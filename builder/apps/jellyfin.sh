install -d -m 2775 -o "$FIRST_USER_NAME" -g "$FIRST_USER_NAME" /srv/shared
install -d -o "$FIRST_USER_NAME" -g "$FIRST_USER_NAME" /opt/compose/jellyfin/data/{config,cache}
