# One folder, /srv/shared, with the same username and password as the Pi itself
install -d -m 2775 -o "$FIRST_USER_NAME" -g "$FIRST_USER_NAME" /srv/shared
ln -sfn /srv/shared "/home/$FIRST_USER_NAME/Shared"
cat >> /etc/samba/smb.conf << EOF

[Shared]
   path = /srv/shared
   read only = no
   valid users = $FIRST_USER_NAME
   force user = $FIRST_USER_NAME
EOF
testparm -s > /dev/null
cat "$PASSWORD_FILE" "$PASSWORD_FILE" | smbpasswd -s -a "$FIRST_USER_NAME"
