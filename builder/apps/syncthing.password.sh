# Older versions keep it in .config
file=/home/$FIRST_USER_NAME/.local/state/syncthing/config.xml
[ -f "$file" ] || file=/home/$FIRST_USER_NAME/.config/syncthing/config.xml
draft=$(mktemp -d)
# This kind of hash only looks at the first 72 bytes, and refuses more
head -c 72 "$PASSWORD_FILE" | syncthing generate --home="$draft" --gui-user="$FIRST_USER_NAME" --gui-password=- > /dev/null
hash=$(sed -n 's:.*<password>\(.*\)</password>.*:\1:p' "$draft/config.xml")
rm -r "$draft"
[ -n "$hash" ]
sed -i "s|<password>.*</password>|<password>$hash</password>|" "$file"
