import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unittest
from contextlib import nullcontext, redirect_stdout, suppress
from io import StringIO
from pathlib import Path
from unittest import mock

from support import ProjectTest, values

from piimage import build, cli, kernel, settings, terminal
from piimage.kernel import KernelError, Text
from piimage.prepare import check_project, prepare

# Answers like builder/kernel/menu.c does with a real kernel, for a few options
PROGRAM = r"""
import json, re, sys
CHOICE = {"HZ_100": 11, "HZ_250": 12, "HZ_1000": 13}
OPTIONS = {**dict.fromkeys(CHOICE, "bool"), "NET": "bool", "MACSEC": "tristate", "BTRFS_FS": "tristate", "LOG_BUF_SHIFT": "int", "DEFAULT_HOSTNAME": "string",
           "AUDIT": "bool", "PREEMPT_RT": "bool", "LOCALVERSION": "string", "START": "hex"}
IDS = CHOICE | {"NET": 2, "MACSEC": 3, "BTRFS_FS": 4, "LOG_BUF_SHIFT": 5, "DEFAULT_HOSTNAME": 6, "AUDIT": 7, "PREEMPT_RT": 8, "LOCALVERSION": 9, "START": 14}
LABELS = {"HZ_1000": "1000 HZ", "MACSEC": "IEEE 802.1AE MAC-level encryption (MACsec)", "BTRFS_FS": "Btrfs filesystem support", "HZ_250": "250 HZ"}

def read(name):
    now = {"NET": "y", "MACSEC": "n", "BTRFS_FS": "m", "LOG_BUF_SHIFT": "17", "DEFAULT_HOSTNAME": "(none)", "AUDIT": "y", "PREEMPT_RT": "n", "LOCALVERSION": "", "START": "0x10"}
    rate = "HZ_250"
    for line in open(name):
        if found := re.match(r"CONFIG_(\w+)=(.*)", line):
            key, value = found[1], found[2].strip('"')
        elif found := re.match(r"# CONFIG_(\w+) is not set", line):
            key, value = found[1], "n"
        else:
            continue
        if key in CHOICE and value == "y":
            rate = key
        elif key in now and key != "AUDIT":
            now[key] = value
    if now["NET"] == "n":
        now["MACSEC"] = "n"
    return now | {key: "y" if key == rate else "n" for key in CHOICE}

def item(name):
    kind = OPTIONS[name]
    allowed = {"bool": ["n", "y"], "tristate": ["n", "m", "y"]}.get(kind, [])
    locked = name == "AUDIT" or name == "MACSEC" and now["NET"] == "n"
    return {"id": IDS[name], "depth": 0, "page": False, "label": LABELS.get(name, name.title()), "kind": "option", "type": kind, "name": name, "value": now[name],
            "default": base[name], "locked": locked, "by": "SECURITY" if name == "AUDIT" else "", "allowed": ["y"] if name in CHOICE else [] if locked else allowed,
            "range": ["12", "25"] if kind == "int" else None, "needs": "Networking (NET)" if name == "MACSEC" and locked else "", "path": [{"id": 0, "title": "Linux"}]}

def choice():
    return {"id": 10, "depth": 0, "page": False, "label": "Timer", "kind": "choice", "type": None, "name": None, "value": None, "default": None, "locked": False, "by": "",
            "allowed": [], "range": None, "needs": "", "path": [], "options": [item(name) for name in CHOICE]}

base = now = last = {}
print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    command, *words = line.split()
    if command in ("base", "load"):
        now = read(words[0])
        base, last = (now, now) if command == "base" else (base, last)
        answer = {}
    elif command == "changed":
        answer, last = [name for name in now if now[name] != last[name]], now
    elif command == "index":
        answer = [[0, None, "Linux", 0], [10, None, "Timer", 0], *([IDS[name], name, LABELS.get(name, name.title()), 10 if name in CHOICE else 0] for name in OPTIONS)]
    elif command == "values":
        answer = {name: now.get(name) for name in words}
    elif command == "items":
        answer = [item(name) for number in words for name in OPTIONS if IDS[name] == int(number)]
    elif command == "page" and words == ["0"]:
        answer = {"id": 0, "title": "Linux", "path": [], "items": [choice(), *(item(name) for name in OPTIONS if name not in CHOICE)]}
    elif command == "help":
        answer = {"text": "Some text\n\n", "needs": "NET"}
    elif command == "info":
        answer = {"options": len(OPTIONS), "visible": len(OPTIONS), "title": "Linux"}
    elif command == "write":
        open(words[0], "w").write("".join(f"CONFIG_{name}={value}\n" for name, value in now.items() if value != "n"))
        answer = {}
    else:
        answer = {"error": "unknown"}
    print(json.dumps(answer), flush=True)
"""


