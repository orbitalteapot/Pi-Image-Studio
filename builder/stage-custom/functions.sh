# shellcheck shell=bash
# Shared by the scripts in this stage. pi-gen sets ROOTFS_DIR and on_chroot,
# prepare.py made everything in PREPARED_DIR.

# shellcheck source=/dev/null
source "${PREPARED_DIR}/settings"
umask 022

CONFIG_TXT="${ROOTFS_DIR}/boot/firmware/config.txt"
CMDLINE_TXT="${ROOTFS_DIR}/boot/firmware/cmdline.txt"

# Kernel options. cmdline.txt has to stay one single line.
add_to_cmdline() {
	local word
	for word in "$@"; do
		grep -qwF -- "${word}" "${CMDLINE_TXT}" || sed -i "1s|\$| ${word}|" "${CMDLINE_TXT}"
	done
}

remove_from_cmdline() {
	local word
	for word in "$@"; do
		sed -i -E "1s/(^| )${word}( |\$)/ /; 1s/^ //; 1s/ \$//" "${CMDLINE_TXT}"
	done
}

# config.txt. A line such as [pi5] limits what follows to that model, until [all].
add_to_config() {
	grep -q '^# Your settings$' "${CONFIG_TXT}" || printf '\n[all]\n# Your settings\n' >> "${CONFIG_TXT}"
	printf '%s\n' "$@" >> "${CONFIG_TXT}"
}

# Runs a script inside the image, with all settings (but no passwords) as environment
# variables. It can't read input, so a question becomes an error.
SHARED="${ROOTFS_DIR}/pi-image-build"
trap 'rm -rf "${SHARED}"' EXIT
run_in_image() {
	install -d -m 700 "${SHARED}"
	install -m 600 "${PREPARED_DIR}/settings" "$1" "${SHARED}/"
	on_chroot <<- EOF
		set -a
		. /pi-image-build/settings
		PASSWORD_FILE=/pi-image-build/password
		set +a
		bash -e "/pi-image-build/$(basename "$1")" < /dev/null
	EOF
}
