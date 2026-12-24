# On the desktop, Kodi is in the menu. Without one, it starts by itself on the TV.
[ "$IMAGE_TYPE" = lite ] || exit 0

cat > /etc/systemd/system/kodi.service << EOF
[Unit]
Description=Kodi media centre
Wants=network-online.target
After=systemd-user-sessions.service plymouth-quit-wait.service sound.target
Conflicts=getty@tty1.service
After=getty@tty1.service
StartLimitIntervalSec=0

[Service]
User=$FIRST_USER_NAME
PAMName=login
TTYPath=/dev/tty1
StandardInput=tty
StandardOutput=journal
ExecStart=/usr/bin/kodi-standalone --windowing=gbm
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
systemctl disable getty@tty1.service
systemctl enable kodi.service
