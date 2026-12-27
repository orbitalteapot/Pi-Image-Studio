# shellcheck shell=bash
# Runs in the image. The packages are in the same folder as this script.
export DEBIAN_FRONTEND=noninteractive
cd "$(dirname "$0")" || exit

versions=()
others=()
for file in linux-image-*.deb; do
	version="${file%%_*}"
	version="${version#linux-image-}"
	versions+=("${version}")
	# The highest version starts, so the others for these models have to go, and everything for compiling with them.
	# A name with - behind it is removed.
	mapfile -t -O "${#others[@]}" others < <(dpkg-query --show --showformat '${db:Status-Status} ${binary:Package}\n' |
		sed -nE "/-studio-rpi-/d; s/^installed (linux-.*-rpi-${version##*-studio-rpi-}(:[a-z0-9]+)?)\$/\1-/p")
done

# Our package replaces linux-image-rpi-v8 and so on (see finish_package in kernel.py), so no update
# brings Raspberry Pi's kernel back, and programs that need a kernel are happy with this one.
apt-get install -y --purge ./linux-image-*.deb "${others[@]}"

# Finds the file that the Pi starts
place_of() {
	local image
	for image in /boot/firmware/kernel*.img; do
		if cmp --silent "${image}" "/boot/vmlinuz-$1"; then
			echo "${image}"
			return
		fi
	done
	return 1
}

for version in "${versions[@]}"; do
	# It doesn't get its place while there is still a higher version. Then once more, now that it's the only one
	place_of "${version}" > /dev/null || dpkg-reconfigure --frontend=noninteractive "linux-image-${version}"
	if ! place="$(place_of "${version}")"; then
		echo "The boot folder didn't get the kernel ${version}. This version of Raspberry Pi OS doesn't know this kind of kernel."
		exit 1
	fi
	# pi-gen's last step makes the initramfs for every kernel in this list
	if [ ! -d "/lib/modules/${version}" ] || ! linux-version list | grep -qxF "${version}"; then
		echo "The drivers of the kernel ${version} are missing."
		exit 1
	fi
	echo "The kernel ${version} is ${place}"
done
