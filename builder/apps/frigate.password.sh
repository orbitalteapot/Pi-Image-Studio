# The same username and password as the Pi itself. Frigate only makes a user of its own when
# there is none, and adds the rest of this database when it first starts.
folder=/opt/compose/frigate/data/config
mkdir -p $folder
(umask 077 && python3 - "$FIRST_USER_NAME" "$PASSWORD_FILE" $folder/frigate.db) << 'EOF'
import base64, hashlib, secrets, sqlite3, sys
user, file, database = sys.argv[1:]
password = open(file, "rb").read().removesuffix(b"\n")
salt = secrets.token_hex(16)
key = hashlib.pbkdf2_hmac("sha256", password, salt.encode(), 600000)
password_hash = f"pbkdf2_sha256$600000${salt}${base64.b64encode(key).decode()}"
with sqlite3.connect(database) as db:
    db.execute('CREATE TABLE IF NOT EXISTS "user" ("username" VARCHAR(30) NOT NULL PRIMARY KEY, "password_hash" VARCHAR(120) NOT NULL)')
    if not db.execute('UPDATE "user" SET password_hash = ? WHERE username = ?', (password_hash, user)).rowcount:
        db.execute('INSERT INTO "user" (username, password_hash) VALUES (?, ?)', (user, password_hash))
EOF
