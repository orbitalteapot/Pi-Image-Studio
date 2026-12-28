#!/bin/bash -e
# The command line: welcome dashboard, prompt, updates, moving to a new image and logging in automatically.
source ../functions.sh

# One program with two names
install -m 755 files/pi-backup "${ROOTFS_DIR}/usr/local/bin/pi-backup"
ln -sfn pi-backup "${ROOTFS_DIR}/usr/local/bin/pi-restore"
install -m 755 files/pi-update "${ROOTFS_DIR}/usr/local/bin/pi-update"

if [ "${WELCOME}" = 1 ]; then
	chmod -x "${ROOTFS_DIR}/etc/update-motd.d/10-uname"
	: > "${ROOTFS_DIR}/etc/motd"
	rm -f "${ROOTFS_DIR}/etc/motd.d/cockpit" # the dashboard has this link too
	install -m 755 files/welcome "${ROOTFS_DIR}/etc/update-motd.d/20-pi-image"
fi

if [ "${COLOR_PROMPT}" = 1 ]; then
	install -D -m 644 files/prompt.bash "${ROOTFS_DIR}/usr/local/share/pi-image/prompt.bash"
	for BASHRC in "${ROOTFS_DIR}/etc/skel/.bashrc" "${ROOTFS_DIR}/home/${FIRST_USER_NAME}/.bashrc"; do
		cat >> "${BASHRC}" <<- 'EOF'

			# Colourful prompt with folder and git branch. Remove this line to get the normal one back
			[ ! -f /usr/local/share/pi-image/prompt.bash ] || . /usr/local/share/pi-image/prompt.bash
		EOF
	done
fi

# The desktop logs in by itself unless it is told not to. A kiosk doesn't use either screen.
if [ -z "${KIOSK_URL}" ]; then
	case "${HAS_DESKTOP}${AUTOLOGIN}" in
		01) BOOT=B2 ;;
		10) BOOT=B3 ;;
		11) BOOT=B4 ;;
		*) exit 0 ;;
	esac
	on_chroot <<- EOF
		SUDO_USER="${FIRST_USER_NAME}" raspi-config nonint do_boot_behaviour ${BOOT}
	EOF
fi
