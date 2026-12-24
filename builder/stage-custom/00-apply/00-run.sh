#!/bin/bash -e
# Puts the user's settings and the customize/ folder into the image.
# PREPARED_DIR and CUSTOMIZE_DIR are set by the pi-image script.

echo "${CUSTOM_HOSTNAME}" > "${ROOTFS_DIR}/etc/hostname"
sed -i "s/^127\.0\.1\.1.*/127.0.1.1\t\t${CUSTOM_HOSTNAME}/" "${ROOTFS_DIR}/etc/hosts"

# Only the password's hash goes through a shell, so any character works.
on_chroot << EOF
echo '${FIRST_USER_NAME}:$(cat "${PREPARED_DIR}/password.hash")' | chpasswd -e
EOF

if [ -f "${PREPARED_DIR}/wifi.nmconnection" ]; then
	install -v -D -m 600 "${PREPARED_DIR}/wifi.nmconnection" \
		"${ROOTFS_DIR}/etc/NetworkManager/system-connections/wifi.nmconnection"
fi

PACKAGES="$(cat "${PREPARED_DIR}/packages")"
if [ -n "${PACKAGES}" ]; then
	log "Installing your packages: ${PACKAGES}"
	on_chroot << EOF
apt-get -o Acquire::Retries=3 update
apt-get -o Acquire::Retries=3 install -y ${PACKAGES}
EOF
fi

if [ -d "${CUSTOMIZE_DIR}/files" ]; then
	log "Copying your files"
	# Owned by root, and existing folders keep their permissions. File modes from
	# Windows and macOS mean nothing here, so only "executable" is kept.
	rsync -rlEK --exclude=/.gitkeep "${CUSTOMIZE_DIR}/files/" "${ROOTFS_DIR}/"
	if [ -d "${CUSTOMIZE_DIR}/files/home/${FIRST_USER_NAME}" ]; then
		on_chroot << EOF
chown -R "${FIRST_USER_NAME}:${FIRST_USER_NAME}" "/home/${FIRST_USER_NAME}"
EOF
	fi
fi

if [ -f "${PREPARED_DIR}/setup.sh" ]; then
	log "Running your setup.sh"
	install -m 700 "${PREPARED_DIR}/setup.sh" "${ROOTFS_DIR}/pi-image-setup.sh"
	on_chroot << EOF
bash -e /pi-image-setup.sh < /dev/null
EOF
	rm -f "${ROOTFS_DIR}/pi-image-setup.sh"
fi

# pi-gen's last step runs this too, but then it pauses for as long as the computer is
# busy, which can be forever. When it has already been done there is nothing to wait for.
on_chroot << 'EOF'
[ ! -f /usr/lib/systemd/system/apt-listchanges.service ] || python3 -c '
import sys
import apt_listchanges.populate_database as seen
seen.MAX_LOAD_AVG = float("inf")
sys.argv = ["seen", "--profile", "apt"]
sys.exit(seen.main())'
EOF
