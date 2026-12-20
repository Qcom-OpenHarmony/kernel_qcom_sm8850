// SPDX-License-Identifier: GPL-2.0
/*
 * Minimal shmem-backed /dev/ashmem misc driver for OpenHarmony 7.0 on Linux 6.12
 * (Replaces Rust-only staging ashmem without modifying any core kernel ABI.)
 */

#include <linux/init.h>
#include <linux/module.h>
#include <linux/fs.h>
#include <linux/file.h>
#include <linux/mm.h>
#include <linux/mman.h>
#include <linux/miscdevice.h>
#include <linux/mutex.h>
#include <linux/shmem_fs.h>
#include <linux/slab.h>
#include <linux/uaccess.h>
#include <linux/compat.h>
#include <linux/uio.h>
#include "../staging/android/uapi/ashmem.h"

#define ASHMEM_NAME_PREFIX "dev/ashmem/"
#define ASHMEM_NAME_PREFIX_LEN (sizeof(ASHMEM_NAME_PREFIX) - 1)
#define ASHMEM_FULL_NAME_LEN (ASHMEM_NAME_LEN + ASHMEM_NAME_PREFIX_LEN)
#define PROT_MASK (PROT_EXEC | PROT_READ | PROT_WRITE)

struct ohos_ashmem_area {
	char name[ASHMEM_FULL_NAME_LEN];
	struct file *file;
	size_t size;
	unsigned long prot_mask;
	struct mutex lock;
};

static inline vm_flags_t ohos_calc_vm_may_flags(unsigned long prot)
{
	return _calc_vm_trans(prot, PROT_READ, VM_MAYREAD) |
	       _calc_vm_trans(prot, PROT_WRITE, VM_MAYWRITE) |
	       _calc_vm_trans(prot, PROT_EXEC, VM_MAYEXEC);
}

static int ohos_ashmem_open(struct inode *inode, struct file *file)
{
	struct ohos_ashmem_area *asma;

	asma = kzalloc(sizeof(*asma), GFP_KERNEL);
	if (!asma)
		return -ENOMEM;

	memcpy(asma->name, ASHMEM_NAME_PREFIX, ASHMEM_NAME_PREFIX_LEN);
	asma->prot_mask = PROT_MASK;
	mutex_init(&asma->lock);
	file->private_data = asma;
	return 0;
}

static int ohos_ashmem_release(struct inode *inode, struct file *file)
{
	struct ohos_ashmem_area *asma = file->private_data;

	if (asma) {
		if (asma->file)
			fput(asma->file);
		kfree(asma);
	}
	return 0;
}

static ssize_t ohos_ashmem_read_iter(struct kiocb *iocb, struct iov_iter *iter)
{
	struct ohos_ashmem_area *asma = iocb->ki_filp->private_data;
	struct file *vmfile = NULL;
	ssize_t ret;

	mutex_lock(&asma->lock);
	if (!asma->file) {
		mutex_unlock(&asma->lock);
		return 0;
	}
	vmfile = get_file(asma->file);
	mutex_unlock(&asma->lock);

	ret = vfs_iter_read(vmfile, iter, &iocb->ki_pos, 0);
	fput(vmfile);
	return ret;
}

static loff_t ohos_ashmem_llseek(struct file *file, loff_t offset, int origin)
{
	struct ohos_ashmem_area *asma = file->private_data;
	struct file *vmfile = NULL;
	loff_t ret;

	mutex_lock(&asma->lock);
	if (asma->size == 0) {
		mutex_unlock(&asma->lock);
		return -EINVAL;
	}
	if (!asma->file) {
		mutex_unlock(&asma->lock);
		return -EBADF;
	}
	vmfile = get_file(asma->file);
	mutex_unlock(&asma->lock);

	ret = vfs_llseek(vmfile, offset, origin);
	if (ret >= 0)
		file->f_pos = vmfile->f_pos;
	fput(vmfile);
	return ret;
}

static int ohos_ashmem_mmap(struct file *file, struct vm_area_struct *vma)
{
	struct ohos_ashmem_area *asma = file->private_data;
	int ret = 0;

	mutex_lock(&asma->lock);

	if (!asma->size) {
		ret = -EINVAL;
		goto out;
	}

	if (vma->vm_end - vma->vm_start > PAGE_ALIGN(asma->size)) {
		ret = -EINVAL;
		goto out;
	}

	if ((vma->vm_flags & ~calc_vm_prot_bits(asma->prot_mask, 0)) &
	    calc_vm_prot_bits(PROT_MASK, 0)) {
		ret = -EPERM;
		goto out;
	}
	vm_flags_clear(vma, ohos_calc_vm_may_flags(~asma->prot_mask));

	if (!asma->file) {
		const char *name = ASHMEM_NAME_DEF;
		struct file *vmfile;

		if (asma->name[ASHMEM_NAME_PREFIX_LEN] != 0)
			name = asma->name;

		vmfile = shmem_file_setup(name, asma->size, vma->vm_flags);
		if (IS_ERR(vmfile)) {
			ret = PTR_ERR(vmfile);
			goto out;
		}
		vmfile->f_mode |= FMODE_LSEEK;
		asma->file = vmfile;
	}

	vma_set_file(vma, asma->file);
	if (vma->vm_flags & VM_SHARED) {
		ret = shmem_zero_setup(vma);
		if (!ret)
			vma_set_file(vma, asma->file);
	} else {
		ret = call_mmap(asma->file, vma);
	}

out:
	mutex_unlock(&asma->lock);
	return ret;
}

