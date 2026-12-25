# Without the username and password of the Pi itself, nobody gets in
cat > /etc/mosquitto/conf.d/pi-image.conf << EOF
listener 1883
allow_anonymous false
password_file /etc/mosquitto/passwd
EOF
