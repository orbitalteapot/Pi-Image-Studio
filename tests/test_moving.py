import contextlib
import importlib.util
import io
import json
import os
import pwd
import shutil
import subprocess
import tarfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest import mock

from support import ROOT, ProjectTest

loader = SourceFileLoader("moving", str(ROOT / "builder/stage-custom/02-features/files/pi-backup"))
moving = importlib.util.module_from_spec(importlib.util.spec_from_loader("moving", loader))
loader.exec_module(moving)

OLD = {"name": "pi", "uid": os.getuid(), "gid": os.getgid()}
NEW = pwd.struct_passwd(("kari", "x", os.getuid(), os.getgid(), "", "/home/kari", "/bin/bash"))


class Moving(ProjectTest):
    """From one folder with a system in it to another"""

    def setUp(self):
        super().setUp()
        self.old, self.new = self.temporary / "old", self.temporary / "new"
        self.write(self.old, "etc/passwd", "root:x:0:0::/root:/bin/bash\npi:x:1000:1000::/home/pi:/bin/bash\n")
        for root, user in ((self.old, "pi"), (self.new, "kari")):
            (root / "home" / user).mkdir(parents=True)

    def write(self, root: Path, path: str, content: str) -> Path:
        file, time = root / path, 1_500_000_000 if root == self.old else 1_600_000_000
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)
        os.utime(file, (time, time))
        return file

    def card(self) -> tuple:
        card = moving.Card(self.old)
        with contextlib.redirect_stdout(io.StringIO()):
            return card, card.contents()

    def move(self, part: str = "home", source=None) -> moving.Copier:
        if not source:
            source, contents = self.card()
            self.assertIn(part, contents["parts"])
        copier = moving.Copier(part, OLD, NEW, moving.Progress(1), self.new)
        for _, files in source.files([part]):
            copier.copy(files)
        return copier

    def read(self, path: str) -> str:
        return (self.new / path).read_text()

    def test_home_folder(self):
        self.write(self.old, "home/pi/My files/a & b.txt", "old")
        self.write(self.old, "home/pi/.cache/big", "x")
        self.write(self.old, "home/pi/.local/share/Trash/files/x", "x")
        self.write(self.old, "home/pi/both.txt", "old")
        self.write(self.new, "home/kari/both.txt", "new")
        (self.old / "home/pi/link").symlink_to("My files")
        os.link(self.old / "home/pi/both.txt", self.old / "home/pi/second name")
        copier = self.move()
        self.assertEqual(copier.failed, [])
        self.assertEqual(self.read("home/kari/My files/a & b.txt"), "old")
        self.assertEqual(self.read("home/kari/both.txt"), "old")
        self.assertEqual(self.read("home/kari/pi-restore-kept/both.txt"), "new")
        self.assertEqual(os.readlink(self.new / "home/kari/link"), "My files")
        self.assertTrue((self.new / "home/kari/second name").samefile(self.new / "home/kari/both.txt"))
        self.assertFalse((self.new / "home/kari/.cache").exists() or (self.new / "home/kari/.local/share/Trash").exists())

    def test_a_second_time_changes_nothing(self):
        self.write(self.old, "home/pi/both.txt", "old")
        self.write(self.new, "home/kari/both.txt", "new")
        self.write(self.old, "home/pi/.bashrc", "old")
        self.write(self.new, "home/kari/.bashrc", "new")
        self.move()
        before = sorted((str(path), path.lstat().st_ino) for path in self.new.rglob("*"))
        self.move()
        self.assertEqual(sorted((str(path), path.lstat().st_ino) for path in self.new.rglob("*")), before)

    def test_what_the_new_image_keeps(self):
        self.write(self.old, "home/pi/.bashrc", "old")
        self.write(self.new, "home/kari/.bashrc", "new")
        self.write(self.old, "home/pi/.ssh/authorized_keys", "key a\nkey b\n")
        self.write(self.new, "home/kari/.ssh/authorized_keys", "key c\nkey a\n")
        self.move()
        self.assertEqual(self.read("home/kari/.bashrc"), "new")
        self.assertEqual(self.read("home/kari/pi-restore-kept/.bashrc"), "old")
        self.assertEqual(self.read("home/kari/.ssh/authorized_keys"), "key c\nkey a\nkey b\n")

    def test_folder_that_is_a_link_now(self):
        self.write(self.old, "home/pi/Games/a.rom", "old")
        (self.new / "srv/shared/Games").mkdir(parents=True)
        (self.new / "home/kari/Games").symlink_to(self.new / "srv/shared/Games")
        self.move()
        self.assertEqual(self.read("srv/shared/Games/a.rom"), "old")

    def test_app_data_is_replaced_as_a_whole(self):
        self.write(self.old, "opt/compose/ha/compose.yaml", "old")
        self.write(self.old, "opt/compose/ha/data/db", "old")
        self.write(self.new, "opt/compose/ha/compose.yaml", "new")
        self.write(self.new, "opt/compose/ha/data/db", "new")
        self.write(self.new, "opt/compose/ha/data/db-wal", "new")
        copier = self.move("docker:ha")
        self.assertEqual(self.read("opt/compose/ha/data/db"), "new")  # Until everything is there
        moving.keep_new_settings(copier)
        copier.swap()
        folder = self.new / "opt/compose/ha"
        self.assertEqual({str(path.relative_to(folder)): path.read_text() for path in folder.rglob("*") if path.is_file()},
                         {"compose.yaml": "new", "compose.yaml.old": "old", "data/db": "old"})
        self.assertEqual(self.read("home/kari/pi-restore-kept/opt/compose/ha/data/db-wal"), "new")

    def test_the_data_of_a_docker_app_still_opens(self):
        self.write(self.old, "opt/compose/x/compose.yaml", "image: nextcloud:36\n")
        self.write(self.old, "opt/compose/x/compose.yaml.old", "image: nextcloud:34\n")  # From an earlier move
        self.write(self.old, "opt/compose/x/.env", "PI_NAME=old\nDATABASE_PASSWORD=old\n")
        self.write(self.new, "opt/compose/x/compose.yaml", "image: nextcloud:35 # One\nimage: nextcloud:35\nimage: redis:8\n")
        self.write(self.new, "opt/compose/x/.env", "DATABASE_PASSWORD=new\nPI_NAME=new\n").chmod(0o600)
        copier = self.move("docker:x")
        moving.keep_new_settings(copier)
        copier.swap()
        self.assertEqual(self.read("opt/compose/x/.env"), "PI_NAME=new\nDATABASE_PASSWORD=old\n")
        self.assertEqual((self.new / "opt/compose/x/.env").stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.read("opt/compose/x/compose.yaml"), "image: nextcloud:36 # One\nimage: nextcloud:36\nimage: redis:8\n")

    def test_programs_in_the_home_folder_are_on_their_own(self):
        self.write(self.old, "home/pi/.kodi/userdata/db", "old")
        self.assertEqual(list(self.card()[1]["parts"]), ["kodi", "home"])
        self.move()
        self.assertFalse((self.new / "home/kari/.kodi").exists())

    def test_docker_volumes(self):
        for name in ("shop", "shop_test"):
            self.write(self.old, f"opt/compose/{name}/compose.yaml", "")
        for name in ("shop_db", "shop_test_db", "other", "0" * 64):
            (self.old / f"var/lib/docker/volumes/{name}/_data").mkdir(parents=True)
        parts = list(self.card()[1]["parts"])
        self.assertEqual(parts, ["docker:shop", "volume:shop_db", "docker:shop_test", "volume:shop_test_db", "volume:other", "home"])
        self.assertEqual(moving.group(parts, ["shop", "shop_test"]),
                         [["docker:shop", "volume:shop_db"], ["docker:shop_test", "volume:shop_test_db"], ["volume:other"], ["home"]])

    def test_empty_parts_of_files_take_no_space(self):
        path = self.old / "home/pi/disk"
        with open(path, "wb") as file:
            file.seek(50_000_000)
            file.write(b"end")
        self.move()
        copy = self.new / "home/kari/disk"
        self.assertEqual(copy.stat().st_size, 50_000_003)
        self.assertEqual(copy.read_bytes()[-4:], b"\0end")
        self.assertLess(copy.stat().st_blocks * 512, 1_000_000)

    def test_full_card(self):
        self.write(self.old, "home/pi/both.txt", "old")
        self.write(self.new, "home/kari/both.txt", "new")
        with mock.patch.object(moving.Copier, "write", side_effect=OSError(28, "No space left on device")), self.assertRaisesRegex(moving.Problem, "card is full"):
            self.move()
        self.assertEqual({path.name for path in (self.new / "home/kari").iterdir()}, {"both.txt"})
        self.assertEqual(self.read("home/kari/both.txt"), "new")

    def test_backup_cannot_write_elsewhere(self):
        (self.new / "etc").mkdir()
        entries = []
        for name, kind, target in (("home", tarfile.DIRTYPE, ""), ("home/x", tarfile.SYMTYPE, str(self.new / "etc")), ("home/x/passwd", tarfile.REGTYPE, ""),
                                   ("home/../../etc/shadow", tarfile.REGTYPE, ""), ("home/fine", tarfile.REGTYPE, "")):
            info = tarfile.TarInfo(name)
            info.type, info.linkname, info.mode, info.uid, info.gid = kind, target, 0o755, OLD["uid"], OLD["gid"]
            entries.append((info, lambda: io.BytesIO()))
        source = mock.Mock(files=lambda parts: [("home", entries)])
        copier = self.move(source=source)
        self.assertEqual(list((self.new / "etc").iterdir()), [])
        self.assertEqual(len(copier.failed), 2)
        self.assertTrue((self.new / "home/kari/fine").exists())

    def test_backup_and_back(self):
        if not shutil.which("zstd"):  # It is always there on the Pi, but not in our container
            (self.temporary / "zstd").write_text("#!/bin/sh\nexec cat\n")
            (self.temporary / "zstd").chmod(0o755)
            self.enterContext(mock.patch.dict(os.environ, {"PATH": f"{self.temporary}:{os.environ['PATH']}"}))
        self.write(self.old, "home/pi/Bjørn/a.txt", "old")
        os.link(self.old / "home/pi/Bjørn/a.txt", self.old / "home/pi/b.txt")
        with open(self.old / "home/pi/latin\udce6", "wb") as file:
            file.write(os.urandom(3_000_000))
        card, contents = self.card()
        folder = self.temporary / "pi-backup-old-1"
        folder.mkdir()
        with mock.patch.object(moving, "PIECE", 1_000_000):
            contents["pieces"] = moving.write_archive(folder, card, list(contents["parts"]), moving.Progress(1))
        self.assertEqual(len(contents["pieces"]), 4)
        (folder / moving.BACKUP).write_text(json.dumps(contents))
        found, = moving.sources_in(self.temporary)
        self.assertEqual(found.contents()["user"], {"name": "pi", "uid": 1000, "gid": 1000})
        self.assertEqual(self.move(source=found).failed, [])
        home = self.new / "home/kari"
        self.assertEqual((home / "latin\udce6").read_bytes(), (self.old / "home/pi/latin\udce6").read_bytes())
        self.assertTrue((home / "b.txt").samefile(home / "Bjørn/a.txt"))
        (folder / "data.tar.zst.003").write_bytes(b"")
        with self.assertRaisesRegex(moving.Problem, "damaged or not complete"):
            found.contents()

    @unittest.skipUnless(shutil.which("ssh-keygen"), "needs ssh-keygen")
    def test_damaged_ssh_keys_are_left_out(self):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", self.temporary / "key"], check=True)
        key = (self.temporary / "key").read_text()
        keys = moving.ssh_keys({"ssh": {"ssh_host_ed25519_key": key, "ssh_host_rsa_key": key[:100], "ssh_host_ecdsa_key": "", "../x": key}})
        self.assertEqual({name: text.strip() for name, text in keys.items()},
                         {"ssh_host_ed25519_key": key.strip(), "ssh_host_ed25519_key.pub": (self.temporary / "key.pub").read_text().strip()})

    def test_names_from_a_backup(self):
        for part in ("home", "docker:my-app", "volume:app_db.1", "printers:ppd"):
            self.assertTrue(moving.is_valid(part), part)
        for part in ("", "etc", "home:x", "docker:", "docker:../../etc", "volume:a/b", "printers:cupsd.conf"):
            self.assertFalse(moving.is_valid(part), part)