class KernelTest(ProjectTest):
    def setUp(self) -> None:
        super().setUp()
        self.work, self.events = self.temporary / "work", []
        self.work.mkdir()
        for name, value in (("WORK", self.work), ("PIGEN", self.temporary / "pi-gen")):
            self.replace(build, name, value)
        # Not the settings of the person who runs the tests
        self.replace(os, "environ", {name: value for name, value in os.environ.items() if not name.startswith("GIT_")} | {"GIT_CONFIG_GLOBAL": "/dev/null"})

    def replace(self, where: object, name: str, value: object) -> None:
        patch = mock.patch.object(where, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def of(self, kind: str) -> list:
        return [event.get({"note": "text", "log": "line", "step": "key"}[kind]) for event in self.events if event["type"] == kind]


class Options(KernelTest):
    def test_reading(self):
        text = '# A comment\nCONFIG_A=y\n # CONFIG_B is not set\nCONFIG_C="a \\"b\\" \\\\ c"\nD=m\nCONFIG_E=12\r\nCONFIG_F="12"\nCONFIG_A=m\nhello\n'
        found = kernel.parse_options(text)
        self.assertEqual(found, {"B": "n", "C": 'a "b" \\ c', "D": "m", "E": "12", "F": "12", "A": "m"})
        self.assertEqual([name for name, value in found.items() if isinstance(value, Text)], ["C", "F"])
        self.assertEqual(kernel.strange_lines(text), ["hello"])

    def test_writing_and_reading_gives_the_same(self):
        options = {"A": "y", "B": "n", "C": Text('a "b" \\ c'), "D": Text("12"), "E": "12", "F": "0x1F", "G": Text(""), "H": Text("n"), "I": Text("y")}
        kernel.write_options(self.project, options)
        text = (self.project / "customize/kernel/kernel.config").read_text()
        self.assertIn('# CONFIG_B is not set\nCONFIG_C="a \\"b\\" \\\\ c"\nCONFIG_D="12"\nCONFIG_E=12\n', text)
        self.assertEqual(kernel.read_options(self.project), options)
        kernel.write_options(self.project, {})
        self.assertFalse((self.project / "customize/kernel/kernel.config").exists())
        self.assertEqual(kernel.read_options(self.project), {})

    def test_your_options_come_last(self):
        combined = kernel.combine("# Linux\nCONFIG_HZ_250=y\n# CONFIG_HZ_1000 is not set\nCONFIG_NET=y\n", {"HZ_1000": "y", "NET": "n"})
        self.assertEqual(combined, "# Linux\nCONFIG_HZ_250=y\nCONFIG_HZ_1000=y\n# CONFIG_NET is not set\n")

    def test_files_that_do_nothing(self):
        self.put("kernel/kernel.config", "CONFIG_A=y\nturbo please\n")
        for name in ("a.patch", "b.diff", "c.PATCH", "README.md", ".hidden.patch"):
            self.put(f"kernel/{name}", "")
        self.assertEqual([path.name for path in kernel.patches(self.project)], ["a.patch"])
        notes = check_project(values(KERNEL="custom"), self.project)
        self.assertEqual(len(notes), 3)
        self.assertIn('"turbo please"', notes[0])
        self.assertIn("b.diff isn't used", notes[1])
        self.assertIn("c.PATCH isn't used", notes[2])
        self.assertEqual(check_project(values(), self.project), [])


    def test_settings_do_not_confuse_raspberry_pis_scripts(self):
        prepare(values(KERNEL="custom", SPLASH="default"), self.project, self.temporary / "prepared")
        self.assertNotRegex((self.temporary / "prepared/settings").read_text(), "(?m)^KERNEL=")


class Models(KernelTest):
    def test_come_from_pi_gen(self):
        self.assertEqual([model["key"] for model in kernel.models("arm64")], ["v8", "2712"])  # Without pi-gen
        packages = self.temporary / "pi-gen/arm64/stage0/02-firmware/01-packages"
        packages.parent.mkdir(parents=True)
        packages.write_text("initramfs-tools\nlinux-image-rpi-v8\nlinux-image-rpi-2712\nlinux-image-rpi-2812\nlinux-headers-rpi-v8\n")
        self.assertEqual(kernel.models("arm64"), [{"key": "v8", "label": "Pi 3, 4 and Zero 2 W"}, {"key": "2712", "label": "Pi 5"}, {"key": "2812", "label": "Kernel 2812"}])
        self.assertEqual(kernel.targets("arm64")[2].options, ("arm64", "bcm2812"))
        older = self.work / "pi-gen/bookworm-armhf/stage0/02-firmware/01-packages"
        older.parent.mkdir(parents=True)
        older.write_text("linux-image-rpi-v6\nlinux-image-rpi-v7\nlinux-image-rpi-v7l\nlinux-image-rpi-v8\n")
        (self.work / "pi-gen/bookworm-armhf/.complete").touch()
        (self.work / "pi-gen/bookworm-armhf/build.sh").write_text('export RELEASE=${RELEASE:-bookworm}\n')
        self.assertIn({"key": "v7l", "label": "Pi 4 in 32-bit mode"}, kernel.models("armhf", "bookworm"))
        self.assertEqual(kernel.targets("armhf", "bookworm")[2].options, ("arm", "bcm2711"))

    def test_come_from_the_pi_gen_of_the_image(self):
        """Raspberry Pi's newest one can have another version of Raspberry Pi OS already, with other kernels."""
        for folder, release, last in ((self.work / "pi-gen/arm64", "forky", "2812"), (self.temporary / "pi-gen/arm64", "trixie", "2712")):
            packages = folder / "stage0/02-firmware/01-packages"
            packages.parent.mkdir(parents=True)
            packages.write_text(f"linux-image-rpi-v8\nlinux-image-rpi-{last}\n")
            (folder / "build.sh").write_text(f"export RELEASE=${{RELEASE:-{release}}}\n")
            (folder / ".complete").touch()
        for changed, last in (({}, "2812"), ({"OS_VERSION": "forky"}, "2812"), ({"OS_VERSION": "trixie"}, "2712"), ({"PIGEN_VERSION": "tested"}, "2712")):
            with self.subTest(changed):
                self.assertEqual([target.key for target in kernel.chosen_targets(values(**changed))], ["v8", last])
                self.assertEqual(kernel.models("arm64", *(values(**changed)[name] for name in ("OS_VERSION", "PIGEN_VERSION")))[-1]["key"], last)
                pigen, _ = self.choose(**changed)
                self.assertIn(last, (pigen / "stage0/02-firmware/01-packages").read_text())

    def choose(self, **changed: str) -> tuple[Path, str]:
        with mock.patch.object(build, "git", side_effect=OSError):
            return build.choose_pigen(values(**changed), self.events.append)

    def test_chosen(self):
        self.assertEqual([target.folder for target in kernel.chosen_targets(values(ARCH="armhf", KERNEL_MODELS="v8 v6"))], ["armhf-v6", "armhf-v8"])
        self.assertEqual([target.key for target in kernel.chosen_targets(values(KERNEL_MODELS="2712"))], ["2712"])
        with self.assertRaisesRegex(KernelError, "no kernel called v7 for this image. Choose from: v8, 2712"):
            kernel.chosen_targets(values(KERNEL_MODELS="v8, v7"))


class Source(KernelTest):
    """With a small Git repository in the place of Linux."""

    def setUp(self) -> None:
        super().setUp()
        self.linux = self.temporary / "linux"
        self.source = f"file://{self.linux}"
        self.git("init", "--quiet", "--initial-branch=rpi-6.18.y", self.linux, folder="/")
        self.first = self.commit("one\ntwo\nthree\n")
        self.git("tag", "-a", "-m", "stable", "stable_20260101")
        self.git("branch", "rpi-6.12.y")
        self.second = self.commit("one\n2\nfour\n")
        for name in ("rpi-7.4.y", "rpi-5.15.y", "rpi-5.4.y", "rpi-4.19.y", "rpi-r.9.y", "rpi-6.6.y_rebase"):
            self.git("branch", name)
        self.replace(kernel, "KERNEL_SOURCE", self.source)

    def git(self, *command: object, folder: object = None) -> str:
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *map(str, command)], cwd=folder or self.linux, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, text: str) -> str:
        (self.linux / "file.c").write_text(text)
        (self.linux / "Makefile").write_text("VERSION = 6\nPATCHLEVEL = 18\nSUBLEVEL = 70\nEXTRAVERSION =\nNAME = Cat\n")
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", "change")
        return self.git("rev-parse", "HEAD")

    def get(self, commit: str) -> Path:
        self.events.clear()
        return kernel.get_source(self.source, "rpi-6.18.y", commit, kernel.patches(self.project), kernel.Job(self.events.append))

    def steps(self) -> list[str]:
        return [event["label"] for event in self.events if event["type"] == "step"]

    def test_versions(self):
        found = kernel.versions(self.source)
        self.assertEqual((found["recommended"], found["fresh"], found["tags"]), ("rpi-6.18.y", True, ["stable_20260101"]))
        self.assertEqual([(branch["name"], branch["kind"]) for branch in found["branches"]],
                         [("rpi-7.4.y", "newer"), ("rpi-6.18.y", "recommended"), ("rpi-6.12.y", "older"), ("rpi-5.15.y", "older")])
        self.linux.rename(self.temporary / "away")
        with mock.patch.object(build, "git", side_effect=OSError):
            self.assertEqual(kernel.versions(self.source), found | {"fresh": False})
            with self.assertRaisesRegex(KernelError, "Couldn't reach example.com"):
                kernel.versions("https://example.com/linux")
        with self.assertRaisesRegex(KernelError, "no public Git repository"):
            kernel.versions(f"file://{self.temporary}/nothing")

    def test_other_repository(self):
        self.replace(kernel, "KERNEL_SOURCE", "https://example.com/linux")
        found = kernel.versions(self.source)
        self.assertEqual(found["branches"][0], {"name": "rpi-6.18.y", "kind": "recommended"})
        self.assertEqual(len(found["branches"]), 8)

    def test_commits(self):
        for version, expected in (("recommended", ("rpi-6.18.y", self.second)), ("rpi-6.12.y", ("rpi-6.12.y", self.first)), ("stable_20260101", ("stable_20260101", self.first)),
                                  (self.first, (self.first[:12], self.first)), (self.first[:10], (self.first[:12], self.first))):
            self.assertEqual(kernel.find_commit(self.source, version)[:2], expected)
        for version, problem in (("rpi-9.9.y", 'no version called "rpi-9.9.y"'), ("0123456789", "Write the whole commit")):
            with self.assertRaisesRegex(KernelError, problem):
                kernel.find_commit(self.source, version)

    def test_only_downloads_what_is_new(self):
        folder = self.get(self.second)
        self.assertEqual((folder / "file.c").read_text(), "one\n2\nfour\n")
        self.assertEqual(kernel.linux_version(folder), "6.18.70")
        self.assertEqual(self.steps(), ["Downloading the source code of Linux", "Preparing the source code"])
        self.get(self.second)
        self.assertEqual(self.steps(), [])
        self.get(self.first)
        self.assertEqual((folder / "file.c").read_text(), "one\ntwo\nthree\n")
        self.get(self.second)  # Both are kept
        self.assertEqual(self.steps(), ["Preparing the source code"])
        third = self.commit("five\n")
        self.get(third)
        self.assertEqual(len(kernel.saved_versions(folder)), 2)
        self.assertEqual((folder / "file.c").read_text(), "five\n")

    def test_after_a_stopped_download(self):
        folder = self.get(self.second)
        marker = folder / ".git/studio.json"
        marker.write_text("{}")
        for name in ("index.lock", "shallow.lock", "objects/pack/tmp_pack_x"):
            (folder / ".git" / name).write_text("")
        (folder / "file.c").write_text("half")
        (folder / "left").write_text("over")
        self.get(self.first)
        self.assertEqual((folder / "file.c").read_text(), "one\ntwo\nthree\n")
        self.assertFalse((folder / "left").exists())
        self.assertEqual(list(folder.glob(".git/**/*tmp_pack*")), [])
        marker.unlink()  # Stopped before there was anything
        (folder / ".git/HEAD").unlink()
        self.get(self.first)
        self.assertEqual(self.steps()[0], "Downloading the source code of Linux")

    def test_patches(self):
        self.put("kernel/1.patch", "--- a/file.c\n+++ b/file.c\n@@ -1,3 +1,3 @@\n one\n-two\n+two and a half\n three\n")
        folder = self.get(self.first)
        self.assertEqual((folder / "file.c").read_text(), "one\ntwo and a half\nthree\n")
        self.assertIn("Adding 1.patch", self.of("log"))
        self.get(self.first)
        self.assertEqual(self.steps(), [])
        self.put("kernel/2.patch", "--- a/new.c\n+++ b/new.c\n@@ -0,0 +1 @@\n+new\n")
        self.get(self.first)
        self.assertEqual((folder / "new.c").read_text(), "new\n")
        with self.assertRaisesRegex(KernelError, r"^Your patch customize/kernel/1.patch doesn't fit this version of the kernel \(rpi-6.18.y\)"):
            self.get(self.second)
        (self.project / "customize/kernel/1.patch").unlink()
        self.get(self.second)
        self.assertEqual((folder / "file.c").read_text(), "one\n2\nfour\n")
        self.assertEqual({path.name for path in folder.iterdir()}, {".git", "Makefile", "file.c", "new.c"})


