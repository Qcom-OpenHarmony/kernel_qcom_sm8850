#!/usr/bin/env python3
"""
Idempotently apply OpenHarmony 7.0 kernel patches (AccessTokenID + Binder token/sender_info)
onto OnePlus Pad 3 Pro SM8850 Linux 6.12 kernel_platform/common while preserving GKI KABI
via ANDROID_KABI_USE(7/8) in struct task_struct.
"""
import os
import pathlib
import shutil
import sys


def patch_file(path: pathlib.Path, marker: str, target: str, replacement: str):
    text = path.read_text()
    if marker in text:
        print(f"[SKIP] {path.name} already patched ({marker})")
        return
    if target not in text:
        raise RuntimeError(f"Target anchor not found in {path}:\n{target}")
    path.write_text(text.replace(target, replacement, 1))
    print(f"[PATCH] {path}")


def main():
    if len(sys.argv) < 3:
        print("Usage: apply_ohos_kernel_patches.py <kernel_common_dir> <ohos_drivers_dir>")
        sys.exit(1)

    kdir = pathlib.Path(sys.argv[1])
    ohos_drv = pathlib.Path(sys.argv[2])

    # 0. Align SUBLEVEL to 69 so vermagic matches stock Android 16 GKI 6.12.69 vendor modules
    patch_file(
        kdir / "Makefile",
        "SUBLEVEL = 69",
        "SUBLEVEL = 58\n",
        "SUBLEVEL = 69\n",
    )

    # 1. Copy drivers/accesstokenid/
    dst_at = kdir / "drivers/accesstokenid"
    if dst_at.exists():
        shutil.rmtree(dst_at)
    shutil.copytree(ohos_drv / "accesstokenid", dst_at)
    print(f"[COPY] {dst_at}")

    # 1b. Copy fs/sharefs/ (OpenHarmony cross-app URI & appdata sharefs)
    src_sfs = ohos_drv / "sharefs"
    if src_sfs.is_dir():
        dst_sfs = kdir / "fs/sharefs"
        if dst_sfs.exists():
            shutil.rmtree(dst_sfs)
        shutil.copytree(src_sfs, dst_sfs)
        print(f"[COPY] {dst_sfs}")
        patch_file(
            kdir / "fs/Kconfig",
            'source "fs/sharefs/Kconfig"',
            'source "fs/unicode/Kconfig"\n',
            'source "fs/unicode/Kconfig"\nsource "fs/sharefs/Kconfig"\n',
        )
        patch_file(
            kdir / "fs/Makefile",
            "CONFIG_SHARE_FS",
            "obj-$(CONFIG_EROFS_FS)\t\t+= erofs/\n",
            "obj-$(CONFIG_EROFS_FS)\t\t+= erofs/\nobj-$(CONFIG_SHARE_FS)\t\t+= sharefs/\n",
        )

    # 2. drivers/Kconfig & drivers/Makefile
    patch_file(
        kdir / "drivers/Kconfig",
        'source "drivers/accesstokenid/Kconfig"',
        "endmenu\n",
        'source "drivers/accesstokenid/Kconfig"\n\nendmenu\n',
    )
    patch_file(
        kdir / "drivers/Makefile",
        "CONFIG_ACCESS_TOKENID",
        "obj-$(CONFIG_S390)\t\t+= s390/\n",
        "obj-$(CONFIG_S390)\t\t+= s390/\nobj-$(CONFIG_ACCESS_TOKENID)\t+= accesstokenid/\n",
    )

    # 3. include/linux/sched.h — use ANDROID_KABI_USE(7/8) to preserve GKI KABI!
    patch_file(
        kdir / "include/linux/sched.h",
        "CONFIG_ACCESS_TOKENID",
        "\tANDROID_KABI_RESERVE(7);\n\tANDROID_KABI_RESERVE(8);\n",
        "#ifdef CONFIG_ACCESS_TOKENID\n"
        "\tANDROID_KABI_USE(7, u64 token);\n"
        "\tANDROID_KABI_USE(8, u64 ftoken);\n"
        "#else\n"
        "\tANDROID_KABI_RESERVE(7);\n"
        "\tANDROID_KABI_RESERVE(8);\n"
        "#endif\n",
    )

    # 4. include/linux/uidgid.h
    patch_file(
        kdir / "include/linux/uidgid.h",
        "NWEBSPAWN_UID",
        "#define GLOBAL_ROOT_GID KGIDT_INIT(0)\n",
        "#define GLOBAL_ROOT_GID KGIDT_INIT(0)\n\n"
        "#ifdef CONFIG_ACCESS_TOKENID\n"
        "#define NWEBSPAWN_UID KUIDT_INIT(3081)\n"
        "#endif\n",
    )

    # 5. kernel/fork.c
    patch_file(
        kdir / "kernel/fork.c",
        "CONFIG_ACCESS_TOKENID",
        "\terr = arch_dup_task_struct(tsk, orig);\n\tif (err)\n\t\tgoto free_tsk;\n",
        "\terr = arch_dup_task_struct(tsk, orig);\n\tif (err)\n\t\tgoto free_tsk;\n\n"
        "#ifdef CONFIG_ACCESS_TOKENID\n"
        "\ttsk->token = orig->token;\n"
        "\ttsk->ftoken = 0;\n"
        "#endif\n",
    )

    # 6. include/uapi/linux/android/binder.h
    patch_file(
        kdir / "include/uapi/linux/android/binder.h",
        "BINDER_GET_ACCESS_TOKEN",
        "\tBINDER_GET_EXTENDED_ERROR\t= _IOWR('b', 17, struct binder_extended_error),\n};",
        "\tBINDER_GET_EXTENDED_ERROR\t= _IOWR('b', 17, struct binder_extended_error),\n};\n\n"
        "struct binder_feature_set {\n"
        "\t__u64 feature_set;\n"
        "};\n\n"
        "struct access_token {\n"
        "\t__u64 sender_tokenid;\n"
        "\t__u64 first_tokenid;\n"
        "\t__u64 reserved[2];\n"
        "};\n\n"
        "struct binder_sender_info {\n"
        "\tstruct access_token tokens;\n"
        "\t__u64 sender_pid_nr;\n"
        "};\n\n"
        "#define BINDER_FEATURE_SET\t_IOWR('b', 30, struct binder_feature_set)\n"
        "#define BINDER_GET_ACCESS_TOKEN\t_IOWR('b', 31, struct access_token)\n"
        "#define BINDER_GET_SENDER_INFO\t_IOWR('b', 32, struct binder_sender_info)",
    )

    # 7. drivers/android/binder_internal.h
    patch_file(
        kdir / "drivers/android/binder_internal.h",
        "struct access_token tokens;",
        "\tenum binder_prio_state prio_state;\n};",
        "\tenum binder_prio_state prio_state;\n"
        "#ifdef CONFIG_ACCESS_TOKENID\n"
        "\tstruct access_token tokens;\n"
        "\t__u64 sender_pid_nr;\n"
        "#endif\n};",
    )
    patch_file(
        kdir / "drivers/android/binder_internal.h",
        "u64 sender_tokenid;",
        "\tspinlock_t lock;\n\tANDROID_VENDOR_DATA(1);\n\tANDROID_OEM_DATA(1);\n};",
        "\tspinlock_t lock;\n\tANDROID_VENDOR_DATA(1);\n\tANDROID_OEM_DATA(1);\n"
        "#ifdef CONFIG_ACCESS_TOKENID\n"
        "\tu64 sender_tokenid;\n"
        "\tu64 first_tokenid;\n"
        "#endif\n};",
    )

    # 8. drivers/android/binder.c
    binder_c = kdir / "drivers/android/binder.c"
    patch_file(
        binder_c,
        "BINDER_CURRENT_FEATURE_SET",
        "#define FORBIDDEN_MMAP_FLAGS                (VM_WRITE)\n",
        "#define FORBIDDEN_MMAP_FLAGS                (VM_WRITE)\n\n"
        "#ifdef CONFIG_ACCESS_TOKENID\n"
        "#define ENABLE_ACCESS_TOKENID 1\n"
        "#define ENABLE_BINDER_SENDER_INFO 1\n"
        "#else\n"
        "#define ENABLE_ACCESS_TOKENID 0\n"
        "#define ENABLE_BINDER_SENDER_INFO 0\n"
        "#endif\n"
        "#define BINDER_CURRENT_FEATURE_SET ((ENABLE_ACCESS_TOKENID << 0) | (ENABLE_BINDER_SENDER_INFO << 2))\n",
    )
    patch_file(
        binder_c,
        "t->sender_tokenid = current->token;",
        "\tt->sender_euid = task_euid(proc->tsk);\n",
        "\tt->sender_euid = task_euid(proc->tsk);\n"
        "#ifdef CONFIG_ACCESS_TOKENID\n"
        "\tt->sender_tokenid = current->token;\n"
        "\tt->first_tokenid = current->ftoken;\n"
        "#endif\n",
    )
    patch_file(
        binder_c,
        "thread->tokens.sender_tokenid = t->sender_tokenid;",
        "\t\tt->buffer->allow_user_free = 1;\n",
        "\t\tt->buffer->allow_user_free = 1;\n"
        "#ifdef CONFIG_ACCESS_TOKENID\n"
        "\t\tbinder_inner_proc_lock(thread->proc);\n"
        "\t\tthread->tokens.sender_tokenid = t->sender_tokenid;\n"
        "\t\tthread->tokens.first_tokenid = t->first_tokenid;\n"
        "\t\tthread->sender_pid_nr = t->from_pid;\n"
        "\t\tbinder_inner_proc_unlock(thread->proc);\n"
        "#endif\n",
    )
    # 8b. Report the real sender pid for one-way (async) BR_TRANSACTIONs.
    # Stock Linux binder reports sender_pid = 0 for TF_ONE_WAY, so OHOS
    # IPCSkeleton::GetCallingPid() returns 0 and RenderService
    # (RSTransactionData::IsCallingPidValid) drops every async COMMIT_TRANSACTION
    # from non-system HAPs -> third-party apps stuck on startingWindow.
    # HongMeng kernel returns the real pid here; align Linux with it.
    # BR_REPLY keeps sender_pid = 0 (unchanged semantics).
    patch_file(
        binder_c,
        "OHOS_ONEWAY_SENDER_PID",
        "\t\t} else {\n\t\t\ttrd->sender_pid = 0;\n\t\t}\n",
        "\t\t} else {\n"
        "\t\t\t/* OHOS_ONEWAY_SENDER_PID */\n"
        "\t\t\ttrd->sender_pid = (cmd == BR_TRANSACTION &&\n"
        "\t\t\t\t\t   (t->flags & TF_ONE_WAY)) ?\n"
        "\t\t\t\t\t  t->from_pid : 0;\n"
        "\t\t}\n",
    )
    patch_file(
        binder_c,
        "case BINDER_GET_ACCESS_TOKEN:",
        "\tcase BINDER_GET_EXTENDED_ERROR:\n"
        "\t\tret = binder_ioctl_get_extended_error(thread, ubuf);\n"
        "\t\tif (ret < 0)\n"
        "\t\t\tgoto err;\n"
        "\t\tbreak;\n",
        "\tcase BINDER_GET_EXTENDED_ERROR:\n"
        "\t\tret = binder_ioctl_get_extended_error(thread, ubuf);\n"
        "\t\tif (ret < 0)\n"
        "\t\t\tgoto err;\n"
        "\t\tbreak;\n"
        "\tcase BINDER_FEATURE_SET: {\n"
        "\t\tstruct binder_feature_set __user *features = ubuf;\n"
        "\t\tif (_IOC_SIZE(cmd) != sizeof(struct binder_feature_set)) {\n"
        "\t\t\tret = -EINVAL;\n"
        "\t\t\tgoto err;\n"
        "\t\t}\n"
        "\t\tif (put_user(BINDER_CURRENT_FEATURE_SET, &features->feature_set)) {\n"
        "\t\t\tret = -EFAULT;\n"
        "\t\t\tgoto err;\n"
        "\t\t}\n"
        "\t\tbreak;\n"
        "\t}\n"
        "#ifdef CONFIG_ACCESS_TOKENID\n"
        "\tcase BINDER_GET_ACCESS_TOKEN: {\n"
        "\t\tstruct access_token __user *tokens = ubuf;\n"
        "\t\tu64 token, ftoken;\n"
        "\t\tif (_IOC_SIZE(cmd) != sizeof(struct access_token)) {\n"
        "\t\t\tret = -EINVAL;\n"
        "\t\t\tgoto err;\n"
        "\t\t}\n"
        "\t\tbinder_inner_proc_lock(proc);\n"
        "\t\ttoken = thread->tokens.sender_tokenid;\n"
        "\t\tftoken = thread->tokens.first_tokenid;\n"
        "\t\tbinder_inner_proc_unlock(proc);\n"
        "\t\tif (put_user(token, &tokens->sender_tokenid) ||\n"
        "\t\t    put_user(ftoken, &tokens->first_tokenid)) {\n"
        "\t\t\tret = -EFAULT;\n"
        "\t\t\tgoto err;\n"
        "\t\t}\n"
        "\t\tbreak;\n"
        "\t}\n"
        "\tcase BINDER_GET_SENDER_INFO: {\n"
        "\t\tstruct binder_sender_info __user *sender = ubuf;\n"
        "\t\tu64 token, ftoken, sender_pid_nr;\n"
        "\t\tif (_IOC_SIZE(cmd) != sizeof(struct binder_sender_info)) {\n"
        "\t\t\tret = -EINVAL;\n"
        "\t\t\tgoto err;\n"
        "\t\t}\n"
        "\t\tbinder_inner_proc_lock(proc);\n"
        "\t\ttoken = thread->tokens.sender_tokenid;\n"
        "\t\tftoken = thread->tokens.first_tokenid;\n"
        "\t\tsender_pid_nr = thread->sender_pid_nr;\n"
        "\t\tbinder_inner_proc_unlock(proc);\n"
        "\t\tif (put_user(token, &sender->tokens.sender_tokenid) ||\n"
        "\t\t    put_user(ftoken, &sender->tokens.first_tokenid) ||\n"
        "\t\t    put_user(sender_pid_nr, &sender->sender_pid_nr)) {\n"
        "\t\t\tret = -EFAULT;\n"
        "\t\t\tgoto err;\n"
        "\t\t}\n"
        "\t\tbreak;\n"
        "\t}\n"
        "#endif\n",
    )

    # AnCo / iSulad container support: binderfs cdev + mknod minor lookup so
    # container /dev/binder & /dev/hwbinder (mknod'd with host binderfs major:minor)
    # resolve directly to the host binderfs device (allowing Android servicemanager
    # to register as SA 9999 with host OHOS samgr).
    binder_internal_h = kdir / "drivers/android/binder_internal.h"
    binderfs_c = kdir / "drivers/android/binderfs.c"
    loop_c = kdir / "drivers/block/loop.c"

    patch_file(
        binder_internal_h,
        "binderfs_lookup_mknod_device",
        "#ifdef CONFIG_ANDROID_BINDERFS\n"
        "extern bool is_binderfs_device(const struct inode *inode);\n",
        "#ifdef CONFIG_ANDROID_BINDERFS\n"
        "extern bool is_binderfs_device(const struct inode *inode);\n"
        "extern struct binder_device *binderfs_lookup_mknod_device(dev_t rdev,\n"
        "\t\t\t\t\t\t\t  struct dentry **proc_log_dir_out);\n",
    )
    patch_file(
        binder_internal_h,
        "static inline struct binder_device *binderfs_lookup_mknod_device",
        "static inline bool is_binderfs_device(const struct inode *inode)\n"
        "{\n"
        "\treturn false;\n"
        "}\n",
        "static inline bool is_binderfs_device(const struct inode *inode)\n"
        "{\n"
        "\treturn false;\n"
        "}\n"
        "static inline struct binder_device *binderfs_lookup_mknod_device(dev_t rdev,\n"
        "\t\t\t\t\t\t\t\t struct dentry **proc_log_dir_out)\n"
        "{\n"
        "\treturn NULL;\n"
        "}\n",
    )
    patch_file(
        binder_c,
        "binderfs_lookup_mknod_device",
        "\tif (is_binderfs_device(nodp)) {\n"
        "\t\tbinder_dev = nodp->i_private;\n"
        "\t\tinfo = nodp->i_sb->s_fs_info;\n"
        "\t\tbinder_binderfs_dir_entry_proc = info->proc_log_dir;\n"
        "\t} else {\n"
        "\t\tbinder_dev = container_of(filp->private_data,\n"
        "\t\t\t\t\t  struct binder_device, miscdev);\n"
        "\t}\n"
        "\trefcount_inc(&binder_dev->ref);\n",
        "\tif (is_binderfs_device(nodp)) {\n"
        "\t\tbinder_dev = nodp->i_private;\n"
        "\t\tinfo = nodp->i_sb->s_fs_info;\n"
        "\t\tbinder_binderfs_dir_entry_proc = info->proc_log_dir;\n"
        "\t\trefcount_inc(&binder_dev->ref);\n"
        "\t} else if ((binder_dev = binderfs_lookup_mknod_device(\n"
        "\t\t\t    nodp->i_rdev,\n"
        "\t\t\t    &binder_binderfs_dir_entry_proc)) != NULL) {\n"
        "\t\t/* refcount already incremented under binderfs_ns_lock */\n"
        "\t} else if (filp->private_data) {\n"
        "\t\tbinder_dev = container_of(filp->private_data,\n"
        "\t\t\t\t\t  struct binder_device, miscdev);\n"
        "\t\trefcount_inc(&binder_dev->ref);\n"
        "\t} else {\n"
        "\t\tput_cred(proc->cred);\n"
        "\t\tput_task_struct(proc->tsk);\n"
        "\t\tdbitmap_free(&proc->dmap);\n"
        "\t\tkfree(proc_wrap);\n"
        "\t\treturn -ENXIO;\n"
        "\t}\n",
    )
    patch_file(
        binderfs_c,
        "<linux/cdev.h>",
        "#include <linux/compiler_types.h>\n",
        "#include <linux/compiler_types.h>\n#include <linux/cdev.h>\n",
    )
    patch_file(
        binderfs_c,
        "binderfs_ns_entries",
        "static dev_t binderfs_dev;\nstatic DEFINE_MUTEX(binderfs_minors_mutex);\n",
        "static dev_t binderfs_dev;\n"
        "static DEFINE_MUTEX(binderfs_minors_mutex);\n\n"
        "struct binderfs_ns_entry {\n"
        "\tstruct list_head node;\n"
        "\tstruct binder_device *device;\n"
        "\tstruct binderfs_info *info;\n"
        "\tint minor;\n"
        "};\n\n"
        "static struct cdev binderfs_cdev;\n"
        "static LIST_HEAD(binderfs_ns_entries);\n"
        "static DEFINE_MUTEX(binderfs_ns_lock);\n",
    )
    patch_file(
        binderfs_c,
        "binderfs_lookup_mknod_device",
        "bool is_binderfs_device(const struct inode *inode)\n"
        "{\n"
        "\tif (inode->i_sb->s_magic == BINDERFS_SUPER_MAGIC)\n"
        "\t\treturn true;\n\n"
        "\treturn false;\n"
        "}\n",
        "bool is_binderfs_device(const struct inode *inode)\n"
        "{\n"
        "\tif (inode->i_sb->s_magic == BINDERFS_SUPER_MAGIC)\n"
        "\t\treturn true;\n\n"
        "\treturn false;\n"
        "}\n\n"
        "struct binder_device *binderfs_lookup_mknod_device(dev_t rdev,\n"
        "\t\t\t\t\t\t   struct dentry **proc_log_dir_out)\n"
        "{\n"
        "\tstruct binderfs_ns_entry *entry, *chosen = NULL;\n\n"
        "\tif (MAJOR(rdev) != MAJOR(binderfs_dev))\n"
        "\t\treturn NULL;\n\n"
        "\tmutex_lock(&binderfs_ns_lock);\n"
        "\tlist_for_each_entry(entry, &binderfs_ns_entries, node) {\n"
        "\t\tif (entry->minor == MINOR(rdev)) {\n"
        "\t\t\tchosen = entry;\n"
        "\t\t\trefcount_inc(&chosen->device->ref);\n"
        "\t\t\tif (proc_log_dir_out)\n"
        "\t\t\t\t*proc_log_dir_out = chosen->info->proc_log_dir;\n"
        "\t\t\tbreak;\n"
        "\t\t}\n"
        "\t}\n"
        "\tmutex_unlock(&binderfs_ns_lock);\n"
        "\treturn chosen ? chosen->device : NULL;\n"
        "}\n",
    )
    patch_file(
        binderfs_c,
        "struct binderfs_ns_entry *ns_entry = NULL;",
        "\tstruct binderfs_info *info = sb->s_fs_info;\n",
        "\tstruct binderfs_info *info = sb->s_fs_info;\n"
        "\tstruct binderfs_ns_entry *ns_entry = NULL;\n",
    )
    patch_file(
        binderfs_c,
        "ns_entry = kzalloc(sizeof(*ns_entry)",
        "\tdevice = kzalloc(sizeof(*device), GFP_KERNEL);\n"
        "\tif (!device)\n"
        "\t\tgoto err;\n",
        "\tdevice = kzalloc(sizeof(*device), GFP_KERNEL);\n"
        "\tif (!device)\n"
        "\t\tgoto err;\n\n"
        "\tns_entry = kzalloc(sizeof(*ns_entry), GFP_KERNEL);\n"
        "\tif (!ns_entry)\n"
        "\t\tgoto err;\n",
    )
    patch_file(
        binderfs_c,
        "list_add_tail(&ns_entry->node, &binderfs_ns_entries);",
        "\tinode->i_private = device;\n"
        "\td_instantiate(dentry, inode);\n"
        "\tfsnotify_create(root->d_inode, dentry);\n"
        "\tinode_unlock(d_inode(root));\n\n"
        "\treturn 0;\n\n"
        "err:\n"
        "\tkfree(name);\n",
        "\tinode->i_private = device;\n"
        "\td_instantiate(dentry, inode);\n"
        "\tfsnotify_create(root->d_inode, dentry);\n"
        "\tns_entry->device = device;\n"
        "\tns_entry->info = info;\n"
        "\tns_entry->minor = minor;\n"
        "\tmutex_lock(&binderfs_ns_lock);\n"
        "\tlist_add_tail(&ns_entry->node, &binderfs_ns_entries);\n"
        "\tmutex_unlock(&binderfs_ns_lock);\n"
        "\tinode_unlock(d_inode(root));\n\n"
        "\treturn 0;\n\n"
        "err:\n"
        "\tkfree(ns_entry);\n"
        "\tkfree(name);\n",
    )
    patch_file(
        binderfs_c,
        "list_for_each_entry_safe(entry, tmp, &binderfs_ns_entries, node)",
        "static void binderfs_evict_inode(struct inode *inode)\n"
        "{\n"
        "\tstruct binder_device *device = inode->i_private;\n"
        "\tstruct binderfs_info *info = BINDERFS_SB(inode->i_sb);\n",
        "static void binderfs_evict_inode(struct inode *inode)\n"
        "{\n"
        "\tstruct binder_device *device = inode->i_private;\n"
        "\tstruct binderfs_info *info = BINDERFS_SB(inode->i_sb);\n"
        "\tstruct binderfs_ns_entry *entry, *tmp;\n",
    )
    patch_file(
        binderfs_c,
        "list_del(&entry->node);",
        "\tida_free(&binderfs_minors, device->miscdev.minor);\n"
        "\tmutex_unlock(&binderfs_minors_mutex);\n\n"
        "\tif (refcount_dec_and_test(&device->ref)) {\n",
        "\tida_free(&binderfs_minors, device->miscdev.minor);\n"
        "\tmutex_unlock(&binderfs_minors_mutex);\n\n"
        "\tmutex_lock(&binderfs_ns_lock);\n"
        "\tlist_for_each_entry_safe(entry, tmp, &binderfs_ns_entries, node) {\n"
        "\t\tif (entry->device == device) {\n"
        "\t\t\tlist_del(&entry->node);\n"
        "\t\t\tkfree(entry);\n"
        "\t\t\tbreak;\n"
        "\t\t}\n"
        "\t}\n"
        "\tmutex_unlock(&binderfs_ns_lock);\n\n"
        "\tif (refcount_dec_and_test(&device->ref)) {\n",
    )
    patch_file(
        binderfs_c,
        "cdev_init(&binderfs_cdev",
        "\tret = register_filesystem(&binder_fs_type);\n"
        "\tif (ret) {\n"
        "\t\tunregister_chrdev_region(binderfs_dev, BINDERFS_MAX_MINOR);\n"
        "\t\treturn ret;\n"
        "\t}\n",
        "\tcdev_init(&binderfs_cdev, &binder_fops);\n"
        "\tbinderfs_cdev.owner = THIS_MODULE;\n"
        "\tret = cdev_add(&binderfs_cdev, binderfs_dev, BINDERFS_MAX_MINOR);\n"
        "\tif (ret) {\n"
        "\t\tunregister_chrdev_region(binderfs_dev, BINDERFS_MAX_MINOR);\n"
        "\t\treturn ret;\n"
        "\t}\n\n"
        "\tret = register_filesystem(&binder_fs_type);\n"
        "\tif (ret) {\n"
        "\t\tcdev_del(&binderfs_cdev);\n"
        "\t\tunregister_chrdev_region(binderfs_dev, BINDERFS_MAX_MINOR);\n"
        "\t\treturn ret;\n"
        "\t}\n",
    )

    # AnCo apexd expects 1:1 loop device minor numbering (loopN = 7:N);
    # ignore bootloader cmdline loop.max_part=7 which strides minors by 8.
    patch_file(
        loop_c,
        "ignore bootloader loop.max_part=7",
        "\tpart_shift = 0;\n\tif (max_part > 0) {\n",
        "\t/* AnCo apexd expects 1:1 loop minor numbering; ignore bootloader loop.max_part=7 */\n"
        "\tmax_part = 0;\n"
        "\tpart_shift = 0;\n"
        "\tif (max_part > 0) {\n",
    )

    print("=== All OHOS 7.0 Linux 6.12 kernel patches applied cleanly ===")


if __name__ == "__main__":
    main()
