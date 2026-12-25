# The password of the Pi itself, for the first start of wg-easy. Then start.sh removes it.
# wg-easy refuses less than 12 characters, so a shorter password is used twice (or more).
folder=/opt/compose/wireguard/data
(umask 077 && python3 - "$PASSWORD_FILE" > $folder/password) << 'EOF'
import sys
password = open(sys.argv[1], encoding="utf-8", newline="").read().removesuffix("\n")
print(password * max(1, -(-12 // len(password))))
EOF
