"""The link "Report this": useful, and without anything private. Issues are public."""

import json
import re
import time
import unittest
from urllib.parse import parse_qs, quote, urlsplit

from support import ROOT, ProjectTest, settings, values
from test_ssh_keys import ED25519, RSA

from piimage import VERSION, report
from piimage.rules import wifi_name

COMMIT = "ac7da68984dee90bee0e581a3dd2af067ec824bd"
PRIVATE = {
    "TARGET_HOSTNAME": "attic-box", "FIRST_USER_NAME": "marlene", "FIRST_USER_PASS": "Tr0ub4dor &3'\"$x", "WPA_ESSID": "Hotel Åse 🍓", "WPA_PASSWORD": 'blue "sky" 12\\x',
    "STATIC_IP": "10.11.12.13/24", "STATIC_GATEWAY": "10.11.12.1", "STATIC_DNS": "10.11.12.2 9.9.9.9", "HOTSPOT_NAME": "Caravan", "HOTSPOT_PASSWORD": "secret-caravan",
    "PUBKEY_SSH_FIRST_USER": f"{ED25519.replace('kari@laptop', 'marlene@bluebook')}, {RSA}", "CONNECT_KEY": "rpuak_AbC-123_x", "KIOSK_URL": "https://dash.example.org/family/board?key=5f",
    "APT_PROXY": "http://cachebox:3142", "KERNEL_SOURCE": "https://github.com/marlene-h/pi-linux", "KERNEL_VERSION": "marlene-test", "IMG_NAME": "for-grandma", "WELCOME_TEXT": "Hansen family",
    "SPLASH_TEXT": "Hansen's Pi", "TIMEZONE_DEFAULT": "Europe/Oslo",
}

# What real programs said when they couldn't reach a server, or could
ABOUT_SERVERS = """
--2026-12-28 03:27:14--  https://{}:8443/x.deb
Resolving {} ({})... failed: Temporary failure in name resolution.
wget: unable to resolve host address '{}'
wget: unable to resolve host address ‘{}’
Connecting to {} ({})|127.0.0.1|:80... failed: Connection refused.
curl: (6) Could not resolve host: {}
curl: (7) Failed to connect to {} port 80 after 0 ms: Could not connect to server
* Connected to {} (127.0.0.1) port 443 (#0)
ssh: Could not resolve hostname {}: Name or service not known
ssh: connect to host {} port 22: Connection refused
Connection closed by {} port 22
The authenticity of host '{} (127.0.0.1)' can't be established.
Warning: Permanently added '{}' (ED25519) to the list of known hosts.
Connection to {} closed by remote host.
rsync: getaddrinfo: {} 873: Temporary failure in name resolution
rsync: [Receiver] failed to connect to {} (127.0.0.1): Connection refused (111)
rsync: link_stat "{}:/photos" failed
ping: {}: Name or service not known
ping: bad address '{}'
nc: getaddrinfo for host "{}" port 80: Temporary failure in name resolution
nc: connect to {} (127.0.0.1) port 80 (tcp) failed: Connection refused
fatal: unable to look up {} (port 9418) (Temporary failure in name resolution)
fatal: unable to access 'https://{}/x.git/': Could not resolve host: {}
  Could not connect to {}:3142 (127.0.0.1). - connect (111: Connection refused)
  Temporary failure resolving '{}'
socket.create_connection(('{}', 80))
urllib3.exceptions.MaxRetryError: HTTPSConnectionPool(host='{}', port=443): Max retries exceeded with url: /hansen (Caused by NameResolutionError("Failed to resolve '{}' ([Errno -3])"))
WARNING: The repository located at {} is not trusted, host: {}
npm error network request to http://{}/foo failed, reason: getaddrinfo ENOTFOUND {}
Error response from daemon: Get "https://{}/v2/": dial tcp: lookup {} on 127.0.0.1:53: no such host
mount error: could not resolve address for {}: Unknown error
mount.cifs //{}/photos /mnt
mount.nfs {}:/photos /mnt
proxy {}:8080
curl: (5) Could not resolve proxy: {}
PING {} (127.0.0.1) 56(84) bytes of data.
--- {} ping statistics ---
traceroute to {} (127.0.0.1), 30 hops max, 60 byte packets
ERROR: The certificate of ‘{}’ is not trusted.
The certificate's owner does not match hostname ‘{}’
errorCode=19 CUID#7 - Name resolution for {} failed:No address returned
getaddrinfo({}): Temporary failure in name resolution
Could not connect to Redis at {}:6379: Connection refused
psql: error: could not translate host name "{}" to address: Temporary failure in name resolution
psql: error: connection to server at "{}" (127.0.0.1), port 5432 failed: Connection refused
ERROR 2002 (HY000): Can't connect to server on '{}' (115)
dial tcp {}:8080: connect: connection refused
""".strip().splitlines()

