#!/usr/bin/env bash
# Fast direct-Kbuild compiler for OHOS-patched OnePlus Pad 3 Pro SM8850 Linux 6.12 GKI Image
# Uses OnePlusOSS prebuilt clang-r536225 + preserves GKI KABI so stock vendor_boot/vendor_dlkm
# .ko modules (msm_drm 144Hz, msm_kgsl Adreno 840, dwc3-msm, ufs-qcom, touch, camera) load cleanly!
#
# Private kernel patches (e.g. code_decrypt_mmap VFS/mm hook + hmos_code_decrypt.ko):
#   Automatically discovered from PRIVATE_PATCHES_DIR, sibling ../Hm2Qcom_private_patches, or
#   ${PORT_WORK}/Hm2Qcom_private_patches (private repo: Qcom-OpenHarmony/Hm2Qcom_private_patches).
#   Set FETCH_PRIVATE_PATCHES=1 to auto-clone/pull, REQUIRE_PRIVATE_PATCHES=1 to fail if absent,
#   or SKIP_PRIVATE_PATCHES=1 to force a public-only build.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="${REPO_DIR:-$(cd "${SCRIPT_DIR}/.." && pwd)}"
PORT_WORK="${PORT_WORK:-/home/ohctf/port_work}"
KERNEL_SRC="${KERNEL_SRC:-${PORT_WORK}/kernel_src_sm8850/kernel_platform/common}"
CLANG_BIN="${CLANG_BIN:-${PORT_WORK}/kernel_src_sm8850/kernel_platform/prebuilts/clang/host/linux-x86/clang-r536225/bin}"
KTOOLS_DIR="${KTOOLS_DIR:-${PORT_WORK}/kernel_src_sm8850/kernel_platform/prebuilts/kernel-build-tools/linux-x86}"
OUT_DIR="${OUT_DIR:-${PORT_WORK}/out_kernel_sm8850}"
KERNEL_LTO="${KERNEL_LTO:-thin}"

PRIVATE_PATCHES_REPO="${PRIVATE_PATCHES_REPO:-git@github.com:Qcom-OpenHarmony/Hm2Qcom_private_patches.git}"
PRIVATE_PATCHES_DIR="${PRIVATE_PATCHES_DIR:-}"
SKIP_PRIVATE_PATCHES="${SKIP_PRIVATE_PATCHES:-0}"
FETCH_PRIVATE_PATCHES="${FETCH_PRIVATE_PATCHES:-0}"
PULL_PRIVATE_PATCHES="${PULL_PRIVATE_PATCHES:-0}"
REQUIRE_PRIVATE_PATCHES="${REQUIRE_PRIVATE_PATCHES:-0}"

export PATH="${CLANG_BIN}:${KTOOLS_DIR}/bin:${PATH}"
export LD_LIBRARY_PATH="${KTOOLS_DIR}/lib64:${LD_LIBRARY_PATH:-}"

apply_patch_idempotent() {
    local patch_file="$1"
    local label="$2"
    if [[ ! -f "$patch_file" ]]; then
        return 0
    fi
    if patch -d "$KERNEL_SRC" -p1 --forward --dry-run --silent < "$patch_file" >/dev/null 2>&1; then
        patch -d "$KERNEL_SRC" -p1 --forward < "$patch_file"
        echo "  [PATCH] Applied ${label}: $(basename "$patch_file")"
    elif patch -d "$KERNEL_SRC" -p1 --reverse --dry-run --silent < "$patch_file" >/dev/null 2>&1; then
        echo "  [SKIP]  Already applied ${label}: $(basename "$patch_file")"
    else
        echo "[ERROR] Failed to apply ${label} patch: ${patch_file}" >&2
        exit 1
    fi
}

