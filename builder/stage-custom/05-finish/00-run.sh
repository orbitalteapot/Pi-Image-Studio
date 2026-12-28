#!/bin/bash -e
# The firewall, and tidying up.
source ../functions.sh

if [ "${FIREWALL}" = 1 ]; then
	run_in_image files/firewall.sh
fi

if [ "${SHARE_IMAGE}" = 1 ]; then
	install -m 644 files/pi-setup.service "${ROOTFS_DIR}/etc/systemd/system/"
	on_chroot <<- 'EOF'
		systemctl enable pi-setup.service
		# Made when the packages were installed, so every Pi would have the same ones. The Pi makes new ones.
		rm -f /etc/ssh/ssh_host_*_key* /etc/ssl/private/ssl-cert-snakeoil.key
	EOF
elif [ -f "${ROOTFS_DIR}/boot/firmware/pi-wifi.txt" ]; then
	install -m 644 files/pi-wifi.service "${ROOTFS_DIR}/etc/systemd/system/"
	on_chroot <<- 'EOF'
		systemctl enable pi-wifi.service
	EOF
fi

# NetworkManager ignores profiles that others can read, and yours may come from Windows
chmod 755 "${ROOTFS_DIR}/etc/NetworkManager/system-connections"
find "${ROOTFS_DIR}/etc/NetworkManager/system-connections" -type f -exec chmod 600 {} +

# pi-gen's last step runs this too, but then it pauses for as long as the computer is
# busy, which can be forever. When it has already been done there is nothing to wait for.
# It would also download changelogs, which only matter to people who changed a setting.
on_chroot << 'EOF'
[ ! -f /usr/lib/systemd/system/apt-listchanges.service ] || python3 -c '
import sys
import apt_listchanges.populate_database as seen
seen.MAX_LOAD_AVG = float("inf")
sys.argv = ["seen", "--profile", "apt", "--no-network"]
sys.exit(seen.main())'
EOF
