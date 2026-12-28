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
    "systemctl": 'case "$2" in *"@$FAILS".service) exit 1 ;; *new.service) touch "$HERE/new.started" ;; esac',
    "sleep": "",
    "uname": 'echo "${KERNEL:-6.18.70+rpt-rpi-v8}"',
    "docker": """
app=$(basename "$PWD")
case "$*" in
    info) [ "$FAILS" != docker ] ;;
    ps*) app=$(basename "${!#}"); [ "$app" = stopped ] || { echo "$app-1"; [ ! -e "$HERE/$app.started" ] || echo "$app-2"; } ;;
    *pull*) [ "$FAILS" != "$app-pull" ] ;;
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
        self.assertEqual(self.asked.count("image prune"), 1)
        self.assertNotIn("prune --all", self.asked)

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

    def test_own_kernel(self):
        self.assertIn("Your own kernel (6.18.70-studio-rpi-v8) doesn't get updates", self.update(KERNEL="6.18.70-studio-rpi-v8"))
        self.assertNotIn("kernel", self.update())

    def test_never_together_with_a_backup(self):
        with open(self.temporary / "pi-backup.lock", "w") as lock:
            subprocess.run(["flock", str(lock.fileno())], pass_fds=[lock.fileno()], check=True)
            self.assertIn("running already", self.update(works=False))
        self.assertEqual(self.asked, "")

    def test_asks_before_it_touches_the_apps(self):
        self.apps("one", "two")
        for answer, updates in (("n\n", False), ("\n", True)):
            (self.temporary / "asked").write_text("")
            ours, theirs = pty.openpty()
            process = subprocess.Popen([self.script], env=os.environ | {"PI_UPDATE_SERVICE": "1"}, stdin=theirs, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            os.write(ours, answer.encode())
            said = process.communicate(timeout=60)[0]
            os.close(theirs)
            os.close(ours)
            self.assertIn("Next are your Docker apps: one two\n", said)
            self.assertIn("pi-backup", said)
            self.assertEqual("pull" in (self.temporary / "asked").read_text(), updates)


if __name__ == "__main__":
    unittest.main()
