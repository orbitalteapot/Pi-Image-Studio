# The command "tailscale", as if it was installed on the Pi itself
cat > /usr/local/bin/tailscale << 'EOF'
#!/bin/sh
# Tailscale runs in Docker: /opt/compose/tailscale
if [ -z "$(docker ps --quiet --filter name='^tailscale$')" ]; then
	echo "Tailscale isn't running yet. The Pi downloads it at its first start, so try again in a few minutes." >&2
	exit 1
fi
[ ! -t 0 ] || [ ! -t 1 ] || terminal=--tty
exec docker exec --interactive $terminal tailscale tailscale "$@"
EOF
chmod 755 /usr/local/bin/tailscale
