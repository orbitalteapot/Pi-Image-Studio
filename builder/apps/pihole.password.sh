# The password of the Pi itself, as Pi-hole's older kind of hash. Pi-hole replaces it with
# a stronger one after the first login, and you can change it in its settings.
file=/opt/compose/pihole/data/pihole.toml
hash() { sha256sum | cut -d' ' -f1 | tr -d '\n'; }
line="  pwhash = \"$(tr -d '\n' < "$PASSWORD_FILE" | hash | hash)\""
if grep -q '^ *pwhash = ' $file 2> /dev/null; then
	sed -i "s/^ *pwhash = .*/$line/" $file # The other settings stay
else
	install -m 600 /dev/null $file
	printf '[webserver.api]\n%s\n' "$line" > $file
fi
