#!/bin/bash
# Starts a finished image in an emulator and checks that it works: the boot animation, making the
# system as large as the SD card, logging in, SSH, the name, services that failed, and all of it
# again after a restart. Needs Linux. Takes 5 to 15 minutes. The image itself isn't changed.
#
#   tests/start/start.sh [IMAGE]
#
# Without IMAGE it takes the newest one in output/. What to expect, such as the login, comes from
# config.env and environment variables, like in the build. Pictures of the screen and everything
# the Pi said are saved in output/start-test/.
#
# The emulator is a Raspberry Pi 3, or a Pi 2 for 32-bit images. It uses the image's own kernel,
# but it has no graphics chip, Wi-Fi, Bluetooth or internet, and it skips the Pi's firmware, so
# config.txt isn't tested.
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

# A copy on an "SD card" with free space. The emulator only takes sizes like 8, 16 and 32 GB.
card=$work/card.img
case $image in
	*.xz) xz -dc -T0 "$image" ;;
	*.gz) gzip -dc "$image" ;;
	*.zip) unzip -p "$image" '*.img' ;;
	*) cat "$image" ;;
esac | dd of="$card" bs=1M iflag=fullblock conv=sparse status=none
size=$((8 * 1024 ** 3))
while ((size < $(stat -c %s "$card") * 3 / 2)); do size=$((size * 2)); done
truncate -s "$size" "$card"

boot=$work/boot
get() {
	MTOOLS_SKIP_CHECK=1 mcopy -o -i "$card@@$(partx -gbo START --nr 1 "$card" | awk '{print $1 * 512}')" "::$1" "$boot/"
}

# Does what the Pi's firmware does: reads the kernel and its options from the boot partition
prepare() {
	local kernel initramfs tree node options
	rm -rf "$boot"
	mkdir "$boot"
	if get kernel7.img 2> /dev/null; then
		machine=raspi2b kernel=kernel7.img initramfs=initramfs7 tree=bcm2709-rpi-2-b.dtb
	else
		machine=raspi3b kernel=kernel8.img initramfs=initramfs8 tree=bcm2710-rpi-3-b.dtb
		get "$kernel"
	fi
	get "$initramfs"
	get "$tree"
	get cmdline.txt

	# The Pi 3 has its good serial port connected to Bluetooth. Take it back, the emulator can't do the other one.
	if [ "$machine" = raspi3b ]; then
		get overlays/disable-bt.dtbo
		fdtoverlay -i "$boot/$tree" -o "$boot/pi.dtb" "$boot/disable-bt.dtbo"
	else
		mv "$boot/$tree" "$boot/pi.dtb"
	fi
	# The usual driver for USB is too much work for the emulator. Linux has another one, like dtoverlay=dwc2.
	fdtput -t s "$boot/pi.dtb" /soc/usb@7e980000 compatible brcm,bcm2835-usb
	fdtput -t s "$boot/pi.dtb" /soc/usb@7e980000 dr_mode host
	# Parts that the emulator doesn't have. Linux crashes or waits for a long time when it looks for them.
	for node in /soc/mailbox@7e00b840 /soc/firmware/virtgpio /soc/firmware/expgpio /cam1_regulator /soc/mmcnr@7e300000; do
		fdtput -t s "$boot/pi.dtb" "$node" status disabled 2> /dev/null || true
	done

	options=(
		"$(fdtget "$boot/pi.dtb" /chosen bootargs)"
		"console=ttyAMA0,115200"
		"$(sed 's/console=serial0,[0-9]*//' "$boot/cmdline.txt")"
		# The emulator is slow, so be patient
		systemd.default_device_timeout_sec=900 systemd.default_timeout_start_sec=900
		# The emulator restarts as soon as Linux switches on the watchdog
		watchdog_disarm=0 systemd.watchdog_device=/dev/no-watchdog
		# Would take hours, because the emulator erases the SD card in tiny steps
		systemd.mask=fstrim.service
	)
	qemu=(qemu-system-aarch64 -M "$machine" -m 1G -display none -no-reboot
		-kernel "$boot/$kernel" -initrd "$boot/$initramfs" -dtb "$boot/pi.dtb" -append "${options[*]}"
		-drive "file=$card,if=none,id=card,format=raw,cache=unsafe" -device "usb-storage,drive=card"
		-device usb-kbd -device "usb-net,netdev=net")
}

for number in 1 2; do
	prepare # Again for the second start, because the first one changes cmdline.txt
	python3 "$here/drive.py" "$number" "$size" "$work" "$results" "${qemu[@]}"
done
echo "The image works. It started twice, and you can log in."