class Tools(KernelTest):
    def setUp(self) -> None:
        super().setUp()
        self.programs, self.state = self.temporary / "bin", self.temporary / "interrupted"
        self.programs.mkdir()
        os.environ |= {"PATH": f"{self.programs}:{os.environ['PATH']}", "STATE": str(self.state)}
        self.program("dpkg-query", "exit 1")
        self.program("dpkg", '[ "$*" = "--configure -a" ] && rm "$STATE"')
        # The message of the real one
        self.program("apt-get", '[ ! -e "$STATE" ] || { echo "E: dpkg was interrupted, you must manually run dpkg --configure -a"; exit 100; }; echo "apt $*"')

    def program(self, name: str, script: str) -> None:
        (self.programs / name).write_text(f"#!/bin/sh\n{script}\n")
        (self.programs / name).chmod(0o755)

    def test_after_a_stopped_installation(self):
        for _ in range(2):  # Also when the packages were downloaded before
            self.state.touch()
            kernel.get_tools(kernel.Job(self.events.append))
        self.program("dpkg", 'rm "$STATE"; echo "dpkg: error processing package gcc-14"; exit 1')
        self.state.touch()
        kernel.get_tools(kernel.Job(self.events.append))  # apt installs that one again
        installed = [line for line in self.of("log") if line.startswith("apt ") and " install " in line]
        self.assertEqual(len(installed), 3)
        for line in installed:
            for option in ("--fix-broken", "Dpkg::Options::=--no-force-unsafe-io", "Dpkg::Use-Pty=0"):
                self.assertIn(option, line)


