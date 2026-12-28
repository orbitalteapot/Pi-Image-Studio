#!/bin/bash -e
# Your own files and scripts from the customize folder, and your lines for config.txt. They come last, so they win.
source ../functions.sh

if [ -d "${CUSTOMIZE_DIR}/files" ]; then
	log "Copying your files"
	# Owned by root, and existing folders keep their permissions. File modes from
	# Windows and macOS mean nothing here, so only "executable" is kept.
	rsync -rlEK --exclude=/.gitkeep --exclude=.DS_Store "${CUSTOMIZE_DIR}/files/" "${ROOTFS_DIR}/"
	if [ -d "${CUSTOMIZE_DIR}/files/home/${FIRST_USER_NAME}" ]; then
		on_chroot <<- EOF
			cd "/home/${FIRST_USER_NAME}"
			chown -R "${FIRST_USER_NAME}:${FIRST_USER_NAME}" .
			[ ! -d .ssh ] || chmod -R go= .ssh # SSH refuses keys that others can read
		EOF
	fi
fi

if [ -f "${PREPARED_DIR}/first-boot.sh" ]; then
	install -D -m 755 files/first-boot "${ROOTFS_DIR}/usr/local/lib/pi-image/first-boot"
	install -m 700 "${PREPARED_DIR}/first-boot.sh" "${ROOTFS_DIR}/usr/local/lib/pi-image/first-boot.sh"
	sed "s/@USER@/${FIRST_USER_NAME}/" files/pi-image-first-boot.service > "${ROOTFS_DIR}/etc/systemd/system/pi-image-first-boot.service"
	on_chroot <<- EOF
		systemctl enable pi-image-first-boot.service
	EOF
fi

if [ -f "${PREPARED_DIR}/config-lines" ]; then
	cat "${PREPARED_DIR}/config-lines" >> "${CONFIG_TXT}"
fi

if [ -f "${PREPARED_DIR}/setup.sh" ]; then
	log "Running your setup.sh"
	run_in_image "${PREPARED_DIR}/setup.sh"
fi

if [ -f "${PREPARED_DIR}/config-lines" ]; then # Only now, because your setup.sh can add an overlay
	OVERLAYS="${ROOTFS_DIR}/boot/firmware/overlays"
	sed -nE 's/^dtoverlay=([^,:]+).*/\1/p' "${PREPARED_DIR}/config-lines" | while read -r NAME; do
		# overlay_map has the ones with another name on some models
		[ -f "${OVERLAYS}/${NAME}.dtbo" ] || grep -qsaF "${NAME}" "${OVERLAYS}/overlay_map.dtb" ||
			log "Note: There is no overlay called ${NAME} in this image, so the Pi skips dtoverlay=${NAME}. Check the spelling in your extra lines for config.txt."
	done
fi
