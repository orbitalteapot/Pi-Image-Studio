folder=/opt/compose/immich
(umask 077 && touch $folder/.env)
install -d -m 2775 -o "$FIRST_USER_NAME" -g "$FIRST_USER_NAME" /srv/shared
install -d -o "$FIRST_USER_NAME" -g "$FIRST_USER_NAME" $folder/data/{photos,cache,models}
