# The password of the Pi itself, as Pi-hole's older kind of hash. Pi-hole replaces it with
# a stronger one after the first login, and you can change it in its settings.
folder=/opt/compose/pihole/data
mkdir -p $folder
hash() { sha256sum | cut -d' ' -f1 | tr -d '\n'; }
printf '[webserver.api]\n  pwhash = "%s"\n' "$(tr -d '\n' < "$PASSWORD_FILE" | hash | hash)" > $folder/pihole.toml
chmod 600 $folder/pihole.toml
echo "TIMEZONE=$TIMEZONE_DEFAULT" > /opt/compose/pihole/.env
