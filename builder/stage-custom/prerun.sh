#!/bin/bash -e
# Always start from a clean copy of the previous stage.
rm -rf "${ROOTFS_DIR}"
copy_previous
cp --remove-destination /etc/resolv.conf "${ROOTFS_DIR}/etc/resolv.conf"
