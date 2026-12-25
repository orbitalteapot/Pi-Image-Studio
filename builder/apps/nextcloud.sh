folder=/opt/compose/nextcloud
(umask 077 && printf 'PI_NAME=%s\nLOGIN_NAME=%s\n' "$TARGET_HOSTNAME" "$FIRST_USER_NAME" > $folder/.env)
install -d -m 2775 -o "$FIRST_USER_NAME" -g "$FIRST_USER_NAME" /srv/shared
install -d -m 700 -o "$FIRST_USER_NAME" -g "$FIRST_USER_NAME" $folder/data/{html,files,setup}
install -o "$FIRST_USER_NAME" -g "$FIRST_USER_NAME" -m 644 /dev/null $folder/data/setup/redis.ini
