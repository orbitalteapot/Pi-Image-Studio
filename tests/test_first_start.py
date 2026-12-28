"""The program that sets up an image for other people, with their pi-setup.txt. Runs it against an empty folder instead of a Pi."""

import contextlib
import importlib.util
import io
import json
import re
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from support import ROOT, ProjectTest, settings, values

from piimage import first_start, prepare
from piimage.first_start import FIELDS, attempt, check, decode, form, main, message, parse, tidy

HARD = "  \"æ € 😀 = # : $(x) `y` \\ '"  # A password with everything in it


def read(text: str) -> tuple[dict, list[str]]:
    answers, problems = parse(text)
    tidy(answers)
    return answers, problems


class Form(unittest.TestCase):
    def test_empty_form(self):
        text = decode(form(values()))
        self.assertEqual(parse(text), ({"country": "GB", "name": "raspberrypi"}, []))
        for name in FIELDS:
            self.assertRegex(text, rf"(?m)^{name} =")
        self.assertIn("username kari", text)
        self.assertEqual(text.count("\n"), text.count("\r\n"))
        self.assertEqual(parse(decode(form(values(), done=True))), ({}, []))
        self.assertNotIn("wifi", decode(form(values(DISABLE_WIFI="1"))))

    def test_encodings(self):
        text = "password = blåbær €\r\nwifi name = Hjemme 😀\r\n"
        for encoding in ("utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be"):
            self.assertEqual(parse(decode(text.encode(encoding))), ({"password": "blåbær €", "wifi name": "Hjemme 😀"}, []), encoding)
        with self.assertRaises(UnicodeDecodeError):
            decode(text.replace("€😀", "").encode("cp1252", "replace"))

    def test_line_endings(self):
        for end in ("\n", "\r\n", "\r"):
            self.assertEqual(parse(f"# Hi{end}password=a{end}{end}name=b"), ({"password": "a", "name": "b"}, []))

    def test_spaces_quotes_and_names(self):
        for line in ("password=secret", "  password   =   secret  ", "Password: secret", 'PASSWORD = "secret"', "password = 'secret'", "password = “secret”"):
            self.assertEqual(parse(line), ({"password": "secret"}, []), line)
        self.assertEqual(parse("Wi-Fi name = Home\nwifi_password = 12345678\nTimeZone = UTC")[0],
                         {"wifi name": "Home", "wifi password": "12345678", "time zone": "UTC"})

    def test_any_character(self):
        self.assertEqual(parse(f"password = {HARD}")[0], {"password": HARD.strip()})
        self.assertEqual(parse('password = "  spaces  "')[0], {"password": "  spaces  "})
        self.assertEqual(parse('password = a"b')[0], {"password": 'a"b'})
        self.assertEqual(parse('password = "')[0], {"password": '"'})

    def test_last_one_that_is_filled_in(self):
        self.assertEqual(parse("password = one\npassword = two\npassword =")[0], {"password": "two"})

    def test_unclear_lines(self):
        for line in ("my-secret-password", "pasword = my-secret", "= my-secret"):
            answers, (problem,) = parse(f"# Hi\n{line}")
            self.assertEqual(answers, {})
            self.assertIn("Line 2 ", problem)
            self.assertNotIn("secret", problem)

    def test_names_instead_of_codes(self):
        self.assertEqual(read("country = norway\ntime zone = europe/oslo\nkeyboard = NO")[0], {"country": "NO", "time zone": "Europe/Oslo", "keyboard": "no"})
        self.assertEqual(read("country = uk\ntime zone = America/New York\nkeyboard = UK")[0], {"country": "GB", "time zone": "America/New_York", "keyboard": "gb"})

    def test_checks(self):
        self.assertEqual(check({"password": "x"}, first=True), [])
        self.assertEqual(check({}, first=False), [])
        for answers, word in (({}, "password is missing"), ({"password": "x" * 255}, "too long"), ({"name": "my pi"}, "The name can only"), ({"country": "XX"}, "country"),
                              ({"wifi password": "12345678"}, "Wi-Fi name is missing"), ({"wifi name": "a", "wifi password": "short"}, "8 to 63"),
                              ({"time zone": "Mars"}, "time zone"), ({"keyboard": "zz"}, "keyboard"), ({"name": "a\x0bb"}, "character")):
            problems = check({"password": "x"} | answers if answers else {}, first=True)
            self.assertEqual(len(problems), 1, answers)
            self.assertIn(word, problems[0])

    def test_message(self):
        self.assertIn("Welcome", message(check({}, first=True))[0])
        wrong = " ".join(message(["The country is wrong."]))
        self.assertIn("The country is wrong.", wrong)
        self.assertIn("pi-setup.txt", wrong)


