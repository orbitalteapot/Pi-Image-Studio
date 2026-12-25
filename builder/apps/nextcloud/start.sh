#!/bin/sh
# Runs in the container each time before Nextcloud starts
set -e
[ -f /setup/password.hash ] || exit 0
# shellcheck disable=SC2016
sql() { php -r '
	$database = new PDO("mysql:host=" . getenv("MYSQL_HOST"), "nextcloud", getenv("MYSQL_PASSWORD"));
	$database->prepare($argv[1])->execute(array_slice($argv, 2));' "$@"; }

# The installation was cut short, for example because the power went out. Start again.
if ! php occ status | grep -q 'installed: true'; then
	sql 'DROP DATABASE IF EXISTS nextcloud'
	sql 'CREATE DATABASE nextcloud'
	rm -f version.php config/config.php
	exit 1
fi

# The password of the Pi itself, instead of the temporary one
sql 'UPDATE nextcloud.oc_users SET password = ? WHERE uid = ?' "1|$(cat /setup/password.hash)" "$NEXTCLOUD_ADMIN_USER"

# These aren't in Nextcloud itself. You can also add them later, under Apps
for app in calendar contacts; do php occ app:install $app || true; done

# The Pi's shared folder
if ! php occ files_external:list | grep -q /shared; then
	php occ app:enable files_external
	php occ files_external:create Shared local null::null --config datadir=/shared
fi
rm /setup/password.hash
