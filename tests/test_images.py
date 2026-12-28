"""The finished images in output/: none replaces another, each keeps its guide, and "Your images" in Studio."""

import json
import os
import shutil
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import test_build
import test_studio
from support import ProjectTest
from test_ssh_keys import ED25519, RSA

from piimage import images, setups

DAY = f"mypi-lite-arm64-{date.today()}"


class Made(test_build.Building):
    """With the pretended pi-gen of the other tests, but without repeating those."""

    def setUp(self):
        super().setUp()
        self.output = self.project / "output"

    def names(self) -> set[str]:
        return {path.name for path in self.output.iterdir()} - {"build.log", "START-HERE.html", images.SETUPS}

    def test_two_on_one_day(self):
        first = self.build(TARGET_HOSTNAME="mypi")
        (self.output / images.beside(first, ".info").name).write_text("what was in the first one")
        os.utime(first, (1, 1))
        second = self.build(TARGET_HOSTNAME="mypi", APPS="cockpit")
        self.assertEqual((first.name, second.name), (f"{DAY}.img.xz", f"{DAY}-2.img.xz"))
        self.assertEqual(self.events[-1]["image"], second.name)
        self.assertEqual(self.names(), {f"{DAY}{more}{ending}" for more in ("", "-2") for ending in (".img.xz", ".html", ".info")})
        self.assertEqual(images.beside(first, ".info").read_text(), "what was in the first one")
        self.assertEqual(images.beside(second, ".info").read_text(), "info\n")
        guides = [images.beside(image, ".html").read_text() for image in (first, second)]
        self.assertEqual(["Cockpit" in guide for guide in guides], [False, True])
        self.assertIn(f"<code>{second.name}</code>", guides[1])
        self.assertEqual((self.output / images.START_HERE).read_text(), guides[1])
        self.assertEqual(self.build(TARGET_HOSTNAME="mypi").name, f"{DAY}-3.img.xz")

    def test_remembers_the_setup(self):
        self.build(TARGET_HOSTNAME="mypi")
        with setups.alone(self.project):
            setups.switch(self.project, "Workshop", new=True)
        self.build(TARGET_HOSTNAME="mypi")
        self.assertEqual({image["file"]: image["setup"] for image in images.describe(self.project)}, {f"{DAY}.img.xz": "My Pi", f"{DAY}-2.img.xz": "Workshop"})
        with setups.alone(self.project):
            setups.rename(self.project, "workshop", "Shed")
            setups.rename(self.project, "My Pi", "Kitchen")
        self.assertEqual(images.setups(self.project), {f"{DAY}.img.xz": "Kitchen", f"{DAY}-2.img.xz": "Shed"})

    def test_several_ssh_keys_become_lines(self):
        self.pigen_does(f'printf "%s\\n" "$PUBKEY_SSH_FIRST_USER" > {self.work}/keys')
        self.build(PUBKEY_SSH_FIRST_USER=f"{ED25519}, {RSA}")
        self.assertEqual((self.work / "keys").read_text(), f"{ED25519}\n{RSA}\n")


for name in dir(test_build.Building):  # They already run in test_build.py
    if name.startswith("test_"):
        setattr(Made, name, None)


