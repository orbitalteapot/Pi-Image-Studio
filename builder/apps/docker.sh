# Use Docker without sudo
usermod -aG docker "$FIRST_USER_NAME"

# Raspberry Pi OS 12 (bookworm) has an older Docker Compose, which only knows "docker-compose"
if ! docker compose version > /dev/null 2>&1; then
	mkdir -p /usr/local/lib/docker/cli-plugins
	cat > /usr/local/lib/docker/cli-plugins/docker-compose <<- 'EOF'
		#!/bin/sh
		# Makes "docker compose" work with the older program docker-compose
		if [ "$1" = docker-cli-plugin-metadata ]; then
			echo '{"SchemaVersion": "0.1.0", "Vendor": "Debian", "Version": "1", "ShortDescription": "Docker Compose"}'
			exit
		fi
		shift
		[ "$*" != "ps --services --status running" ] || set -- ps --services --filter status=running
		exec docker-compose "$@"
	EOF
	chmod 755 /usr/local/lib/docker/cli-plugins/docker-compose
	docker compose version
fi

# Raspberry Pi turns off what Docker needs to show and limit memory use
grep -q cgroup_enable=memory /boot/firmware/cmdline.txt || sed -i '1s/$/ cgroup_enable=memory/' /boot/firmware/cmdline.txt

# This kind of log is compressed and has a maximum size. The normal one can fill the card.
mkdir -p /etc/docker
echo '{ "log-driver": "local" }' > /etc/docker/daemon.json
