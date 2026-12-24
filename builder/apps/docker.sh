# Use Docker without sudo
usermod -aG docker "$FIRST_USER_NAME"

# Raspberry Pi turns off what Docker needs to show and limit memory use
grep -q cgroup_enable=memory /boot/firmware/cmdline.txt || sed -i '1s/$/ cgroup_enable=memory/' /boot/firmware/cmdline.txt

# This kind of log is compressed and has a maximum size. The normal one can fill the card.
mkdir -p /etc/docker
echo '{ "log-driver": "local" }' > /etc/docker/daemon.json