resolve_private_patches_dir() {
    if [[ "$SKIP_PRIVATE_PATCHES" == "1" ]]; then
        echo ""
        return 0
    fi
    if [[ -n "$PRIVATE_PATCHES_DIR" ]]; then
        echo "$PRIVATE_PATCHES_DIR"
        return 0
    fi
    local sibling_dir
    sibling_dir="$(dirname "$REPO_DIR")/Hm2Qcom_private_patches"
    if [[ -d "$sibling_dir" ]]; then
        echo "$sibling_dir"
        return 0
    fi
    if [[ -d "${PORT_WORK}/Hm2Qcom_private_patches" ]]; then
        echo "${PORT_WORK}/Hm2Qcom_private_patches"
        return 0
    fi
    if [[ "$FETCH_PRIVATE_PATCHES" == "1" ]]; then
        local target_dir="${PORT_WORK}/Hm2Qcom_private_patches"
        if [[ ! -d "$PORT_WORK" ]]; then
            target_dir="$sibling_dir"
        fi
        echo "==> Cloning private kernel patches from ${PRIVATE_PATCHES_REPO} -> ${target_dir}" >&2
        if git clone --depth 1 "$PRIVATE_PATCHES_REPO" "$target_dir" >&2; then
            echo "$target_dir"
            return 0
        fi
        echo "[WARN] Could not clone private repo ${PRIVATE_PATCHES_REPO} (no access or offline)" >&2
    fi
    echo ""
}

RESOLVED_PRIVATE_DIR="$(resolve_private_patches_dir)"
if [[ -n "$RESOLVED_PRIVATE_DIR" && -d "${RESOLVED_PRIVATE_DIR}/.git" && "$PULL_PRIVATE_PATCHES" == "1" ]]; then
    echo "==> Updating Hm2Qcom_private_patches (${RESOLVED_PRIVATE_DIR})"
    git -C "$RESOLVED_PRIVATE_DIR" pull --ff-only || echo "[WARN] git pull failed; using existing checkout"
fi
if [[ -z "$RESOLVED_PRIVATE_DIR" || ! -d "$RESOLVED_PRIVATE_DIR" ]]; then
    if [[ "$REQUIRE_PRIVATE_PATCHES" == "1" ]]; then
        echo "[ERROR] REQUIRE_PRIVATE_PATCHES=1 but Hm2Qcom_private_patches not found!" >&2
        echo "        Clone ${PRIVATE_PATCHES_REPO} next to kernel_qcom_sm8850 or set PRIVATE_PATCHES_DIR." >&2
        exit 1
    fi
    RESOLVED_PRIVATE_DIR=""
fi

echo "==> [1/5] Applying OHOS 7.0 public kernel patches (AccessTokenID + Binder + VM defaults) to $KERNEL_SRC"
python3 "${REPO_DIR}/scripts/apply_ohos_kernel_patches.py" "$KERNEL_SRC" "${REPO_DIR}/ohos_drivers"
apply_patch_idempotent "${REPO_DIR}/patches/0002-sm8850-6.12.69-upstream-mm-vm-defaults.patch" "public"

