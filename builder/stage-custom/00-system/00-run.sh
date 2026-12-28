#!/bin/bash -e
# The name, the password and the files that were made from the settings.
source ../functions.sh

echo "${TARGET_HOSTNAME}" > "${ROOTFS_DIR}/etc/hostname"
sed -i "s/^127\.0\.1\.1.*/127.0.1.1\t\t${TARGET_HOSTNAME}/" "${ROOTFS_DIR}/etc/hosts"

# Only the password's hash goes through a shell, so any character works.
on_chroot << EOF
echo '${FIRST_USER_NAME}:$(cat "${PREPARED_DIR}/password.hash")' | chpasswd -e
EOF

# Keep config files that we or the user changed when an update has a new version.
# Without this, dpkg asks what to do, and that stops pi-gen's last step.
cat > "${ROOTFS_DIR}/etc/apt/apt.conf.d/90pi-image" << 'EOF'
Dpkg::Options { "--force-confdef"; "--force-confold"; };
EOF

# Existing folders keep their permissions
rsync -rlK --chmod=D755,Fgo-w "${PREPARED_DIR}/rootfs/" "${ROOTFS_DIR}/"

# pi-gen installs cloud-init. This stops it from starting.
if [ "${ENABLE_CLOUD_INIT}" != 1 ]; then
	[ ! -d "${ROOTFS_DIR}/etc/cloud" ] ||
		touch "${ROOTFS_DIR}/etc/cloud/cloud-init.disabled"
fi

if [ "${KEEP_LOGS}" = 1 ]; then
	# The file name is the one raspi-config uses
	mkdir -p "${ROOTFS_DIR}/etc/systemd/journald.conf.d"
	printf '[Journal]\nStorage=persistent\n' > "${ROOTFS_DIR}/etc/systemd/journald.conf.d/80-raspi-config-journal-storage.conf"
fi

if [ "${REDUCE_WRITES}" = 1 ]; then
	# Compressed memory instead of a swap file on the card. Logs are already only in memory.
	mkdir -p "${ROOTFS_DIR}/etc/rpi/swap.conf.d"
	printf '[Main]\nMechanism=zram\n' > "${ROOTFS_DIR}/etc/rpi/swap.conf.d/80-pi-image.conf"
	# Raspberry Pi OS 12 (bookworm) does it in another way
	if [ -e "${ROOTFS_DIR}/etc/dphys-swapfile" ]; then
		echo '[zram0]' > "${ROOTFS_DIR}/etc/systemd/zram-generator.conf"
		on_chroot <<- EOF
			systemctl disable dphys-swapfile
		EOF
	fi
fi

# Raspberry Pi OS 12 (bookworm) never asks for a password with sudo, unless this file is gone
if [ "${PASSWORDLESS_SUDO}" != 1 ]; then
	rm -f "${ROOTFS_DIR}/etc/sudoers.d/010_pi-nopasswd"
fi
