import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
import unittest
from contextlib import nullcontext, suppress
from pathlib import Path
from unittest import mock

from support import ROOT, ProjectTest, values

from piimage import build
from piimage.build import make_ready
from piimage.start_page import write_start_page

# Behaves like pi-gen's build.sh, without making a system
PIGEN = r"""#!/bin/bash -e
export RELEASE=${RELEASE:-trixie} # Don't forget to update stage0/prerun.sh
echo "[12:00:00] Begin /pi-gen/arm64"
for stage in $STAGE_LIST "$PWD/export-image"; do
	echo "[12:00:0$((++n))] Begin $stage"
	[ ! -f "$stage/SKIP" ] || continue
	printf 'Reading 5%%\rReading 100%%\n'
	EXTRA
	echo "[12:00:0$n] End $stage"
done
echo "pass=$FIRST_USER_PASS host=$TARGET_HOSTNAME wifi=$WPA_PASSWORD layout=$KEYBOARD_LAYOUT"
mkdir -p "$WORK_DIR" "$DEPLOY_DIR"
echo image > "$DEPLOY_DIR/$IMG_FILENAME.img.xz"
echo info > "$DEPLOY_DIR/$IMG_FILENAME.info"
"""


def running_groups() -> set[int]:
    groups = set()
    for path in Path("/proc").glob("[0-9]*/stat"):
        with suppress(OSError):  # Ended in the meantime
            state, _parent, group = path.read_text().rpartition(")")[2].split()[:3]
            if state != "Z":  # Ended too
                groups.add(int(group))
    return groups


