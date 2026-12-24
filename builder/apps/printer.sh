# Share printers with the home network, and let the user manage them in the browser
usermod -aG lpadmin "$FIRST_USER_NAME"
sed -i 's/^Listen localhost:631/Port 631/; s/^Browsing No/Browsing On/; s/^WebInterface No/WebInterface Yes/
	s#^<Location />#&\n  Allow @LOCAL#; s#^<Location /admin>#&\n  Allow @LOCAL#' /etc/cups/cupsd.conf
grep -q '^Port 631' /etc/cups/cupsd.conf
cupsd -t