# From logs of real builds
OF_BUILDS = """
[14:29:18] Begin /pi-gen/arm64/export-image/05-finalise/01-run.sh
Get:12 http://deb.debian.org/debian trixie/main arm64 libssl3t64 arm64 3.5.4-1~deb13u1 [1,234 kB]
Setting up openssh-server (1:10.0p1-7+deb13u4) ...
Unpacking zlib1g:arm64 (1:1.3.dfsg+really1.3.1-1+deb13u1) ...
Preparing to unpack .../7-raspberrypi-archive-keyring_2025.1+rpt1_all.deb ...
Setting up raspberrypi-archive-keyring (2025.1+rpt1) ...
Setting up rpi-keyboard-config (1.0) ...
Unpacking python3.13-minimal (3.13.5-2) over (3.13.5-1) ...
update-initramfs: Generating /boot/initrd.img-6.18.65+rpt-rpi-2712
Removed '/etc/systemd/system/timers.target.wants/apt-listchanges.timer'.
Created symlink '/etc/systemd/system/multi-user.target.wants/smbd.service' -> '/usr/lib/systemd/system/smbd.service'.
/usr/share/hplip/base/device.py:49: SyntaxWarning: invalid escape sequence '\\d'
  File "/usr/lib/python3.13/urllib/request.py", line 1319, in do_open
urllib.error.URLError: <urlopen error [Errno 111] Connection refused>
subprocess.CalledProcessError: Command '['apt-get', 'install']' returned non-zero exit status 100.
socket.gaierror: [Errno -3] Temporary failure in name resolution
ERROR: Failed building wheel for foo-1.2.3.tar.gz
setup.sh: line 3: nginks: command not found
/pi-image-build/setup.sh: line 12: cd: /opt/thing: No such file or directory
/usr/bin/ld: cannot find libfoo.so: No such file or directory
make[3]: *** [../scripts/Makefile.build:287: drivers/scsi/scsi_error.o] Error 1
fs/btrfs/super.c:123:45: error: 'foo' undeclared (first use in this function)
hello.c:12, from other.c:4:
error: patch failed: Makefile:12
my-hat.dts:12.3-14: ERROR (syntax error): at Makefile:12: not finished
  GEN     modules.builtin
aarch64-linux-gnu-ld:./arch/arm64/kernel/vmlinux.lds:33: syntax error
Started at 2026-12-28T03:27:14
  INSTALL debian/linux-image-6.18.70-studio-rpi-v8/lib/modules/6.18.70-studio-rpi-v8/kernel/drivers/md/dm-mirror.ko.xz
dtc: /boot/firmware/overlays/vc4-kms-v3d.dtbo and /boot/firmware/config.txt
Failed to connect to bus: No medium found
Cloning into 'https://github.com/RPi-Distro/pi-gen.git'
Permission denied: customize/packages.txt, compose.yaml, README.md and package.json
""".strip().splitlines()


