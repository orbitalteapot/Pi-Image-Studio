# Only the login is set up here, and in syncthing.password.sh. Syncthing makes its own identity
# when the Pi first starts, so two Pis from the same image don't get the same one.
# Older versions keep it in .config, so ask where.
folder=$(su "$FIRST_USER_NAME" -c 'syncthing --paths 2> /dev/null || syncthing paths' | sed -n 's:^[[:space:]]*\(/.*\)/config\.xml$:\1:p')
[ -n "$folder" ]
su "$FIRST_USER_NAME" -c "umask 077; mkdir -p '$folder'"
cat > "$folder/config.xml" << EOF
<configuration version="36">
	<gui enabled="true" tls="false">
		<address>0.0.0.0:8384</address>
		<user>$FIRST_USER_NAME</user>
		<password></password>
	</gui>
</configuration>
EOF
chown "$FIRST_USER_NAME:$FIRST_USER_NAME" "$folder/config.xml"
chmod 600 "$folder/config.xml"
systemctl enable "syncthing@$FIRST_USER_NAME.service"
