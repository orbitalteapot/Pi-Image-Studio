import base64
import contextlib
import hashlib
import io
import os
import pwd
import re
import shutil
import sqlite3
import subprocess
import unittest
from unittest import mock

from PIL import Image
from support import ROOT, ProjectTest, values

from piimage import prepare
from piimage.apps import APPS


class FromCustomize(ProjectTest):
    def test_packages(self):
        path = self.put("packages.txt", "\ufeff# comment\r\ngit  vim # editor\r\n\r\nlibstdc++6 foo:arm64 bar=1:2.3-4~x htop")
        self.assertEqual(prepare.package_list(path), ["git", "vim", "libstdc++6", "foo:arm64", "bar=1:2.3-4~x", "htop"])
        self.assertEqual(prepare.package_list(ROOT / "customize/packages.txt"), [])
        self.assertEqual(prepare.package_list(self.put("packages.txt", "git\r\nvim\r\n".encode("utf-16"))), ["git", "vim"])  # From PowerShell

    def test_wrong_package_names(self):
        for name in ("Git", "$(id)", "a;b", "git,vim", "--yes", "'x'"):
            with self.assertRaisesRegex(prepare.ProjectError, "isn't a package name", msg=name):
                prepare.package_list(self.put("packages.txt", name))

    def test_scripts(self):
        self.assertIsNone(prepare.script(ROOT / "customize/setup.sh"))
        self.assertIsNone(prepare.script(self.project / "customize/nothing.sh"))
        self.assertEqual(prepare.script(self.put("setup.sh", "#!/bin/bash\r\n  echo hi\r\n")), b"#!/bin/bash\n  echo hi\n")

    def test_own_apps(self):
        self.put("apps/blog/docker-compose.yml", "services: {}")
        self.assertEqual(prepare.all_apps(values(APPS="git"), self.project), ["docker", "git"])
        self.put("apps/.git/config", "")
        prepare.check_project(values(), self.project)
        self.assertEqual(prepare.check_project(values(), self.project), [])
        self.put("files/home/pi/notes.txt", "")
        self.assertRegex(prepare.check_project(values(), self.project)[0], "files/home/pi isn't your home folder")
        self.put("apps/empty/readme.txt", "")
        with self.assertRaisesRegex(prepare.ProjectError, "apps/empty needs a file called compose.yaml"):
            prepare.check_project(values(), self.project)

    def test_missing_wallpaper(self):
        prepare.check_project(values(WALLPAPER="custom"), self.project)  # Lite has no desktop
        with self.assertRaisesRegex(prepare.ProjectError, "customize/wallpaper.jpg"):
            prepare.check_project(values(WALLPAPER="custom", IMAGE_TYPE="desktop"), self.project)


class Network(unittest.TestCase):
    def test_wifi(self):
        profile = prepare.network_profiles(values(WPA_ESSID="Aé;", WPA_PASSWORD="a b\\c;"))["wifi"]
        self.assertIn("[wifi]\nmode=infrastructure\nssid=65;195;169;59;\n", profile)
        self.assertIn("psk=a\\sb\\\\c;\n", profile)
        self.assertNotIn("hidden", profile)

    def test_open_and_hidden_wifi(self):
        profile = prepare.network_profiles(values(WPA_ESSID="Cafe", WPA_HIDDEN="1"))["wifi"]
        self.assertNotIn("security", profile)
        self.assertIn("hidden=true", profile)

    def test_fixed_address(self):
        fixed = {"STATIC_IP": "192.168.1.50/24", "STATIC_GATEWAY": "192.168.1.1", "WPA_ESSID": "Home"}
        profiles = prepare.network_profiles(values(**fixed))
        self.assertIn("method=manual\naddress1=192.168.1.50/24,192.168.1.1\ndns=192.168.1.1;\n", profiles["ethernet"])
        self.assertIn("[ipv4]\nmethod=auto", profiles["wifi"])
        profiles = prepare.network_profiles(values(**fixed, STATIC_DEVICE="wifi", STATIC_DNS="1.1.1.1, 9.9.9.9"))
        self.assertEqual(list(profiles), ["wifi"])
        self.assertIn("dns=1.1.1.1;9.9.9.9;", profiles["wifi"])

    def test_hotspot(self):
        profile = prepare.network_profiles(values(HOTSPOT_NAME="Pi", HOTSPOT_PASSWORD="hunter22"))["hotspot"]
        for line in ("id=hotspot", "type=wifi", "mode=ap", "ssid=80;105;", "psk=hunter22", "method=shared"):
            self.assertIn(line + "\n", profile)


