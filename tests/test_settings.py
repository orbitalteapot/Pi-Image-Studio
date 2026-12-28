import unittest

from support import ROOT, ProjectTest, values

from piimage import settings
from piimage.apps import APPS, PRESETS


def problems(**changed: str) -> dict[str, str]:
    return settings.check(values(**changed))


class Reading(unittest.TestCase):
    def test_values_are_literal(self):
        loaded = settings.parse('\ufeff# comment\r\nFIRST_USER_NAME = kari\r\nFIRST_USER_PASS="p$HOME `id` "x" #1\\ "\r\n'
                                "WPA_ESSID='My Wi-Fi'\r\nRELEASE=buster\r\n")
        self.assertEqual(loaded.values["FIRST_USER_NAME"], "kari")
        self.assertEqual(loaded.values["FIRST_USER_PASS"], 'p$HOME `id` "x" #1\\ ')
        self.assertEqual(loaded.values["WPA_ESSID"], "My Wi-Fi")
        self.assertEqual(loaded.values["IMAGE_TYPE"], "lite")
        self.assertEqual((len(loaded.errors), len(loaded.notes)), (0, 1))

    def test_mistakes(self):
        for line in ("HOSTNAM=x", 'ENABLE_SSH="1" # on', "hello"):
            self.assertEqual(len(settings.parse(line).errors), 1, line)

    def test_forgiving(self):
        found = values(ENABLE_SSH="yes", FIREWALL="On", WPA_COUNTRY="no", IMAGE_TYPE="Lite", SPLASH="")
        settings.tidy(found)
        self.assertEqual([found[name] for name in ("ENABLE_SSH", "FIREWALL", "WPA_COUNTRY", "IMAGE_TYPE", "SPLASH")], ["1", "1", "NO", "lite", "orbit"])


class Saving(ProjectTest):
    def test_round_trip(self):
        path = self.project / "config.env"
        before = values(FIRST_USER_PASS='a"b\'$x `\\ ', WPA_ESSID="Café 🍓", SPLASH_TEXT="Kari's Pi", COMPRESSION_LEVEL="9", APPS="docker samba")
        settings.save(path, before)
        self.assertEqual(settings.load(path, {}).values, before)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_reads_what_powershell_writes(self):
        path = self.project / "config.env"
        path.write_bytes('WPA_ESSID="Blåbær"\r\n'.encode("utf-16"))
        self.assertEqual(settings.load(path, {}).values["WPA_ESSID"], "Blåbær")

    def test_environment_wins(self):
        path = self.project / "config.env"
        settings.save(path, values())
        found = settings.load(path, {"FIRST_USER_NAME": "ola", "WPA_ESSID": "", "OTHER": "x"}).values
        self.assertEqual((found["FIRST_USER_NAME"], found["FIRST_USER_PASS"]), ("ola", "hunter22"))

    def test_example_is_up_to_date(self):
        self.assertEqual((ROOT / "config.example.env").read_text(encoding="utf-8"), settings.render(),
                         "Update it: cd builder && python3 -c 'from piimage import settings; print(settings.render(), end=\"\")' > ../config.example.env")


