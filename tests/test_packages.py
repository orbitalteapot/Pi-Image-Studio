import gzip
import io
from unittest import mock

from support import ProjectTest, values

from piimage import packages, prepare

LISTS = {
    "archive.raspberrypi.com/debian/dists/forky/main": "Package: rpi-swap\nProvides: dphys-swapfile, swap-tool (= 1.2)\nDepends: ack\n",
    "deb.debian.org/debian/dists/forky/main": "Package: vim\nDescription: editor\n Package: not-a-name\n",
    "deb.debian.org/debian/dists/forky/contrib": "",
    "deb.debian.org/debian/dists/forky/non-free": "Package: libretro-snes9x\n",
}
EVERYTHING = {name for app in packages.APPS.values() for name in app.packages} | {name for _, names in packages.FEATURES for name in names.split()} | {packages.DESKTOP}


class Packages(ProjectTest):
    def fit(self, *without: str, extra: str = "", **changed: str) -> list[str]:
        self.put("packages.txt", extra)
        self.prepared, chosen = self.temporary / "prepared", values(**{"SPLASH": "default"} | changed)
        prepare.prepare(chosen, self.project, self.prepared)
        return packages.fit(chosen, self.project, prepare.all_apps(chosen, self.project), "forky", EVERYTHING - set(without), self.prepared)

    def lean(self) -> list[str]:
        return (self.prepared / "packages-lean").read_text().split()

    def test_reads_the_archives(self):
        def answer(address, timeout):
            return io.BytesIO(gzip.compress(LISTS[address.removeprefix("http://").removesuffix("/binary-arm64/Packages.gz")].encode()))

        opener = mock.Mock(open=mock.Mock(side_effect=answer))
        with mock.patch.object(packages.urllib.request, "build_opener", return_value=opener):
            found = packages.available("forky", "arm64", "", self.temporary)
            self.assertEqual(found, {"rpi-swap", "dphys-swapfile", "swap-tool", "vim", "libretro-snes9x"})
            self.assertEqual(packages.available("forky", "arm64", "", self.temporary), found)
            self.assertEqual(opener.open.call_count, 4)  # Not again on the same day
            opener.open.side_effect = OSError
            self.assertIsNone(packages.available("duke", "arm64", "", self.temporary))

    def test_everything_is_there(self):
        self.assertEqual(self.fit(APPS="docker samba terminal gpio"), [])
        self.assertIn("docker-cli", self.lean())

    def test_leaves_out_extras(self):
        self.assertEqual(self.fit("fastfetch", APPS="terminal"), ["Raspberry Pi OS forky doesn't have fastfetch, so Better terminal comes without that."])
        self.assertIn("btop", self.lean())
        self.assertNotIn("fastfetch", self.lean())

    def test_part_of_another_package(self):
        self.assertEqual(self.fit("docker-cli", APPS="docker"), [])
        self.assertNotIn("docker-cli", self.lean())

    def test_what_cannot_work(self):
        for without, extra, changed, message in (
            ("scratch3", "", {"APPS": "scratch", "IMAGE_TYPE": "desktop"}, "Scratch isn't available for Raspberry Pi OS forky"),
            ("cage", "", {"KIOSK_URL": "https://x.org"}, "the package cage"),
            ("", "vmi", {}, 'no package called "vmi"'),
        ):
            with self.subTest(message), self.assertRaisesRegex(packages.Missing, message):
                self.fit(without, extra=extra, **changed)
        self.assertEqual(self.fit("scratch3", "cage", extra="git=1:2.47 gh:arm64"), [])

    def test_another_desktop(self):
        (note,) = self.fit(packages.DESKTOP, IMAGE_TYPE="desktop")
        self.assertIn("keeps Raspberry Pi's own look", note)
