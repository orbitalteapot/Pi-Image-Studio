#!/bin/bash -e
# Everything before this stage is done, so the next build can reuse it. The age
# of this file is the age of that system, so don't touch it again.
[ -f "${WORK_DIR}/base.key" ] || echo "${BASE_KEY}" > "${WORK_DIR}/base.key"

# Always start from a clean copy of the previous stage.
rm -rf "${ROOTFS_DIR}"
copy_previous
cp --remove-destination /etc/resolv.conf "${ROOTFS_DIR}/etc/resolv.conf"
