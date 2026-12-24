# Only the login is set up here. Syncthing makes its own identity when the Pi first
# starts, so two Pis from the same image don't get the same one.
home=/home/$FIRST_USER_NAME
folder=$home/.local/state/syncthing
draft=$(mktemp -d)
# This kind of hash only looks at the first 72 bytes, and refuses more
head -c 72 "$PASSWORD_FILE" | syncthing generate --home="$draft" --gui-user="$FIRST_USER_NAME" --gui-password=- > /dev/null
hash=$(sed -n 's:.*<password>\(.*\)</password>.*:\1:p' "$draft/config.xml")
rm -r "$draft"
[ -n "$hash" ]

for path in "$home/.local" "$home/.local/state" "$folder"; do
	[ -d "$path" ] || install -d -m 700 -o "$FIRST_USER_NAME" -g "$FIRST_USER_NAME" "$path"
done
cat > "$folder/config.xml" << EOF
<configuration version="37">
	<gui enabled="true" tls="false">
		<address>0.0.0.0:8384</address>
		<user>$FIRST_USER_NAME</user>
		<password>$hash</password>
	</gui>
</configuration>
EOF
chown "$FIRST_USER_NAME:$FIRST_USER_NAME" "$folder/config.xml"
chmod 600 "$folder/config.xml"
systemctl enable "syncthing@$FIRST_USER_NAME.service"