class Cleaning(unittest.TestCase):
    def clean(self, text: str, setup: str = "Grandma's kitchen", **changed: str) -> str:
        return report.cleaner(values(**{**PRIVATE, **changed}), setup)(text)

    def test_what_you_typed_is_removed_however_it_is_written(self):
        """Every setting with a text, also one that is made later."""
        for name in settings.SETTINGS:
            if settings.SETTINGS[name].kind not in ("text", "secret") or name in report.HARMLESS:
                continue
            value = PRIVATE.get(name) or self.fail(f"Is {name} private? Add it to PRIVATE here, or to HARMLESS in report.py")
            for form in {value, value.upper(), json.dumps(value)[1:-1], quote(value, safe=""), wifi_name(value), value.encode().hex(), re.sub(r"(\W)", r"\\\1", value, flags=re.ASCII)}:
                found = self.clean(f"before x{form}x after")
                self.assertRegex(found, r"^before x?\[removed\]", name)
                self.assertNotIn(form.lower(), found.lower(), name)
        self.assertEqual(self.clean("In Grandma's Kitchen now"), "In [removed] now")

    def test_parts(self):
        for text in ("ssh marlene@somewhere", "marlene@bluebook", "bluebook", "Could not resolve 'cachebox'", "Unable to connect to cachebox:3142", "dash.example.org", "GET /family/board",
                     "/home/marlene/.ssh", "WORK\\marlene", "remote: marlene-h", "ATTIC-BOX.local"):
            self.assertIn("[removed]", self.clean(text), text)
            self.assertNotRegex(self.clean(text), "(?i)marlene|bluebook|cachebox|example|family|attic", text)

    def test_lines_for_config_txt(self):
        self.assertEqual(self.clean("hook: dtparam=secretpin=7 missing", EXTRA_CONFIG="dtoverlay=imx219; dtparam=secretpin=7"), "hook: [removed] missing")

    def test_short_values(self):
        found = self.clean("a pi@host chown pi:pi /home/pi apt packages a", FIRST_USER_NAME="pi", FIRST_USER_PASS="a")
        self.assertEqual(found, "[removed] [removed] chown [removed]:[removed] /home/[removed] apt packages [removed]")

    def test_what_nobody_typed_in_the_settings(self):
        """Your own scripts can print anything."""
        for text, leaked in (
            ("connect to 192.168.4.17 port 22", "192.168"), ("from 10.0.0.5: refused", "10.0"), ("192.168.1.5_nas", "192"), ("inet6 fe80::ba27:ebff:fe12:3456/64", "ba27"), ("[2001:db8::7]:80", "db8"),
            ("lladdr b8:27:eb:12:34:56", "eb:12"), ("mail to someone@mail.example.com", "someone"), ("root@buildbox", "buildbox"), ("ping nas.local", "nas"), ("server.home.arpa", "server"),
            ("https://user:pw@github.com/x.git", "pw"), ("curl http://nas:8080/x?y=1", "nas"), ("curl: (6) Could not resolve host: files.hansen.no", "hansen"), ("Could not resolve 'files.hansen.no'", "hansen"),
            ("db_password = correct horse", "horse"), ('{"token": "abc"}', "abc"), ("mysql --password hunter2 -u x", "hunter2"), ("db-password hunter2", "hunter2"), ("WPA_PSK=abc def", "abc"), ("PASSWORD: x y", "x y"),
            ("kari:$6$saltsalt$hashhash.x/y:19000", "hashhash"), ("kari:$y$j9T$abc$def", "j9T"), (ED25519, "AAAA"), (RSA[:60], "AAAA"), ("rpoak_x1", "x1"), ("ghp_" + "a1B2" * 10, "a1B2"),
            ("-----BEGIN OPENSSH PRIVATE KEY-----", "OPENSSH"), ("/Users/ola/pi", "ola"), (r"C:\Users\Ola\pi", "Ola"), ("customize/files/home/ola is", "ola"),
        ):
            found = report.cleaner(values(FIRST_USER_NAME="somebody"))(text)
            self.assertIn("[removed]", found, text)
            self.assertNotIn(leaked, found, text)

    def test_names_of_servers(self):
        clean = report.cleaner(values(FIRST_USER_NAME="somebody"))
        for server in ("files.hansen-family.no", "hansen.sh", "git.hansen.py", "HANSEN.INFO", "hansen.local", "blåbær.hansen.no", "hansen.xn--p1ai", "hansen", "hansen-nas2", "3hansen"):
            for line in ABOUT_SERVERS:
                if "located at" in line and "." not in server:
                    continue  # Nothing says that this word is a server
                self.assertNotIn("hansen", clean(line.replace("{}", server)).lower(), line)
        for line in ("certificate is valid for *.hansen.no", "no_proxy=.hansen.no", "backup of files.hansen.no done", "/etc/nginx/sites-enabled/files.hansen.no", "from hansen.sh", "/etc/letsencrypt/live/hansen.sh/fullchain.pem", "nas_1.hansen.no."):
            self.assertNotIn("hansen", clean(line), line)
        self.assertEqual(clean("wget: unable to resolve host address 'files.hansen.no'"), "wget: unable to resolve host address '[removed]'")

    def test_the_log_of_a_build_stays(self):
        clean = report.cleaner(values(FIRST_USER_NAME="somebody"), "My Pi")
        for line in OF_BUILDS:
            self.assertEqual(clean(line), line)

    def test_a_very_long_line(self):
        chosen, started = values(), time.monotonic()
        found = report.link({}, "x", ["x" * 50_000], report.cleaner(chosen), 4000)
        self.assertIn("x" * report.LONGEST_LINE, found)
        self.assertLess(time.monotonic() - started, 10)

    def test_what_helps_stays(self):
        for line in (
            f"pi-gen {COMMIT}", "[13:20:52] Begin /pi-gen/arm64/stage2/01-sys-tweaks", "E: Unable to locate package vmi", "Err:1 http://deb.debian.org/debian trixie InRelease",
            "  Could not resolve 'archive.raspberrypi.com'", "Failed to start getty@tty1.service", "dpkg: error processing package linux-image-6.18.34+rpt-rpi-v8 (--configure):",
            "Setting up raspberrypi-sys-mods (1:20260101) ...", "/usr/bin/install: cannot stat '/work/build/stage2/rootfs/usr/local/bin/x'", "Reading state information...", "tar: write error: No space left on device",
        ):
            self.assertEqual(report.cleaner(values(FIRST_USER_NAME="somebody"), "My Pi")(line), line)


