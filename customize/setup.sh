#!/bin/bash
# Commands to run inside your image while it is being built. They run as root,
# after your packages are installed and your files are copied. $FIRST_USER_NAME
# is your username. The build stops if a command fails.
#
# The Pi isn't running yet, so use "systemctl enable" (start at boot), not
# "systemctl start". Some examples; remove the # to use them:

# Turn on I2C
# raspi-config nonint do_i2c 0

# Add a line to the Pi's config.txt
# echo "dtoverlay=disable-bt" >> /boot/firmware/config.txt

# Start your own service at boot (put it in customize/files/etc/systemd/system/)
# systemctl enable my-app.service
