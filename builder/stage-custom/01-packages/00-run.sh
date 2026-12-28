#!/bin/bash -e
# Installs the packages of the apps and the features, and the ones that the user asks for.
source ../functions.sh

LEAN="$(cat "${PREPARED_DIR}/packages-lean")"
FULL="$(cat "${PREPARED_DIR}/packages-full")"
[ -n "${LEAN}${FULL}" ] || exit 0

log "Installing packages: ${LEAN} ${FULL}"
export DEBIAN_FRONTEND=noninteractive
export APT_LISTCHANGES_FRONTEND=none # It would download the news about every updated package
on_chroot << EOF
apt-get -o Acquire::Retries=3 update
[ -z "${LEAN}" ] || apt-get -o Acquire::Retries=3 install -y --no-install-recommends ${LEAN}
[ -z "${FULL}" ] || apt-get -o Acquire::Retries=3 install -y ${FULL}
EOF