class Wifi(ProjectTest):
    def test_older_systems(self):
        networks = moving.wpa_networks('country=NO\n\nnetwork={\n\tssid="Fjell }"\n\tpsk="pass word"\n\tscan_ssid=1\n}\n'
                                       "network={\n\tssid=486a656d\n\tkey_mgmt=NONE\n}\n"
                                       'network={\n\tssid="Work"\n\tkey_mgmt=WPA-EAP\n}\n')
        self.assertEqual(list(networks), ["Fjell }", "Hjem"])
        self.assertIn("ssid=70;106;101;108;108;32;125;\nhidden=true\n", networks["Fjell }"])
        self.assertIn("key-mgmt=wpa-psk\npsk=pass\\sword\n", networks["Fjell }"])
        self.assertNotIn("psk", networks["Hjem"])

    def test_networkmanager(self):
        self.assertEqual(list(moving.networkmanager_networks("[wifi]\nmode=infrastructure\nssid=72;106;101;109;\n")), ["Hjem"])
        self.assertEqual(list(moving.networkmanager_networks("[wifi]\nssid=My = Wi-Fi\n")), ["My = Wi-Fi"])
        self.assertEqual(moving.networkmanager_networks("[wifi]\nmode=ap\nssid=Hotspot\n"), {})
        self.assertEqual(moving.networkmanager_networks("[connection]\ntype=ethernet\n"), {})

    @unittest.skipUnless(importlib.util.find_spec("yaml"), "needs yaml")
    def test_netplan(self):
        text = """
network:
  version: 2
  wifis:
    wlan0:
      access-points:
        "Hjem":
          hidden: true
          auth: {key-management: psk, password: "a b"}
        "New": {auth: {key-management: sae, password: "12345678"}}
        "Open": {}
        "Hotspot": {mode: ap}
"""
        networks = moving.netplan_networks(text)
        self.assertEqual(list(networks), ["Hjem", "New", "Open"])
        self.assertIn("key-mgmt=wpa-psk\npsk=a\\sb\n", networks["Hjem"])
        self.assertIn("key-mgmt=sae\n", networks["New"])
        self.assertEqual(moving.netplan_networks("network: {ethernets: {}}"), {})
        self.assertEqual(moving.netplan_networks("{"), {})

    def test_adding(self):
        folder = self.temporary / "etc/NetworkManager/system-connections"
        folder.mkdir(parents=True)
        (folder / "wifi.nmconnection").write_text("[connection]\nid=wifi\n\n[wifi]\nssid=Home\n")
        with mock.patch.object(moving, "run"):
            added = moving.add_wifi({"Home": "[wifi]\nssid=Home\n", "wifi": "[connection]\nid=x\n[wifi]\nssid=wifi\n", "../é/x": "[connection]\nid=y\n[wifi]\nssid=a\n"}, self.temporary)
        self.assertEqual(added, ["wifi", "../é/x"])
        self.assertEqual({path.name for path in folder.iterdir()}, {"wifi.nmconnection", "wifi 2.nmconnection", "_é_x.nmconnection"})
        self.assertEqual((folder / "wifi 2.nmconnection").read_text(), "[connection]\nid=wifi 2\n[wifi]\nssid=wifi\n")
        self.assertEqual((folder / "wifi 2.nmconnection").stat().st_mode & 0o777, 0o600)
