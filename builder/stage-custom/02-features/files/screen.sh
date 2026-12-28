#!/bin/bash -e
# Runs in the image. Turns the screen of the desktop around, and off after a while. Not a part of
# desktop.sh, because this works with every look: it only needs labwc, kanshi, swayidle and wlopm.

umask 022
SKEL=/etc/skel
LOGIN=/etc/xdg/labwc-greeter
MINUTES=$((10#$BLANK_MINUTES)) # Without 10#, bash counts 010 as 8
[ "$MINUTES" -gt 0 ] || [ "$SCREEN_ROTATION" != 0 ] || exit 0

# Another version of Raspberry Pi OS can have a desktop that is made in another way
if ! type labwc kanshi swayidle wlopm > /dev/null 2>&1 || [ ! -f /etc/xdg/labwc/rc.xml ] || [ ! -f $LOGIN/rc.xml ]; then
	date +"[%T] Note: The desktop has changed since this project was tested. Turning the screen, and turning it off after a while, may not work."
fi

if [ "$MINUTES" -gt 0 ]; then
	# Raspberry Pi's own settings look for exactly this line
	LINE="swayidle -w timeout $((MINUTES * 60)) 'wlopm --off \\*' resume 'wlopm --on \\*' &"
	mkdir -p $SKEL/.config/labwc
	echo "$LINE" >> $SKEL/.config/labwc/autostart
	[ ! -d $LOGIN ] || echo "$LINE" >> $LOGIN/autostart
fi
if [ "$SCREEN_ROTATION" != 0 ]; then
	# Wayland counts the other way around. One profile for one screen, and one for two.
	OUTPUT="	output \"*\" transform $((360 - SCREEN_ROTATION))"
	mkdir -p $SKEL/.config/kanshi
	printf 'profile {\n%s\n}\nprofile {\n%s\n%s\n}\n' "$OUTPUT" "$OUTPUT" "$OUTPUT" > $SKEL/.config/kanshi/config
	[ ! -d $LOGIN ] || cp $SKEL/.config/kanshi/config $LOGIN/config.kanshi
	# Touch only turns with a screen it belongs to. The official touchscreens are in these files
	# already. This is for every other one, on the first HDMI port.
	for FILE in /etc/xdg/labwc/rc.xml $LOGIN/rc.xml; do
		[ ! -f "$FILE" ] || sed -i 's|^</openbox_config>|  <touch mapToOutput="HDMI-A-1" mouseEmulation="yes" />\n&|' "$FILE"
	done
fi
