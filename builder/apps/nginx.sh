# The website can be changed without sudo, in the folder "website"
cat > /var/www/html/index.html << EOF
<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<title>$TARGET_HOSTNAME</title>
<style>
	body { display: grid; place-content: center; min-height: 90vh; margin: 0; padding: 1em; text-align: center; font: 1.1em/1.6 system-ui, sans-serif; color: #eee; background: #12141c }
	h1 { margin: 0; font-size: 3em; color: $SPLASH_COLOR }
	code { padding: .2em .4em; border-radius: .3em; background: #fff2 }
</style>
<h1>It works</h1>
<p>This page comes from your Raspberry Pi.<br>Change it: <code>nano ~/website/index.html</code></p>
EOF
rm -f /var/www/html/index.nginx-debian.html
chown -R "$FIRST_USER_NAME:www-data" /var/www/html
ln -sfn /var/www/html "/home/$FIRST_USER_NAME/website"