class OnThePi(ProjectTest):
    """With the image's files in a folder, and the programs that change the Pi replaced."""

    def setUp(self) -> None:
        super().setUp()
        self.values = values(SHARE_IMAGE="1", FIRST_USER_PASS="", APPS="samba portainer", WPA_ESSID="Maker", SPLASH="none")
        prepare.prepare(self.values, self.project, self.temporary / "prepared")
        self.pi = self.temporary / "prepared/rootfs"
        self.form, self.problem = self.pi / first_start.FORM, self.pi / first_start.PROBLEM
        for name, text in {"etc/hosts": "127.0.0.1\tlocalhost\n127.0.1.1\t\traspberrypi\n", "etc/hostname": "raspberrypi\n", "etc/timezone": "Europe/London\n",
                           "etc/default/keyboard": 'XKBLAYOUT="gb"\n', "boot/firmware/cmdline.txt": "quiet cfg80211.ieee80211_regdom=GB\n",
                           "var/www/html/index.html": "<title>raspberrypi</title>\n", "opt/compose/x/.env": "PI_NAME=raspberrypi\nTIMEZONE=Europe/London\n"}.items():
            (self.pi / name).parent.mkdir(parents=True, exist_ok=True)
            (self.pi / name).write_text(text)
        self.ran, self.passwords, self.fails = [], [], ""
        for name, new in {"ROOT": self.pi, "SECRET": self.temporary / "secret", "run": self.run_program, "hold": mock.Mock()}.items():
            patch = mock.patch.object(first_start, name, new)
            patch.start()
            self.addCleanup(patch.stop)
        for target in ("socket.sethostname", "os.sync", "builtins.print", "traceback.print_exc"):
            patch = mock.patch(target)
            patch.start()
            self.addCleanup(patch.stop)

    def run_program(self, *command, check=True, **options) -> None:
        self.ran.append(" ".join(str(part).rpartition("/")[2] for part in command))
        if "PASSWORD_FILE" in options.get("env", {}):
            self.passwords.append(Path(options["env"]["PASSWORD_FILE"]).read_text())
        if "input" in options:
            self.passwords.append(options["input"])
        if self.fails and self.fails in self.ran[-1]:
            raise subprocess.CalledProcessError(1, command, output="It broke")

    def start(self, text: str | None = None) -> str:
        """Fills in the form, starts the Pi, and returns what is wrong"""
        if text is not None:
            self.form.write_text(text)
        self.ran.clear()
        self.passwords.clear()
        main()
        return self.problem.read_text("utf-8-sig") if self.problem.exists() else ""

    def is_waiting(self) -> bool:
        return first_start.hold.called

    def test_nothing_of_the_maker_is_in_the_image(self):
        everything = b"".join(path.read_bytes() for path in self.pi.parent.rglob("*") if path.is_file())
        self.assertNotIn(b"Maker", everything)
        self.assertEqual((self.pi.parent / "password.hash").read_text(), "!\n")
        self.assertFalse((self.pi.parent / "password").exists())

    def test_waits_for_a_password(self):
        self.assertIn("password is missing", self.start())
        self.assertTrue(self.is_waiting())
        self.assertEqual(self.ran, [])

    def test_everything(self):
        self.assertEqual(self.start(f"password = {HARD}\nwifi name = Å;=\nwifi password = a b\\c;12\ncountry = NO\nname = stue\n"), "")
        self.assertFalse(self.is_waiting())
        self.assertEqual((self.pi / "etc/hostname").read_text(), "stue\n")
        self.assertEqual((self.pi / "etc/hosts").read_text(), "127.0.0.1\tlocalhost\n127.0.1.1\t\tstue\n")
        self.assertEqual((self.pi / "var/www/html/index.html").read_text(), "<title>stue</title>\n")
        self.assertEqual((self.pi / "opt/compose/x/.env").read_text(), "PI_NAME=stue\nTIMEZONE=Europe/Oslo\n")
        self.assertEqual(str((self.pi / "etc/localtime").readlink()), "/usr/share/zoneinfo/Europe/Oslo")
        self.assertIn("raspi-config nonint do_configure_keyboard no", self.ran)
        self.assertEqual((self.pi / "boot/firmware/cmdline.txt").read_text(), "quiet cfg80211.ieee80211_regdom=NO\n")
        self.assertIn("iw reg set NO", self.ran)
        self.assertIn("rfkill unblock wifi", self.ran)
        self.assertEqual([line for line in self.ran if "password.sh" in line], ["bash -e portainer.password.sh", "bash -e samba.password.sh"])
        self.assertEqual(self.passwords, [HARD.strip() + "\n"] * 2 + [f"kari:{HARD.strip()}\n"])
        self.assertFalse(first_start.SECRET.exists())
        self.assertNotIn("æ €", self.form.read_text("utf-8-sig"))
        self.assertNotIn("12", self.form.read_text("utf-8-sig"))

    def test_same_wifi_as_in_an_ordinary_image(self):
        name, password = "Kafé; 5G", r"a b\c;12#"
        self.start(f"password = x\nwifi name = {name}\nwifi password = {password}")
        profile = self.pi / "etc/NetworkManager/system-connections/wifi.nmconnection"
        self.assertEqual(profile.read_text(), prepare.network_profiles(values(WPA_ESSID=name, WPA_PASSWORD=password))["wifi"])
        self.assertEqual(profile.stat().st_mode & 0o777, 0o600)

    def test_correcting_a_mistake(self):
        problem = self.start("password = hunter22\nwifi name = Home\nwifi password = short\nkeyboard = xx")
        self.assertIn("Wi-Fi password must have", problem)
        self.assertIn("keyboard isn't", problem)
        self.assertNotIn("hunter22", problem)
        self.assertTrue(self.is_waiting())
        self.assertEqual(self.ran, [])
        first_start.hold.reset_mock()
        self.assertEqual(self.start("password = hunter22\nwifi name = Home\nwifi password = long enough"), "")
        self.assertFalse(self.is_waiting())

    def test_changing_the_wifi_later(self):
        self.start("password = x")
        self.start()
        self.assertEqual(self.ran, [])  # Nothing was filled in
        self.start("wifi name = New")
        self.assertIn("ssid=78;101;119;", (self.pi / "etc/NetworkManager/system-connections/wifi.nmconnection").read_text())
        self.assertEqual(self.passwords, [])
        self.assertIn("Until then, the Pi works as before", self.start("name = my pi"))
        self.assertFalse(self.is_waiting())

    def test_wifi_that_was_turned_off(self):
        self.start("password = x")
        state = self.pi / "var/lib/NetworkManager/NetworkManager.state"
        state.parent.mkdir(parents=True)
        state.write_text("[main]\nWirelessEnabled=false\n")
        self.start("password = y")
        self.assertIn("WirelessEnabled=false", state.read_text())
        self.start("wifi name = Home")
        self.assertIn("WirelessEnabled=true", state.read_text())

    def test_power_cut_at_every_moment(self):
        """Stops at each write and each program in turn. The next start always finishes the job."""

        class PowerCut(BaseException):
            pass

        steps, real_write, real_run = 0, first_start.write, self.run_program

        def cut(function):
            def replaced(*args, **options):
                nonlocal steps
                steps -= 1
                if steps == 0:
                    raise PowerCut
                return function(*args, **options)
            return replaced

        for moment in range(1, 40):
            (self.pi / first_start.DONE).unlink(missing_ok=True)
            self.form.write_text("password = x\nname = stue\ncountry = NO\nwifi name = Home")
            steps = moment
            with mock.patch.object(first_start, "write", cut(real_write)), mock.patch.object(first_start, "run", cut(real_run)):
                try:
                    self.start()
                    break
                except PowerCut:
                    pass
            self.assertEqual(self.start(), "")
            self.assertFalse(self.is_waiting(), moment)
            self.assertTrue((self.pi / first_start.DONE).exists())
            self.assertEqual((self.pi / "etc/hostname").read_text(), "stue\n")
            self.assertEqual(parse(decode(self.form.read_bytes())), ({}, []))
        self.assertGreater(moment, 10)

    def test_a_program_that_fails(self):
        self.fails = "samba"
        problem = self.start("password = hunter22")
        self.assertIn("It broke", problem)
        self.assertNotIn("hunter22", problem)
        self.assertTrue(self.is_waiting())
        self.assertFalse((self.pi / first_start.DONE).exists())
        self.assertFalse(first_start.SECRET.exists())

    def test_a_new_password_when_an_app_was_removed(self):
        self.start("password = x")
        self.fails = "portainer"
        self.assertEqual(self.start("password = hunter22"), "")
        self.assertEqual(self.ran[-3:], ["bash -e portainer.password.sh", "bash -e samba.password.sh", "chpasswd"])
        self.assertNotIn("hunter22", self.form.read_text("utf-8-sig"))

    def test_form_that_is_gone(self):
        self.form.unlink()
        self.assertIn("password is missing", self.start())
        self.assertIn("password =", self.form.read_text("utf-8-sig"))

    def test_card_that_cannot_be_opened(self):
        (self.pi / "boot/firmware/cmdline.txt").unlink()
        self.assertEqual(self.start("password = x"), "")
        self.assertIn("bootfs", first_start.hold.call_args[0][0][0])

    def test_wrong_encoding(self):
        self.form.write_bytes("password = blåbær".encode("cp1252"))
        self.assertIn("UTF-8", self.start())
        self.assertTrue(self.is_waiting())