def read_with_bash(path, *names: str) -> list[str]:
    script = 'source "$1"; shift; for name; do printf "%s\\0" "${!name}"; done'
    result = subprocess.run(["bash", "-c", script, "-", path, *names], capture_output=True, text=True, check=True, env={"PATH": os.environ["PATH"]})
    return result.stdout.split("\0")[:-1]


@contextlib.contextmanager
def stand_ins():
    """The big letters and the Plymouth theme have their own tests and take a while."""
    theme = mock.Mock(write_theme=lambda splash, folder, upside_down: (folder / "pi-image.plymouth").write_text(f"{splash.theme} {upside_down}"))
    with mock.patch.dict("sys.modules", {"piimage.plymouth": theme, "piimage.banner": mock.Mock(banner=lambda text, colour: f"{text} {colour}")}):
        yield


class Everything(ProjectTest):
    def make(self, **changed: str) -> dict[str, str]:
        """Runs prepare() and returns name -> mode of all files."""
        self.out = self.temporary / "out"
        with stand_ins():
            prepare.prepare(values(**changed), self.project, self.out)
        return {str(path.relative_to(self.out)): f"{path.stat().st_mode & 0o777:o}" for path in self.out.rglob("*") if path.is_file()}

    def read(self, name: str) -> str:
        return (self.out / name).read_text()

    def test_small(self):
        files = self.make(SPLASH="default", WELCOME="0", DISABLE_WIFI="1")
        self.assertEqual(set(files), {"settings", "password.hash", "packages-lean", "packages-full"})
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.read("packages-lean"), "unattended-upgrades\n")
        self.assertEqual(self.read("packages-full"), "\n")
        self.assertRegex(self.read("password.hash"), r"^\$6\$[^$]+\$.{86}\n$")

    def test_animation_on_an_upside_down_screen(self):
        for rotation, upside_down in (("0", False), ("90", False), ("180", True)):
            self.make(SPLASH="ring", SCREEN_ROTATION=rotation)
            self.assertEqual(self.read("rootfs/usr/share/plymouth/themes/pi-image/pi-image.plymouth"), f"ring {upside_down}")

    def test_settings_survive_the_shell(self):
        text = "Kari's $(id) `id` \"Pi\" \\"
        self.make(SPLASH_TEXT=text, APPS="samba homeassistant", IMAGE_TYPE="lite")
        found = read_with_bash(self.out / "settings", "SPLASH_TEXT", "HAS_DESKTOP", "HAS_SPLASH", "CHOSEN_APPS", "OPEN_PORTS", "TARGET_HOSTNAME")
        ports = " ".join(APPS["samba"].ports + APPS["homeassistant"].ports)
        self.assertEqual(found, [text, "0", "1", "docker samba homeassistant", ports, "raspberrypi"])

    def test_secrets_stay_out_of_the_settings(self):
        secrets = {"FIRST_USER_PASS": "secret-login", "WPA_PASSWORD": "secret-wifi", "CONNECT_KEY": "rpuak_secret"}
        files = self.make(**secrets, WPA_ESSID="Home", APPS="samba")
        for name in ("settings", "packages-lean", "packages-full"):
            self.assertNotIn("secret", self.read(name))
        self.assertEqual(self.read("password"), "secret-login\n")
        self.assertEqual(self.read("connect.key"), "rpuak_secret")
        for name in ("password", "password.hash", "connect.key", "rootfs/etc/NetworkManager/system-connections/wifi.nmconnection"):
            self.assertEqual(files[name], "600", name)

    def test_the_password_is_only_there_for_apps_that_need_it(self):
        self.assertNotIn("password", self.make(APPS="git"))

    def test_settings_that_do_not_apply_are_off(self):
        self.make(ENABLE_SSH="0", FAIL2BAN="1", PUBKEY_ONLY_SSH="1", DARK_MODE="1")
        self.assertEqual(read_with_bash(self.out / "settings", "FAIL2BAN", "PUBKEY_ONLY_SSH", "DARK_MODE"), ["0", "0", "0"])
        self.assertNotIn("fail2ban", self.read("packages-lean"))

    def test_packages(self):
        self.put("packages.txt", "vim\ngit")
        self.make(APPS="git kodi", FIREWALL="1", KIOSK_URL="")
        self.assertEqual(self.read("packages-lean").split(), ["plymouth", "plymouth-label", "ufw", "unattended-upgrades", "git", "gh"])
        self.assertEqual(self.read("packages-full").split(), ["kodi", "vim", "git"])
        self.make(APPS="git", EXTRA_PACKAGES="htop, vim=2:9.1")
        self.assertEqual(self.read("packages-full").split(), ["vim", "git", "htop", "vim=2:9.1"])

    def test_lines_for_config_txt(self):
        self.assertNotIn("config-lines", self.make())
        self.make(EXTRA_CONFIG="dtoverlay=imx219;[pi5] ; dtoverlay=nothing-like-this,x=1;")
        boot = self.temporary / "pi/boot/firmware"
        (boot / "overlays").mkdir(parents=True)
        (boot / "overlays/imx219.dtbo").touch()
        (boot / "config.txt").write_text("[all]\n# Your settings\n[pi5]\ndtparam=pciex1_gen=3")
        result = subprocess.run(["bash", "-c", 'log() { echo "$1"; }; export -f log; exec bash -e 00-run.sh'], cwd=ROOT / "builder/stage-custom/04-yours", check=True, capture_output=True, text=True,
                                env={"PATH": "/usr/bin:/bin", "ROOTFS_DIR": str(self.temporary / "pi"), "PREPARED_DIR": str(self.out), "CUSTOMIZE_DIR": str(self.project / "nothing")})
        self.assertEqual((boot / "config.txt").read_text(), "[all]\n# Your settings\n[pi5]\ndtparam=pciex1_gen=3\n"
                                                            "[all]\n# Your own lines\ndtoverlay=imx219\n[pi5]\ndtoverlay=nothing-like-this,x=1\n[all]\n")
        self.assertEqual(result.stdout.count("Note:"), 1)
        self.assertIn("no overlay called nothing-like-this", result.stdout)

    def test_an_overlay_from_setup_sh_is_not_missing(self):
        self.put("setup.sh", 'touch "$PI/overlays/my-hat.dtbo"; cat "$PI/config.txt"\n')
        self.make(EXTRA_CONFIG="dtoverlay=my-hat;dtoverlay=nothing-like-this")
        boot = self.temporary / "pi/boot/firmware"
        (boot / "overlays").mkdir(parents=True)
        (boot / "config.txt").touch()
        in_image = 'log() { echo "$1"; }; on_chroot() { sed "s|/pi-image-build|$ROOTFS_DIR/pi-image-build|g" | bash -e; }; export -f log on_chroot; exec bash -e 00-run.sh'  # There is no chroot here
        result = subprocess.run(["bash", "-c", in_image], cwd=ROOT / "builder/stage-custom/04-yours", check=True, capture_output=True, text=True,
                                env={"PATH": "/usr/bin:/bin", "PI": str(boot), "ROOTFS_DIR": str(self.temporary / "pi"), "PREPARED_DIR": str(self.out), "CUSTOMIZE_DIR": str(self.project / "nothing")})
        self.assertTrue((boot / "overlays/my-hat.dtbo").exists())
        self.assertRegex(result.stdout, r"(?s)setup\.sh.*dtoverlay=my-hat\n.*Note: There is no overlay called nothing-like-this")  # setup.sh can change your lines
        self.assertEqual(result.stdout.count("Note:"), 1)

    def test_look(self):
        files = self.make(WELCOME_TEXT="Hello", IMAGE_TYPE="desktop")
        self.assertEqual(self.read("rootfs/usr/local/share/pi-image/banner"), "Hello #00e5a0\n")
        self.assertEqual(self.read("rootfs/usr/share/plymouth/themes/pi-image/pi-image.plymouth"), "orbit False")
        self.assertEqual(files["rootfs/usr/share/pi-image/wallpaper"], "644")

    def test_own_wallpaper(self):
        picture = io.BytesIO()
        Image.new("RGBA", (5000, 2500), "red").save(picture, "PNG")
        self.put("wallpaper.PNG", picture.getvalue())
        self.make(WALLPAPER="custom", IMAGE_TYPE="desktop")
        with Image.open(self.out / "rootfs/usr/share/pi-image/wallpaper") as result:
            self.assertEqual((result.format, result.size), ("JPEG", (3840, 1920)))

    def test_broken_wallpaper(self):
        self.put("wallpaper.jpg", "not a picture")
        with self.assertRaisesRegex(prepare.ProjectError, "Couldn't read the picture customize/wallpaper.jpg"):
            self.make(WALLPAPER="custom", IMAGE_TYPE="desktop")

    def test_kiosk(self):
        url = "https://example.com/a?b=$HOME&c='d'"
        files = self.make(KIOSK_URL=url, SCREEN_ROTATION="90", KIOSK_CURSOR="1")
        found = read_with_bash(self.out / "rootfs/etc/default/pi-kiosk", "KIOSK_URL", "KIOSK_ROTATE", "KIOSK_ZOOM", "KIOSK_CURSOR", "KIOSK_DARK")
        self.assertEqual(found, [url, "90", "1", "yes", "no"])
        self.assertIn("rootfs/usr/local/share/pi-kiosk/splash.png", files)
        with Image.open(self.out / "rootfs/usr/local/share/pi-kiosk/splash.png") as picture:
            self.assertEqual(picture.size, (1080, 1920))  # The page is upright on a turned screen
        self.assertIn("cage chromium wlr-randr curl", self.read("packages-lean"))

    def test_scripts_and_containers(self):
        self.put("first-boot.sh", "echo hi\r\n")
        self.put("setup.sh", "# nothing yet\n")
        self.put("apps/blog/docker-compose.yml", "services: {}")
        self.put("apps/blog/data/start", "#!/bin/sh").chmod(0o777)
        files = self.make()
        self.assertEqual(self.read("first-boot.sh"), "echo hi\n")
        self.assertNotIn("setup.sh", files)
        self.assertEqual(self.read("rootfs/opt/compose/blog/compose.yaml"), "services: {}")
        self.assertEqual(files["rootfs/opt/compose/blog/data/start"], "755")

    def test_folders_are_readable(self):
        old = os.umask(0o077)
        self.addCleanup(os.umask, old)
        self.make(WPA_ESSID="Home", KIOSK_URL="https://example.com")
        self.assertEqual({path.stat().st_mode & 0o777 for path in (self.out / "rootfs").rglob("*") if path.is_dir()}, {0o755})


