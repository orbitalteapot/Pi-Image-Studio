#!/bin/bash -e
# Sets up the apps you chose. Their packages are installed already.
source ../functions.sh

APPS="${STAGE_DIR}/../apps"

if [ -f "${PREPARED_DIR}/password" ]; then
	install -d -m 700 "${SHARED}"
	install -m 600 "${PREPARED_DIR}/password" "${SHARED}/password"
fi
for APP in ${CHOSEN_APPS}; do
	log "Setting up ${APP}"
	[ ! -f "${APPS}/${APP}.sh" ] || run_in_image "${APPS}/${APP}.sh"
done
# In an image for other people, the Pi does this at its first start (first_start.py)
[ "${SHARE_IMAGE}" = 1 ] || for APP in ${CHOSEN_APPS}; do
	[ ! -f "${APPS}/${APP}.password.sh" ] || run_in_image "${APPS}/${APP}.password.sh"
done

# Docker apps, from builder/apps and customize/apps. They are downloaded when the Pi first starts.
if [ -d "${ROOTFS_DIR}/opt/compose" ]; then
	install -m 644 files/compose@.service "${ROOTFS_DIR}/etc/systemd/system/"
	for FOLDER in "${ROOTFS_DIR}"/opt/compose/*/; do
		on_chroot <<- EOF
			systemctl enable "compose@$(basename "${FOLDER}").service"
		EOF
	done
	if [ "${APP_UPDATES}" = 1 ]; then
		install -m 644 files/pi-update.{service,timer} "${ROOTFS_DIR}/etc/systemd/system/"
		on_chroot <<- 'EOF'
			systemctl enable pi-update.timer
		EOF
	fi
fi

# Addresses for the welcome dashboard
if [ "${WELCOME}" = 1 ]; then
	mkdir -p "${ROOTFS_DIR}/usr/local/share/pi-image"
	PYTHONPATH="${STAGE_DIR}/.." CHOSEN_APPS="${CHOSEN_APPS}" python3 -Bc '
import os
from piimage.apps import APPS
for key in os.environ["CHOSEN_APPS"].split():
    if APPS[key].link:
        print(APPS[key].label, APPS[key].link, sep="\t")' > "${ROOTFS_DIR}/usr/local/share/pi-image/links"
fi
