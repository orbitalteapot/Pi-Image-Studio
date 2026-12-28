#!/bin/bash -e
# Raspberry Pi Connect, automatic updates and Fail2ban.
source ../functions.sh

if [ -f "${PREPARED_DIR}/connect.key" ]; then
	install -m 600 "${PREPARED_DIR}/connect.key" "${ROOTFS_DIR}/pi-image-connect.key"
	on_chroot <<- EOF
		# Lite only has it since Raspberry Pi OS 13
		command -v rpi-connect > /dev/null || { apt-get update && apt-get install -y rpi-connect-lite; }
		folder=/home/${FIRST_USER_NAME}/.config
		own="-o ${FIRST_USER_NAME} -g ${FIRST_USER_NAME}"
		install -d -m 700 \$own "\$folder" "\$folder/com.raspberrypi.connect"
		install -m 600 \$own /pi-image-connect.key "\$folder/com.raspberrypi.connect/auth.key"
		rm /pi-image-connect.key
		# Signs in and removes the key when the Pi is online, also when nobody has logged in
		su "${FIRST_USER_NAME}" -c "SYSTEMD_OFFLINE=1 systemctl --user enable rpi-connect.service"
		install -d /var/lib/systemd/linger
		touch "/var/lib/systemd/linger/${FIRST_USER_NAME}"
	EOF
fi

if [ "${AUTO_UPDATES}" = 1 ]; then
	# Debian's own security updates are on already. These are the packages from Raspberry Pi, by the place
	# they come from: the name that it gives itself isn't the same in every version.
	cat > "${ROOTFS_DIR}/etc/apt/apt.conf.d/52pi-image-updates" <<- 'EOF'
		Unattended-Upgrade::Origins-Pattern {
			"site=archive.raspberrypi.com,codename=${distro_codename}";
			"origin=Raspbian,codename=${distro_codename}";
		};
		Unattended-Upgrade::Remove-Unused-Dependencies "true";
	EOF
fi

if [ "${FAIL2BAN}" = 1 ]; then
	cat > "${ROOTFS_DIR}/etc/fail2ban/jail.d/pi-image.conf" <<- 'EOF'
		# Five wrong passwords: no more tries for an hour
		[DEFAULT]
		bantime = 1h
		maxretry = 5
		# Raspberry Pi OS 12 (bookworm) looks for a file that isn't there
		[sshd]
		backend = systemd
	EOF
fi
