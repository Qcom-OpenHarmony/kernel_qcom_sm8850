// SPDX-License-Identifier: GPL-2.0-only
/*
 * AnCo / iSulad (DroidTong) host compatibility stubs for SM8850 OHOS/HMOS kernel:
 *  - /dev/hwlog_exception, /dev/hwlog_jank, /dev/hwlog_dubai (sink misc devices)
 *  - /proc/devhost/root/tty (isolated procfs directory bind-mounted to container /proc/tty)
 */

#include <linux/fs.h>
#include <linux/init.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/poll.h>
#include <linux/proc_fs.h>
#include <linux/wait.h>

static DECLARE_WAIT_QUEUE_HEAD(hwlog_stub_wq);

static ssize_t hwlog_stub_read(struct file *filp, char __user *buf,
			       size_t count, loff_t *ppos)
{
	if (filp->f_flags & O_NONBLOCK)
		return -EAGAIN;
	if (wait_event_interruptible(hwlog_stub_wq, false))
		return -ERESTARTSYS;
	return 0;
}

static __poll_t hwlog_stub_poll(struct file *filp, poll_table *wait)
{
	poll_wait(filp, &hwlog_stub_wq, wait);
	return EPOLLOUT | EPOLLWRNORM;
}

static ssize_t hwlog_stub_write(struct file *filp, const char __user *buf,
				size_t count, loff_t *ppos)
{
	return count;
}

static long hwlog_stub_ioctl(struct file *filp, unsigned int cmd,
			     unsigned long arg)
{
	return 0;
}

static const struct file_operations hwlog_stub_fops = {
	.owner = THIS_MODULE,
	.read = hwlog_stub_read,
	.poll = hwlog_stub_poll,
	.write = hwlog_stub_write,
	.unlocked_ioctl = hwlog_stub_ioctl,
#ifdef CONFIG_COMPAT
	.compat_ioctl = hwlog_stub_ioctl,
#endif
	.llseek = noop_llseek,
};

static struct miscdevice hwlog_devs[] = {
	{
		.minor = MISC_DYNAMIC_MINOR,
		.name = "hwlog_exception",
		.fops = &hwlog_stub_fops,
		.mode = 0666,
	},
	{
		.minor = MISC_DYNAMIC_MINOR,
		.name = "hwlog_jank",
		.fops = &hwlog_stub_fops,
		.mode = 0666,
	},
	{
		.minor = MISC_DYNAMIC_MINOR,
		.name = "hwlog_dubai",
		.fops = &hwlog_stub_fops,
		.mode = 0666,
	},
};

static int __init anco_compat_init(void)
{
	struct proc_dir_entry *devhost_dir;
	struct proc_dir_entry *root_dir;
	int i, ret;

	for (i = 0; i < ARRAY_SIZE(hwlog_devs); i++) {
		ret = misc_register(&hwlog_devs[i]);
		if (ret)
			pr_warn("anco_compat: failed to register /dev/%s: %d\n",
				hwlog_devs[i].name, ret);
	}

	devhost_dir = proc_mkdir("devhost", NULL);
	if (devhost_dir) {
		root_dir = proc_mkdir("root", devhost_dir);
		if (root_dir)
			proc_mkdir("tty", root_dir);
	}

	pr_info("anco_compat: initialized hwlog stubs and /proc/devhost/root/tty\n");
	return 0;
}
device_initcall(anco_compat_init);