class Checking(unittest.TestCase):
    def test_minimum(self):
        self.assertEqual(set(settings.check(settings.defaults())), {"FIRST_USER_NAME", "FIRST_USER_PASS"})
        self.assertEqual(problems(), {})

    def test_presets(self):
        for key, preset in PRESETS.items():
            with self.subTest(key):
                self.assertLessEqual(set(preset.values), set(settings.SETTINGS))
                # You have to type your own address
                self.assertEqual(list(problems(**preset.values)), ["KIOSK_URL"] if preset.values["KIOSK_URL"] else [])

    def test_accepts(self):
        for name, value in (
            ("FIRST_USER_NAME", "pi"), ("TARGET_HOSTNAME", "my-pi4"), ("WPA_PASSWORD", ""), ("WPA_PASSWORD", 'a b;"\\$`12'),
            ("WPA_COUNTRY", "NO"), ("TIMEZONE_DEFAULT", "America/Argentina/Buenos_Aires"), ("LOCALE_DEFAULT", "nb_NO.UTF-8"),
            ("KIOSK_URL", "https://example.com/a?b=1&c=$d#e"), ("STATIC_IP", "192.168.1.50/24"), ("STATIC_IP", "192.168.1.0/16"), ("STATIC_IP", "192.168.1.2/30"), ("STATIC_DNS", "1.1.1.1, 9.9.9.9"),
            ("KEYBOARD_KEYMAP", "no"),
            ("EXTRA_PACKAGES", "git, g++  libc6:armhf vim=2:9.1-1~x"),
            ("EXTRA_CONFIG", "# Camera; dtoverlay=imx219,rotation=0;[pi5]; hdmi_cvt:1=800 480 60; gpio=17=op,dh;dtoverlay=;"),
            ("EXTRA_CONFIG", "[boot_partition=1];[gpio4=1];include more.txt;initramfs my.img followkernel;# " + "x" * 99),
        ):
            self.assertIsNone(settings.problem_with(name, value), f"{name}={value}")

    def test_rejects(self):
        for name, value in (
            ("FIRST_USER_NAME", "Kari"), ("FIRST_USER_NAME", "root"), ("FIRST_USER_NAME", "video"), ("FIRST_USER_PASS", "supersecretpassword"),
            ("TARGET_HOSTNAME", "my_pi"), ("TARGET_HOSTNAME", "pi.local"), ("WPA_PASSWORD", "1234567"), ("WPA_PASSWORD", "blåbærsyltetøy"),
            ("WPA_ESSID", "x" * 33), ("WPA_COUNTRY", "UK"), ("TIMEZONE_DEFAULT", "../../../etc/passwd"), ("TIMEZONE_DEFAULT", "Europe"),
            ("LOCALE_DEFAULT", "english"), ("KEYBOARD_KEYMAP", "norwegian"), ("PUBKEY_SSH_FIRST_USER", "-----BEGIN OPENSSH PRIVATE KEY-----"),
            ("PUBKEY_SSH_FIRST_USER", "ssh-ed25519 AAAA $(id)"), ("SPLASH_COLOR", "red"), ("KIOSK_URL", 'https://x/"; id'), ("KIOSK_URL", "example.com"),
            ("KIOSK_URL", "https://example.com/"), ("WPA_ESSID", "Home\u2028"), ("FIRST_USER_PASS", "\x1cpass"),
            ("APPS", "docker nothing"), ("FIRST_USER_PASS", "two\nlines"), ("FIRST_USER_PASS", "x" * 257), ("STATIC_IP", "192.168.1.50"),
            ("STATIC_IP", "192.168.1.0/24"), ("STATIC_IP", "192.168.1.255/24"), ("STATIC_IP", "10.0.255.255/16"), ("STATIC_IP", "192.168.1.7/30"),
            ("EXTRA_PACKAGES", "git Vim"), ("EXTRA_PACKAGES", "git; id"), ("EXTRA_PACKAGES", "--yes"), ("EXTRA_PACKAGES", "$(id)"),
            ("EXTRA_CONFIG", "imx219"), ("EXTRA_CONFIG", "dtoverlay imx219"), ("EXTRA_CONFIG", "dtoverlay = imx219"), ("EXTRA_CONFIG", "[pi5"),
            ("EXTRA_CONFIG", "a=1\nb=2"), ("EXTRA_CONFIG", "a=\x1b[0m"), ("EXTRA_CONFIG", "a=1;dtoverlay=" + "x" * 89),
        ):
            self.assertIsNotNone(settings.problem_with(name, value), f"{name}={value}")

    def test_combinations(self):
        for name, changed in (
            ("PUBKEY_SSH_FIRST_USER", {"PUBKEY_ONLY_SSH": "1"}),
            ("WPA_ESSID", {"WPA_PASSWORD": "hunter22"}),
            ("STATIC_GATEWAY", {"STATIC_IP": "192.168.1.50/24"}),
            ("STATIC_GATEWAY", {"STATIC_IP": "192.168.1.50/24", "STATIC_GATEWAY": "192.168.2.1"}),
            ("STATIC_IP", {"STATIC_IP": "192.168.1.1/24", "STATIC_GATEWAY": "192.168.1.1"}),
            ("STATIC_GATEWAY", {"STATIC_IP": "192.168.1.50/24", "STATIC_GATEWAY": "192.168.1.0"}),
            ("HOTSPOT_NAME", {"HOTSPOT_NAME": "Pi", "HOTSPOT_PASSWORD": "hunter22", "WPA_ESSID": "Home"}),
            ("HOTSPOT_NAME", {"HOTSPOT_NAME": "Pi", "HOTSPOT_PASSWORD": "hunter22", "APPS": "pihole"}),
            ("STATIC_IP", {"STATIC_IP": "192.168.1.50/255.255.255.0", "STATIC_GATEWAY": "192.168.1.1"}),
            ("FAN_PIN", {"FAN_PIN": "014", "SERIAL_PORT": "console"}),
            ("FAN_PIN", {"FAN_PIN": "4", "ENABLE_1WIRE": "1"}),
            ("FAN_PIN", {"FAN_PIN": "8", "ENABLE_SPI": "1"}),
            ("APPS", {"APPS": "vlc"}),
            ("APPS", {"APPS": "homeassistant", "ARCH": "armhf"}),
        ):
            self.assertEqual(list(problems(**changed)), [name], changed)

    def test_settings_that_do_not_apply_are_not_checked(self):
        self.assertEqual(problems(ENABLE_SSH="0", PUBKEY_ONLY_SSH="1", SPLASH="default", SPLASH_TEXT="x" * 99), {})


    def test_a_weak_password_with_ssh_gets_a_note(self):
        for password in ("a", "kari", "Kari2024!", "raspberry123", "12345678901", "aaaaaaaaaaa", "Password1", "mypi-1234"):
            found = values(FIRST_USER_PASS=password, TARGET_HOSTNAME="mypi")
            self.assertEqual((list(settings.advice(found)), settings.check(found)), (["FIRST_USER_PASS"], {}), password)
        for changed in ({"FIRST_USER_PASS": "correct horse battery"}, {"FIRST_USER_PASS": ""}, {"FIRST_USER_PASS": "a", "ENABLE_SSH": "0"}, {"FIRST_USER_PASS": "a", "SHARE_IMAGE": "1"},
                        {"FIRST_USER_PASS": "a", "PUBKEY_ONLY_SSH": "1", "PUBKEY_SSH_FIRST_USER": "a key"}):
            self.assertEqual(settings.advice(values(**changed)), {}, changed)
        self.assertIn("Block repeated wrong passwords", settings.advice(values(FIRST_USER_PASS="a"))["FIRST_USER_PASS"])
        self.assertNotIn("Block", settings.advice(values(FIRST_USER_PASS="a", FAIL2BAN="1"))["FIRST_USER_PASS"])


