#!/bin/bash -e
# Shows one web page on the whole screen. prepare.py makes /etc/default/pi-kiosk and the picture.
source ../functions.sh

[ -n "${KIOSK_URL}" ] || exit 0

rsync -rl --chmod=D755,F644 files/kiosk/ "${ROOTFS_DIR}/"
chmod 755 "${ROOTFS_DIR}"/usr/local/lib/pi-kiosk/*
sed -i "s/@USER@/${FIRST_USER_NAME}/" "${ROOTFS_DIR}/etc/systemd/system/pi-kiosk.service"

# The waiting page looks like the end of the boot animation
[ "${HAS_SPLASH}" = 1 ] || SPLASH_BACKGROUND="#000000" SPLASH_COLOR="#ffffff"
sed -i "s/@BACKGROUND@/${SPLASH_BACKGROUND}/; s/@COLOUR@/${SPLASH_COLOR}/" "${ROOTFS_DIR}/usr/local/share/pi-kiosk/start.html"
# The browser window gets a similar colour before it shows the first page. Otherwise it flashes white.
# (A Chromium theme would give the exact colour, but shows a message about it on the screen.)
mkdir -p "${ROOTFS_DIR}/etc/chromium/policies/managed"
echo "{ \"BrowserThemeColor\": \"${SPLASH_BACKGROUND}\" }" > "${ROOTFS_DIR}/etc/chromium/policies/managed/pi-kiosk.json"

# An invisible mouse pointer: one see-through dot
CURSORS="${ROOTFS_DIR}/usr/local/share/pi-kiosk/no-cursor/default/cursors"
mkdir -p "${CURSORS}"
echo 'WGN1chAAAAAAAAEAAQAAAAIA/f8YAAAAHAAAACQAAAACAP3/GAAAAAEAAAABAAAAAQAAAAAAAAAAAAAAAAAAAAAAAAA=' |
	base64 -d > "${CURSORS}/left_ptr"

on_chroot << EOF
# Nothing else may use the screen. Masked, because updates turn disabled services on again.
# To get the desktop back:
#   sudo systemctl disable pi-kiosk
#   sudo systemctl unmask lightdm getty@tty1
#   sudo systemctl enable lightdm getty@tty1
systemctl disable getty@tty1.service
systemctl mask getty@tty1.service
if [ -e /usr/lib/systemd/system/lightdm.service ]; then
	systemctl disable lightdm.service
	systemctl mask lightdm.service
fi
systemctl set-default graphical.target
systemctl enable pi-kiosk.service
EOF
