#!/bin/sh
# Runs in the container each time before Nextcloud starts
set -e
installed() { grep -qs "'installed' => true" config/config.php; } # Asking Nextcloud itself needs the database, which may still be starting

# The Pi has another name now. When this fails, the database isn't ready, and Docker tries again.
if installed && ! grep -qF "'$PI_NAME.*'" config/config.php; then
	php occ config:system:set trusted_domains 1 --value="$PI_NAME"
	php occ config:system:set trusted_domains 2 --value="$PI_NAME.*"
fi

[ -f /setup/password.hash ] || exit 0
# shellcheck disable=SC2016
sql() { php -r '
	$database = new PDO("mysql:host=" . getenv("MYSQL_HOST"), "nextcloud", getenv("MYSQL_PASSWORD"));
	$database->prepare($argv[1])->execute(array_slice($argv, 2));' "$@"; }

# The installation was cut short, for example because the power went out. Start again.
if ! installed; then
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