class Running(KernelTest):
    def test_plain_words(self):
        job = kernel.Job(self.events.append, self.work / "build.log")
        for output, expected in (("gcc: fatal error: Killed signal terminated program cc1", "more memory"), ("No space left on device", "disk is full"), ("other", "^It failed$")):
            with self.assertRaisesRegex(KernelError, expected):
                job.run("sh", "-c", 'echo "$1"; exit 1', "sh", output, failed="It failed")
        with self.assertRaises(KernelError) as caught:
            job.run("sh", "-c", 'seq 100; echo "a.c:1: error: wrong"; seq 200 400; exit 1', failed="It failed")
        self.assertIn("a.c:1: error: wrong", caught.exception.log)
        self.assertLess(len(caught.exception.log), 30)
        self.assertIn("a.c:1: error: wrong\n", (self.work / "build.log").read_text())

    def test_progress_of_a_download(self):
        kernel.Job(self.events.append, self.work / "build.log").run("printf", r"Receiving 5%%\rReceiving 100%%, done.\n", failed="")
        self.assertEqual(self.of("log"), ["Receiving 5%", "Receiving 100%, done."])
        self.assertEqual((self.work / "build.log").read_text(), "Receiving 100%, done.\n")

    def test_stopping_stops_everything(self):
        stop, started = threading.Event(), time.monotonic()
        job = kernel.Job(lambda event: stop.set() if event["line"] == "ready" else self.events.append(event), stop=stop)
        pid = self.temporary / "pid"
        with self.assertRaises(build.Stopped):
            job.run("sh", "-c", f"sleep 60 & echo $! > {pid}; echo ready; wait", failed="")
        self.assertLess(time.monotonic() - started, 20)
        with suppress(FileNotFoundError):
            self.assertIn(") Z ", Path("/proc", pid.read_text().strip(), "stat").read_text())

    def test_settings_stay_secret(self):
        with mock.patch.dict(os.environ, {"WPA_PASSWORD": "secret", "HTTPS_PROXY": "http://proxy", "MAKEFLAGS": "-n", "KBUILD_OUTPUT": "/x", "LC_CTYPE": "x"}):
            found = kernel.tidy_environment(A="b")
        self.assertEqual((found["HTTPS_PROXY"], found["A"]), ("http://proxy", "b"))
        self.assertFalse(found.keys() & {"WPA_PASSWORD", "MAKEFLAGS", "KBUILD_OUTPUT", "LC_CTYPE"})

    def test_one_at_a_time(self):
        for purpose, message in (("menu", "are open in Studio"), ("build", "A kernel is being built")):
            with kernel.alone(purpose), self.assertRaisesRegex(KernelError, message), kernel.alone("build"):
                pass
        with kernel.alone("menu"):
            pass


