#!/usr/bin/env bash
# Fast direct-Kbuild compiler for OHOS-patched OnePlus Pad 3 Pro SM8850 Linux 6.12 GKI Image
# Uses OnePlusOSS prebuilt clang-r536225 + preserves GKI KABI so stock vendor_boot/vendor_dlkm
# .ko modules (msm_drm 144Hz, msm_kgsl Adreno 840, dwc3-msm, ufs-qcom, touch, camera) load cleanly!
set -euo pipefail

PORT_WORK="${PORT_WORK:-/home/ohctf/port_work}"
KERNEL_SRC="${KERNEL_SRC:-${PORT_WORK}/kernel_src_sm8850/kernel_platform/common}"
CLANG_BIN="${PORT_WORK}/kernel_src_sm8850/kernel_platform/prebuilts/clang/host/linux-x86/clang-r536225/bin"
KTOOLS_DIR="${PORT_WORK}/kernel_src_sm8850/kernel_platform/prebuilts/kernel-build-tools/linux-x86"
REPO_DIR="${PORT_WORK}/kernel_qcom_sm8850"
OUT_DIR="${PORT_WORK}/out_kernel_sm8850"

export PATH="${CLANG_BIN}:${KTOOLS_DIR}/bin:${PATH}"
export LD_LIBRARY_PATH="${KTOOLS_DIR}/lib64:${LD_LIBRARY_PATH:-}"

echo "==> [1/4] Applying OHOS 7.0 kernel patches (AccessTokenID + Binder) to $KERNEL_SRC"
python3 "${REPO_DIR}/scripts/apply_ohos_kernel_patches.py" "$KERNEL_SRC" "${REPO_DIR}/ohos_drivers"

echo "==> [2/4] Preparing .config from gki_defconfig + ohos_sm8850.fragment"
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

# Enable GENDWARFKSYMS (Android 16 GKI KMI CRC match!) + MODULE_FORCE_LOAD safety;
# disable TRIM_UNUSED_KSYMS so all stock vendor_boot/vendor_dlkm .ko symbols remain exported.
"${KERNEL_SRC}/scripts/config" --file "${OUT_DIR}/.config" \
    --set-str LOCALVERSION "-android16-6-o-gd49c9d7602d2-4k" \
    --disable LOCALVERSION_AUTO \
    --enable ACCESS_TOKENID \
    --enable GENDWARFKSYMS \
    --enable MODULE_FORCE_LOAD \
    --disable DEBUG_INFO_BTF \
    --disable RUST \
    --disable TRIM_UNUSED_KSYMS \
    --disable MODULE_SIG_FORCE \
    --disable MODULE_SIG_PROTECT \
    --disable LTO_CLANG_THIN \
    --disable LTO_CLANG_FULL \
    --enable LTO_NONE

make "${MAKE_ARGS[@]}" olddefconfig

echo "==> [3/4] Compiling SM8850 6.12 OHOS Image with $(nproc) cores..."
make "${MAKE_ARGS[@]}" -j"$(nproc)" Image

echo "==> [4/4] Kernel build complete!"
ls -lh "${OUT_DIR}/arch/arm64/boot/Image"
