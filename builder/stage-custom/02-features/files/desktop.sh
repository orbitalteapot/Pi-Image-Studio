#!/bin/bash -e
# Runs in the image. Sets how the desktop looks, for every user: system settings where
# possible, and otherwise /etc/skel plus the first user's home folder.
# Raspberry Pi's desktop is labwc (windows), pcmanfm-pi (background and icons),
# wf-panel-pi (taskbar and dock) and lightdm with pi-greeter (login screen).

umask 022
SKEL=/etc/skel
PANEL=/etc/xdg/wf-panel-pi/wf-panel-pi.ini
GREETER=/etc/lightdm/pi-greeter.conf

# Another version of Raspberry Pi OS can have a desktop that is made in another way. Then it's better
# to keep all of Raspberry Pi's own look than to change half of it.
for FILE in $PANEL $GREETER /etc/xdg/{labwc/rc.xml,labwc-greeter/rc.xml,openbox/rpd-rc.xml,lxsession/rpd-x/desktop.conf,lxpanel-pi/panels/panel} \
	/etc/xdg/{pcmanfm/default/desktop-items-0.conf,qt6ct/qt6ct.conf,qt6ct/colors/pixtrix.conf,qt6ct/colors/pixonyx.conf} /etc/xsettingsd/xsettingsd.conf; do
	if [ ! -e "$FILE" ]; then
		echo "There is no $FILE, so the desktop keeps Raspberry Pi's own look"
		# About Raspberry Pi OS 12 and older, packages.py told so before the build
		[ ! -d /etc/xdg/qt6ct ] || date +"[%T] Note: The desktop has changed since this project was tested, so it keeps Raspberry Pi's own look."
		exit 0
	fi
done

# ini FILE SECTION KEY VALUE: sets one key and leaves the rest of the file alone
ini() {
	python3 - "$@" << 'PY'
import sys
path, section, key, value = sys.argv[1:]
lines = open(path).read().splitlines()
if f"[{section}]" not in lines:
    lines.append(f"[{section}]")
start = lines.index(f"[{section}]") + 1
end = next((i for i in range(start, len(lines)) if lines[i].startswith("[")), len(lines))
old = next((i for i in range(start, end) if lines[i].split("=")[0].strip() == key), None)
lines[start if old is None else old:start if old is None else old + 1] = [f"{key}={value}"]
open(path, "w").write("\n".join(lines) + "\n")
PY
}