class Menu(KernelTest):
    def setUp(self) -> None:
        super().setUp()
        self.program = self.temporary / "program.py"
        self.program.write_text(PROGRAM)
        source = self.work / "kernel/linux"
        source.mkdir(parents=True)
        (source / "Makefile").write_text("VERSION = 6\nPATCHLEVEL = 18\nSUBLEVEL = 70\n")
        for name, value in (("find_commit", lambda *_: ("rpi-6.18.y", "a" * 40, True)), ("get_tools", lambda *_: None), ("get_source", lambda *_: source)):
            self.replace(kernel, name, value)
        self.replace(kernel.Tree, "defaults", lambda tree: "CONFIG_LOCALVERSION=\"-v8\"\nCONFIG_NET=y\n")
        self.replace(kernel.Program, "make", lambda tree: kernel.Program([sys.executable, str(self.program)], tree.folder, dict(os.environ)))

    def open(self, model: str = "", **changed: str) -> kernel.Menu:
        menu = kernel.Menu.open(values(**changed), self.project, self.events.append, model)
        self.addCleanup(menu.close)
        return menu

    def saved(self) -> dict[str, str]:
        return kernel.read_options(self.project)

    def test_opening_and_closing(self):
        menu = self.open(model="2712")
        info = menu.info()
        self.assertEqual((info["version"], info["model"], info["visible"]), ("6.18.70", "2712", 12))
        self.assertEqual([model["key"] for model in info["models"]], ["v8", "2712"])
        with self.assertRaisesRegex(KernelError, "open in Studio"):
            self.open()
        menu.close()
        menu.close()
        with self.assertRaisesRegex(KernelError, "were closed"):
            menu.page()
        with self.assertRaisesRegex(KernelError, "no kernel called v9"):
            self.open(model="v9")
        self.open().close()  # Nothing is left locked

    def test_stopping_while_it_opens(self):
        def emit(event):
            if event.get("label") == "Reading the options":
                raise build.Stopped
        with self.assertRaises(build.Stopped):
            kernel.Menu.open(values(), self.project, emit)
        self.open()

    def test_changing(self):
        menu = self.open()
        self.assertEqual(menu.set("MACSEC", "m"), {"changed": ["MACSEC"], "options": {"MACSEC": "m"}})
        self.assertEqual(self.saved(), {"MACSEC": "m"})
        self.assertEqual(menu.set("MACSEC", "n")["options"], {})  # The default isn't written down
        self.assertEqual(self.saved(), {})
        self.assertEqual(menu.set("DEFAULT_HOSTNAME", "12")["options"], {"DEFAULT_HOSTNAME": "12"})
        self.assertIsInstance(self.saved()["DEFAULT_HOSTNAME"], Text)
        self.assertEqual(menu.set("LOG_BUF_SHIFT", " 018 ")["options"]["LOG_BUF_SHIFT"], "18")
        self.assertEqual(menu.set("START", "0x20")["options"]["START"], "0x20")
        menu.reset("START")
        self.assertEqual({item["name"] for item in menu.chosen()["items"]}, {"DEFAULT_HOSTNAME", "LOG_BUF_SHIFT"})
        self.assertEqual(menu.reset()["options"], {})

    def test_one_of_a_choice(self):
        menu = self.open()
        self.assertEqual(menu.set("HZ_1000", "y"), {"changed": ["HZ_250", "HZ_1000"], "options": {"HZ_1000": "y"}})
        self.assertEqual(menu.set("HZ_100", "y")["options"], {"HZ_100": "y"})
        self.assertTrue(menu.page()["items"][0]["chosen"])
        self.assertEqual([option["chosen"] for option in menu.page()["items"][0]["options"]], [True, False, False])
        with self.assertRaisesRegex(KernelError, "One of these has to be on"):
            menu.set("HZ_100", "n")
        self.assertEqual(menu.set("HZ_250", "y")["options"], {})

    def test_what_is_not_possible(self):
        menu = self.open()
        for name, value, problem in (("NOPE", "y", "no option called NOPE"), ("LOCALVERSION", "x", "name of the kernel"), ("AUDIT", "n", "stays on, because SECURITY needs it"),
                                     ("BTRFS_FS", "x", "can't be x"), ("LOG_BUF_SHIFT", "x", "has to be a number"), ("LOG_BUF_SHIFT", "26", "from 12 to 25"),
                                     ("START", "20", "starts with 0x"), ("DEFAULT_HOSTNAME", "a\nb", "one line")):
            with self.subTest(name), self.assertRaisesRegex(KernelError, problem):
                menu.set(name, value)
        menu.set("NET", "n")
        with self.assertRaisesRegex(KernelError, r"can't be changed now. It needs: Networking \(NET\)"):
            menu.set("MACSEC", "m")
        self.assertEqual(self.saved(), {"NET": "n"})
        name = next(item for item in menu.page()["items"] if item["name"] == "LOCALVERSION")
        self.assertEqual((name["locked"], name["value"]), (True, "-studio-rpi-v8"))

    def test_searching(self):
        menu = self.open()
        for text, expected in (("1000 hz", ["HZ_1000"]), ("CONFIG_NET", ["NET"]), ("btrfs", ["BTRFS_FS"]), ("hz", ["HZ_100", "HZ_250", "HZ_1000"]), ("nothing", []), (" ", [])):
            self.assertEqual({item["name"] for item in menu.search(text)["items"]}, set(expected), text)
        self.assertEqual(menu.help("MACSEC"), {"name": "MACSEC", "label": "IEEE 802.1AE MAC-level encryption (MACsec)", "text": "Some text", "needs": "NET", "by": "", "where": ""})

    def test_friendly_switches(self):
        menu = self.open()
        self.assertEqual({quick["key"]: quick["on"] for quick in menu.quick()}, {"realtime": False, "timer": False, "network": False})
        menu.set("HZ_100", "y")
        self.assertEqual(menu.set_quick("timer", True)["options"], {"HZ_1000": "y"})
        self.assertEqual(menu.set_quick("network", True)["options"], {"HZ_1000": "y", "MACSEC": "m"})
        self.assertEqual({quick["key"]: quick["on"] for quick in menu.quick()}, {"realtime": False, "timer": True, "network": True})
        self.assertEqual(menu.set_quick("timer", False)["options"], {"MACSEC": "m"})
        with self.assertRaisesRegex(KernelError, "doesn't have that"):
            menu.set_quick("disks", True)

    def test_file_from_somebody_else(self):
        menu = self.open()
        self.assertEqual(menu.load("CONFIG_LOCALVERSION=\"-x\"\nCONFIG_HZ_1000=y\n# CONFIG_HZ_250 is not set\nCONFIG_NET=y\nCONFIG_OLD=y\n# CONFIG_AUDIT is not set\nCONFIG_MACSEC=m\n"),
                         {"chosen": 2, "unknown": ["OLD"], "left_out": ["AUDIT"], "changed": ["MACSEC", "HZ_250", "HZ_1000"], "options": {"HZ_1000": "y", "MACSEC": "m"}})
        everything = menu.export()
        menu.reset()
        self.assertEqual(menu.load(everything)["options"], {"HZ_1000": "y", "MACSEC": "m"})
        with self.assertRaisesRegex(KernelError, "no kernel options in this file"):
            menu.load("hello")
        self.assertEqual(self.saved(), {"HZ_1000": "y", "MACSEC": "m"})

    def test_options_of_another_version(self):
        self.put("kernel/kernel.config", "CONFIG_GONE=y\nCONFIG_HZ_1000=y\nCONFIG_LOCALVERSION=\"-x\"\n")
        menu = self.open()
        self.assertEqual(menu.chosen()["missing"], ["GONE"])
        mine = {"GONE": "y", "HZ_1000": "y", "NET": "n"}
        self.assertEqual(menu.set("NET", "n")["options"], mine)
        menu.reset()
        # NET=y is normal here, but not for every version
        for options in (mine, mine | {"NET": "y", "DEFAULT_HOSTNAME": Text("12")}):
            self.assertEqual(menu.replace(options | {"LOCALVERSION": Text("-x")})["options"], options)
            self.assertEqual(self.saved(), options)
        self.assertEqual({quick["key"]: quick["on"] for quick in menu.quick()}["timer"], True)
        self.assertEqual(menu.replace({}), {"changed": ["DEFAULT_HOSTNAME", "HZ_250", "HZ_1000"], "options": {}})


