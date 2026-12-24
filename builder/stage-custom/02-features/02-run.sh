#!/bin/bash -e
# How the desktop looks.
source ../functions.sh

[ "${HAS_DESKTOP}" != 1 ] || run_in_image files/desktop.sh
