import os
import subprocess
import sys

from support import ROOT, ProjectTest

# Behaves like an emulated Pi. PROBLEM says what is wrong with it.
EMULATOR = r"""
import json, os, re, socket, sys, threading

problem = os.environ.get("PROBLEM", "")
work = re.search(r"path=(.*)/serial,", " ".join(sys.argv))[1]
name = "other" if problem == "name" else "mypi"
pictures = 0


def listen(which):
    server = socket.socket(socket.AF_UNIX)
    server.bind(f"{work}/{which}")
    server.listen()
    return server


def screendump(path):
    global pictures
    pictures += 1
    show = pictures < 6 and problem != "animation"
    data = bytearray((bytes((10, 12, 20)) if show else bytes(3)) * 100)
    if show:
        data[150 + pictures] = 255
    with open(path, "wb") as file:
        file.write(b"P6 10 10 255\n" + data)
    if pictures == 6:
        started.set()


def talk():
    serial = consoles.accept()[0]
    lines = serial.makefile("r")
    say = lambda text: serial.sendall(text.replace("\n", "\r\n").encode())
    started.wait()
    if problem == "panic":
        say("[    3.1] Kernel panic - not syncing: No working init found.\n")
        return
    if problem == "restart":
        os._exit(0)
    say(f"Debian GNU/Linux 13 {name} ttyAMA0\n\n{name} login: ")
    logins = 0
    while line := lines.readline():
        say(line)
        if line == "\n":
            say(f"{name} login: ")
        elif line == "kari\n":
            say("Passord: ")
            password = lines.readline()
            logins += 1
            if logins == 1:  # Too busy the first time
                say(f"\nlogin: timed out after 60 seconds\n{name} login: ")
            elif password == "p$a 'x\n":
                say("Welcome\nLast login: Fri\nkari@mypi:~ $ ")
            else:
                say(f"\nLogin incorrect\n{name} login: ")
        elif line.startswith("echo logged-"):
            say("logged-in\n")
        elif line.startswith("timeout 600 systemctl"):
            address = "" if problem == "network" else "169.254.243.57 fe80::83e2"
            disk = 2.5 if problem == "disk" else 7.4
            failed = "session-1.scope rpi-eeprom-update.service " + ("nginx.service" if problem == "service" else "")
            say(f"degraded\n<name={name}>\n<kernel=6.18.70-studio-rpi-v8>\n<addresses={address}>\n<disk={int(disk * 1e9)}>\n<failed={failed}>\n")
        elif line.startswith("journalctl"):
            say("nginx: bad config\n<shown>\n")


started = threading.Event()
consoles, controls = listen("serial"), listen("control")
threading.Thread(target=talk, daemon=True).start()
control = controls.accept()[0].makefile("rw")
print('{"QMP": {}}', file=control, flush=True)
for line in control:
    command = json.loads(line)
    print('{"event": "STOP"}', file=control)
    if command["execute"] == "screendump":
        screendump(command["arguments"]["filename"])
    if command["execute"] == "send-key" and len(command["arguments"]["keys"]) == 3:
        sys.exit()
    print('{"return": {}}', file=control, flush=True)
"""

SSH = """#!/bin/sh
[ "$SSHPASS" = "p\\$a 'x" ] && [ "$PROBLEM" != ssh ] && echo mypi
"""

# Runs a program with a clock that goes 20 times as fast
FAST = """
import runpy, sys, time
sleep, clock = time.sleep, time.monotonic
time.sleep = lambda seconds: sleep(seconds / 20)
time.monotonic = lambda: clock() * 20
del sys.argv[0]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


class StartTest(ProjectTest):
    """Tests tests/start/drive.py. For the real thing, run tests/start/start.sh with an image."""

    def start(self, problem: str = "", number: int = 1, **settings: str) -> tuple[int, str]:
        emulator, ssh = self.put("emulator.py", EMULATOR), self.put("bin/sshpass", SSH)
        ssh.chmod(0o755)
        results = self.temporary / "results"
        results.mkdir()
        environment = os.environ | {
            "PROBLEM": problem, "PATH": f"{ssh.parent}:{os.environ['PATH']}", "TARGET_HOSTNAME": "mypi", "FIRST_USER_NAME": "kari", "FIRST_USER_PASS": "p$a 'x",
            "SPLASH": "orbit", "SPLASH_BACKGROUND": "#0a0c14", "ENABLE_SSH": "1", "PUBKEY_ONLY_SSH": "0", "STATIC_IP": ""} | settings
        done = subprocess.run([sys.executable, "-c", FAST, ROOT / "tests/start/drive.py", str(number), str(3 * 10**9), self.temporary, results, sys.executable, emulator],
                              env=environment, capture_output=True, text=True, timeout=120)
        self.assertNotIn("Traceback", done.stderr)
        return done.returncode, done.stderr.strip().partition("\n")[0]

    def test_good_image(self) -> None:
        self.assertEqual(self.start(), (0, ""))
        self.assertTrue(list((self.temporary / "results").glob("screen-1-*.png")))

    def test_own_kernel(self) -> None:
        self.assertEqual(self.start(KERNEL="custom", KERNEL_MODELS="2712"), (0, ""))  # For a Pi 5, so not tested here
        for made, answer in (("6.18.70-studio-rpi-v8", (0, "")), ("6.18.71-studio-rpi-v8", (1, "The Pi runs the kernel 6.18.70-studio-rpi-v8, and not the one you made: 6.18.71-studio-rpi-v8."))):
            self.setUp()
            (self.temporary / "kernel").mkdir()
            (self.temporary / f"kernel/linux-image-{made}_6.18.70-1_arm64.deb").touch()
            self.assertEqual(self.start(KERNEL="custom", KERNEL_MODELS="v8 2712"), answer)

    def test_second_start(self) -> None:
        self.assertEqual(self.start(number=2), (0, ""))

    def test_image_without_animation(self) -> None:
        self.assertEqual(self.start("animation", SPLASH="text"), (0, ""))

    def test_problems(self) -> None:
        for problem, sentence in {
            "panic": "Linux crashed while it started (kernel panic).",
            "restart": "The Pi restarted or switched off by itself.",
            "animation": "The boot animation wasn't shown.",
            "name": 'The name of the Pi is "other" instead of "mypi".',
            "disk": "The system wasn't made as large as the SD card.",
            "service": "The service nginx.service failed.",
            "network": "The Pi didn't get an address on the network.",
            "ssh": "Logging in over SSH with the password didn't work.",
        }.items():
            with self.subTest(problem):
                self.setUp()
                self.assertEqual(self.start(problem), (1, sentence))

    def test_older_system_restarts_first(self) -> None:
        self.assertEqual(self.start("restart", number=0), (0, ""))
        for problem, sentence in {"panic": "Linux crashed while it started (kernel panic).", "": "The Pi didn't restart after it got itself ready."}.items():
            self.setUp()
            self.assertEqual(self.start(problem, number=0), (1, sentence))

    def test_wrong_password(self) -> None:
        self.assertEqual(self.start(FIRST_USER_PASS="wrong"), (1, 'Logging in as "kari" with the password didn\'t work.'))