class Tree(KernelTest):
    def test_says_what_this_kernel_does_not_do(self):
        source = self.work / "kernel/linux"
        (source / "fs").mkdir(parents=True)
        (source / "Makefile").write_text("VERSION = 6\nPATCHLEVEL = 18\nSUBLEVEL = 70\n")
        (source / "fs/Kconfig").write_text("config NET\n\tbool\nmenuconfig BTRFS_FS\n\tbool\nconfig AUDIT\n\tbool\nconfig SIZE\n\tint\n")
        tree = kernel.Tree(kernel.Target("v8", "Pi 4", "arm64"), self.work / "kernel/build/v8", "rpi-6.18.y", kernel.Job(self.events.append))
        self.replace(kernel.Tree, "defaults", lambda tree: "CONFIG_AUDIT=y\nCONFIG_SIZE=4\n")
        self.replace(kernel.Tree, "make", lambda tree, *_, **__: tree.config.write_text("CONFIG_AUDIT=y\nCONFIG_SIZE=8\nCONFIG_LOCALVERSION=\"-studio-rpi-v8\"\nCONFIG_OK=y\n"))
        self.replace(kernel.Program, "make", mock.Mock(side_effect=KernelError("Too new")))
        self.assertEqual(tree.choose({"OK": "y"}), [])
        self.assertIn('CONFIG_OK=y\nCONFIG_LOCALVERSION="-studio-rpi-v8"\n', "\n".join(kernel.combine("", {"OK": "y"} | kernel.fixed(tree.target)).splitlines()) + "\n")
        notes = tree.choose({"NOPE": "y", "GONE": "n", "BTRFS_FS": "y", "AUDIT": "n", "SIZE": "9", "LOCALVERSION": Text("-x")})
        self.assertEqual(notes, [
            "This kernel always has the name -studio-rpi-v8, so your own LOCALVERSION was left out.",
            "This kernel has no option CONFIG_NOPE, so it was left out.",
            "CONFIG_BTRFS_FS was left out, because it doesn't go together with your other options.",
            "CONFIG_AUDIT stays on. This kernel always has it.",
            "CONFIG_SIZE became 8 instead of 9, because this kernel doesn't allow that."])

    def test_another_version_starts_again(self):
        source = self.work / "kernel/linux"
        source.mkdir(parents=True)
        target, folder = kernel.Target("v8", "Pi 4", "arm64"), self.work / "kernel/build/v8"
        for sublevel, kept in (("70", False), ("71", True)):
            (source / "Makefile").write_text(f"VERSION = 6\nPATCHLEVEL = 18\nSUBLEVEL = {sublevel}\n")
            tree = kernel.Tree(target, folder, "", kernel.Job(self.events.append))
            self.assertEqual((folder / "old.o").exists(), kept)
            (folder / "old.o").touch()
        (source / "Makefile").write_text("VERSION = 7\nPATCHLEVEL = 0\nSUBLEVEL = 0\n")
        kernel.Tree(target, folder, "", kernel.Job(self.events.append))
        self.assertFalse((folder / "old.o").exists())
        with self.assertRaisesRegex(KernelError, "rpi-7.0.y has no kernel for the Pi 4"):
            kernel.Tree(target, folder, "rpi-7.0.y", tree.job).defaults()
        with self.assertRaisesRegex(KernelError, "rpi-7.0.y has no kernel for models with the kernel 2812"):
            kernel.Tree(kernel.Target("2812", "Kernel 2812", "arm64"), folder, "rpi-7.0.y", tree.job).defaults()
        (source / "Makefile").write_text("VERSION = 5\nPATCHLEVEL = 4\nSUBLEVEL = 83\n")
        with self.assertRaisesRegex(KernelError, "rpi-5.4.y is Linux 5.4.83, which is too old to build here. Choose version 5.15 or a newer one."):
            kernel.Tree(target, folder, "rpi-5.4.y", tree.job)


# Behaves like pi-gen's build.sh, without making a system
PIGEN = r"""#!/bin/bash -e
for stage in $STAGE_LIST "$PWD/export-image"; do echo "[12:00:00] Begin $stage"; done
ls "$PREPARED_DIR/kernel" 2> /dev/null | sed 's/^/kernel: /'
mkdir -p "$DEPLOY_DIR"
echo image > "$DEPLOY_DIR/$IMG_FILENAME.img.xz"
"""


