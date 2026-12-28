#!/bin/bash
# Starts a finished image in an emulator and checks that it works: the boot animation, making the
# system as large as the drive, logging in, SSH, the name, services that failed, and all of it
# again after a restart. Needs Linux. Takes 5 to 15 minutes. The image itself isn't changed.
#
#   tests/start/start.sh [IMAGE]
#
# Without IMAGE it takes the newest one in output/. What to expect, such as the login, comes from
# config.env and environment variables, like in the build. Pictures of the screen and everything
# the Pi said are saved in output/start-test/.
#
# The emulator is a Raspberry Pi 3 with the image on a USB drive. It uses the image's own kernel: the
# 64-bit one, which 32-bit images have too, for the Pi 4. It has no graphics chip, Wi-Fi, Bluetooth
# or internet, and it skips the Pi's firmware, so config.txt isn't tested. If you built your own kernel
# (KERNEL=custom), this checks that the Pi runs it. That needs the one for the Pi 3 and 4 (v8).
set -euo pipefail

here=$(dirname "$(realpath "$0")")
project=$(dirname "$(dirname "$here")")

fail() {
	echo "$*" >&2
	exit 1
}

for tool in qemu-system-aarch64 mcopy fdtoverlay partx xz ssh sshpass; do
	command -v "$tool" > /dev/null || fail "\"$tool\" is missing. Install what the test needs:
sudo apt-get install qemu-system-arm mtools device-tree-compiler xz-utils unzip openssh-client sshpass python3-pil"
done

image=${1:-$(find "$project/output" -maxdepth 1 \( -name '*.img' -o -name '*.img.*z' -o -name '*.zip' \) -printf '%T@ %p\n' 2> /dev/null | sort -n | tail -1 | cut -d' ' -f2-)}
[ -f "$image" ] || fail "There is no image to start. Build one first, or say which one: tests/start/start.sh IMAGE"
echo "Starting $image"

results=$project/output/start-test
rm -rf "${results:?}"
mkdir -p "$results"
work=$(mktemp -d "${TMPDIR:-/tmp}/start-test.XXXXXX")
trap 'rm -rf "${work:?}"' EXIT

# A copy of the image, with 4 GB of free space behind it like on an SD card
card=$work/card.img
case $image in
	*.xz) xz -dc -T0 "$image" ;;
	*.gz) gzip -dc "$image" ;;
	*.zip) unzip -p "$image" '*.img' ;;
	*) cat "$image" ;;
esac | dd of="$card" bs=1M iflag=fullblock conv=sparse status=none
size=$(stat -c %s "$card")
truncate -s +4G "$card"

boot=$work/boot
copy() {
	MTOOLS_SKIP_CHECK=1 mcopy -o -i "$card@@$(partx -gbo START --nr 1 "$card" | awk '{print $1 * 512}')" "$@"
}
get() {
	copy "::$1" "$boot/"
}

# Does what the Pi's firmware does: reads the kernel and its options from the boot partition
prepare() {
	local file node options
	rm -rf "$boot"
	mkdir "$boot"
	for file in kernel8.img initramfs8 cmdline.txt bcm2710-rpi-3-b.dtb overlays/disable-bt.dtbo; do
		get "$file"
	done

	# An image for other people has no password. Fill one in, like they do.
	if [ "$1" = 1 ] && get pi-setup.txt 2> /dev/null; then
		[ -n "${FIRST_USER_PASS:-}" ] || fail "This image is for other people. Say which password to fill in: FIRST_USER_PASS=... tests/start/start.sh"
		echo "password = $FIRST_USER_PASS" > "$boot/pi-setup.txt"
		copy "$boot/pi-setup.txt" ::
	fi

	# The Pi 3 uses its good serial port for Bluetooth. Take it back, because the emulator can't do the other one.
	fdtoverlay -i "$boot/bcm2710-rpi-3-b.dtb" -o "$boot/pi.dtb" "$boot/disable-bt.dtbo"
	# The usual driver for USB is too much work for the emulator. Linux has another one, like dtoverlay=dwc2.
	fdtput -t s "$boot/pi.dtb" /soc/usb@7e980000 compatible brcm,bcm2835-usb
	fdtput -t s "$boot/pi.dtb" /soc/usb@7e980000 dr_mode host
	# Parts that the emulator doesn't have. Linux crashes or waits for a long time when it looks for them.
	for node in /soc/mailbox@7e00b840 /soc/firmware/virtgpio /soc/firmware/expgpio /cam1_regulator /soc/mmcnr@7e300000; do
		fdtput -t s "$boot/pi.dtb" "$node" status disabled 2> /dev/null || true
	done

	options=(
		"$(fdtget "$boot/pi.dtb" /chosen bootargs)"
		"$(sed 's/console=serial0,[0-9]*//' "$boot/cmdline.txt")"
		# After the ones for the screen, so that serious problems are reported here
		"console=ttyAMA0,115200" systemd.show_status=error
		# The emulator is slow, so be patient
		systemd.default_device_timeout_sec=900 systemd.default_timeout_start_sec=900
		# The emulator restarts as soon as Linux switches on the watchdog
		watchdog_disarm=0 systemd.watchdog_device=/dev/no-watchdog
	)
	qemu=(qemu-system-aarch64 -M raspi3b -m 1G -display none -no-reboot
		-kernel "$boot/kernel8.img" -initrd "$boot/initramfs8" -dtb "$boot/pi.dtb" -append "${options[*]}"
		-drive "file=$card,if=none,id=card,format=raw,cache=unsafe" -device "usb-storage,drive=card"
		-device usb-kbd -device "usb-net,netdev=net")
}

starts="1 2"
if [[ $(copy ::cmdline.txt -) == *init=*/firstboot* ]]; then
	starts="0 1 2" # Raspberry Pi OS 12 (bookworm) first gets itself ready, and restarts by itself
fi
for number in $starts; do
	prepare "$number" # Again for the second start, because the first one changes cmdline.txt
	python3 "$here/drive.py" "$number" "$size" "$work" "$results" "${qemu[@]}"
done
echo "The image works. It started twice, and you can log in."
