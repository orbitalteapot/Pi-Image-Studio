# The same username and password as the Pi itself. Users you added yourself stay.
(umask 077 && python3 - "$FIRST_USER_NAME" "$PASSWORD_FILE" /etc/mosquitto/passwd > /etc/mosquitto/passwd.new) << 'EOF'
# The format that mosquitto_passwd makes. That program wants the password on its command line.
import base64, hashlib, os, sys
user, file, users = sys.argv[1:]
if os.path.exists(users):
    print(end="".join(line for line in open(users) if not line.startswith(f"{user}:")))
password = open(file, "rb").read().removesuffix(b"\n")
salt = os.urandom(12)
key = hashlib.pbkdf2_hmac("sha512", password, salt, 101)
print(f"{user}:$7$101${base64.b64encode(salt).decode()}${base64.b64encode(key).decode()}")
EOF
chown mosquitto: /etc/mosquitto/passwd.new
mv /etc/mosquitto/passwd.new /etc/mosquitto/passwd
