"""The link "Report this": useful, and without anything private. Issues are public."""

import json
import re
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
                     "/home/marlene/.ssh", "remote: marlene-h", "ATTIC-BOX.local"):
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
            ("db_password = correct horse", "horse"), ('{"token": "abc"}', "abc"), ("mysql --password hunter2 -u x", "hunter2"), ("WPA_PSK=abc def", "abc"), ("PASSWORD: x y", "x y"),
            ("kari:$6$saltsalt$hashhash.x/y:19000", "hashhash"), ("kari:$y$j9T$abc$def", "j9T"), (ED25519, "AAAA"), (RSA[:60], "AAAA"), ("rpoak_x1", "x1"), ("ghp_" + "a1B2" * 10, "a1B2"),
            ("-----BEGIN OPENSSH PRIVATE KEY-----", "OPENSSH"), ("/Users/ola/pi", "ola"), (r"C:\Users\Ola\pi", "Ola"), ("customize/files/home/ola is", "ola"),
        ):
            found = report.cleaner(values(FIRST_USER_NAME="somebody"))(text)
            self.assertIn("[removed]", found, text)
            self.assertNotIn(leaked, found, text)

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
