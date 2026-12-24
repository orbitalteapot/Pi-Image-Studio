#!/bin/bash
# Quick tests for reading, checking and saving settings. No Docker or network needed:
#   tests/run.sh
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
EXAMPLE_FILE=$ROOT/config.example.env
# shellcheck source=builder/config.sh
source "$ROOT/builder/config.sh"

# A setting in the environment would override the files under test
while read -r name; do unset "$name"; done < <(known_settings)

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
FAILED=0

equal() { # description, expected, actual
	if [[ $2 == "$3" ]]; then
		echo "ok    $1"
	else
		printf 'FAIL  %s\n        expected: %q\n        actual:   %q\n' "$1" "$2" "$3"
		FAILED=1
	fi
}
accepts() { equal "$1 accepts '$2'" "" "$(check_value "$1" "$2" || true)"; }
rejects() { equal "$1 rejects '$2'" "rejected" "$(check_value "$1" "$2" > /dev/null && echo accepted || echo rejected)"; }

VALID=$'FIRST_USER_NAME="kari"\nFIRST_USER_PASS="hunter22"\n'

# ---- Reading ----
# shellcheck disable=SC2016 # Nothing in here may be expanded
printf '%s\r\n' $'\xef\xbb\xbf# comment' 'FIRST_USER_NAME = kari' 'FIRST_USER_PASS="p$HOME `id` "x" #1\ "' \
	"WPA_ESSID='My Wi-Fi'" 'ENABLE_SSH=yes' 'WPA_COUNTRY=no' 'RELEASE=buster' > "$TMP/config.env"
load_config "$TMP/config.env"
# shellcheck disable=SC2016
equal "special characters are kept literally" 'p$HOME `id` "x" #1\ ' "${CFG[FIRST_USER_PASS]}"
equal "quotes are optional" kari "${CFG[FIRST_USER_NAME]}"
equal "single quotes work" "My Wi-Fi" "${CFG[WPA_ESSID]}"
equal "yes means 1" 1 "${CFG[ENABLE_SSH]}"
equal "country becomes upper case" NO "${CFG[WPA_COUNTRY]}"
equal "missing settings get defaults" lite "${CFG[IMAGE_TYPE]}"
equal "retired settings give a note, not an error" "1 0" "${#NOTES[@]} ${#ERRORS[@]}"
equal "this config is valid" valid "$(check_config && echo valid)"

# ---- Saving ----
CFG[COMPRESSION_LEVEL]=9
declare -A before=()
for name in "${!CFG[@]}"; do before[$name]=${CFG[$name]}; done
save_config "$TMP/saved.env"
load_config "$TMP/saved.env"
for name in "${!before[@]}"; do equal "$name survives saving" "${before[$name]}" "${CFG[$name]}"; done
equal "the saved file is private" 600 "$(stat -c %a "$TMP/saved.env")"

FIRST_USER_NAME=ola
load_config "$TMP/saved.env"
unset FIRST_USER_NAME
equal "environment variables win" ola "${CFG[FIRST_USER_NAME]}"

# ---- Mistakes ----
errors() {
	printf '%s' "$1" > "$TMP/bad.env"
	load_config "$TMP/bad.env"
	check_config || true
	equal "$2" "$3" "${#ERRORS[@]}"
}
errors "" "an empty config is missing username and password" 2
errors "$VALID" "username and password are enough" 0
errors "${VALID}HOSTNAM=x" "a misspelled setting is an error" 1
errors "${VALID}ENABLE_SSH=\"1\" # on" "a comment after a value is an error" 1
errors "${VALID}hello" "a line without = is an error" 1
errors "${VALID}PUBKEY_ONLY_SSH=1" "key-only SSH needs a key" 1

accepts FIRST_USER_NAME pi
rejects FIRST_USER_NAME Kari
rejects FIRST_USER_NAME root
rejects FIRST_USER_NAME video
rejects FIRST_USER_PASS supersecretpassword
accepts TARGET_HOSTNAME my-pi4
rejects TARGET_HOSTNAME my_pi
rejects TARGET_HOSTNAME pi.local
accepts WPA_PASSWORD ""
accepts WPA_PASSWORD 'a b;"\$`12'
rejects WPA_PASSWORD 1234567
rejects WPA_PASSWORD blåbærsyltetøy
rejects WPA_ESSID "$(printf 'x%.0s' {1..33})"
accepts WPA_COUNTRY NO
rejects WPA_COUNTRY UK
accepts TIMEZONE_DEFAULT America/Argentina/Buenos_Aires
rejects TIMEZONE_DEFAULT ../../../etc/passwd
rejects TIMEZONE_DEFAULT Europe
accepts LOCALE_DEFAULT nb_NO.UTF-8
rejects LOCALE_DEFAULT english
accepts KEYBOARD_KEYMAP no
rejects KEYBOARD_KEYMAP norwegian
accepts PUBKEY_SSH_FIRST_USER "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5 me@laptop"
rejects PUBKEY_SSH_FIRST_USER "-----BEGIN OPENSSH PRIVATE KEY-----"
# shellcheck disable=SC2016
rejects PUBKEY_SSH_FIRST_USER 'ssh-ed25519 AAAA $(id)'

# ---- Files for the image ----
equal "keyboard name" "English (UK)" "$(keyboard_name gb)"
printf '# comment\r\ngit  vim # editor\r\n\r\nhtop' > "$TMP/packages.txt"
equal "package list" "git vim htop" "$(package_list "$TMP/packages.txt")"
equal "example packages.txt installs nothing" "" "$(package_list "$ROOT/customize/packages.txt")"
equal "example setup.sh does nothing" no "$(has_commands "$ROOT/customize/setup.sh" && echo yes || echo no)"
profile=$(wifi_profile 'Aé;' 'a b\c')
equal "Wi-Fi name as bytes" "ssid=65;195;169;59;" "$(grep ^ssid= <<< "$profile")"
equal "Wi-Fi password escaped" 'psk=a\sb\\c' "$(grep ^psk= <<< "$profile")"
equal "open Wi-Fi has no password section" 0 "$(wifi_profile Cafe "" | grep -c security || true)"

if ((FAILED)); then
	echo "Some tests failed."
	exit 1
fi
echo "All tests passed."