echo "==> [2/5] Applying private kernel patches (Hm2Qcom_private_patches)"
if [[ -n "$RESOLVED_PRIVATE_DIR" ]]; then
    echo "  Using PRIVATE_PATCHES_DIR=${RESOLVED_PRIVATE_DIR}"
    if [[ -d "${RESOLVED_PRIVATE_DIR}/kernel_patches/sm8850_6.12" ]]; then
        shopt -s nullglob
        for p in "${RESOLVED_PRIVATE_DIR}/kernel_patches/sm8850_6.12"/*.patch; do
            apply_patch_idempotent "$p" "private"
        done
        shopt -u nullglob
    elif [[ -f "${RESOLVED_PRIVATE_DIR}/code_decrypt_mmap/kernel/0001-mm-vfs-hmos-code-decrypt-mmap-hook-linux6.12.patch" ]]; then
        apply_patch_idempotent \
            "${RESOLVED_PRIVATE_DIR}/code_decrypt_mmap/kernel/0001-mm-vfs-hmos-code-decrypt-mmap-hook-linux6.12.patch" \
            "private"
    else
        echo "  [WARN] No sm8850_6.12 patches found under ${RESOLVED_PRIVATE_DIR}"
    fi
else
    echo "  [INFO] Hm2Qcom_private_patches not present; building without private kernel hooks (set PRIVATE_PATCHES_DIR or FETCH_PRIVATE_PATCHES=1 to include)"
fi

echo "==> [3/5] Preparing .config from gki_defconfig + ohos_sm8850.fragment"
mkdir -p "$OUT_DIR"
MAKE_ARGS=(
    -C "$KERNEL_SRC"
    "O=$OUT_DIR"
    "ARCH=arm64"
    "LLVM=1"
    "LLVM_IAS=1"
    "CROSS_COMPILE=aarch64-linux-gnu-"
    "HOSTCFLAGS=-I${KTOOLS_DIR}/include"
    "HOSTLDFLAGS=-L${KTOOLS_DIR}/lib64 -Wl,-rpath,${KTOOLS_DIR}/lib64"
)

make "${MAKE_ARGS[@]}" gki_defconfig
cat "${REPO_DIR}/configs/ohos_sm8850.fragment" >> "${OUT_DIR}/.config"

LTO_FLAGS=(--enable LTO_CLANG_THIN --disable LTO_CLANG_FULL --disable LTO_NONE)
if [[ "$KERNEL_LTO" == "none" ]]; then
    LTO_FLAGS=(--disable LTO_CLANG_THIN --disable LTO_CLANG_FULL --enable LTO_NONE)
fi

# Enable GENDWARFKSYMS + EXTENDED_MODVERSIONS + CFI_ICALL_NORMALIZE_INTEGERS (exact Android 16
# GKI 6.12 KMI & kCFI ABI match with stock vendor_boot/vendor_dlkm .ko modules!), plus
# CFI_PERMISSIVE and MODULE_FORCE_LOAD safety during OHOS bring-up.
"${KERNEL_SRC}/scripts/config" --file "${OUT_DIR}/.config" \
    --set-str LOCALVERSION "-android16-6-g5fd39602326e-ab16372235-4k" \
    --disable LOCALVERSION_AUTO \
    --enable ACCESS_TOKENID \
    --enable SHARE_FS \
    --enable SHAREFS_SUPPORT_OVERRIDE \
    --enable SHAREFS_SUPPORT_WRITE \
    --enable GENDWARFKSYMS \
    --enable EXTENDED_MODVERSIONS \
    --enable CFI_CLANG \
    --enable CFI_ICALL_NORMALIZE_INTEGERS \
    --enable CFI_PERMISSIVE \
    --set-val GKI_TASK_STRUCT_VENDOR_SIZE_MAX 1024 \
    --enable MODULE_FORCE_LOAD \
    --disable DEBUG_INFO_BTF \
    --disable RUST \
    --disable TRIM_UNUSED_KSYMS \
    --disable MODULE_SIG_FORCE \
    --disable MODULE_SIG_PROTECT \
    "${LTO_FLAGS[@]}"

make "${MAKE_ARGS[@]}" olddefconfig

echo "==> [4/5] Compiling SM8850 6.12 OHOS Image with $(nproc) cores..."
# Override LOCALVERSION env so setlocalversion does not append a trailing '+'
make "${MAKE_ARGS[@]}" LOCALVERSION="" -j"$(nproc)" Image

echo "==> [5/5] Building private out-of-tree kernel modules (if present)"
if [[ -n "$RESOLVED_PRIVATE_DIR" && -f "${RESOLVED_PRIVATE_DIR}/code_decrypt_mmap/kernel/Kbuild" ]]; then
    MOD_STAGE="${OUT_DIR}/private_modules_src/code_decrypt_mmap_kernel"
    MOD_OUT="${OUT_DIR}/private_modules"
    rm -rf "$MOD_STAGE"
    mkdir -p "$MOD_STAGE" "$MOD_OUT"
    cp -a "${RESOLVED_PRIVATE_DIR}/code_decrypt_mmap/kernel/." "$MOD_STAGE/"
    make -C "$OUT_DIR" \
        "M=${MOD_STAGE}" \
        "ARCH=arm64" \
        "LLVM=1" \
        "LLVM_IAS=1" \
        "CROSS_COMPILE=aarch64-linux-gnu-" \
        "HOSTCFLAGS=-I${KTOOLS_DIR}/include" \
        "HOSTLDFLAGS=-L${KTOOLS_DIR}/lib64 -Wl,-rpath,${KTOOLS_DIR}/lib64" \
        LOCALVERSION="" \
        -j"$(nproc)" \
        modules
    cp -f "${MOD_STAGE}/hmos_code_decrypt.ko" "${MOD_OUT}/hmos_code_decrypt.ko"
    echo "  [OK] Built private module: ${MOD_OUT}/hmos_code_decrypt.ko"
    ls -lh "${MOD_OUT}/hmos_code_decrypt.ko"
fi

echo "==> Kernel build complete!"
ls -lh "${OUT_DIR}/arch/arm64/boot/Image"
