# shellcheck shell=bash
# Reading, checking and saving config.env. Sourced by pi-image and the tests.
# shellcheck disable=SC2004 # CFG is an associative array, so $ is needed

EXAMPLE_FILE=${EXAMPLE_FILE:-/builder/config.example.env}

# Used in older versions of this project. Accepted, but they no longer do anything.
RETIRED="RELEASE USE_QCOW2 BASE_QCOW2_SIZE STAGE_LIST KEYBOARD_LAYOUT"

declare -gA CFG=()    # The settings
declare -ga ERRORS=() # Everything wrong with them, so it can all be reported at once
declare -ga NOTES=()

# Every setting name, taken from config.example.env
known_settings() { sed -nE 's/^#?([A-Z_]+)=.*/\1/p' "$EXAMPLE_FILE"; }

is_known() { [[ $(known_settings) =~ (^|$'\n')"$1"($'\n'|$) ]]; }

trim() {
	local s=$1
	s=${s#"${s%%[![:space:]]*}"}
	printf '%s' "${s%"${s##*[![:space:]]}"}"
}

# Reads NAME="value" lines. Values are taken literally: nothing is expanded or
# executed, and only the outer quotes are removed.
read_config_file() {
	local file=$1 line name value number=0
	while IFS= read -r line || [[ -n $line ]]; do
		number=$((number + 1))
		((number > 1)) || line=${line#$'\xef\xbb\xbf'} # Added by Windows Notepad
		line=$(trim "$line")
		[[ -n $line && $line != \#* ]] || continue

		if [[ ! $line =~ ^([A-Za-z_][A-Za-z0-9_]*)[[:space:]]*=(.*)$ ]]; then
			ERRORS+=("Line $number should look like NAME=\"value\".")
			continue
		fi
		name=${BASH_REMATCH[1]}
		value=$(trim "${BASH_REMATCH[2]}")

		if [[ " $RETIRED " == *" $name "* ]]; then
			NOTES+=("$name is no longer used and was ignored.")
			continue
		elif ! is_known "$name"; then
			ERRORS+=("Line $number: there is no setting called $name. See config.example.env for the names.")
			continue
		fi

		if [[ $value == [\"\']* ]]; then
			if ((${#value} < 2)) || [[ ${value: -1} != "${value:0:1}" ]]; then
				ERRORS+=("Line $number: the value of $name must end with a quote. Put comments on their own line.")
				continue
			fi
			value=${value:1:${#value}-2}
		fi
		CFG[$name]=$value
	done < "$file"
}

# Defaults from the example, then config.env, then environment variables (for CI).
load_config() {
	local file=$1 name
	CFG=() ERRORS=() NOTES=()
	read_config_file "$EXAMPLE_FILE"
	[[ ! -f $file ]] || read_config_file "$file"
	while read -r name; do
		[[ -z ${!name:-} ]] || CFG[$name]=${!name}
	done < <(known_settings)

	CFG[IMAGE_TYPE]=${CFG[IMAGE_TYPE],,}
	CFG[WPA_COUNTRY]=${CFG[WPA_COUNTRY]^^}
	for name in ENABLE_SSH PUBKEY_ONLY_SSH PASSWORDLESS_SUDO ENABLE_CLOUD_INIT; do
		case ${CFG[$name]:-} in
			[Yy] | [Yy][Ee][Ss] | [Tt][Rr][Uu][Ee] | [Oo][Nn]) CFG[$name]=1 ;;
			[Nn] | [Nn][Oo] | [Ff][Aa][Ll][Ss][Ee] | [Oo][Ff][Ff]) CFG[$name]=0 ;;
		esac
	done
}

# Writes the settings using the example as a template, so the comments stay.
save_config() {
	local file=$1 line name
	(
		umask 077
		while IFS= read -r line; do
			if [[ $line =~ ^(#?)([A-Z_]+)= ]] && name=${BASH_REMATCH[2]} &&
				[[ -z ${BASH_REMATCH[1]} || -n ${CFG[$name]:-} ]]; then
				printf '%s="%s"\n' "$name" "${CFG[$name]:-}"
			else
				printf '%s\n' "$line"
			fi
		done < "$EXAMPLE_FILE" > "$file.tmp"
	)
	mv "$file.tmp" "$file"
}

# ---- Checks ----
# check_value NAME VALUE prints what is wrong and fails, or succeeds silently.

has_locale() { awk -v want="$1" '$1 == want {found = 1} END {exit !found}' /usr/share/i18n/SUPPORTED; }

# The keyboard's name, for example gb -> English (UK)
keyboard_name() {
	awk -v want="$1" '/^! /{on = ($2 == "layout"); next}
		on && $1 == want {sub(/^[ \t]*[^ \t]+[ \t]+/, ""); print; exit}' /usr/share/X11/xkb/rules/base.lst
}

is_country() { [[ $1 =~ ^[A-Z]{2}$ ]] && grep -q "^$1"$'\t' /usr/share/zoneinfo/zone.tab; }

check_value() {
	local name=$1 v=$2 LC_ALL=C
	case $name in
		IMAGE_TYPE) [[ $v =~ ^(lite|desktop|full)$ ]] || echo "must be lite, desktop or full" ;;
		ARCH) [[ $v =~ ^(arm64|armhf)$ ]] || echo "must be arm64 (64-bit) or armhf (32-bit)" ;;
		TARGET_HOSTNAME)
			[[ $v =~ ^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$ ]] ||
				echo "can only contain letters, numbers and dashes, and can't start or end with a dash"
			;;
		FIRST_USER_NAME)
			if [[ -z $v || $v == yourusername ]]; then
				echo "is missing: choose a username"
			elif [[ ! $v =~ ^[a-z][a-z0-9_-]{0,31}$ ]]; then
				echo "must start with a small letter and can only contain small letters, numbers, - and _"
			elif getent passwd "$v" > /dev/null || getent group "$v" > /dev/null; then
				echo "can't be \"$v\": the system already uses that name"
			fi
			;;
		FIRST_USER_PASS)
			[[ -n $v && $v != supersecretpassword ]] || echo "is missing: choose a password"
			;;
		WPA_ESSID)
			if [[ $v == yourssid ]]; then
				echo "is still the example value. Leave it empty if you don't use Wi-Fi"
			elif ((${#v} > 32)); then
				echo "is too long: Wi-Fi names have at most 32 characters"
			fi
			;;
		WPA_PASSWORD)
			[[ -z $v || $v =~ ^[[:print:]]{8,63}$ || $v =~ ^[0-9A-Fa-f]{64}$ ]] ||
				echo "must have 8 to 63 characters, without accents or symbols like €"
			;;
		WPA_COUNTRY) is_country "$v" || echo "must be a two-letter country code, such as GB, US or NO" ;;
		PUBKEY_SSH_FIRST_USER)
			[[ -z $v || $v =~ ^(ssh-|ecdsa-|sk-)[a-z0-9@.-]+\ [A-Za-z0-9+/=]+(\ [^\"\$\`\\]*)?$ ]] ||
				echo "doesn't look like a public key. It should start with ssh-ed25519 or ssh-rsa"
			;;
		TIMEZONE_DEFAULT)
			[[ $v =~ ^[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*$ && -f /usr/share/zoneinfo/$v ]] ||
				echo "isn't a known time zone. Examples: Europe/London, America/New_York"
			;;
		LOCALE_DEFAULT) has_locale "$v" || echo "isn't a known language. Examples: en_GB.UTF-8, nb_NO.UTF-8" ;;
		KEYBOARD_KEYMAP) [[ -n $(keyboard_name "$v") ]] || echo "isn't a known keyboard. Examples: gb, us, de, no" ;;
		ENABLE_SSH | PUBKEY_ONLY_SSH | PASSWORDLESS_SUDO | ENABLE_CLOUD_INIT)
			[[ $v =~ ^[01]?$ ]] || echo "must be 1 (on) or 0 (off)"
			;;
		IMG_NAME) [[ $v =~ ^[A-Za-z0-9._-]*$ ]] || echo "can only contain letters, numbers, dots, - and _" ;;
		DEPLOY_COMPRESSION) [[ $v =~ ^(xz|gz|zip|none)?$ ]] || echo "must be xz, gz, zip or none" ;;
		COMPRESSION_LEVEL) [[ $v =~ ^[0-9]?$ ]] || echo "must be a number from 0 to 9" ;;
		APT_PROXY) [[ -z $v || $v =~ ^http://[A-Za-z0-9.:_-]+/?$ ]] || echo "must look like http://192.168.1.10:3142" ;;
	esac | grep . && return 1
	return 0
}

# Fills ERRORS. Succeeds if there are none.
check_config() {
	local name message
	while read -r name; do
		message=$(check_value "$name" "${CFG[$name]:-}") || ERRORS+=("$name $message.")
	done < <(known_settings)
	if [[ ${CFG[PUBKEY_ONLY_SSH]:-} == 1 && -z ${CFG[PUBKEY_SSH_FIRST_USER]} ]]; then
		ERRORS+=("PUBKEY_ONLY_SSH is on, so PUBKEY_SSH_FIRST_USER needs your public key. Otherwise you can't log in.")
	fi
	((${#ERRORS[@]} == 0))
}

# ---- Files that go into the image ----

# NetworkManager profile. The name is written as bytes and the password is
# escaped, so spaces, emoji, semicolons and backslashes all work.
wifi_profile() {
	local ssid=$1 password=$2 bytes
	bytes=$(printf '%s' "$ssid" | od -An -v -tu1 | tr -s ' \n' ';')
	bytes=${bytes#;}
	printf '[connection]\nid=wifi\ntype=wifi\n\n[wifi]\nmode=infrastructure\nssid=%s;\n' "${bytes%;}"
	if [[ -n $password ]]; then
		password=${password//\\/\\\\}
		password=${password// /\\s}
		printf '\n[wifi-security]\nkey-mgmt=wpa-psk\npsk=%s\n' "$password"
	fi
	printf '\n[ipv4]\nmethod=auto\n\n[ipv6]\nmethod=auto\n'
}

# Package names from packages.txt on one line, without comments
package_list() { sed 's/#.*//' "$1" | tr -s '[:space:]' ' ' | sed 's/^ //; s/ $//'; }

# Is there anything but comments in this script?
has_commands() { grep -qvE '^[[:space:]]*(#.*)?$' "$1"; }
