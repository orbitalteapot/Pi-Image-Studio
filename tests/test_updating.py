"""The command pi-update, with programs in the place of apt, Docker and systemd that only write down what they are asked."""

import os
import pty
import subprocess
import unittest

from support import ROOT, ProjectTest

SCRIPT = ROOT / "builder/stage-custom/02-features/files/pi-update"
FAKES = {
    "apt-get": '[ "$FAILS" != "${!#}" ]',
    "dpkg": "",
    "dpkg-query": 'printf "installed ok bash\\nhalf-installed reinstreq sudo\\n$QUERY"',
    "systemctl": 'case "$2" in *"@$FAILS".service) exit 1 ;; *new.service) touch "$HERE/new.started" ;; esac',
    "sleep": "",
    "lslocks": 'if [ -e "$HERE/busy" ]; then echo /var/lib/apt/lists/lock; rm "$HERE/busy"; fi',
    "uname": 'echo "${KERNEL:-6.18.70+rpt-rpi-v8}"',
    "docker": """
app=$(basename "$PWD")
case "$*" in
    info) [ "$FAILS" != docker ] ;;
    ps*) app=$(basename "${!#}"); [[ $app == stopped || $* == *"$HERE/compose/linked" ]] || { echo "$app-1"; [ ! -e "$HERE/$app.started" ] || echo "$app-2"; } ;;
    *--help) echo "$HELP" ;;
    *config) cat compose.yaml ;;
    "compose pull --quiet web") [ -n "$PUBLISHED" ] ;;
    *" build "*) [ "$FAILS" != "$app-build" ] ;;
    *pull*) [ "$FAILS" != "$app-pull" ] ;;
    *.Image*) shift 3; for id; do echo "image-of-$id"; done ;;
    inspect*) echo "false ${RESTARTS:-0}" ;;
esac""",
}