static int ohos_ashmem_set_name(struct ohos_ashmem_area *asma, void __user *name)
{
	char local_name[ASHMEM_NAME_LEN];
	long len;
	int ret = 0;

	len = strncpy_from_user(local_name, name, ASHMEM_NAME_LEN);
	if (len < 0)
		return len;

	mutex_lock(&asma->lock);
	if (asma->file) {
		ret = -EINVAL;
	} else {
		strscpy(asma->name + ASHMEM_NAME_PREFIX_LEN, local_name,
			ASHMEM_NAME_LEN);
	}
	mutex_unlock(&asma->lock);
	return ret;
}

static int ohos_ashmem_get_name(struct ohos_ashmem_area *asma, void __user *name)
{
	char local_name[ASHMEM_NAME_LEN];
	size_t len;

	mutex_lock(&asma->lock);
	if (asma->name[ASHMEM_NAME_PREFIX_LEN] != 0) {
		len = strscpy(local_name, asma->name + ASHMEM_NAME_PREFIX_LEN,
			      ASHMEM_NAME_LEN);
	} else {
		len = strscpy(local_name, ASHMEM_NAME_DEF, ASHMEM_NAME_LEN);
	}
	mutex_unlock(&asma->lock);

	if (copy_to_user(name, local_name, len + 1))
		return -EFAULT;
	return 0;
}

static int ohos_ashmem_set_prot_mask(struct ohos_ashmem_area *asma,
				     unsigned long prot)
{
	int ret = 0;

	mutex_lock(&asma->lock);
	if ((prot & ~PROT_MASK) || (prot & ~asma->prot_mask))
		ret = -EINVAL;
	else
		asma->prot_mask = prot;
	mutex_unlock(&asma->lock);
	return ret;
}

static long ohos_ashmem_ioctl(struct file *file, unsigned int cmd,
			      unsigned long arg)
{
	struct ohos_ashmem_area *asma = file->private_data;
	long ret = -ENOTTY;

	switch (cmd) {
	case ASHMEM_SET_NAME:
		ret = ohos_ashmem_set_name(asma, (void __user *)arg);
		break;
	case ASHMEM_GET_NAME:
		ret = ohos_ashmem_get_name(asma, (void __user *)arg);
		break;
	case ASHMEM_SET_SIZE:
		ret = -EINVAL;
		mutex_lock(&asma->lock);
		if (!asma->file) {
			ret = 0;
			asma->size = (size_t)arg;
		}
		mutex_unlock(&asma->lock);
		break;
	case ASHMEM_GET_SIZE:
		ret = asma->size;
		break;
	case ASHMEM_SET_PROT_MASK:
		ret = ohos_ashmem_set_prot_mask(asma, arg);
		break;
	case ASHMEM_GET_PROT_MASK:
		ret = asma->prot_mask;
		break;
	case ASHMEM_PIN:
		ret = ASHMEM_NOT_PURGED;
		break;
	case ASHMEM_UNPIN:
		ret = 0;
		break;
	case ASHMEM_GET_PIN_STATUS:
		ret = ASHMEM_IS_PINNED;
		break;
	case ASHMEM_PURGE_ALL_CACHES:
		ret = 0;
		break;
	case ASHMEM_GET_FILE_ID: {
		unsigned long id = 0;
		mutex_lock(&asma->lock);
		if (asma->file)
			id = (unsigned long)file_inode(asma->file)->i_ino;
		mutex_unlock(&asma->lock);
		ret = put_user(id, (unsigned long __user *)arg);
		break;
	}
	}
	return ret;
}

static const struct file_operations ohos_ashmem_fops = {
	.owner = THIS_MODULE,
	.open = ohos_ashmem_open,
	.release = ohos_ashmem_release,
	.read_iter = ohos_ashmem_read_iter,
	.llseek = ohos_ashmem_llseek,
	.mmap = ohos_ashmem_mmap,
	.unlocked_ioctl = ohos_ashmem_ioctl,
#ifdef CONFIG_COMPAT
	.compat_ioctl = compat_ptr_ioctl,
#endif
};

static struct miscdevice ohos_ashmem_misc = {
	.minor = MISC_DYNAMIC_MINOR,
	.name = "ashmem",
	.fops = &ohos_ashmem_fops,
	.mode = 0666,
};

static int __init ohos_ashmem_init(void)
{
	int ret = misc_register(&ohos_ashmem_misc);
	if (ret)
		pr_err("ohos_ashmem: misc_register failed: %d\n", ret);
	else
		pr_info("ohos_ashmem: /dev/ashmem initialized\n");
	return ret;
}
device_initcall(ohos_ashmem_init);
