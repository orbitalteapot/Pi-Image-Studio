#!/bin/bash -e
# What the screen shows while the Pi starts.
source ../functions.sh

# A kiosk without an animation shouldn't show text before the page either
if [ "${HAS_SPLASH}" = 1 ] || { [ -n "${KIOSK_URL}" ] && [ "${SPLASH}" != text ]; }; then
	# Messages go to a screen nobody looks at (Ctrl+Alt+F3). A serial cable still gets them.
	sed -i 's/\bconsole=tty1\b/console=tty3/' "${CMDLINE_TXT}"
	add_to_cmdline quiet loglevel=3 logo.nologo vt.global_cursor_default=0
	add_to_config "# No rainbow screen at power-on" "disable_splash=1"
	# Bring the cursor back for the text login
	mkdir -p "${ROOTFS_DIR}/etc/issue.d"
	printf '\033[?25h' > "${ROOTFS_DIR}/etc/issue.d/00-cursor.issue"
fi

if [ "${HAS_SPLASH}" = 1 ]; then
	add_to_cmdline splash plymouth.ignore-serial-consoles
	# pi-gen's last step puts the theme in the initramfs
	on_chroot << 'EOF'
plymouth-set-default-theme pi-image
# Small sharp screens would get a blurry picture at double size. "Theme" has to stay the first
# line, or it isn't found and the Pi shows three dots instead.
sed -i '/^Theme=/a DeviceScale=1' /etc/plymouth/plymouthd.conf
[ "$(plymouth-set-default-theme)" = pi-image ]
theme=/usr/share/plymouth/themes/pix/pix.plymouth
if [ -f "$theme" ]; then
	# Updates of the desktop switch back to the "pix" theme, so make that one ours too
	dpkg-divert --local --rename --divert "$theme.orig" --add "$theme"
	cp /usr/share/plymouth/themes/pi-image/pi-image.plymouth "$theme"
fi
# Updates on the Pi leave out drivers of small screens otherwise, and the animation starts late
echo MODULES=most > /etc/initramfs-tools/conf.d/pi-image
EOF
elif [ "${SPLASH}" = text ]; then
	remove_from_cmdline quiet splash plymouth.ignore-serial-consoles
fi