class Folder(ProjectTest):
    def setUp(self):
        super().setUp()
        self.output = self.project / "output"
        (self.output / "kernel").mkdir(parents=True)

    def make(self, name: str, seconds: int = 1000, *beside: str) -> Path:
        path = self.output / name
        path.write_text("image")
        os.utime(path, (seconds, seconds))
        for ending in beside:
            images.beside(path, ending).write_text(f"{ending} of {name}")
        return path

    def test_free_names(self):
        for taken, wanted, found in (
            ([], "a-lite-arm64-2026-01-02.img", "a-lite-arm64-2026-01-02.img"),
            (["a-lite-arm64-2026-01-02.zip"], "a-lite-arm64-2026-01-02.img.gz", "a-lite-arm64-2026-01-02-2.img.gz"),  # They would share a guide
            (["a-lite-arm64-2026-01-02.html"], "a-lite-arm64-2026-01-02.img", "a-lite-arm64-2026-01-02-2.img"),  # You moved the image, and keep the guide
            (["a-lite-arm64-2026-01-02.img", "a-lite-arm64-2026-01-02-2.img"], "a-lite-arm64-2026-01-02.img", "a-lite-arm64-2026-01-02-3.img"),
            (["a.b-lite-arm64-2026-01-02.img"], "a-lite-arm64-2026-01-02.img", "a-lite-arm64-2026-01-02.img"),
        ):
            for name in taken:
                (self.output / name).touch()
            self.assertEqual(images.free_name(self.output, wanted).name, found)
            for name in taken:
                (self.output / name).unlink()

    def test_only_what_this_program_made(self):
        self.make("old-lite-arm64-2025-01-02.img.xz", 1000)
        self.make("new.pi_1-desktop-armhf-2026-01-02-12.zip", 2000, ".html", ".info")
        for name in ("holiday.zip", "raspios-trixie-arm64-lite.img.xz", "x-lite-arm64-2026-01-02.img.xz.partial", "build.log", "boot-preview.webp", "kernel/linux-image-6.18_1_arm64.deb"):
            (self.output / name).write_text("mine")
        (self.output / "folder-lite-arm64-2026-01-02.img").mkdir()
        (self.output / "link-lite-arm64-2026-01-02.img").symlink_to("holiday.zip")
        self.assertEqual(images.describe(self.project), [
            {"file": "new.pi_1-desktop-armhf-2026-01-02-12.zip", "type": "desktop", "arch": "armhf", "made": 2000, "bytes": 5, "setup": "", "guide": True},
            {"file": "old-lite-arm64-2025-01-02.img.xz", "type": "lite", "arch": "arm64", "made": 1000, "bytes": 5, "setup": "", "guide": False}])
        for name in ("../config.env", "holiday.zip", "build.log", "kernel/linux-image-6.18_1_arm64.deb", "link-lite-arm64-2026-01-02.img", ""):
            self.assertIsNone(images.find(self.project, name), name)

    def test_a_damaged_list_of_setups(self):
        image = self.make("a-lite-arm64-2026-01-02.img")
        for text in ("", "[]", "{", '{"a-lite-arm64-2026-01-02.img": 1}'):
            (self.output / images.SETUPS).write_text(text)
            self.assertEqual(images.describe(self.project)[0]["setup"], "", text)
        images.remember(image, self.project, "Kåk")
        self.assertEqual(images.describe(self.project)[0]["setup"], "Kåk")

    def test_delete(self):
        first, second, third = (self.make(f"pi-lite-arm64-2026-01-0{day}.img.xz", day, ".html", ".info") for day in (1, 2, 3))
        start = self.output / images.START_HERE
        shutil.copy(images.beside(third, ".html"), start)
        images.save_setups(self.project, {first.name: "My Pi", second.name: "Shed"})
        images.delete(self.project, second)
        self.assertEqual(images.setups(self.project), {first.name: "My Pi"})
        self.assertEqual(start.read_text(), f".html of {third.name}")
        self.assertEqual({path.name.split(".")[0] for path in self.output.glob("pi-*")}, {"pi-lite-arm64-2026-01-01", "pi-lite-arm64-2026-01-03"})
        images.delete(self.project, third)
        self.assertEqual(start.read_text(), f".html of {first.name}")
        images.delete(self.project, first)
        self.assertEqual({path.name for path in self.output.iterdir()}, {"kernel", images.SETUPS})

    def test_an_image_that_you_unpacked(self):
        """It has the same guide, so that stays as long as one of them is there."""
        self.make("old-lite-arm64-2026-01-01.img.xz", 1, ".html", ".info")
        packed = self.make("pi-lite-arm64-2026-01-02.img.xz", 2, ".html", ".info")
        for ending in (".img", ".zip"):
            unpacked = self.make(f"pi-lite-arm64-2026-01-02{ending}", 3)
            shutil.copy(images.beside(packed, ".html"), self.output / images.START_HERE)
            images.save_setups(self.project, {packed.name: "My Pi", unpacked.name: "My Pi"})
            images.delete(self.project, unpacked)
            self.assertEqual([(image["file"], image["guide"], image["setup"]) for image in images.describe(self.project)],
                             [(packed.name, True, "My Pi"), ("old-lite-arm64-2026-01-01.img.xz", True, "")])
            self.assertTrue(images.beside(packed, ".info").exists())
            self.assertEqual((self.output / images.START_HERE).read_text(), f".html of {packed.name}")
        images.delete(self.project, packed)
        self.assertEqual((self.output / images.START_HERE).read_text(), ".html of old-lite-arm64-2026-01-01.img.xz")
        self.assertEqual(list(self.output.glob("pi-*")), [])

    def test_an_image_that_is_open_in_another_program(self):
        """Windows doesn't let you delete it then."""
        image = self.make("pi-lite-arm64-2026-01-02.img", 1, ".html")
        images.save_setups(self.project, {image.name: "My Pi"})
        with mock.patch.object(Path, "unlink", side_effect=PermissionError), self.assertRaises(PermissionError):
            images.delete(self.project, image)
        self.assertEqual([(found["setup"], found["guide"]) for found in images.describe(self.project)], [("My Pi", True)])

    def test_a_guide_from_an_older_version_stays(self):
        self.make("a-lite-arm64-2026-01-02.img")
        (self.output / images.START_HERE).write_text("of an older one")
        images.delete(self.project, self.output / "a-lite-arm64-2026-01-02.img")
        self.assertTrue((self.output / images.START_HERE).exists())


