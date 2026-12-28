import gzip
import io
import lzma
from unittest import mock
from urllib.error import HTTPError

from support import ProjectTest, values

from piimage import packages, prepare

# How pi-gen says where the packages are: now, and in bookworm and older
SOURCES = {
    "debian.sources": """\
Types: deb
URIs: http://deb.debian.org/debian/
Suites: RELEASE RELEASE-updates
Components: main contrib non-free-firmware
Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp

Types: deb
URIs: http://deb.debian.org/debian-security/
Suites: RELEASE-security
Components: main
""",
    "raspi.sources": "Types: deb\nURIs: http://archive.raspberrypi.com/debian/\nSuites: RELEASE\nComponents: main\n",
    "51cache": 'Acquire::http { Proxy "APT_PROXY"; };\n',
}
OLD_SOURCES = {
    "sources.list": "deb [ arch=armhf ] http://raspbian.raspberrypi.com/raspbian/ RELEASE main rpi\n#deb-src http://raspbian.raspberrypi.com/raspbian/ RELEASE main rpi\n",
    "raspi.list": "deb http://archive.raspberrypi.com/debian/ RELEASE main\n",
}
LISTS = {
    "archive.raspberrypi.com/debian/dists/forky/main/binary-arm64/Packages.gz": "Package: rpi-swap\nProvides: dphys-swapfile, swap-tool (= 1.2)\nDepends: ack\n",
    "deb.debian.org/debian/dists/forky/main/binary-arm64/Packages.xz": "Package: vim\nDescription: editor\n Package: not-a-name\n",
    "deb.debian.org/debian/dists/forky/contrib/binary-arm64/Packages.xz": "Package: libretro-snes9x\n",
    "deb.debian.org/debian/dists/forky/non-free-firmware/binary-arm64/Packages.xz": "Package: firmware-zd1211\n",
    "deb.debian.org/debian-security/dists/forky-security/main/binary-arm64/Packages.gz": "Package: new-one\n",
}
EVERYTHING = {name for app in packages.APPS.values() for name in app.packages} | {name for _, names in packages.FEATURES for name in names.split()} | {packages.DESKTOP}


