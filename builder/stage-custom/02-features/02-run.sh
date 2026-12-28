#!/bin/bash -e
# How the desktop looks, and what it does with the screen.
source ../functions.sh

[ "${HAS_DESKTOP}" = 1 ] || exit 0

run_in_image files/desktop.sh
run_in_image files/screen.sh

# The first user already has a home folder, so skel no longer reaches it
on_chroot << EOF
cd /etc/skel
for FILE in .local/share/themes/*/gtk-3.0/gtk.css .config/labwc/autostart .config/pcmanfm/default/pcmanfm.conf .config/kanshi/config; do
	[ -f "\$FILE" ] || continue
	su "${FIRST_USER_NAME}" -c "umask 022; cp --parents '\$FILE' ~/"
done
EOF