class Region(unittest.TestCase):
    def test_another_country_keeps_what_you_chose_yourself(self):
        self.assertEqual(settings.for_country(values(), "SE"), settings.region_defaults("SE"))
        self.assertEqual(settings.for_country(values(KEYBOARD_KEYMAP="de", TIMEZONE_DEFAULT="Europe/Madrid"), "SE"), {"LOCALE_DEFAULT": "en_GB.UTF-8"})
        self.assertEqual(settings.for_country(values(KEYBOARD_KEYMAP="nonsense", TIMEZONE_DEFAULT="Europe/Madrid", LOCALE_DEFAULT="nb_NO.UTF-8"), "SE"), {"KEYBOARD_KEYMAP": "se"})

    def test_every_time_zone_of_a_country_belongs_to_it(self):
        in_chicago = values(WPA_COUNTRY="US", LOCALE_DEFAULT="en_US.UTF-8", KEYBOARD_KEYMAP="us", TIMEZONE_DEFAULT="America/Chicago")
        self.assertEqual(settings.for_country(in_chicago, "NO"), settings.region_defaults("NO"))
        self.assertNotIn("TIMEZONE_DEFAULT", settings.for_country(in_chicago, "US"))
        self.assertNotIn("TIMEZONE_DEFAULT", settings.for_country({**in_chicago, "TIMEZONE_DEFAULT": "Asia/Tokyo"}, "NO"))
        self.assertNotIn("TIMEZONE_DEFAULT", settings.for_country({**in_chicago, "TIMEZONE_DEFAULT": "Australia/Perth"}, "AU"))
        self.assertEqual(settings.for_country({**in_chicago, "WPA_COUNTRY": "XX", "TIMEZONE_DEFAULT": "Mars"}, "NO")["TIMEZONE_DEFAULT"], "Europe/Oslo")

    def test_every_country_gets_valid_suggestions(self):
        for country in settings.countries():
            for name, value in settings.region_defaults(country).items():
                self.assertIsNone(settings.problem_with(name, value), f"{country}: {name}={value}")

    def test_the_largest_part_of_a_country(self):
        self.assertEqual(settings.region_defaults("AU")["TIMEZONE_DEFAULT"], "Australia/Sydney")
        self.assertEqual(settings.region_defaults("CA")["KEYBOARD_KEYMAP"], "us")

    def test_names(self):
        self.assertEqual(settings.keyboards()["gb"], "English (UK)")
        self.assertEqual(settings.country_names()["NO"], "Norway")


class Apps(unittest.TestCase):
    def test_docker_is_added_when_needed(self):
        self.assertEqual(settings.chosen_apps(values(APPS="jellyfin git jellyfin")), ["docker", "jellyfin", "git"])

    def test_links_can_be_filled_in(self):
        for app in APPS.values():
            app.link.format(host="mypi.local", user="kari"), app.usage.format(host="mypi.local", user="kari")


if __name__ == "__main__":
    unittest.main()
