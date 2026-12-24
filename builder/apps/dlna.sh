for folder in /srv/shared /srv/shared/Films /srv/shared/Music /srv/shared/Photos; do
	install -d -m 2775 -o "$FIRST_USER_NAME" -g "$FIRST_USER_NAME" $folder
done
sed -i "s|^media_dir=.*|media_dir=V,/srv/shared/Films\nmedia_dir=A,/srv/shared/Music\nmedia_dir=P,/srv/shared/Photos|
	s|^#friendly_name=.*|friendly_name=$TARGET_HOSTNAME|" /etc/minidlna.conf