class InStudio(test_studio.StudioTest):
    NAME = "pi-lite-arm64-2026-01-02.img.xz"
    build = f'emit(type="done", image="{NAME}", megabytes=612, minutes=35)'

    def setUp(self):
        super().setUp()
        self.output = self.project / "output"
        self.output.mkdir()
        self.image = self.output / self.NAME
        self.image.write_text("image")
        images.beside(self.image, ".html").write_text("<!doctype html><style>p{}</style>My guide")
        images.beside(self.image, ".info").write_text("packages")

    def test_list_and_guide(self):
        found = self.json("GET", "/api/images")["images"]
        self.assertEqual([(image["file"], image["guide"]) for image in found], [(self.NAME, True)])
        status, page = self.ask("GET", f"/api/images/guide?file={self.NAME}")
        self.assertEqual((status, page[-8:]), (200, b"My guide"))
        policy = self.answer.getheader("Content-Security-Policy")
        self.assertRegex(policy, "default-src 'none'.*; sandbox ")
        self.assertNotIn("script", policy)
        for name in ("", "../config.env", "build.log", "other-lite-arm64-2026-01-02.img.xz"):
            self.assertEqual(self.ask("GET", f"/api/images/guide?file={name}")[0], 404, name)
        self.assertEqual(self.ask("GET", f"/api/images/guide?file={self.NAME}", Sec_Fetch_Site="cross-site")[0], 403)
        self.ask("GET", "/api/images")
        self.assertNotIn("unsafe", self.answer.getheader("Content-Security-Policy"))

    def test_delete(self):
        self.json("POST", "/api/save", {"values": {"FIRST_USER_NAME": "kari", "FIRST_USER_PASS": "hunter22"}})
        self.json("POST", "/api/build", {})
        self.server.studio.build.reader.join(10)
        self.assertEqual(self.json("GET", "/api/start")["build"]["state"], "done")
        (self.output / "holiday.zip").write_text("mine")
        for name in ("holiday.zip", "../config.env", "kernel"):
            self.json("POST", "/api/images/delete", {"file": name})
        self.assertTrue((self.output / "holiday.zip").exists() and self.config.exists())
        self.json("POST", "/api/images/delete", {}, status=400)
        self.assertEqual(self.ask("POST", "/api/images/delete", {"file": self.NAME}, Origin="https://evil.example")[0], 403)
        self.assertEqual(self.json("POST", "/api/images/delete", {"file": self.NAME}), {"images": []})
        self.assertEqual([path.name for path in self.output.iterdir()], ["holiday.zip"])
        self.assertEqual(self.json("GET", "/api/start")["build"]["state"], "idle")


class FailedInStudio(test_studio.StudioTest):
    build = f"""
emit(type="log", line="pi-gen {"a" * 40}")
emit(type="failed", message="Setting up X didn't work.", log=["hello kari, it is hunter22", "last line"])
"""

    def test_report(self):
        self.json("GET", "/api/build/report", status=404)
        self.json("POST", "/api/save", {"values": {"FIRST_USER_NAME": "kari", "FIRST_USER_PASS": "hunter22"}})
        self.json("POST", "/api/build", {})
        self.server.studio.build.reader.join(10)
        url = self.json("GET", "/api/build/report?app=1")["url"]
        self.assertIn("a" * 40, url)
        self.assertIn("&log=hello+%5Bremoved%5D%2C+it+is+%5Bremoved%5D%0Alast+line", url)
        self.assertNotRegex(json.dumps(url), "kari|hunter22")


if __name__ == "__main__":
    unittest.main()
