# shellcheck shell=bash
# Runs in the image. The packages are in the same folder as this script.
export DEBIAN_FRONTEND=noninteractive
cd "$(dirname "$0")" || exit

# Our package replaces linux-image-rpi-v8 and so on (see finish_package in kernel.py), so no update
# brings Raspberry Pi's kernel back, and programs that need a kernel are happy with this one.
apt-get install -y ./linux-image-*.deb

for file in linux-image-*.deb; do
	package="${file%%_*}"
	version="${package#linux-image-}"
	model="${version##*-studio-rpi-}"

	# The highest version starts, so the others for these models have to go, and everything for compiling with them
	mapfile -t others < <(dpkg-query --show --showformat '${db:Status-Status} ${binary:Package}\n' |
		sed -nE "/-studio-rpi-/d; s/^installed (linux-.*-rpi-${model}(:[a-z0-9]+)?)\$/\1/p")
	if [ "${#others[@]}" -gt 0 ]; then
		apt-get purge -y "${others[@]}"
	fi
	# Now that it's the only one, it gets its place in the boot folder
	dpkg-reconfigure --frontend=noninteractive "${package}"

	place=
	for image in /boot/firmware/kernel*.img; do
		if cmp --silent "${image}" "/boot/vmlinuz-${version}"; then
			place="${image}"
		fi
	done
	if [ -z "${place}" ]; then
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
