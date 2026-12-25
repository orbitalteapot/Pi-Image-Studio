# The password is the one of the Pi itself
cat "$PASSWORD_FILE" "$PASSWORD_FILE" | smbpasswd -s -a "$FIRST_USER_NAME"
