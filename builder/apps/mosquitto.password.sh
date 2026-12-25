# The same username and password as the Pi itself.
python3 - "$FIRST_USER_NAME" "$PASSWORD_FILE" > /etc/mosquitto/passwd << 'EOF'
# The format that mosquitto_passwd makes. That program wants the password on its command line.
import base64, hashlib, os, sys
user, file = sys.argv[1:]
password = open(file, "rb").read().removesuffix(b"\n")
salt = os.urandom(12)
key = hashlib.pbkdf2_hmac("sha512", password, salt, 101)
print(f"{user}:$7$101${base64.b64encode(salt).decode()}${base64.b64encode(key).decode()}")
EOF
chown mosquitto: /etc/mosquitto/passwd
chmod 600 /etc/mosquitto/passwd
