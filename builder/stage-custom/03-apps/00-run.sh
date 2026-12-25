#!/bin/bash -e
# Sets up the apps you chose. Their packages are installed already.
source ../functions.sh

APPS="${STAGE_DIR}/../apps"

if [ -f "${PREPARED_DIR}/password" ]; then
	install -d -m 700 "${SHARED}"
	install -m 600 "${PREPARED_DIR}/password" "${SHARED}/password"
fi
for APP in ${CHOSEN_APPS}; do
	for SCRIPT in "${APPS}/${APP}.sh" "${APPS}/${APP}.password.sh"; do
		[ -f "${SCRIPT}" ] || continue
		# In an image for other people, the Pi does this at its first start (first_start.py)
		[[ ${SCRIPT} != *.password.sh ]] || [ "${SHARE_IMAGE}" != 1 ] || continue
		log "Setting up ${APP}"
		run_in_image "${SCRIPT}"
	done
done

# Docker apps, from builder/apps and customize/apps. They are downloaded when the Pi first starts.
if [ -d "${ROOTFS_DIR}/opt/compose" ]; then
	install -m 644 files/compose@.service "${ROOTFS_DIR}/etc/systemd/system/"
	for FOLDER in "${ROOTFS_DIR}"/opt/compose/*/; do
		on_chroot <<- EOF
			systemctl enable "compose@$(basename "${FOLDER}").service"
		EOF
	done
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