# Black or white, whichever is easier to read on this colour
readable_on() {
	local brightness=$((16#${1:1:2} * 299 + 16#${1:3:2} * 587 + 16#${1:5:2} * 114))
	if ((brightness > 150000)); then echo '#000000'; else echo '#ffffff'; fi
}

# ---- Light or dark ----

if [ "$DARK_MODE" = 1 ]; then
	THEME=PiXonyx SCHEME=prefer-dark LOGIN_PICTURE=RPiSystem_dark BAR='#3d3e3f' BAR_TEXT='#deddda' SELECTED='#76747c' SELECTED_TEXT='#f6f5f4'
else
	THEME=PiXtrix SCHEME=default LOGIN_PICTURE=RPiSystem BAR='#ffffff' BAR_TEXT='#000000' SELECTED='#87919b' SELECTED_TEXT='#f0f0f0'
fi
if [ "$DESKTOP_ACCENT" = 1 ]; then
	SELECTED=$SPLASH_COLOR
	SELECTED_TEXT=$(readable_on "$SPLASH_COLOR")
fi

cat > /usr/share/glib-2.0/schemas/99_pi-image.gschema.override << EOF
[org.gnome.desktop.interface]
gtk-theme='$THEME'
color-scheme='$SCHEME'
EOF
glib-compile-schemas /usr/share/glib-2.0/schemas
sed -i "s|<name>PiX[a-z]*</name>|<name>$THEME</name>|" /etc/xdg/labwc/rc.xml /etc/xdg/labwc-greeter/rc.xml /etc/xdg/openbox/rpd-rc.xml
sed -i "s|^Net/ThemeName .*|Net/ThemeName \"$THEME\"|" /etc/xsettingsd/xsettingsd.conf
sed -i "s|^sNet/ThemeName=.*|sNet/ThemeName=$THEME|" /etc/xdg/lxsession/rpd-x/desktop.conf
ini /etc/xdg/qt6ct/qt6ct.conf Appearance color_scheme_path "/etc/xdg/qt6ct/colors/${THEME,,}.conf"
ini $GREETER greeter gtk-theme-name "$THEME"
# Older apps (GTK 2 and Qt 5) read their colours here
sed -i -E "s|(selected_bg_color):#[0-9a-fA-F]+|\1:$SELECTED|; s|(selected_fg_color):#[0-9a-fA-F]+|\1:$SELECTED_TEXT|
	s|(bar_bg_color):#[0-9a-fA-F]+|\1:$BAR|; s|(bar_fg_color):#[0-9a-fA-F]+|\1:$BAR_TEXT|" \
	/etc/xsettingsd/xsettingsd.conf /etc/xdg/lxsession/rpd-x/desktop.conf

# ---- Colour ----

CSS=
if [ "$DESKTOP_ACCENT" = 1 ]; then
	CSS+="@define-color theme_selected_bg_color $SELECTED;"$'\n'"@define-color theme_selected_fg_color $SELECTED_TEXT;"$'\n'
	# Window titles, and the menu when you right-click the desktop
	cat > /etc/xdg/labwc/themerc-override <<- EOF
		window.active.title.bg.color: $SELECTED
		window.active.label.text.color: $SELECTED_TEXT
		window.active.button.unpressed.image.color: $SELECTED_TEXT
		menu.items.active.bg.color: $SELECTED
		menu.items.active.text.color: $SELECTED_TEXT
	EOF
	# Qt 6
	sed -i -E "s/#ff(87919b|76747c), #ff(f0f0f0|f6f5f4)/#ff${SELECTED:1}, #ff${SELECTED_TEXT:1}/g; s/#ff(87919b|76747c)\$/#ff${SELECTED:1}/" \
		/etc/xdg/qt6ct/colors/pixtrix.conf /etc/xdg/qt6ct/colors/pixonyx.conf
fi
if [ "$DESKTOP_STYLE" = dock ] || [ "$DESKTOP_STYLE" = both ]; then
	CSS+="@define-color bar_bg_color rgba(0,0,0,0);"$'\n'"@define-color bar_fg_color rgb(255,255,255);"$'\n'
fi
if [ -n "$CSS" ]; then
	# Themes with the same name, in the folders that are searched first. Control Centre
	# reads and changes the one in the home folder.
	for NAME in PiXtrix PiXonyx; do
		for FOLDER in /usr/local/share/themes $SKEL/.local/share/themes; do
			mkdir -p "$FOLDER/$NAME/gtk-3.0"
			printf '@import url("/usr/share/themes/%s/gtk-3.0/gtk.css");\n%s' $NAME "$CSS" > "$FOLDER/$NAME/gtk-3.0/gtk.css"
		done
	done
fi

# ---- Taskbar and dock: the same keys as "Style" in Control Centre ----

EDGE=top
case "$DESKTOP_STYLE" in
	bottom)
		EDGE=bottom
		ini $PANEL panel position bottom
		;;
	both)
		ini $PANEL panel widgets_left ""
		ini $PANEL dock widgets_left "nmenu spacing0 tlist"
		;;
	dock)
		ini $PANEL panel widgets_left ""
		ini $PANEL panel widgets_right ""
		ini $PANEL dock widgets_left "nmenu spacing0 tlist spacing0 clock spacing0"
		ini $PANEL dock widgets_right "netman volumepulse updater ejecter squeek split bluetooth connect power tray batt"
		ini $PANEL clock analogue 1
		;;
esac
if [ "$DESKTOP_STYLE" = dock ] || [ "$DESKTOP_STYLE" = both ]; then
	ini $PANEL nmenu overlay_text_col "rgb(255,255,255)"
	# These styles have no icons on the desktop
	ini /etc/xdg/pcmanfm/default/pcmanfm.conf ui use_swaybg 1
	mkdir -p $SKEL/.config/pcmanfm/default
	printf '[ui]\nuse_swaybg=1\n\n[places]\nplaces_trash=1\n' > $SKEL/.config/pcmanfm/default/pcmanfm.conf
