# Without a username and password, nobody gets in
cat > /etc/mosquitto/conf.d/pi-image.conf << EOF
listener 1883
allow_anonymous false
password_file /etc/mosquitto/passwd
EOF
