games=/home/$FIRST_USER_NAME/Games
if [[ " $CHOSEN_APPS " == *" samba "* ]]; then
	# Then you can also put games in it from another computer
	install -d -m 2775 -o "$FIRST_USER_NAME" -g "$FIRST_USER_NAME" /srv/shared /srv/shared/Games
	ln -sfn /srv/shared/Games "$games"
else
	install -d -o "$FIRST_USER_NAME" -g "$FIRST_USER_NAME" "$games"
fi
# Open that folder when you choose "Load Content"
sed -i 's|^rgui_browser_directory = .*|rgui_browser_directory = "~/Games"|' /etc/retroarch.cfg