class Updating(ProjectTest):
    def setUp(self) -> None:
        super().setUp()
        for name in ("bin", "boot", "compose"):
            (self.temporary / name).mkdir()
        for name, does in FAKES.items():
            self.program(name, f'#!/bin/bash\nHERE={self.temporary}\necho "{name} $*" >> $HERE/asked\n{does}\n')
        text = SCRIPT.read_text()
        for old, new in {"/usr/sbin:/usr/bin": f"{self.temporary}/bin:/usr/bin", "folder=/opt/compose": f"folder={self.temporary}/compose",
                         "/run/": f"{self.temporary}/", "find /boot/firmware": f"find {self.temporary}/boot", "((EUID))": "false"}.items():
            self.assertIn(old, text)
            text = text.replace(old, new)
        self.script = self.program("pi-update", text)

    def program(self, name: str, text: str) -> str:
        path = self.temporary / "bin" / name
        path.write_text(text)
        path.chmod(0o755)
        return str(path)

    def apps(self, *names: str) -> None:
        for name in names:
            (self.temporary / "compose" / name).mkdir()
            (self.temporary / "compose" / name / "compose.yaml").touch()

    def update(self, *arguments: str, works: bool = True, **environment: str) -> str:
        (self.temporary / "asked").write_text("")
        done = subprocess.run([self.script, *arguments], env=os.environ | environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.asked = (self.temporary / "asked").read_text()
        self.assertEqual(done.returncode == 0, works, done.stdout)
        return done.stdout

    def test_only_a_system(self):
        said = self.update()
        self.assertIn("The system is up to date.", said)
        self.assertTrue(said.endswith("\nDone.\n"))
        self.assertNotIn("docker", self.asked)
        self.assertNotIn("restart", said.lower())
        self.assertIn("no Docker apps", self.update("apps"))

    def test_apps(self):
        self.apps("new", "same", "stopped")
        said = self.update()
        self.assertIn("full-upgrade", self.asked)
        self.assertIn("\nnew\nIt has a new version", said)
        self.assertIn("\nsame\nIt was up to date already.", said)
        self.assertIn("\nstopped\nIt isn't running, so it stays as it is.", said)
        self.assertIn("\nnew runs.", said)
        self.assertNotIn("same runs", said)
        self.assertNotIn("stopped.service", self.asked)
        self.assertIn("image rm image-of-new-1\n", self.asked)  # Also when it has a name of its own, such as nextcloud:35
        self.assertEqual(self.asked.count("image rm"), 1)
        self.assertEqual(self.asked.count("image prune"), 1)
        self.assertNotIn("prune --all", self.asked)

    def test_an_app_on_another_drive(self):
        drive = self.temporary / "ssd"
        drive.mkdir()
        (drive / "compose.yaml").touch()
        (self.temporary / "compose/linked").symlink_to(drive)
        self.assertIn("\nlinked\nIt was up to date already.", self.update("apps"))

    def test_an_app_that_is_built_on_the_pi(self):
        self.apps("blog", "same")
        services = "services:\n  db:\n    image: mariadb\n    environment:\n      build: 1\n  web:\n    build:\n      context: .\n"
        new = {"HELP": "  --ignore-buildable  Ignore images that can be built"}
        for image, options, builds in (("", new, True), ("    image: blog\n", new, True), ("    image: blog\n", {}, True),
                                       ("", new | {"PUBLISHED": "1"}, True), ("    image: blog\n", new | {"PUBLISHED": "1"}, False)):
            with self.subTest(image=image, options=options):
                (self.temporary / "compose/blog/compose.yaml").write_text(services + image)
                self.update("apps", **options)
                self.assertEqual("compose pull --ignore-buildable --quiet\n" in self.asked, "HELP" in options)
                self.assertEqual(self.asked.count(" build "), builds)
                self.assertEqual(self.asked.count("compose build --pull --quiet web\n"), builds)
        self.assertIn("Something didn't work: blog. ", self.update("apps", works=False, FAILS="blog-build"))

    def test_goes_on_when_something_fails(self):
        self.apps("a", "b", "c")
        for fails, name in (("a-pull", "a"), ("a", "a"), ("full-upgrade", "the system"), ("update", "the system")):
            said = self.update(works=False, FAILS=fails)
            self.assertIn(f"Something didn't work: {name}. ", said)
            self.assertIn("restart compose@c.service", self.asked)
        self.update("apps", works=False, FAILS="a-pull")
        self.assertNotIn("compose@a.service", self.asked)  # The old version keeps running
        self.assertIn("Docker isn't running", self.update(works=False, FAILS="docker"))

    def test_an_app_that_does_not_keep_running(self):
        self.apps("new")
        self.assertIn("new stops all the time", self.update("apps", works=False, RESTARTS="7"))

    def test_one_of_both(self):
        self.apps("same")
        self.update("apps")
        self.assertNotIn("apt-get", self.asked)
        self.update("system")
        self.assertNotIn("docker", self.asked)
        self.assertIn("Type pi-update", self.update("same", works=False))
        self.assertEqual(self.asked, "")

    def test_says_when_a_restart_is_needed(self):
        self.program("dpkg", f"#!/bin/sh\necho new > {self.temporary}/boot/kernel8.img\n")
        self.assertIn("sudo reboot", self.update())

    def test_waits_for_other_updates(self):
        (self.temporary / "busy").touch()
        self.assertIn("The Pi is busy with other updates.", self.update())
        self.assertLess(self.asked.rindex("lslocks"), self.asked.index("dpkg"))
        self.assertNotIn("busy", self.update())

    def test_repairs_an_update_that_was_cut_off(self):
        self.update()
        self.assertRegex(self.asked, "apt-get .*--fix-broken full-upgrade")
        self.assertNotIn("download", self.asked)
        self.program("apt-get", f'#!/bin/sh\necho "apt-get $*" >> {self.temporary}/asked\n[ "$1" != download ] || touch dbus_2_arm64.deb\n')
        self.update(QUERY="unpacked reinstreq dbus")
        self.assertRegex(self.asked, r"(?s) update\n.*apt-get download dbus\ndpkg .*--unpack \./dbus_2_arm64\.deb\napt-get .*full-upgrade")

    def test_own_kernel(self):
        self.assertIn("Your own kernel (6.18.70-studio-rpi-v8) doesn't get updates", self.update(KERNEL="6.18.70-studio-rpi-v8"))
        self.assertNotIn("kernel", self.update())

    def test_never_together_with_a_backup(self):
        with open(self.temporary / "pi-backup.lock", "w") as lock:
            subprocess.run(["flock", str(lock.fileno())], pass_fds=[lock.fileno()], check=True)
            self.assertIn("running already", self.update(works=False))
        self.assertEqual(self.asked, "")

    def answer(self, keys: str, lost: str = "") -> str:
        """Types an answer, or loses the connection after a line of the script. Returns what the programs were asked."""
        (self.temporary / "asked").write_text("")
        ours, theirs = pty.openpty()
        os.write(ours, keys.encode())
        with subprocess.Popen([self.script], env=os.environ | {"PI_UPDATE_SERVICE": "1"}, stdin=theirs, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as process:
            os.close(theirs)
            said = ""
            for line in process.stdout:
                said += line
                if lost and lost in line:
                    os.close(ours)
        if not lost:
            os.close(ours)
        self.assertIn("Next are your Docker apps: one two\n", said)
        self.assertIn("pi-backup", said)
        return (self.temporary / "asked").read_text()

    def test_asks_before_it_touches_the_apps(self):
        self.apps("one", "two")
        for keys, updates in (("n\n", False), ("NO\n", False), ("\n", True), ("Yes\n", True), ("later\nq\nn\n", False), ("later\ny\n", True), ("\x04", False)):
            self.assertEqual("compose pull" in self.answer(keys), updates, keys)

    def test_leaves_the_apps_alone_when_the_connection_is_lost(self):
        self.apps("one", "two")
        self.program("dpkg", "#!/bin/sh\n/bin/sleep 0.5\n")
        for lost in ("Updating the system", "Next are your"):
            self.assertNotIn("docker", self.answer("", lost), lost)


if __name__ == "__main__":
    unittest.main()
