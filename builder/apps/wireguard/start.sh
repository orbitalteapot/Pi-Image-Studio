#!/bin/sh
# Runs in the container, before wg-easy itself
set -e

# The Pi's kernel no longer has the older kind of firewall that this image prefers
for tool in iptables ip6tables; do
	for end in "" -save -restore; do
		ln -sf "$tool-nft$end" "/usr/sbin/$tool$end"
	done
done

# Sets up the login at the first start. The password isn't needed after that, so it is removed.
if [ -s /etc/wireguard/password ]; then
	INIT_PASSWORD=$(cat /etc/wireguard/password)
	# The address of your home on the internet, which phones and laptops connect to. This is how wg-easy finds it too.
	INIT_HOST=$(timeout 20 nslookup -type=a myip.opendns.com 208.67.222.222 | sed -n 's/^Address: *\([0-9.]*\)$/\1/p') || true
	export INIT_ENABLED=true INIT_PASSWORD INIT_HOST="${INIT_HOST:-$PI_NAME.local}"
	(until [ -f /etc/wireguard/wg0.conf ]; do sleep 5; done; rm -f /etc/wireguard/password) &
fi

exec /usr/bin/dumb-init node server/index.mjs