class Building(KernelTest):
    def setUp(self) -> None:
        super().setUp()
        self.commit, self.made, self.notes = "a" * 40, [], []
        pigen = self.temporary / "pi-gen/arm64"
        for number in range(3):
            (pigen / f"stage{number}").mkdir(parents=True)
        (pigen / "build.sh").write_text(PIGEN)
        (pigen / "build.sh").chmod(0o755)
        for name, value in (("make_ready", mock.Mock()), ("PREPARED", self.temporary / "prepared"), ("emulation", nullcontext),
                            ("prepare", lambda values, project, out: out.mkdir())):
            self.replace(build, name, value)
        for name, value in (("find_commit", lambda *_: ("rpi-6.18.y", self.commit, True)), ("get_tools", lambda *_: None), ("get_source", lambda *_: None)):
            self.replace(kernel, name, value)
        source = self.work / "kernel/linux"
        source.mkdir(parents=True)
        (source / "Makefile").write_text("VERSION = 6\nPATCHLEVEL = 18\nSUBLEVEL = 70\n")
        self.replace(kernel.Tree, "choose", lambda tree, options: list(self.notes))
        self.replace(kernel.Kernels, "package", self.package)
        self.free = 100
        self.replace(shutil, "disk_usage", lambda _: mock.Mock(free=self.free * 1024**3))

    def package(self, tree: kernel.Tree, notes: list[str]) -> None:
        """In the place of the hour of compiling."""
        folder = kernel.place("packages", tree.target.folder)
        shutil.rmtree(folder, ignore_errors=True)
        name = f"linux-image-6.18.70-studio-rpi-{tree.target.key}_6.18.70-{len(self.made)}_arm64.deb"
        kernel.save(folder / name, "package")
        kernels = kernel.Kernels(self.values, self.project)
        kernel.save(folder / "made.json", json.dumps({"recipe": kernels.recipe, "file": name, "version": "", "notes": notes}))
        self.made.append(tree.target.key)
        tree.job.say(f"compiling {tree.target.key}")

    def build(self, **changed: str) -> list[str]:
        self.events.clear()
        self.made.clear()
        self.values = values(**{"KERNEL": "custom", "SPLASH": "default", "PIGEN_VERSION": "tested"} | changed)
        build.build(self.values, self.project, self.events.append)
        return self.made

    def test_image(self):
        self.notes = ["This kernel has no option CONFIG_X, so it was left out."]
        self.assertEqual(self.build(), ["v8", "2712"])
        keys = ["prepare", "kernel-source", "kernel-v8", "kernel-2712", "stage0", "stage1", "stage2", "stage-custom", "export-image"]
        self.assertEqual([step["key"] for step in self.events[0]["steps"]], keys)
        self.assertEqual(self.events[0]["steps"][2]["label"], "Building the kernel for Pi 3, 4 and Zero 2 W")
        self.assertEqual(self.of("step"), keys)
        self.assertEqual(self.of("note"), self.notes)
        packages = ["linux-image-6.18.70-studio-rpi-2712_6.18.70-1_arm64.deb", "linux-image-6.18.70-studio-rpi-v8_6.18.70-0_arm64.deb"]
        self.assertEqual([line for line in self.of("log") if line.startswith("kernel: ")], [f"kernel: {name}" for name in packages])
        self.assertEqual(sorted(path.name for path in (self.project / "output/kernel").iterdir()), packages)
        log = (self.project / "output/build.log").read_text()
        self.assertLess(log.index("compiling 2712"), log.index("Begin"))
        self.assertEqual(json.loads((self.work / "timings.json").read_text())["kernel-arm64"], {"kernel-source": 1, "kernel-v8": 1, "kernel-2712": 1})

    def test_only_when_something_changed(self):
        self.build()
        self.assertEqual(self.build(TARGET_HOSTNAME="other"), [])
        self.assertEqual(self.of("step")[:2], ["prepare", "stage0"])
        self.assertEqual(self.build(KERNEL_MODELS="v8"), [])
        self.put("kernel/kernel.config", "CONFIG_A=y\n")
        self.assertEqual(self.build(), ["v8", "2712"])
        self.put("kernel/1.patch", "patch")
        self.assertEqual(self.build(KERNEL_MODELS="2712"), ["2712"])
        self.assertEqual(self.build(), ["v8"])
        self.commit = "b" * 40
        self.assertEqual(self.build(), ["v8", "2712"])

    def test_version_without_a_kernel_for_some_models(self):
        kernel.save(kernel.options_file("arm64", "bcm2711"), "")
        note = "rpi-6.18.y doesn't have this kernel, so Raspberry Pi's own stays. (Pi 5)"
        self.assertEqual((self.build(), self.of("note")), (["v8"], [note]))
        self.assertEqual([path.name for path in (self.project / "output/kernel").iterdir()], ["linux-image-6.18.70-studio-rpi-v8_6.18.70-0_arm64.deb"])
        self.assertEqual((self.build(), self.of("note")), ([], [note]))
        self.assertNotIn("kernel-source", self.of("step"))
        self.assertEqual(self.build(KERNEL_MODELS="2712"), ["2712"])  # You asked for it. Tree.defaults says that it isn't possible

    def test_trying_a_version_that_is_too_old_costs_nothing(self):
        self.build()
        self.commit, makefile = "b" * 40, self.work / "kernel/linux/Makefile"
        kernel.save(kernel.options_file("arm64", "bcm2711"), "")  # And none for the Pi 5
        now = makefile.read_text()
        makefile.write_text("VERSION = 5\nPATCHLEVEL = 4\nSUBLEVEL = 83\n")
        with self.assertRaisesRegex(KernelError, "too old"):
            self.build()
        self.commit = "a" * 40
        makefile.write_text(now)
        kernel.save(kernel.options_file("arm64", "bcm2712"), "")
        self.assertEqual(self.build(), [])

    def test_overlays_are_shared(self):
        self.build(KERNEL_MODELS="2712")
        self.assertEqual(self.of("note"), [])
        self.put("kernel/1.patch", "patch")
        self.build(KERNEL_MODELS="2712")
        self.assertRegex(self.of("note")[0], "^Raspberry Pi's kernel stays for Pi 3, 4 and Zero 2 W, but with the overlays of your own kernel")
        self.build()
        self.assertEqual(self.of("note"), [])
        (self.project / "customize/kernel/1.patch").unlink()
        self.replace(build, "choose_pigen", lambda *_: (self.temporary / "pi-gen/arm64", "x"))
        self.build(KERNEL_MODELS="2712", OS_VERSION="bookworm")  # Its own kernel is older than the recommended one
        self.assertEqual(len(self.of("note")), 1)

    def test_kernel_of_raspberry_pi(self):
        self.assertEqual(self.build(KERNEL="standard"), [])
        self.assertFalse((self.project / "output/kernel").exists())

    def test_without_internet(self):
        self.replace(kernel, "find_commit", lambda *_: ("rpi-6.18.y", self.commit, False))
        self.build()
        self.assertEqual(self.of("note"), ["Couldn't ask github.com for the newest kernel, so this is rpi-6.18.y from the last time."])

    def test_full_disk(self):
        self.free = 9
        self.build()
        self.assertIn("Docker has 9 GB of free disk space. Your own kernel may need about 11 GB.", self.of("note"))

    def test_only_the_kernel(self):
        self.values = settings.defaults()
        (self.project / "config.env").write_text('KERNEL_MODELS="v8"\nFIRST_USER_NAME="Not Valid"\n')
        self.values = settings.load(self.project / "config.env").values
        with redirect_stdout(StringIO()) as output, mock.patch.dict(os.environ, {"PROJECT_DIR": str(self.project)}):
            cli.kernel(self.project, as_json=True)
        events = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([step["key"] for step in events[0]["steps"]], ["kernel-source", "kernel-v8"])
        self.assertEqual(events[-1], {"type": "done", "kernel": ["linux-image-6.18.70-studio-rpi-v8_6.18.70-0_arm64.deb"], "version": "6.18.70-studio-rpi-v8", "minutes": 0})
        with redirect_stdout(StringIO()) as output:
            cli.kernel(self.project, as_json=False)
        self.assertIn("Your kernel is ready!", output.getvalue())
        self.assertIn("sudo apt install ./linux-image-*.deb", output.getvalue())
        (self.project / "config.env").write_text('KERNEL_MODELS="v8;v9"\nKERNEL_VERSION="a b"\n')
        with self.assertRaisesRegex(build.BuildError, "Version.*For"):
            cli.kernel(self.project, as_json=True)

    def test_summary(self):
        self.put("kernel/kernel.config", "CONFIG_A=y\nCONFIG_B=y\n")
        self.put("kernel/1.patch", "")
        with redirect_stdout(StringIO()) as output:
            terminal.show_summary(values(KERNEL="custom"), self.project)
        self.assertRegex(output.getvalue(), r"Kernel options +2 of your own")
        self.assertRegex(output.getvalue(), r"Kernel patches +1 of your own")


