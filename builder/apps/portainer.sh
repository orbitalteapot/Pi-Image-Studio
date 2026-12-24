# The password of the Pi itself, for the user "admin". Without one, Portainer locks itself five
# minutes after it started, which may be long before you open it.
hash=$(tr -d '\n' < "$PASSWORD_FILE" | perl -e 'print crypt(<STDIN>, "\$2b\$10\$" . shift)' "$(openssl rand -hex 11)")
[ ${#hash} = 60 ]
echo "ADMIN_PASSWORD='$hash'" > /opt/compose/portainer/.env
chmod 600 /opt/compose/portainer/.env
