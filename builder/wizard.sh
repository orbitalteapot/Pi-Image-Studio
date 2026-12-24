# shellcheck shell=bash
# The questions that create config.env. Sourced by pi-image, which sets the colours.
# shellcheck disable=SC2154,SC2004

# Keyboards where you can type a password without switching alphabet first
LATIN_KEYBOARDS=" at be br ca ch cz de dk ee es fi fr gb hr hu ie is it lt lv nl no pl pt ro se si sk tr us "

# ask NAME "Question" - repeats until the answer is valid. Enter keeps the current value.
ask() {
	local name=$1 question=$2 answer message
	while true; do
		read -rep "$question${CFG[$name]:+ [${CFG[$name]}]}: " answer || exit 1
		answer=$(trim "$answer")
		answer=${answer:-${CFG[$name]:-}}
		[[ $name != WPA_COUNTRY ]] || answer=${answer^^}
		if message=$(check_value "$name" "$answer"); then
			CFG[$name]=$answer
			return
		fi
		echo "  ${red}That $message.${reset}"
	done
}

# Same, but hidden and typed twice
ask_secret() {
	local name=$1 question=$2 answer again message hint=
	[[ -z ${CFG[$name]:-} ]] || hint=" [Enter = keep current]"
	while true; do
		IFS= read -rsp "$question$hint: " answer || exit 1
		echo
		[[ -n $answer || -z $hint ]] || return 0
		if ! message=$(check_value "$name" "$answer"); then
			echo "  ${red}That $message.${reset}"
			continue
		fi
		if [[ -n $answer ]]; then
			IFS= read -rsp "  Type it again: " again || exit 1
			echo
			if [[ $answer != "$again" ]]; then
				echo "  ${red}Those didn't match. Try again.${reset}"
				continue
			fi
		fi
		CFG[$name]=$answer
		return
	done
}

# choose NAME "Question" value "description" [value "description"]...
choose() {
	local name=$1 question=$2 i answer default=1
	shift 2
	local options=("$@")
	echo "$question"
	for ((i = 0; i < ${#options[@]}; i += 2)); do
		echo "  $((i / 2 + 1))) ${options[i + 1]}"
		[[ ${options[i]} != "${CFG[$name]:-}" ]] || default=$((i / 2 + 1))
	done
	while true; do
		read -rep "Choose [$default]: " answer || exit 1
		answer=$(trim "$answer")
		answer=${answer:-$default}
		if [[ $answer =~ ^[1-9]$ ]] && ((answer <= ${#options[@]} / 2)); then
			CFG[$name]=${options[(answer - 1) * 2]}
			return
		fi
		echo "  ${red}Type a number from 1 to $((${#options[@]} / 2)).${reset}"
	done
}

# yes_no "Question" default(y/n)
yes_no() {
	local answer hint="Y/n"
	[[ $2 == y ]] || hint="y/N"
	while true; do
		read -rep "$1 [$hint]: " answer || exit 1
		answer=$(trim "$answer")
		case ${answer:-$2} in
			[Yy]*) return 0 ;;
			[Nn]*) return 1 ;;
		esac
	done
}

# Good starting points for time zone, language and keyboard
region_defaults() {
	local country=$1 locale
	CFG[TIMEZONE_DEFAULT]=$(awk -F'\t' -v c="$country" '$1 == c {print $3; exit}' /usr/share/zoneinfo/zone.tab)
	CFG[LOCALE_DEFAULT]=en_GB.UTF-8
	for locale in "en_$country.UTF-8" "en_$country"; do
		if has_locale "$locale"; then
			CFG[LOCALE_DEFAULT]=$locale
			break
		fi
	done
	CFG[KEYBOARD_KEYMAP]=us
	[[ $LATIN_KEYBOARDS != *" ${country,,} "* ]] || CFG[KEYBOARD_KEYMAP]=${country,,}
}

heading() { printf '\n%s%s%s\n' "$bold" "$1" "$reset"; }

wizard() {
	local file=$1 previous_country=
	load_config "$file"
	[[ ! -f $file ]] || previous_country=${CFG[WPA_COUNTRY]}

	echo
	echo "${bold}Let's set up your Raspberry Pi image.${reset}"
	echo "Press Enter to accept the suggestion in [brackets]."

	heading "Image"
	choose IMAGE_TYPE "What do you want on it?" \
		lite "Lite: no desktop, best for servers and projects (fastest to build)" \
		desktop "Desktop" \
		full "Desktop with recommended apps, such as LibreOffice (slowest to build)"
	choose ARCH "Which Raspberry Pi is it for?" \
		arm64 "Pi 3, 4, 5, 400, 500 or Zero 2 W (64-bit)" \
		armhf "Pi 1, 2, Zero or Zero W, or a mix of models (32-bit)"
	ask TARGET_HOSTNAME "Name of your Pi on the network"

	heading "Login"
	ask FIRST_USER_NAME "Username"
	ask_secret FIRST_USER_PASS "Password"

	heading "Region"
	ask WPA_COUNTRY "Country code, such as GB, US or NO"
	[[ ${CFG[WPA_COUNTRY]} == "$previous_country" ]] || region_defaults "${CFG[WPA_COUNTRY]}"
	ask TIMEZONE_DEFAULT "Time zone"
	ask LOCALE_DEFAULT "Language"
	ask KEYBOARD_KEYMAP "Keyboard"

	heading "Wi-Fi"
	if yes_no "Connect to Wi-Fi automatically?" y; then
		ask WPA_ESSID "Wi-Fi name"
		[[ -z ${CFG[WPA_ESSID]} ]] || ask_secret WPA_PASSWORD "Wi-Fi password"
	else
		CFG[WPA_ESSID]="" CFG[WPA_PASSWORD]=""
	fi

	heading "Remote access"
	if yes_no "Turn on SSH, so you can log in from another computer?" y; then
		CFG[ENABLE_SSH]=1
		ask PUBKEY_SSH_FIRST_USER "SSH public key (optional, Enter to skip)"
		CFG[PUBKEY_ONLY_SSH]=0
		if [[ -n ${CFG[PUBKEY_SSH_FIRST_USER]} ]] && yes_no "Allow SSH only with that key? (more secure)" y; then
			CFG[PUBKEY_ONLY_SSH]=1
		fi
	else
		CFG[ENABLE_SSH]=0 CFG[PUBKEY_ONLY_SSH]=0
	fi

	save_config "$file"
	give_to_user "$file"
	echo
	echo "${green}Saved to config.env.${reset} Edit that file, or run \"$RUN setup\", to change your answers."
}
