#!/bin/bash -e
# Puts your own kernel in the place of Raspberry Pi's.
source ../functions.sh

[ -d "${PREPARED_DIR}/kernel" ] || exit 0

log "Installing your kernel"
install -d -m 700 "${SHARED}"
cp "${PREPARED_DIR}"/kernel/*.deb "${SHARED}/"
run_in_image files/kernel.sh
