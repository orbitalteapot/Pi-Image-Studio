"""The program that corrects the Wi-Fi of your own image with pi-wifi.txt. Runs it against an empty folder instead of a Pi."""

import subprocess
import unittest
from pathlib import Path
from unittest import mock

from support import ProjectTest, values

from piimage import first_start, own_wifi, prepare
from piimage.first_start import decode, parse
from piimage.own_wifi import FIELDS, form, main

FIXED = {"STATIC_IP": "192.168.1.50/24", "STATIC_GATEWAY": "192.168.1.1", "STATIC_DEVICE": "wifi"}


class OwnWifi(ProjectTest):
    def make(self, **changed: str) -> None:
        self.settings = values(SPLASH="none", **changed)
        prepare.prepare(self.settings, self.project, self.temporary / "prepared")
        self.pi = self.temporary / "prepared/rootfs"
        self.form, self.problem, self.profile = (self.pi / name for name in (own_wifi.FORM, own_wifi.PROBLEM, own_wifi.PROFILE))
        self.ran = []
        for place, name, new in ((first_start, "ROOT", self.pi), (first_start, "run", self.run_program)):
            patch = mock.patch.object(place, name, new)
            patch.start()
            self.addCleanup(patch.stop)
        for target in ("os.sync", "builtins.print", "traceback.print_exc"):
            patch = mock.patch(target)
            patch.start()
            self.addCleanup(patch.stop)

    def run_program(self, *command: str, **_) -> None:
        self.ran.append(" ".join(command))

    def start(self, text: str | bytes) -> str:
        """Fills in the form, starts the Pi, and returns what is wrong"""
        (self.pi / "boot/firmware/cmdline.txt").write_text("quiet cfg80211.ieee80211_regdom=GB\n")
        self.form.write_bytes(text if isinstance(text, bytes) else text.encode())
        self.ran.clear()
        main()
        return self.problem.read_text("utf-8-sig") if self.problem.exists() else ""

    def expect(self, **changed: str) -> None:
        """The Wi-Fi is the same as in an image that was built with these settings."""
        def read(text: str) -> dict:
            parser = own_wifi.ConfigParser(delimiters="=", interpolation=None)
            parser.read_string(text)
            return {title: dict(section) for title, section in parser.items()}
        self.assertEqual(read(self.profile.read_text()), read(prepare.network_profiles({**self.settings, **changed})["wifi"]))
        self.assertEqual(self.profile.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.form.read_bytes(), form(self.settings))

    def test_empty_form(self):
        text = decode(form(values(**FIXED)))
        self.assertEqual(parse(text, FIELDS), ({}, []))
        for name in FIELDS:
            self.assertRegex(text, rf"(?m)^{name} =\r$")
        self.assertEqual(text.count("\n"), text.count("\r\n"))
        self.assertIn("fixed address 192.168.1.50. ", text)
        self.assertNotIn("address", decode(form(values())))

    def test_who_gets_the_file(self):
        self.make(WPA_ESSID="Home")
        self.assertEqual(self.form.read_bytes(), (self.pi / own_wifi.EMPTY).read_bytes())
        self.assertFalse((self.pi / first_start.FORM).exists())
        for other in ({"SHARE_IMAGE": "1"}, {"HOTSPOT_NAME": "Mine", "HOTSPOT_PASSWORD": "12345678"}, {"DISABLE_WIFI": "1"}):
            self.make(**other)
            self.assertFalse(self.form.exists() or (self.pi / own_wifi.EMPTY).exists(), other)

    def test_a_wrong_password(self):
        self.make(WPA_ESSID="Å;= home", WPA_PASSWORD="wrong password", WPA_HIDDEN="1", **FIXED)
        self.assertEqual(self.start("wifi password = right\\ password"), "")
        self.expect(WPA_PASSWORD="right\\ password")
        self.start("wifi name = Å;= home\nwifi password = another one")
        self.expect(WPA_PASSWORD="another one")

    def test_a_wrong_name(self):
        self.make(WPA_ESSID="Hme", WPA_PASSWORD="12345678", WPA_HIDDEN="1", **FIXED)
        self.start("wifi name = Home")
        self.expect(WPA_ESSID="Home", STATIC_IP="")
        self.assertIn("rfkill unblock wifi", self.ran)

    def test_a_new_router_with_the_same_name(self):
        self.make(WPA_ESSID="Home", WPA_PASSWORD="12345678", **FIXED)
        self.assertIn("fixed address can't be changed", self.start("fixed address = 192.168.178.50"))
        self.assertEqual(self.start("wifi name = Home\nwifi password = new password\nfixed address = none"), "")
        self.expect(WPA_PASSWORD="new password", STATIC_IP="")

    def join(self, name: str, ssid: str, password: str = "12345678") -> Path:
        """A network that was joined on the Pi itself, such as with the desktop"""
        path = self.profile.with_name(f"{name}.nmconnection")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"[connection]\nid={name}\nuuid=1-2\ntype=wifi\n\n[wifi]\nmode=infrastructure\nssid={ssid}\n\n[wifi-security]\nkey-mgmt=wpa-psk\npsk={password}\n")
        return path

    def test_more_than_one_network(self):
        self.make(WPA_ESSID="Old router", WPA_PASSWORD="12345678")
        fiber = self.join("Fiber-123", "Fiber-123")
        self.join("Hotspot", "Mine").write_text("[connection]\ntype=wifi\n[wifi]\nmode=ap\nssid=Mine\n")
        self.join("Wired", "").write_text("[connection]\ntype=ethernet\n")
        before = self.profile.read_bytes(), fiber.read_bytes()
        self.assertIn("more than one Wi-Fi network: Fiber-123, Old router. Also fill in", self.start("wifi password = new password"))
        self.assertEqual((self.profile.read_bytes(), fiber.read_bytes()), before)
        self.assertEqual(self.start("country = NO"), "")
        self.assertEqual(self.start("wifi name = Fiber-123\nwifi password = new password"), "")
        self.assertIn("psk=new\\spassword\n", fiber.read_text())
        self.assertIn("uuid=1-2\n", fiber.read_text())
        self.expect()
        self.start("wifi name = Another\nwifi password = 87654321")  # Takes the place of the one from the build
        self.expect(WPA_ESSID="Another", WPA_PASSWORD="87654321")

    def test_only_a_network_that_was_joined_later(self):
        self.make()
        home = self.join("Home", r"a\\;b\\c")  # How NetworkManager writes a;b\c
        self.assertEqual(self.start("wifi password = 87654321"), "")
        self.assertIn("psk=87654321", home.read_text())
        self.start("wifi name = a;b\\c\nwifi password = 11111111")
        self.assertIn("psk=11111111", home.read_text())
        self.assertFalse(self.profile.exists())

    def test_wifi_that_was_turned_off(self):
        self.make(WPA_ESSID="Home", WPA_PASSWORD="12345678")
        state = self.pi / "var/lib/NetworkManager/NetworkManager.state"
        state.parent.mkdir(parents=True)
        state.write_text("[main]\nNetworkingEnabled=true\nWirelessEnabled=false\nWWANEnabled=true\n")
        self.start("country = NO")
        self.assertIn("WirelessEnabled=false", state.read_text())
        self.start("wifi password = 87654321")
        self.assertEqual(state.read_text(), "[main]\nNetworkingEnabled=true\nWirelessEnabled=true\nWWANEnabled=true\n")

    def test_no_wifi_before(self):
        self.make()
        self.assertIn("name is missing", self.start("wifi password = 12345678"))
        self.assertIn("name is missing", self.start("wifi password = none"))
        self.assertIn("write: none", self.start("wifi name = Home"))
        self.assertFalse(self.profile.exists())
        self.assertEqual(self.start("wifi name = Home\nwifi password = 12345678"), "")
        self.expect(WPA_ESSID="Home", WPA_PASSWORD="12345678")

    def test_no_password(self):
        self.make(WPA_ESSID="Home", WPA_PASSWORD="12345678")
        self.start("wifi password = None")
        self.expect(WPA_PASSWORD="")

    def test_a_profile_that_networkmanager_wrote(self):
        self.make(WPA_ESSID="x")
        self.profile.write_text("[connection]\nid=wifi\nuuid=1-2\ntype=wifi\n\n[wifi]\nmode=infrastructure\nssid=Home % 1\n\n"
                                "[wifi-security]\nkey-mgmt=sae\npsk=old\n\n[ipv4]\naddress1=10.0.0.2/24\nmethod=manual\n\n[proxy]\n")
        self.start("wifi password = 12345678")
        text = self.profile.read_text()
        for line in ("uuid=1-2", "ssid=Home % 1", "key-mgmt=wpa-psk", "psk=12345678", "address1=10.0.0.2/24"):
            self.assertIn(f"\n{line}\n", text)
        self.profile.write_text("nonsense")
        self.assertIn("name is missing", self.start("wifi password = 12345678"))
        self.start("wifi name = Home\nwifi password = 12345678")
        self.expect(WPA_ESSID="Home", WPA_PASSWORD="12345678")

    def test_the_country(self):
        self.make(WPA_ESSID="Home")
        before = self.profile.read_bytes()
        self.assertEqual(self.start("country = norway"), "")
        self.assertEqual((self.pi / "boot/firmware/cmdline.txt").read_text(), "quiet cfg80211.ieee80211_regdom=NO\n")
        self.assertEqual(self.profile.read_bytes(), before)
        self.start("country = GB")
        self.assertEqual(self.ran, [])

    def test_mistakes_change_nothing(self):
        self.make(WPA_ESSID="Home", WPA_PASSWORD="12345678")
        before = self.profile.read_bytes()
        for text, word in (("wifi password = secret", "8 to 63"), ("password = my-secret", 'such as "wifi name ="'), ("wifi name = New\ncountry = XX", "country"),
                           ("wifi name = blåbær".encode("cp1252"), "UTF-8")):
            problem = self.start(text)
            self.assertIn(word, problem)
            self.assertIn("pi-wifi.txt", problem)
            self.assertIn("the Pi works as before", problem)
            self.assertNotIn("secret", problem)
            self.assertNotIn(b"Home", self.form.read_bytes())
        self.assertEqual(self.profile.read_bytes(), before)
        self.assertEqual(self.ran, [])
        self.assertEqual(self.start(form(self.settings)), "")

    def test_a_form_that_is_gone(self):
        self.make()
        self.start("")
        self.assertEqual(self.form.read_bytes(), form(self.settings))
        self.form.unlink()
        main()
        self.assertEqual(self.form.read_bytes(), form(self.settings))

    def test_a_card_that_cannot_be_opened(self):
        self.make()
        self.form.unlink()
        main()
        self.assertFalse(self.form.exists() or self.problem.exists())

    def test_power_cut_at_every_moment(self):
        class PowerCut(BaseException):
            pass

        self.make(WPA_ESSID="Home", WPA_PASSWORD="wrong password")
        steps, real_write = 0, first_start.write

        def cut(*args):
            nonlocal steps
            steps -= 1
            if steps == 0:
                raise PowerCut
            real_write(*args)

        for moment in range(1, 10):
            steps = moment
            with mock.patch.object(first_start, "write", cut), mock.patch.object(own_wifi, "write", cut):
                try:
                    self.start("wifi password = right password\ncountry = NO")
                    break
                except PowerCut:
                    pass
            main()
            self.expect(WPA_PASSWORD="right password")
            self.assertIn("regdom=NO", (self.pi / "boot/firmware/cmdline.txt").read_text())
        self.assertEqual(moment, 4)

    def test_only_starts_when_something_was_filled_in(self):
        """The condition in pi-wifi.service"""
        self.make()
        service = (prepare.BUILDER / "stage-custom/05-finish/files/pi-wifi.service").read_text()
        condition = next(line for line in service.splitlines() if line.startswith("ExecCondition=")).split("'")[1].replace("/boot/", f"{self.pi}/boot/")

        def runs() -> bool:
            return subprocess.run(["sh", "-c", condition], cwd=self.pi / first_start.OURS).returncode == 0

        self.assertFalse(runs())
        self.problem.touch()
        self.assertTrue(runs())
        self.problem.unlink()
        self.form.write_text("wifi name = Home")
        self.assertTrue(runs())
        self.form.unlink()
        self.assertTrue(runs())


if __name__ == "__main__":
    unittest.main()