class Making(ProjectTest):
    """What changes for the person who makes the image"""

    def test_personal_settings_are_not_needed(self):
        self.assertIn("FIRST_USER_PASS", settings.check(values(FIRST_USER_PASS="")))
        shared = values(SHARE_IMAGE="1", FIRST_USER_PASS="", WPA_ESSID="x", WPA_PASSWORD="short", PUBKEY_ONLY_SSH="1", HOTSPOT_NAME="y", STATIC_IP="nonsense")
        self.assertEqual(settings.check(shared), {})
        self.assertEqual(prepare.effective(shared)["WPA_ESSID"], "")

    def test_warns_about_own_files(self):
        shared = values(SHARE_IMAGE="1")
        self.assertEqual(prepare.check_project(shared, self.project), [])
        self.put("files/etc/motd", "Hi")
        self.put("setup.sh", "echo hi\n")
        (note,) = prepare.check_project(shared, self.project)
        self.assertIn("customize/files, customize/setup.sh", note)
        self.assertEqual(prepare.check_project(values(), self.project), [])

    def test_password_scripts(self):
        """Every app that needs the password has one, and only those scripts use it."""
        for path in (ROOT / "builder/apps").glob("*.sh"):
            uses = re.search("PASSWORD_FILE", path.read_text()) is not None
            self.assertEqual(uses, path.name.endswith(".password.sh"), path.name)
        found = {path.name.split(".")[0] for path in (ROOT / "builder/apps").glob("*.password.sh")}
        self.assertEqual(found, {key for key, app in prepare.APPS.items() if app.password})


