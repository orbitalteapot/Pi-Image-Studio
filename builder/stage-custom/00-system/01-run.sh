#!/bin/bash -e
# Hardware options in config.txt and cmdline.txt. The firmware picks the right version
# of an overlay for each model.
source ../functions.sh

if [ "${ENABLE_I2C}" = 1 ]; then
	add_to_config "dtparam=i2c_arm=on"
	echo i2c-dev > "${ROOTFS_DIR}/etc/modules-load.d/i2c.conf"
fi
[ "${ENABLE_SPI}" != 1 ] || add_to_config "dtparam=spi=on"
[ "${ENABLE_1WIRE}" != 1 ] || add_to_config "dtoverlay=w1-gpio,gpiopin=4"

case "${SERIAL_PORT}" in
	device)
		sed -i 's/console=serial0,[0-9]* *//' "${CMDLINE_TXT}"
		add_to_config "enable_uart=1" "[pi5]" "dtparam=uart0=on" "[all]"
		;;
	console)
		# pi-gen's cmdline.txt already has console=serial0
		add_to_config "enable_uart=1" "[pi5]" "dtparam=uart0_console" "[all]"
		;;
esac

# In thousandths of a degree. 10# because 014 would mean 12
[ -z "${FAN_PIN}" ] || add_to_config "dtoverlay=gpio-fan,gpiopin=$((10#${FAN_PIN})),temp=60000"

if [ "${DISABLE_BLUETOOTH}" = 1 ]; then
	add_to_config "dtoverlay=disable-bt"
	on_chroot <<- EOF
		systemctl disable bluetooth
	EOF
fi
[ "${DISABLE_WIFI}" != 1 ] || add_to_config "dtoverlay=disable-wifi"

if [ "${DISABLE_LEDS}" = 1 ]; then
	# The lights on the network socket have a different "off" on each model
	add_to_config "dtparam=act_led_trigger=none" "dtparam=pwr_led_trigger=none" \
		"[pi3+]" "dtparam=eth_led0=14,eth_led1=14" \
		"[pi4]" "dtparam=eth_led0=4,eth_led1=4" \
		"[pi5]" "dtparam=eth_led0=4,eth_led1=4" "[all]"
fi

[ "${PCIE_GEN3}" != 1 ] || add_to_config "[pi5]" "dtparam=pciex1_gen=3" "[all]"
[ "${USB_FULL_POWER}" != 1 ] || add_to_config "[pi5]" "usb_max_current_enable=1" "[all]"

# The picture is turned clockwise. The desktop and the kiosk do that themselves (02-features).
case "${SCREEN_ROTATION}" in
	90) CONSOLE=1 SIDE=right_side_up ;;
	180) CONSOLE=2 SIDE= ;;
	270) CONSOLE=3 SIDE=left_side_up ;;
	*) exit 0 ;;
esac
add_to_cmdline "fbcon=rotate:${CONSOLE}" # Text
# Not for upside down: the boot animation is made upside down already (plymouth.py), and the
# kernel would turn everything else a second time.
[ -n "${SIDE}" ] || exit 0
for SCREEN in HDMI-A-1 HDMI-A-2 DSI-1 DSI-2; do
	add_to_cmdline "video=${SCREEN}:panel_orientation=${SIDE}" # Boot animation
done