@unittest.skipUnless(shutil.which("dpkg-deb"), "needs dpkg-deb")
class Package(KernelTest):
    def test_takes_the_place_of_raspberry_pis(self):
        name = "linux-image-6.18.70-studio-rpi-v8"
        work = self.temporary / "package"
        trees = work / "usr/lib/linux-image-6.18.70-studio-rpi-v8/broadcom"
        for folder in ("DEBIAN", "boot", trees):
            (work / folder).mkdir(parents=True)
        for tree in ("bcm2711-rpi-4-b", "bcm2712-rpi-5-b", "bcm2712d0-rpi-5-b"):
            (trees / f"{tree}.dtb").write_text("")
        (work / "DEBIAN/md5sums").write_text("".join(f"d41d8cd98f00b204e9800998ecf8427e  {path.relative_to(work)}\n" for path in sorted(trees.iterdir())))
        (work / f"boot/config-{name.removeprefix('linux-image-')}").write_text("CONFIG_WIREGUARD=m\n")
        (work / "DEBIAN/control").write_text(f"Package: {name}\nVersion: 6.18.70-1\nArchitecture: arm64\nMaintainer: x <x@y>\nDescription: Linux\n long\n")
        for script in ("postinst", "postrm"):
            (work / "DEBIAN" / script).write_text("#!/bin/sh\nset -e\necho first\n\nexit 0\n")
            (work / "DEBIAN" / script).chmod(0o755)
        (self.temporary / "made").mkdir()
        made = self.temporary / f"made/{name}_6.18.70-1_arm64.deb"
        subprocess.run(["dpkg-deb", "--build", work, made], check=True, capture_output=True)
        result = kernel.finish_package(made, self.work, kernel.Target("v8", "Pi 4", "arm64"), kernel.targets("arm64"), kernel.Job(self.events.append))
        self.assertEqual([path.name for path in self.work.iterdir()], [made.name])
        files = subprocess.run(["dpkg-deb", "--contents", result], check=True, capture_output=True, text=True).stdout
        self.assertRegex(files, r"-rw-r--r-- root/root .* ./usr/lib/linux-image-6.18.70-studio-rpi-v8/overlays/README\n")
        self.assertIn("bcm2711-rpi-4-b.dtb", files)
        self.assertNotIn("bcm2712", files)  # Those are for the kernel 2712
        fields = subprocess.run(["dpkg-deb", "--field", result, "Package", "Provides", "Conflicts", "Replaces", "Description"], check=True, capture_output=True, text=True).stdout
        self.assertEqual(fields, f"Package: {name}\nProvides: linux-image-studio-rpi-v8, wireguard-modules (= 1.0.0)\n"
                         "Conflicts: linux-image-studio-rpi-v8, linux-image-rpi-v8\nReplaces: linux-image-studio-rpi-v8\nDescription: Linux\n long\n")
        out = self.temporary / "out"
        subprocess.run(["dpkg-deb", "--control", result, out], check=True)
        for script in ("postinst", "postrm"):
            text = (out / script).read_text()
            self.assertEqual((text.count("\nexit 0"), text.count("echo first"), text.startswith("#!/bin/sh\n")), (1, 1, True))
            self.assertIn("vmlinuz-*-rpi-v8", text)
            self.assertIn("ischroot || ", text)  # Also when the last kernel of your own is removed
            subprocess.run(["sh", "-n", out / script], check=True)
        self.assertEqual((out / "md5sums").read_text().count("\n"), 1)
        self.assertEqual((out / "triggers").read_text(), "interest-noawait /boot\ninterest-noawait /usr/lib/raspi-firmware\n")
        self.triggered(out / "postinst")

    def triggered(self, postinst: Path) -> None:
        """Another kernel or new firmware was installed. The overlays that are put back last stay."""
        boot, programs = self.temporary / "boot", self.temporary / "bin"
        boot.mkdir()
        programs.mkdir()
        for name, text in (("uname", 'echo "$RUNNING"'), ("ischroot", '[ "$RUNNING" = image ]'), ("run-parts", 'echo "$DEB_MAINT_PARAMS" "$@"')):
            (programs / name).write_text(f"#!/bin/sh\n{text}\n")
            (programs / name).chmod(0o755)
        mine, theirs = ["7.4.0-studio-rpi-v8", "6.18.70-studio-rpi-2712"], ["6.18.65+rpt-rpi-v8", "6.18.65+rpt-rpi-2712"]
        for version in (*mine, theirs[1]):
            (boot / f"vmlinuz-{version}").touch()
        postinst.write_text(postinst.read_text().replace("/boot/", f"{boot}/"))
        for running, last in (("6.18.70-studio-rpi-2712", "6.18.70-studio-rpi-2712"), ("7.4.0-studio-rpi-v8", "7.4.0-studio-rpi-v8"), ("6.18.65+rpt-rpi-v8", "6.18.65+rpt-rpi-v8")):
            if running == theirs[0]:  # On a Pi 4, somebody went back to Raspberry Pi's kernel
                (boot / f"vmlinuz-{mine.pop(0)}").unlink()
                (boot / f"vmlinuz-{running}").touch()
            with self.subTest(running):
                found = self.put_back(postinst, programs, boot, running)
                self.assertEqual((set(mine) - set(found), found[-1]), (set(), last))
        for running in ("image", "6.18.70-v8+"):  # While an image is made, or with a kernel that isn't from a package
            self.assertEqual(self.put_back(postinst, programs, boot, running), mine)

    def put_back(self, postinst: Path, programs: Path, boot: Path, running: str) -> list[str]:
        found = subprocess.run(["sh", postinst, "triggered", "/boot"], env={"PATH": f"{programs}:{os.environ['PATH']}", "RUNNING": running}, check=True, capture_output=True, text=True).stdout
        versions = re.findall(r"--arg=([^/ ]+) --arg=", found)
        self.assertEqual(found, "".join(f"configure --regex=raspi-firmware --arg={version} --arg={boot}/vmlinuz-{version} /etc/kernel/postinst.d\n" for version in versions))
        return versions

    def test_device_trees(self):
        """Each Pi gets those of the kernel that it starts with, also a Pi that nobody knows yet."""
        chips = ("bcm2708-rpi-b", "bcm2710-rpi-3-b", "bcm2711-rpi-4-b", "bcm2712d0-rpi-5-b", "bcm2812-rpi-6-b")
        for system, keys, expected in (("arm64", "v8 2712", {"v8": "2708 2710 2711 2812", "2712": "2712"}),
                                       ("arm64", "v8 2712 2812", {"v8": "2708 2710 2711", "2712": "2712", "2812": "2812"}),
                                       ("arm64", "v8 2712 2812-rt v9", {"v8": "2708 2710 2711", "2812-rt": "2812", "v9": "2708 2710 2711"}),
                                       ("armhf", "v6 v7 v7l v8", {"v6": "2708", "v7": "2710", "v7l": "2711 2712 2812", "v8": "2711 2712 2812"})):
            every = [kernel.Target(key, key, system) for key in keys.split()]
            for key, numbers in expected.items():
                target = next(target for target in every if target.key == key)
                self.assertEqual(" ".join(name[3:7] for name in chips if not kernel.other_models(Path(f"{name}.dtb"), target, every)), numbers, (keys, key))


if __name__ == "__main__":
    unittest.main()