class Link(ProjectTest):
    def fields(self, lines: list[str], message: str = "It stopped.", only: str = "", longest: int = 4000, **changed: str) -> dict[str, str]:
        chosen = values(**{**PRIVATE, **changed})
        self.link = report.link(report.facts(chosen, self.project, COMMIT, only), message, lines, report.cleaner(chosen, "Grandma"), longest)
        self.assertLessEqual(len(self.link), longest)
        self.assertEqual(self.link.partition("?")[0], "https://github.com/orbitalteapot/Pi-Image-Studio/issues/new")
        return {name: value for name, (value,) in parse_qs(urlsplit(self.link).query, keep_blank_values=True, strict_parsing=True).items()}

    def test_facts(self):
        found = self.fields(["one", "two for marlene"], "marlene can't\nlog in")
        self.assertEqual({name: found[name] for name in ("title", "message", "log", "version", "model", "pigen", "kernel")}, {
            "title": "[removed] can't log in", "message": "[removed] can't log in", "log": "one\ntwo for [removed]", "version": VERSION, "model": "Pi 3, 4, 5, Zero 2 W", "pigen": COMMIT, "kernel": "Raspberry Pi's own"})
        self.assertRegex(found["system"], r"^Lite, newest \(tested with ")
        self.assertEqual(self.fields([], only="kernel")["system"], "Only the kernel")
        self.assertEqual(self.fields([], KERNEL="custom")["kernel"], "Built from another source")
        self.assertEqual(self.fields([], KERNEL="custom", KERNEL_SOURCE=settings.KERNEL_SOURCE)["kernel"], "Built from Raspberry Pi's source, another version")
        self.assertEqual(self.fields([], KERNEL="custom", KERNEL_SOURCE=settings.KERNEL_SOURCE, KERNEL_VERSION="rpi-6.18.y")["kernel"], "Built from Raspberry Pi's source, rpi-6.18.y")

    def test_nothing_private_in_the_whole_link(self):
        everything = [f"{name}={value}" for name, value in PRIVATE.items()] + [value for value in PRIVATE.values()] + ["Grandma was here"]
        found = json.dumps(self.fields(everything, " ".join(PRIVATE.values()), longest=100_000), ensure_ascii=False).lower()
        for value in (*PRIVATE.values(), "Grandma", "marlene", "bluebook", "cachebox", "10.11.12", "hansen", "caravan", "AAAA"):
            self.assertNotIn(value.lower(), found)

    def test_keeps_the_last_lines_when_there_are_too_many(self):
        for longest in (2000, 4000):
            log = self.fields([f"line {number} " + "é" * 20 for number in range(200)], longest=longest)["log"].splitlines()
            self.assertGreater(len(log), 5)
            self.assertTrue(log[-1].startswith("line 199 "))
        self.assertEqual(len(self.fields(["x " * 5000])["log"]), report.LONGEST_LINE)

    def test_the_form_has_these_fields(self):
        form = (ROOT / ".github/ISSUE_TEMPLATE" / report.FORM).read_text()
        filled = self.fields(["x"]).keys() - {"template", "title"}
        self.assertLessEqual(filled, set(re.findall(r"^    id: (\w+)$", form, re.MULTILINE)))

    def test_the_app_has_the_same_version(self):
        self.assertEqual(json.loads((ROOT / "desktop/package.json").read_text())["version"], VERSION)


if __name__ == "__main__":
    unittest.main()