fi
sed -i "s/^  edge=.*/  edge=$EDGE/" /etc/xdg/lxpanel-pi/panels/panel

# ---- Background, also on the login screen ----

PICTURE=/usr/share/pi-image/wallpaper
for FILE in /etc/xdg/pcmanfm/default/desktop-items-{0,1}.conf; do # First screen, and the others
	case "$WALLPAPER" in
		match | custom)
			ini "$FILE" '*' wallpaper $PICTURE
			ini "$FILE" '*' wallpaper_mode crop
			ini "$FILE" '*' desktop_bg "$SPLASH_BACKGROUND"
			ini "$FILE" '*' desktop_shadow "$SPLASH_BACKGROUND"
			;;
		plain)
			ini "$FILE" '*' wallpaper_mode color
			ini "$FILE" '*' desktop_bg "$SPLASH_BACKGROUND"
			ini "$FILE" '*' desktop_shadow "$SPLASH_BACKGROUND"
			ini "$FILE" '*' desktop_fg "$(readable_on "$SPLASH_BACKGROUND")" # Names of icons
			;;
	esac
	# Room for the taskbar, so it doesn't cover icons
	if [ $EDGE = bottom ]; then
		ini "$FILE" '*' tmargin 5
		ini "$FILE" '*' bmargin 41
	fi
done
case "$WALLPAPER" in
	match | custom)
		ini $GREETER greeter wallpaper $PICTURE
		ini $GREETER greeter wallpaper_mode crop
		ini $GREETER greeter desktop_bg "$SPLASH_BACKGROUND"
		;;
	plain)
		ini $GREETER greeter wallpaper_mode color
		ini $GREETER greeter desktop_bg "$SPLASH_BACKGROUND"
		;;
	default) ini $GREETER greeter wallpaper /usr/share/rpd-wallpaper/$LOGIN_PICTURE.png ;;
esac

# ---- Screen: turn it off after a while, or turn it around ----

MINUTES=$((10#$BLANK_MINUTES)) # Without 10#, bash counts 010 as 8
if [ "$MINUTES" -gt 0 ]; then
	# Raspberry Pi's own settings look for exactly this line
	LINE="swayidle -w timeout $((MINUTES * 60)) 'wlopm --off \\*' resume 'wlopm --on \\*' &"
	mkdir -p $SKEL/.config/labwc
	echo "$LINE" >> $SKEL/.config/labwc/autostart
	echo "$LINE" >> /etc/xdg/labwc-greeter/autostart
fi
if [ "$SCREEN_ROTATION" != 0 ]; then
	# Wayland counts the other way around. One profile for one screen, and one for two.
	OUTPUT="	output \"*\" transform $((360 - SCREEN_ROTATION))"
	mkdir -p $SKEL/.config/kanshi
	printf 'profile {\n%s\n}\nprofile {\n%s\n%s\n}\n' "$OUTPUT" "$OUTPUT" "$OUTPUT" |
		tee $SKEL/.config/kanshi/config > /etc/xdg/labwc-greeter/config.kanshi
	# Touch only turns with a screen it belongs to. The official touchscreens are in these files
	# already. This is for every other one, on the first HDMI port.
	sed -i 's|^</openbox_config>|  <touch mapToOutput="HDMI-A-1" mouseEmulation="yes" />\n&|' /etc/xdg/labwc/rc.xml /etc/xdg/labwc-greeter/rc.xml
fi

# ---- The first user already has a home folder, so skel no longer reaches it ----

cd $SKEL
for FILE in .local/share/themes/*/gtk-3.0/gtk.css .config/labwc/autostart .config/pcmanfm/default/pcmanfm.conf .config/kanshi/config; do
	[ -f "$FILE" ] || continue
	su "$FIRST_USER_NAME" -c "umask 022; cp --parents '$FILE' ~/"
done
