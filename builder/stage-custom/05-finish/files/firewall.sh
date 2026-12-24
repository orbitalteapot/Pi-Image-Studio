#!/bin/bash -e
# Runs in the image. Blocks everything that comes in, except SSH and the apps you chose.
# Names like mypi.local keep working: ufw always allows those.

# While building, ufw can't ask the kernel what it supports: the emulator has no firewall,
# and this computer may not have IPv6. This gives it the Pi's answers.
# "ufw enable" is never used, because that would change the firewall of this computer.
cat > /tmp/ufw-build.py << 'EOF'
import os, runpy, sys
import ufw.util
ufw.util.get_iptables_version = lambda exe=None: "1.8.11"
ufw.util.get_netfilter_capabilities = lambda exe=None, do_checks=True: ["recent-set", "recent-update"]
exists = os.path.exists
os.path.exists = lambda path: str(path) == "/proc/sys/net/ipv6" or exists(path)
sys.argv[0] = "ufw"
runpy.run_path("/usr/sbin/ufw", run_name="__main__")
EOF
ufw() { python3 /tmp/ufw-build.py "$@"; }

# Otherwise the screen fills with a message about every packet that was blocked
ufw logging off
ufw default deny incoming
ufw default allow outgoing
[ "$ENABLE_SSH" != 1 ] || ufw allow 22/tcp comment SSH
for PORT in $OPEN_PORTS; do ufw allow "$PORT"; done
if [ -n "$HOTSPOT_NAME" ]; then
	# Addresses, names and internet for what is connected to the hotspot
	ufw allow in on wlan0 to any port 67 proto udp
	ufw allow in on wlan0 to any port 53
	ufw route allow in on wlan0
fi
sed -i 's/^ENABLED=.*/ENABLED=yes/' /etc/ufw/ufw.conf
rm /tmp/ufw-build.py

# ufw doesn't say so when it leaves something out, so check that both kinds of address got the rules
if [ "$ENABLE_SSH" = 1 ]; then
	grep -q '^### tuple ### allow tcp 22 ' /etc/ufw/user.rules
	grep -q '^### tuple ### allow tcp 22 ' /etc/ufw/user6.rules
fi
