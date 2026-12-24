# Node-RED doesn't run as root in its container, but as user 1000. That is also the first user here.
install -d -o 1000 -g 1000 /opt/compose/nodered/data
printf 'TIMEZONE=%s\nPI_NAME=%s\n' "$TIMEZONE_DEFAULT" "$TARGET_HOSTNAME" > /opt/compose/nodered/.env
# The newest version that still works on 32-bit
[ "$ARCH" != armhf ] || echo VERSION=latest-22 >> /opt/compose/nodered/.env
