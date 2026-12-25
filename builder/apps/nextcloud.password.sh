# The password of the Pi itself. Nextcloud replaces this kind of hash after the first login.
# shellcheck disable=SC2016
hash=$(tr -d '\n' < "$PASSWORD_FILE" | perl -e 'print crypt(<STDIN>, "\$2y\$10\$" . shift)' "$(openssl rand -hex 11)")
[ ${#hash} = 60 ]
folder=/opt/compose/nextcloud/data/setup
(umask 077 && echo "$hash" > $folder/password.hash)
chown "$FIRST_USER_NAME:$FIRST_USER_NAME" $folder/password.hash