class ReadyMade(ProjectTest):
    def setUp(self) -> None:
        super().setUp()
        if not (ROOT / ".github/ready-made.py").exists():
            self.skipTest("Only in the repository")
        spec = importlib.util.spec_from_file_location("ready_made", ROOT / ".github/ready-made.py")
        self.tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.tool)

    def test_the_images_can_be_built(self):
        workflow = (ROOT / ".github/workflows/ready-made.yml").read_text()
        keys = re.search("for key in (.*); do", workflow)[1].split()
        self.assertNotIn("coding", keys)
        for key in keys:
            self.assertEqual(settings.check(settings.defaults() | self.tool.settings(key)), {}, key)

    def test_only_a_newer_system_is_new(self):
        refs = """\
aaaa	refs/heads/arm64
0000	refs/heads/bookworm-arm64
1111	refs/tags/2026-11-30-raspios-trixie-arm64
2222	refs/tags/2026-12-01-raspios-trixie-arm64
2222	refs/tags/2026-12-20-raspios-trixie-arm64
0000	refs/tags/2026-12-22-raspios-bookworm-arm64
3333	refs/tags/2026-12-22-raspios-trixie-armhf
"""

        def new(*releases: str, more: str = "", draft: bool = False) -> bool:
            return self.tool.is_new(refs + more, [{"tag_name": name, "draft": draft} for name in releases])

        self.assertTrue(new("images-2026-11-30", "v1.0.0"))
        self.assertFalse(new("images-2026-12-02-17", "images-2026-10-01"))  # The tag of the 20th has nothing new
        self.assertFalse(new("images-2026-11-30", draft=True))
        self.assertFalse(new("v1.0.0"))  # The first time, a person decides
        forky = "2222	refs/heads/trixie-arm64\n4444	refs/tags/2027-01-05-raspios-forky-arm64\n5555	refs/tags/2027-01-05-raspios-forky-arm64^{}\n"
        self.assertTrue(new("images-2026-12-02", more=forky))
        self.assertFalse(new("images-2027-01-05", more=forky))

    def test_new_models(self):
        official = {
            "imager": {"devices": [{"name": "Raspberry Pi 6", "description": "And 600", "tags": ["pi6-64bit", "pi6-32bit"]},
                                   {"name": "Raspberry Pi Zero 2 W", "description": "", "tags": ["pi3-64bit"]},
                                   {"name": "Raspberry Pi 1", "description": "", "tags": ["pi1-32bit"]}, {"name": "No filtering", "tags": []}]},
            "os_list": [{"name": "Raspberry Pi OS (32-bit)", "devices": ["pi1-32bit"]}, {"name": "Raspberry Pi OS (64-bit)", "devices": ["pi6-64bit", "pi3-64bit"]}]}
        found = self.tool.read_devices(official)
        self.assertEqual(found, {"Raspberry Pi 6": ("And 600", "pi6-64bit"), "Raspberry Pi Zero 2 W": ("", "pi3-64bit")})
        self.assertEqual(self.tool.models(list(found)), "a Raspberry Pi 6 or Zero 2 W")
        with mock.patch.object(self.tool.urllib.request, "urlopen", return_value=io.BytesIO(b'{"os_list": []}')), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.tool.devices(), self.tool.DEVICES)

    def test_release(self):
        image = {"image_filename": "home-server.img.xz", "release_date": "2026-01-02", "extract_size": 3, "extract_sha256": "a" * 64,
                 "image_download_size": 612_000_000, "image_download_sha256": "b" * 64, "kernel_version": "6"}
        (self.temporary / "server.json").write_text(json.dumps(image))
        with mock.patch.object(self.tool, "devices", return_value=self.tool.DEVICES):
            self.tool.write_release(self.temporary, "someone/project", "images-2026-01-02")
        self.assertEqual((self.temporary / "SHA256SUMS").read_text(), f"{'b' * 64}  home-server.img.xz\n")
        (entry,) = json.loads((self.temporary / self.tool.LIST).read_text())["os_list"]
        self.assertEqual(entry["url"], "https://github.com/someone/project/releases/download/images-2026-01-02/home-server.img.xz")
        notes = (self.temporary / "notes.md").read_text()
        self.assertIn("612 MB", notes)
        self.assertRegex(notes, "^<!-- .*latest release.* -->\nReady-made images for a Raspberry Pi 5, 4, 3 or Zero 2 W")


if __name__ == "__main__":
    unittest.main()