class Packages(ProjectTest):
    def pigen(self, files: dict[str, str]):
        folder = self.temporary / "pi-gen/stage0/00-configure-apt/files"
        folder.mkdir(parents=True)
        for name, text in files.items():
            (folder / name).write_text(text)
        return self.temporary / "pi-gen"

    def fit(self, *without: str, **changed: str) -> list[str]:
        self.prepared, chosen = self.temporary / "prepared", values(**{"SPLASH": "default"} | changed)
        prepare.prepare(chosen, self.project, self.prepared)
        return packages.fit(chosen, prepare.all_apps(chosen, self.project), "forky", EVERYTHING - set(without), self.prepared)

    def lean(self) -> list[str]:
        return (self.prepared / "packages-lean").read_text().split()

    def test_reads_the_archives(self):
        def answer(address, timeout):
            name = address.removeprefix("http://")
            if name not in LISTS:
                raise HTTPError(address, 404, "Not found", None, None)
            return io.BytesIO((gzip if name.endswith(".gz") else lzma).compress(LISTS[name].encode()))

        pigen, opener = self.pigen(SOURCES), mock.Mock(open=mock.Mock(side_effect=answer))
        with mock.patch.object(packages.urllib.request, "build_opener", return_value=opener):
            found = packages.available(pigen, "forky", "arm64", "", self.temporary)
            self.assertEqual(found, {"rpi-swap", "dphys-swapfile", "swap-tool", "vim", "libretro-snes9x", "firmware-zd1211", "new-one"})
            asked = opener.open.call_count
            self.assertEqual(packages.available(pigen, "forky", "arm64", "", self.temporary), found)
            self.assertEqual(opener.open.call_count, asked)  # Not again on the same day
            self.assertIsNone(packages.available(pigen, "duke", "arm64", "", self.temporary))  # Not in these archives
            for problem in (OSError, lambda *_, **__: io.BytesIO(b"<html>Log in to the Wi-Fi</html>"), lambda *_, **__: io.BytesIO(b"")):
                opener.open.side_effect = problem
                self.assertIsNone(packages.available(pigen, "forky", "armhf", "", self.temporary))

    def test_where_pigen_looks(self):
        pigen = self.pigen(OLD_SOURCES)
        raspberry, raspbian = "http://archive.raspberrypi.com/debian/dists/bookworm/main", "http://raspbian.raspberrypi.com/raspbian/dists/bookworm"
        self.assertEqual(packages.lists(pigen, "bookworm", "armhf"),
                         [f"{raspberry}/binary-armhf/Packages", f"{raspbian}/main/binary-armhf/Packages", f"{raspbian}/rpi/binary-armhf/Packages"])
        self.assertEqual(packages.lists(pigen, "bookworm", "arm64"), [f"{raspberry}/binary-arm64/Packages"])
        with mock.patch.object(packages.urllib.request, "build_opener"):  # pi-gen has them somewhere else
            self.assertIsNone(packages.available(self.temporary, "bookworm", "arm64", "", self.temporary))

    def own(self, wanted: str, arch: str = "arm64", **known: set[str] | None) -> str:
        """What is wrong with these packages"""
        known = {"arm64": {"vim", "vi", "topp", "htop", "python3-pip", "g++", "awk", "nano", "docker-cli"}, "armhf": {"vim", "linux-image-rpi-v7"}} | known
        try:
            packages.check_own(dict.fromkeys(wanted.split(), "packages.txt"), arch, "trixie", known.get)
        except packages.Missing as problem:
            return str(problem)
        return ""

    def test_your_own_packages(self):
        self.assertEqual(self.own("vim=2:9.1 htop/trixie g++ awk linux-image-rpi-v7 linux-image-rpi-v7:armhf vim:any nano-"), "")
        self.assertEqual(self.own("htop:arm64 htop", "armhf"), "")
        for wanted, guess in (("vmi", "vim"), ("htopp", "htop"), ("python-pip", "python3-pip"), ("pyton3pip", "python3-pip"), ("dokcer-cli=1", "docker-cli"), ("htop:armhf", "htop")):
            self.assertEqual(self.own(f"vim {wanted}"), f'There is no package called "{wanted.split("=")[0].split(":")[0]}" in Raspberry Pi OS trixie. '
                                                        f'Did you mean "{guess}"? Change it in packages.txt.')
        self.assertRegex(self.own("qwertyuiop vmi"), '"qwertyuiop".*search on https://packages.debian.org.*"vmi"')

    def test_when_the_archives_cannot_be_reached(self):
        self.assertEqual(self.own("nothing", arm64=None), "")
        self.assertEqual(self.own("nothing", armhf=None), "")  # It could be there

    def test_everything_is_there(self):
        self.assertEqual(self.fit(APPS="docker samba terminal gpio"), [])
        self.assertIn("docker-cli", self.lean())

    def test_leaves_out_extras(self):
        self.assertEqual(self.fit("fastfetch", APPS="terminal"), ["Raspberry Pi OS forky doesn't have fastfetch, so Better terminal comes without that."])
        self.assertIn("btop", self.lean())
        self.assertNotIn("fastfetch", self.lean())
        (note,) = self.fit("wlr-randr", "curl", KIOSK_URL="https://x.org")
        self.assertIn("doesn't have wlr-randr, curl, which one of your settings uses", note)
        self.assertNotIn("curl", self.lean())

    def test_part_of_another_package(self):
        self.assertEqual(self.fit("docker-cli", APPS="docker"), [])
        self.assertNotIn("docker-cli", self.lean())

    def test_what_cannot_work(self):
        for without, changed, message in (
            ("scratch3", {"APPS": "scratch", "IMAGE_TYPE": "desktop"}, "Scratch isn't available for Raspberry Pi OS forky"),
            ("cage", {"KIOSK_URL": "https://x.org"}, "the package cage"),
            ("chromium", {"KIOSK_URL": "https://x.org"}, "the package chromium"),
            ("docker-compose", {"APPS": "pihole"}, "Docker isn't available for Raspberry Pi OS forky"),
        ):
            with self.subTest(message), self.assertRaisesRegex(packages.Missing, message):
                self.fit(without, **changed)
        self.assertEqual(self.fit("scratch3", "cage"), [])

    def test_another_desktop(self):
        (note,) = self.fit(packages.DESKTOP, IMAGE_TYPE="desktop")
        self.assertIn("keeps Raspberry Pi's own look", note)
