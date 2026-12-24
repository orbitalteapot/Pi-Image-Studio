#!/bin/bash
# Commands to run once on the Pi itself, the first time it starts and has internet.
# They run as root. $FIRST_USER_NAME is your username. If the script ends with an error,
# it is tried again later. To see what it did:
#   journalctl -u pi-image-first-boot
#
# Use this for things that need a running Pi. Everything else is better in setup.sh,
# because then it's done before you start the Pi. Remove the # to use the example:

# Get your project. This needs git: write it in customize/packages.txt too
# git clone https://github.com/you/project "/home/$FIRST_USER_NAME/project"
# chown -R "$FIRST_USER_NAME:" "/home/$FIRST_USER_NAME/project"