class Building(ProjectTest):
    def setUp(self):
        super().setUp()
        self.work, self.pigen, self.events = self.temporary / "work", self.temporary / "pi-gen", []
        self.work.mkdir()
        for number in range(6):
            (self.pigen / f"arm64/stage{number}").mkdir(parents=True)
            (self.pigen / f"arm64/stage{number}/prerun.sh").touch()
        self.pigen_does(":")
        for name, value in (("make_ready", mock.Mock()), ("GIGABYTES", dict.fromkeys(build.GIGABYTES, 0)), ("WORK", self.work), ("PIGEN", self.pigen), ("PREPARED", self.temporary / "prepared"), ("emulation", nullcontext),
                            ("prepare", lambda values, project, out: out.mkdir())):
            patch = mock.patch.object(build, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def pigen_does(self, extra: str) -> None:
        script = self.pigen / "arm64/build.sh"
        script.write_text(PIGEN.replace("EXTRA", extra))
        script.chmod(0o755)

    def build(self, **changed: str):
        self.events.clear()
        return build.build(values(**{"SPLASH": "default", "PIGEN_VERSION": "tested"} | changed), self.project, self.events.append)

    def of(self, kind: str) -> list[dict]:
        return [event for event in self.events if event["type"] == kind]

    def test_first_build(self):
        with mock.patch.dict(os.environ, {"WPA_PASSWORD": "secret-wifi"}):
            image = self.build(FIRST_USER_PASS="secret-login", TARGET_HOSTNAME="mypi", KEYBOARD_KEYMAP="no")
        self.assertRegex(image.name, r"^mypi-lite-arm64-\d{4}-\d\d-\d\d\.img\.xz$")
        self.assertEqual(image.read_text(), "image\n")
        steps = ["prepare", "stage0", "stage1", "stage2", "stage-custom", "export-image"]
        self.assertEqual([step["key"] for step in self.of("plan")[0]["steps"]], steps)
        self.assertEqual([step["key"] for step in self.of("step")], steps)
        self.assertEqual(self.of("step")[1]["time"], "12:00:01")
        lines = [event["line"] for event in self.of("log")]
        self.assertIn("Reading 100%", lines)
        self.assertIn("pass=replaced-later host=raspberrypi wifi= layout=Norwegian", lines)
        name = image.name.removesuffix(".img.xz")
        self.assertEqual({*os.listdir(self.project / "output")}, {image.name, f"{name}.html", f"{name}.info", ".images.json", "build.log", "START-HERE.html"})
        self.assertEqual(self.events[-1]["type"], "done")
        self.assertFalse((self.temporary / "prepared").exists())
        self.assertNotIn("secret", (self.project / "output/build.log").read_text() + json.dumps(self.events))

    def test_name_of_an_image_for_other_people(self):
        self.assertRegex(self.build(SHARE_IMAGE="1", TARGET_HOSTNAME="mypi").name, "^mypi-to-share-lite-")
        self.assertRegex(self.build(SHARE_IMAGE="1", IMG_NAME="media-centre").name, "^media-centre-lite-")

    def test_second_build_is_quicker(self):
        self.build()
        self.build(FIRST_USER_PASS="other", TARGET_HOSTNAME="other", APPS="git")
        plan = self.of("plan")[0]
        self.assertTrue(plan["reused"])
        self.assertEqual([(step["key"], step["seconds"]) for step in plan["steps"]], [("prepare", 1), ("stage-custom", 1), ("export-image", 1)])
        self.assertEqual([step["key"] for step in self.of("step")], ["prepare", "stage-custom", "export-image"])
        self.build(FIRST_USER_NAME="ola")
        self.assertFalse(self.of("plan")[0]["reused"])
        saved = self.work / "build/base.json"
        saved.write_text(json.dumps(json.loads(saved.read_text()) | {"started": 0}))
        self.build(FIRST_USER_NAME="ola")
        self.assertFalse(self.of("plan")[0]["reused"])

    def test_continues_after_the_last_finished_stage(self):
        self.pigen_does('mkdir -p "$WORK_DIR/$(basename "$stage")/rootfs"; [ $n != 3 ] || exit 1')
        with self.assertRaises(build.BuildError):
            self.build()
        self.pigen_does('[ "$stage" != "$PWD/stage2" ] || [ ! -e "$WORK_DIR/stage2" ]; mkdir -p "$WORK_DIR/$(basename "$stage")/rootfs"')
        self.build()
        self.assertEqual([step["key"] for step in self.of("step")], ["prepare", "stage2", "stage-custom", "export-image"])
        self.build(IMAGE_TYPE="desktop")
        self.assertEqual([step["key"] for step in self.of("step")], ["prepare", "stage3", "stage4", "stage-custom", "export-image"])
        self.build()  # Back to Lite, which has nothing left to do
        self.assertEqual([step["key"] for step in self.of("step")], ["prepare", "stage-custom", "export-image"])
        # Other settings: what is there doesn't count, also when that build fails right away
        self.pigen_does("exit 1")
        with self.assertRaises(build.BuildError):
            self.build(FIRST_USER_NAME="ola")
        self.pigen_does(":")
        self.build()
        self.assertFalse(self.of("plan")[0]["reused"])

    def test_stopped_while_removing_an_old_system(self):
        self.build()
        with mock.patch.object(build.shutil, "rmtree", side_effect=build.Stopped), self.assertRaises(build.Stopped):
            (self.work / "build/stage0").mkdir()
            build.Base("other settings").clean()
        self.build()
        self.assertFalse(self.of("plan")[0]["reused"])

    def test_continuing_gets_new_package_lists(self):
        folder = self.pigen / "arm64"
        for finished, place in ((0, []), (2, ["stage2"]), (3, [])):
            build.choose_stages(folder, 3, finished)
            self.assertEqual([path.parent.name for path in folder.glob("*/00-apt-update")], place)
            self.assertEqual(len(list(folder.glob("*/SKIP"))), finished)

    def test_newest_pigen(self):
        upstream = self.temporary / "upstream"

        def git(*command: str) -> str:
            who = ("-c", "user.name=test", "-c", "user.email=test@example.com")
            return subprocess.run(["git", "-C", upstream, *who, *command], check=True, capture_output=True, text=True).stdout.strip()

        def publish(says: str) -> str:
            self.pigen_does(f"echo {says}")
            shutil.copytree(self.pigen / "arm64", upstream, dirs_exist_ok=True)
            git("add", "--all")
            git("commit", "--message", says)
            return git("rev-parse", "HEAD")

        upstream.mkdir()
        git("init", "--initial-branch", "arm64")
        commit = publish("one")
        with mock.patch.object(build, "PIGEN_URL", str(upstream)):
            for says, reused in (("one", False), ("one", True), ("two", False)):
                if says == "two":
                    commit = publish("two")
                self.pigen_does("echo tested")
                self.build(PIGEN_VERSION="newest")
                lines = [event["line"] for event in self.of("log")]
                self.assertEqual(lines[0], f"pi-gen {commit}")
                self.assertIn(says, lines)
                self.assertEqual(self.of("plan")[0]["reused"], reused)
                self.assertFalse([note for note in self.of("note") if "pi-gen" in note["text"]])
            # A download that was stopped halfway
            (self.work / "pi-gen/arm64/.complete").unlink()
            (self.work / "pi-gen/arm64/build.sh").unlink()
            self.build(PIGEN_VERSION="newest")
            self.assertIn("two", [event["line"] for event in self.of("log")])
            # The newest one can't be downloaded: the last one and its system are still there
            publish("three")
            real_git = build.git

            def no_clone(*command, **options):
                if command[0] == "clone":
                    raise subprocess.TimeoutExpired("git", 300)
                return real_git(*command, **options)

            with mock.patch.object(build, "git", no_clone):
                self.build(PIGEN_VERSION="newest")
            self.assertIn("two", [event["line"] for event in self.of("log")])
            self.assertTrue(self.of("plan")[0]["reused"])
            self.assertIn("from your last build", self.of("note")[0]["text"])
            # The project is a git worktree, so its .git points to a folder that isn't here
            (self.project / ".git").write_text("gitdir: /nowhere/.git/worktrees/x\n")
            with contextlib.chdir(self.project):
                self.build(PIGEN_VERSION="newest")
            self.assertIn("three", [event["line"] for event in self.of("log")])
            # A new version that doesn't work
            publish("four; exit 1")
            with self.assertRaisesRegex(build.BuildError, "stopped with an error.*Tested"):
                self.build(PIGEN_VERSION="newest")
            publish("three")
            self.build(PIGEN_VERSION="newest")
        # Without internet
        self.pigen_does("echo tested")
        with mock.patch.object(build, "PIGEN_URL", str(self.temporary / "nowhere")):
            for says, which in (("three", "from your last build"), ("tested", "that came with this project")):
                self.build(PIGEN_VERSION="newest")
                self.assertIn(says, [event["line"] for event in self.of("log")])
                self.assertIn(which, self.of("note")[0]["text"])
                shutil.rmtree(self.work / "pi-gen", ignore_errors=True)

    def test_versions_of_the_system(self):
        """Raspberry Pi moves to a new Debian: the old one gets a branch with its name."""
        upstream = self.temporary / "upstream"

        def git(*command: str) -> None:
            who = ("-c", "user.name=test", "-c", "user.email=test@example.com")
            subprocess.run(["git", "-C", upstream, *who, *command], check=True, capture_output=True)

        def publish(branch: str, codename: str, tag: str = "") -> None:
            git("checkout", "-B", branch)
            shutil.copytree(self.pigen / "arm64", upstream, dirs_exist_ok=True)
            script = upstream / "build.sh"
            script.write_text(script.read_text().replace(":-trixie}", f":-{codename}}}").replace("EXTRA", ""))
            git("add", "--all")
            git("commit", "--allow-empty", "--message", codename)
            if tag:
                git("tag", f"{tag}-raspios-{codename}-arm64")

        def made() -> str:
            return re.search("this is (.*)", "\n".join(event["line"] for event in self.of("log")))[1]

        upstream.mkdir()
        git("init")
        self.pigen_does('echo "this is $RELEASE"')
        publish("bullseye-arm64", "bullseye", "2021-10-30")
        publish("bookworm-arm64", "bookworm", "2023-10-10")
        publish("arm64", "trixie", "2025-10-01")
        publish("someones-patch-arm64", "trixie")
        with mock.patch.object(build, "PIGEN_URL", str(upstream)), mock.patch.object(build.packages, "available", return_value=None):
            self.assertEqual(build.os_versions("arm64"), {"newest": "trixie", "older": ["bookworm"], "fresh": True})
            for version, result in (("trixie", "trixie"), ("bookworm", "bookworm"), ("newest", "trixie")):
                self.build(PIGEN_VERSION="newest", OS_VERSION=version)
                self.assertEqual(made(), result)
                self.assertEqual(self.of("note"), [])
            with self.assertRaisesRegex(build.BuildError, '"forky".*newest, which is trixie now, or bookworm'):
                self.build(OS_VERSION="forky")

            publish("trixie-arm64", "trixie")
            publish("arm64", "forky", "2027-10-01")
            for version, result in (("trixie", "trixie"), ("forky", "forky")):
                self.build(OS_VERSION=version)  # "tested" is only for the newest
                self.assertEqual(made(), result)
            self.build(PIGEN_VERSION="newest")
            self.assertEqual(made(), "forky")
            self.assertRegex(self.of("note")[0]["text"], 'Raspberry Pi OS forky.*tested with trixie.*OS_VERSION="trixie"')
            self.build(PIGEN_VERSION="tested")
            self.assertEqual(made(), "trixie")
            self.assertEqual(build.os_versions("arm64"), {"newest": "forky", "older": ["trixie", "bookworm"], "fresh": True})
            # What to do when it doesn't work
            self.pigen_does("exit 1")
            publish("trixie-arm64", "trixie")
            publish("arm64", "forky")
            with self.assertRaisesRegex(build.BuildError, 'tested with Raspberry Pi OS trixie, not with forky.*OS_VERSION="trixie"'):
                self.build(PIGEN_VERSION="newest")
            with self.assertRaisesRegex(build.BuildError, "stopped with an error.$"):
                self.build(OS_VERSION="trixie", PIGEN_VERSION="newest")
            self.pigen_does('echo "this is $RELEASE"')

            # The old one doesn't have its branch yet, but this project has a pi-gen for it
            git("branch", "--delete", "--force", "trixie-arm64")
            self.assertEqual(build.os_versions("arm64")["older"], ["trixie", "bookworm"])
            self.build(OS_VERSION="trixie")
            self.assertEqual(made(), "trixie")
            self.assertEqual(self.of("note"), [])

        with mock.patch.object(build, "PIGEN_URL", str(self.temporary / "nowhere")), mock.patch.object(build.packages, "available", return_value=None):
            self.assertEqual(build.os_versions("arm64"), {"newest": "forky", "older": ["trixie", "bookworm"], "fresh": False})
            self.build(OS_VERSION="bookworm")
            self.assertEqual(made(), "bookworm")
            self.assertIn("from your last build", self.of("note")[0]["text"])
            shutil.rmtree(self.work / "pi-gen")
            self.build(OS_VERSION="trixie")  # Came with this project
            self.assertEqual(made(), "trixie")
            with self.assertRaisesRegex(build.BuildError, "Couldn't reach GitHub.*Raspberry Pi OS bookworm"):
                self.build(OS_VERSION="bookworm")
            (self.work / "os-versions-arm64.json").unlink()
            self.assertEqual(build.os_versions("arm64"), {"newest": "trixie", "older": [], "fresh": False})

    def test_pigen_has_moved(self):
        upstream = self.temporary / "upstream"
        shutil.copytree(self.pigen / "arm64", upstream)
        for command in (("init", "--initial-branch", "main"), ("add", "--all"), ("-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "--message", "one")):
            subprocess.run(["git", "-C", upstream, *command], check=True, capture_output=True)
        with mock.patch.object(build, "PIGEN_URL", str(upstream)):
            for version in ("newest", "trixie"):
                self.build(PIGEN_VERSION="newest", OS_VERSION=version)
                self.assertRegex(self.of("note")[0]["text"], "in another place now.*that came with this project")
            with self.assertRaisesRegex(build.BuildError, "OS bookworm in another place now"):
                self.build(OS_VERSION="bookworm")

    def test_a_package_that_does_not_exist(self):
        (self.project / "customize/packages.txt").write_text("htop\nhtpo\n")
        with mock.patch.object(build.packages, "available", return_value={"vim", "htop"}) as available:
            with self.assertRaisesRegex(build.BuildError, r'"htpo" in Raspberry Pi OS trixie. Did you mean "htop"\? Change it in customize/packages.txt. .*"vmi".*EXTRA_PACKAGES'):
                self.build(EXTRA_PACKAGES="vmi")
            self.assertEqual([step["key"] for step in self.of("step")], ["prepare"])  # Before the long part
            available.return_value = None  # Without internet it goes on as before, and only asks once
            available.reset_mock()
            self.build(EXTRA_PACKAGES="vmi")
            self.assertEqual(available.call_count, 1)
            (self.project / "customize/packages.txt").unlink()
            available.reset_mock()
            self.build()
            available.assert_not_called()

    def test_a_refusal_keeps_the_system_that_is_ready(self):
        self.build()
        with mock.patch.object(build.packages, "available", return_value={"htop"}), self.assertRaisesRegex(build.BuildError, "htpo"):
            self.build(EXTRA_PACKAGES="htpo", FIRST_USER_NAME="ola")
        self.build()
        self.assertTrue(self.of("plan")[0]["reused"])

    def test_real_pigen_says_what_it_makes(self):
        if not Path("/pi-gen").is_dir():
            self.skipTest("Only in the container")
        for arch in build.PIGEN_BRANCHES:
            self.assertRegex(build.release_of(Path("/pi-gen") / arch), "^[a-z]+$")

    def test_makes_the_container_ready(self):
        programs, scripts, pigen = self.temporary / "bin", self.temporary / "scripts", self.pigen / "arm64"
        keys = self.temporary / "keys"
        for folder in (programs, scripts, keys):
            folder.mkdir()
        (scripts / "sid").touch()
        (pigen / "depends").write_text("bash\nbash-static:bash-user-static\nnew-tool:new-package\nother-tool\n")
        with mock.patch.multiple(build, PROGRAMS=programs, DEBOOTSTRAP=scripts, KEYS=keys), mock.patch.object(build.subprocess, "run") as run:
            make_ready(pigen, "http://cache:3142")
            self.assertIn("debian-archive-keyring", run.call_args.args[0])  # A Debian that this container doesn't know yet
            (keys / "debian-archive-trixie-stable.gpg").touch()
            (programs / "bash-static").unlink()
            make_ready(pigen, "http://cache:3142")
            self.assertNotIn("debian-archive-keyring", run.call_args.args[0])
        self.assertTrue((programs / "bash-static").samefile(shutil.which("bash")))
        self.assertTrue((scripts / "trixie").samefile(scripts / "sid"))
        self.assertEqual(run.call_args.args[0][-2:], ["new-package", "other-tool"])
        self.assertEqual(run.call_args.kwargs["env"]["http_proxy"], "http://cache:3142")
        # Someone can stop it halfway, and then dpkg wants to be repaired first
        self.assertEqual([call.args[0][0] for call in run.call_args_list], ["dpkg", "apt-get", "apt-get"] * 2)
        self.assertEqual(run.call_args_list[0].args[0], ["dpkg", "--configure", "-a"])
        self.assertIn("--fix-broken", run.call_args.args[0])

    def test_our_own_stage_can_tell_something(self):
        self.pigen_does('echo "[12:00:00] Note: The dock is gone."')
        self.build()
        self.assertEqual({note["text"] for note in self.of("note")}, {"The dock is gone."})

    def test_failure(self):
        for extra, message in (
            ('echo "E: Unable to locate package vmi"; exit 1', 'There is no package called "vmi"'),
            ('echo "[12:00:00] Running your setup.sh"; echo oops; echo "[12:00:00] Build failed"; exit 1', "Your customize/setup.sh stopped"),
            ('echo "[12:00:00] Running your setup.sh"; seq 500; exit 1', "Your customize/setup.sh stopped"),
            ('echo "[12:00:00] Installing packages: vim"; echo "E: Unmet dependencies"; exit 1', "packages couldn't be installed"),
            ('echo "E: Version \'9\' for \'vim\' was not found"; exit 1', 'Version 9 of the package "vim"'),
            ('echo "[12:00:00] Setting up samba"; echo oops; exit 1', "Setting up Shared folder didn't work"),
            ("exit 1", "The build stopped with an error"),
        ):
            self.pigen_does(extra)
            with self.assertRaisesRegex(build.BuildError, message) as caught:
                self.build()
            self.assertTrue(caught.exception.log)
            self.assertTrue((self.project / "output/build.log").exists())
            self.assertEqual(self.of("done"), [])

    def test_no_image(self):
        self.pigen_does("exit 0")
        with self.assertRaisesRegex(build.BuildError, "without creating an image"):
            self.build()

    def test_only_one_at_a_time(self):
        with build.only_one(), self.assertRaisesRegex(build.BuildError, "already running"):
            self.build()

    def test_stopping_ends_everything_pigen_started(self):
        self.pigen_does(f"echo $$ > {self.work}/pid; sleep 60")

        def stop(*_args):
            raise build.Stopped

        old = signal.signal(signal.SIGUSR1, stop)
        self.addCleanup(signal.signal, signal.SIGUSR1, old)
        threading.Timer(1, os.kill, (os.getpid(), signal.SIGUSR1)).start()
        started = time.monotonic()
        with self.assertRaises(build.Stopped):
            self.build()
        self.assertLess(time.monotonic() - started, 8)
        time.sleep(0.2)
        self.assertNotIn(int((self.work / "pid").read_text()), running_groups())

    def test_a_forgotten_program_does_not_keep_the_build_waiting(self):
        # It keeps the output open, like gpg-agent. stop_leftovers finds it because it runs inside the system
        def stop_it():
            with suppress(OSError):
                os.kill(int((self.work / "pid").read_text()), signal.SIGKILL)

        with mock.patch.object(build, "stop_leftovers", stop_it):
            self.pigen_does(f"[ -f {self.work}/pid ] || {{ setsid sleep 60 & echo $! > {self.work}/pid; }}")
            started = time.monotonic()
            self.build()
        self.assertLess(time.monotonic() - started, 10)


# The parts of pi-gen and the image that our own stage needs
STAND_INS = r"""
on_chroot() { sed "s|/etc/|$ROOTFS_DIR/etc/|g" | HOME=$ROOTFS_DIR/home/kari bash -ec 'su() { bash -c "$3"; }; . /dev/stdin'; }
run_in_image() { sed "s|/etc/|$ROOTFS_DIR/etc/|g" "$1" | bash -e; }
"""


class Stage(ProjectTest):
    """Runs a script of our own stage, with a folder as the image."""

    def run_script(self, name: str, **settings: str) -> str:
        stage, self.image = self.temporary / "stage-custom", self.temporary / "image"
        shutil.copytree(ROOT / "builder/stage-custom", stage)
        (stage / "functions.sh").write_text(STAND_INS)
        (self.image / "home/kari").mkdir(parents=True)
        (self.image / "etc/apt/apt.conf.d").mkdir(parents=True)
        for folder in ("skel", "xdg/labwc", "xdg/labwc-greeter"):
            (self.image / "etc" / folder).mkdir(parents=True)
        for folder in ("labwc", "labwc-greeter"):
            (self.image / f"etc/xdg/{folder}/rc.xml").write_text("<openbox_config>\n</openbox_config>\n")
        script = stage / name
        return subprocess.run(["bash", "-e", script.name], cwd=script.parent, env=os.environ | {"ROOTFS_DIR": str(self.image), "PREPARED_DIR": str(self.temporary), "FIRST_USER_NAME": "kari"} | settings,
                              check=True, capture_output=True, text=True).stdout

    def read(self, name: str) -> str:
        return (self.image / name).read_text()

    def programs(self, *names: str) -> str:
        """A PATH with only these stand-ins, and what the scripts need themselves."""
        folder = self.temporary / f"bin-{len(names)}"
        folder.mkdir()
        for name in names:
            (folder / name).write_text("")
            (folder / name).chmod(0o755)
        for name in ("bash", "cat", "chmod", "cp", "date", "dirname", "grep", "mkdir", "rm", "sed"):
            (folder / name).symlink_to(shutil.which(name))
        return str(folder)

    def test_screen_needs_programs_of_the_desktop(self):
        note = "Turning the screen, and turning it off after a while, may not work"
        for programs, expected in ((("labwc", "kanshi", "swayidle", "wlopm"), False), (("labwc", "kanshi", "swayidle"), True)):
            with self.subTest(programs):
                said = self.run_script("02-features/02-run.sh", HAS_DESKTOP="1", SCREEN_ROTATION="90", BLANK_MINUTES="0", PATH=self.programs(*programs))
                self.assertEqual(note in said, expected)
                for folder in (self.temporary / "stage-custom", self.image):
                    shutil.rmtree(folder)

    def test_screen_of_a_desktop_that_keeps_its_look(self):
        said = self.run_script("02-features/02-run.sh", HAS_DESKTOP="1", SCREEN_ROTATION="90", BLANK_MINUTES="010")
        self.assertIn("so the desktop keeps Raspberry Pi's own look", said)
        for place in ("home/kari/.config/kanshi/config", "etc/xdg/labwc-greeter/config.kanshi"):
            self.assertEqual(self.read(place).count('output "*" transform 270'), 3)
        for place in ("home/kari/.config/labwc/autostart", "etc/xdg/labwc-greeter/autostart"):
            self.assertIn("swayidle -w timeout 600 'wlopm --off \\*'", self.read(place))
        self.assertIn("mapToOutput", self.read("etc/xdg/labwc/rc.xml"))

    def test_screen_that_stays_as_it_is(self):
        said = self.run_script("02-features/02-run.sh", HAS_DESKTOP="1", SCREEN_ROTATION="0", BLANK_MINUTES="0")
        self.assertNotIn("Turning the screen", said)
        self.assertEqual(list((self.image / "home/kari").iterdir()), [])

    def test_updates_from_raspberry_pi(self):
        """The archive of the next version has another name for itself, but not another address."""
        self.run_script("02-features/04-run.sh", AUTO_UPDATES="1", FAIL2BAN="0")
        self.assertIn('"site=archive.raspberrypi.com,codename=${distro_codename}";', self.read("etc/apt/apt.conf.d/52pi-image-updates"))


class StartPage(ProjectTest):
    def page(self, apps: tuple[str, ...] = (), **changed: str) -> str:
        path = self.temporary / "page.html"
        write_start_page(path, values(TARGET_HOSTNAME="mypi", **{"SPLASH": "default", **changed}), apps, "mypi.img.xz", self.project)
        return path.read_text(encoding="utf-8")

    def test_says_how_to_log_in(self):
        page = self.page(("docker", "cockpit", "homeassistant", "pihole", "samba"))
        for text in ("mypi.img.xz", "ssh kari@mypi.local", '<a href="https://mypi.local:9090">', "http://mypi.local:8123", r"\\mypi.local\Shared",
                     "<code>docker run --rm hello-world</code>", "downloads Home Assistant and Pi-hole the first time"):
            self.assertIn(text, page)
        self.assertIn("SSH is off", self.page(ENABLE_SSH="0"))
        self.assertIn("press Ctrl+Alt+F2, and log in", self.page(ENABLE_SSH="0", KIOSK_URL="https://x.org"))
        self.assertIn("Kodi starts on the TV", self.page(ENABLE_SSH="0", APPS="kodi"))
        self.assertIn("pi-restore", page)
        self.assertIn("pi-update", page)
        self.assertNotIn("pi-restore", self.page(ENABLE_SSH="0", APPS="kodi"))

    def test_a_desktop_opens_on_the_screen(self):
        page = self.page(("vlc",), IMAGE_TYPE="desktop")
        for text in ("When the desktop asks", "Or to log in from another computer", "in the menu of the desktop"):
            self.assertIn(text, page)
        self.assertIn("opens by itself", self.page(IMAGE_TYPE="desktop", AUTOLOGIN="1", ENABLE_SSH="0"))

    def test_has_no_secrets(self):
        page = self.page(FIRST_USER_PASS="secret-1", WPA_PASSWORD="secret-2", WPA_ESSID="Home", CONNECT_KEY="rpuak_secret-3")
        self.assertNotIn("secret-", page)

    def test_trouble(self):
        page = self.page(SPLASH="orbit")
        for text in ("mypi.local isn&#x27;t found", "ssh-keygen -R mypi.local", "press Esc"):
            self.assertIn(text, page)
        page = self.page(ENABLE_SSH="0")
        self.assertNotIn("ssh-keygen", page)
        self.assertNotIn("press Esc", page)

    def test_an_image_for_other_people(self):
        page = self.page(SHARE_IMAGE="1", WPA_ESSID="Maker")
        for text in ("pi-setup.txt", "bootfs", "so you can share it"):
            self.assertIn(text, page)
        self.assertNotIn("Maker", page)
        self.assertNotIn("pi-setup.txt", self.page())
        self.assertNotIn("pi-wifi.txt", page)

    def test_correcting_the_wifi(self):
        self.assertIn("The Wi-Fi doesn&#x27;t work, or you have a new router", self.page(WPA_ESSID="Home"))
        self.assertIn("You want to use Wi-Fi</h3>", self.page())
        for other in ({"HOTSPOT_NAME": "Mine"}, {"DISABLE_WIFI": "1"}):
            self.assertNotIn("pi-wifi.txt", self.page(**other))

    def test_the_logo_may_disappear_during_the_build(self):
        self.assertIn("mypi is ready", self.page(SPLASH="custom"))

    def test_escapes_everything(self):
        page = self.page(WPA_ESSID="<script>&", KIOSK_URL="https://x/?a=1&b='2'")
        self.assertIn("&lt;script&gt;&amp;", page)
        self.assertNotIn("<script", page)
        self.assertIn('href="https://x/?a=1&amp;b=&#x27;2&#x27;"', page)


class Workflows(unittest.TestCase):
    def test_an_issue_only_blames_what_failed(self):
        """When a job before it failed, the main one didn't run, and the issue shouldn't say that it didn't work."""
        for path in (ROOT / ".github/workflows").glob("*.yml"):
            tell = path.read_text().partition("\n  tell:\n")[2]
            if jobs := re.search(r"needs: \[(.*)\]", tell):
                self.assertRegex(tell, rf"title: .*needs\.({jobs[1].replace(', ', '|')})\.result", path.name)


    def test_only_the_same_kind_of_run_is_cancelled(self):
        """A weekly check or a merged pull request shouldn't end hours of building that someone started."""
        for path in (ROOT / ".github/workflows").glob("*.yml"):
            if "cancel-in-progress: true" in (text := path.read_text()):
                self.assertRegex(text, r"\n  group: .*\$\{\{ github\.event_name \}\}", path.name)


class Compose(unittest.TestCase):
    def test_studio_is_only_for_this_computer(self):
        self.assertIn("127.0.0.1:8080:8080", (ROOT / "compose.yaml").read_text())


if __name__ == "__main__":
    unittest.main()