class Catalogue(unittest.TestCase):
    def test_container_apps_have_a_compose_file(self):
        for key, app in APPS.items():
            if app.container:
                self.assertTrue((ROOT / f"builder/apps/{key}/compose.yaml").is_file(), key)

    def test_package_names(self):
        for key, app in APPS.items():
            self.assertTrue(all(re.fullmatch("[a-z0-9][a-z0-9+.-]+", name) for name in app.packages), key)

    def test_no_two_apps_use_the_same_port(self):
        ports = [port for app in APPS.values() for port in app.ports]
        self.assertEqual(sorted(ports), sorted(set(ports)))

    def test_the_firewall_knows_the_ports_of_docker_apps(self):
        for key, app in APPS.items():
            if app.container:
                published = re.findall(r'^ +- "(\d+):\d+(?:/(\w+))?"', (ROOT / f"builder/apps/{key}/compose.yaml").read_text(), re.M)
                for port, protocol in published:
                    self.assertTrue({f"{port}/{protocol or 'tcp'}", port} & set(app.ports), (key, port))


@unittest.skipUnless(shutil.which("perl") and shutil.which("openssl"), "needs what Raspberry Pi OS has")
class PasswordScripts(ProjectTest):
    PASSWORDS = "a'b", '-"$HOME \\', " æ`id` #%s ", "\U0001f600" * 6, "é" * 127

    def run_script(self, key, password):
        # Not in the real /opt
        script = (ROOT / f"builder/apps/{key}.password.sh").read_text().replace("/opt/compose", str(self.project / "customize"))
        file = self.put("password", password + "\n")
        user = pwd.getpwuid(os.getuid()).pw_name
        for _ in range(2):  # Running it again must be fine
            subprocess.run(["bash", "-e"], input=script, text=True, check=True,
                           env={"PATH": os.environ["PATH"], "PASSWORD_FILE": str(file), "FIRST_USER_NAME": user})
        return user

    def test_wireguard(self):
        for password in self.PASSWORDS:
            self.put("wireguard/data/x", "")
            self.run_script("wireguard", password)
            saved = (self.project / "customize/wireguard/data/password").read_text(encoding="utf-8").removesuffix("\n")
            self.assertGreaterEqual(len(saved), 12)
            self.assertEqual(saved.replace(password, ""), "")
        self.assertEqual(saved, password)  # Long enough already

    def test_frigate(self):
        for password in self.PASSWORDS:
            user = self.run_script("frigate", password)
            with contextlib.closing(sqlite3.connect(self.project / "customize/frigate/data/config/frigate.db")) as db:
                [(name, saved)] = db.execute('SELECT username, password_hash FROM "user"')
            kind, rounds, salt, key = saved.split("$")
            self.assertEqual((name, kind), (user, "pbkdf2_sha256"))
            self.assertEqual(base64.b64decode(key), hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(rounds)))

    def test_nextcloud(self):
        for password in self.PASSWORDS:
            self.put("nextcloud/data/setup/x", "")
            self.run_script("nextcloud", password)
            saved = (self.project / "customize/nextcloud/data/setup/password.hash").read_text().strip()
            again = subprocess.run(["perl", "-e", "print crypt(<STDIN>, shift)", saved], input=password.encode(), capture_output=True, check=True)
            self.assertRegex(saved, r"^\$2y\$10\$.{53}$")
            self.assertEqual(again.stdout.decode(), saved)


if __name__ == "__main__":
    unittest.main()
