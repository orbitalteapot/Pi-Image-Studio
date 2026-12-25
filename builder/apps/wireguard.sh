printf 'PI_NAME=%s\nLOGIN_NAME=%s\n' "$TARGET_HOSTNAME" "$FIRST_USER_NAME" > /opt/compose/wireguard/.env
install -d -m 700 /opt/compose/wireguard/data
