"""One start of an image in the emulator: watches the screen, logs in and checks what works.
start.sh runs this twice, because the first start of a Pi is special. Ends with 1 and a sentence if something is wrong."""

import atexit
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path

from PIL import Image

PROJECT = Path(__file__).resolve().parent.parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(PROJECT / "builder"))

from piimage import settings  # noqa: E402
from piimage.themes import THEMES, parse_colour  # noqa: E402

# Services that can't work in the emulator, and why. All others must not fail.
EMULATOR_ONLY = {
    "rpi-eeprom-update.service": "there is no chip with firmware to update",
    "lightdm.service": "the desktop needs a graphics chip",
    "pi-kiosk.service": "the kiosk needs a graphics chip",
}

# When the Pi says one of these, it's no use to wait any longer
STUCK = {
    r"Kernel panic": "Linux crashed while it started (kernel panic).",
    r"emergency mode|root account is locked": "The Pi stopped in emergency mode, because a part of the system couldn't start.",
    r"\(initramfs\)": "Linux couldn't open the system on the SD card.",
}

# Systemd is ready when it isn't "starting" any more. The < > make the answers easy to find.
CHECKS = ("timeout 600 systemctl is-system-running --wait; echo \"<name=$(hostname)>\"; echo \"<kernel=$(uname -r)>\"; echo \"<addresses=$(hostname -I)>\"; echo \"<disk=$(findmnt -bno SIZE /)>\"; "
          "echo \"<failed=$(systemctl list-units --state=failed --plain --no-legend --no-pager | cut -d' ' -f1 | tr '\\n' ' ')>\"\n")


class Failed(Exception):
    """What is wrong, as a sentence."""


class Ended(Failed):
    """The emulator stops when the Pi restarts."""


def is_animation(picture: Image.Image, background: tuple[int, int, int]) -> bool:
    """The boot animation has its own colour all around it. Text has a black background, and an empty screen has no picture."""
    right, bottom = picture.width - 1, picture.height - 1
    corners = [picture.getpixel(place) for place in ((0, 0), (right, 0), (0, bottom), (right, bottom))]
    return (all(abs(a - b) <= 8 for corner in corners for a, b in zip(corner, background))  # Some screens have fewer colours
            and any(low != high for low, high in picture.getextrema()))


class Pi:
    def __init__(self, command: list[str], work: Path, results: Path, number: int):
        self.work, self.results, self.number = work, results, number
        self.started = time.monotonic()
        self.text = ""  # Everything the Pi said on its serial port
        self.recent: list[bytes] = []  # The last few pictures, so that a blinking cursor isn't news
        self.watch_for: tuple[int, int, int] | None = None  # The background of the boot animation
        self.animation = 0  # Pictures of it so far
        for name in ("serial", "control"):
            (work / name).unlink(missing_ok=True)
        with open(results / "emulator.log", "a") as log:
            self.process = subprocess.Popen([
                *command,
                "-chardev", f"socket,id=serial,path={work}/serial,server=on,wait=off,logfile={results}/serial-{number}.log", "-serial", "chardev:serial",
                "-qmp", f"unix:{work}/control,server=on,wait=off",
                # systemd thinks the emulator's network card is a cable between two computers. It chooses an address
                # itself then, one that starts with 169.254.
                "-netdev", "user,id=net,net=169.254.0.0/16,host=169.254.0.2,dns=169.254.0.3",
            ], stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        atexit.register(self.stop)
        self.control = self.connect("control")
        self.answers = self.control.makefile("r")
        self.answers.readline()  # Says hello
        self.ask("qmp_capabilities")
        self.serial = self.connect("serial")
        threading.Thread(target=self.listen, daemon=True).start()

    def connect(self, name: str) -> socket.socket:
        for _ in range(100):
            connection = socket.socket(socket.AF_UNIX)
            try:
                connection.connect(str(self.work / name))
                return connection
            except OSError:
                connection.close()
                time.sleep(0.1)
        raise Failed("The emulator (QEMU) didn't start. See emulator.log.")

    def stop(self) -> None:
        self.process.kill()
        self.process.wait()

    def listen(self) -> None:
        # In a thread, because the emulator stops when nobody reads the serial port
        with suppress(OSError), self.serial.makefile("r", encoding="utf-8", errors="replace", newline="") as lines:
            while letter := lines.read(1):
                self.text += letter

    def say(self, text: str) -> None:
        print(f"{time.monotonic() - self.started:5.0f}s  {text}", flush=True)

    def ask(self, command: str, **arguments) -> dict:
        """Tells the emulator to do something, and returns its answer. Empty if it has ended."""
        try:
            self.control.sendall(json.dumps({"execute": command, "arguments": arguments}).encode() + b"\n")
            for line in self.answers:
                if "event" not in (answer := json.loads(line)):
                    return answer
        except OSError:
            pass
        return {}

    def press(self, *keys: str) -> None:
        self.ask("send-key", keys=[{"type": "qcode", "data": key} for key in keys])

    def look(self) -> None:
        """Takes a picture of the screen, and saves it when there is something new."""
        path = self.work / "screen.ppm"
        # QEMU can lock up when it does this while the Pi reads from its SD card, so let the Pi wait
        self.ask("stop")
        answer = self.ask("screendump", filename=str(path))
        self.ask("cont")
        if "return" not in answer:
            return
        picture = Image.open(path).convert("RGB")
        pixels = picture.tobytes()
        if pixels not in self.recent:
            picture.save(self.results / f"screen-{self.number}-{time.monotonic() - self.started:04.0f}s.png")
            self.animation += bool(self.watch_for and is_animation(picture, self.watch_for))
        self.recent = [pixels, *self.recent[:2]]

    def wait(self, pattern: str, seconds: float, after: int = 0) -> re.Match | None:
        """Waits until the Pi says something. after is how much of the text to skip."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            ended = self.process.poll() is not None
            if found := re.search(pattern, self.text[after:]):
                return found
            for sign, problem in STUCK.items():
                if re.search(sign, self.text):
                    self.look()
                    raise Failed(problem)
            if ended:
                raise Ended("The Pi restarted or switched off by itself.")
            self.look()
            time.sleep(3)
        return None

    def type(self, text: str) -> int:
        """Returns where the answer starts."""
        position = len(self.text)
        self.serial.sendall(text.encode())
        return position

    def wait_for_silence(self) -> None:
        """What we type while the Pi is still busy can get lost, or end up in the next question."""
        for _ in range(12):
            length = len(self.text)
            time.sleep(5)
            if length == len(self.text):
                return

    def log_in(self, user: str, password: str) -> bool:
        for _ in range(4):  # A Pi that is still busy starting can be too slow: you get 60 seconds
            for _ in range(8):
                if prompt := self.wait(r"[\w-]+ login: ", 10, self.type("\n")):
                    break
            else:
                continue
            self.wait_for_silence()
            # The question is in the language of the image. Lines with [ are messages from Linux.
            if not self.wait(r"\n(?!\[)[^\n]*: ?$", 60, self.type(user + "\n")):
                continue
            position = self.type(password + "\n")
            asks_again = rf"\n{re.escape(prompt[0])}"
            if self.wait(asks_again, 10, position):
                continue
            for _ in range(12):
                # In two parts, so what we type isn't taken for the answer
                self.type("echo logged-''in\n")
                if found := self.wait(f"logged-in|{asks_again}", 15, position):
                    if found[0] == "logged-in":
                        self.wait_for_silence()
                        return True
                    break
        return False

    def ssh(self, user: str, password: str, address: str) -> str:
        """The name of the Pi, asked over SSH. Empty if that doesn't work."""
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.ask("human-monitor-command", **{"command-line": f"hostfwd_add net tcp:127.0.0.1:{port}-{address}:22"})
        command = ["sshpass", "-e", "ssh", "-F", "/dev/null", "-p", str(port), "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                   "-o", "PubkeyAuthentication=no", "-o", "ConnectTimeout=60", "-o", "LogLevel=ERROR", f"{user}@127.0.0.1", "hostname"]
        for _ in range(3):
            answer = subprocess.run(["timeout", "180", *command], env=os.environ | {"SSHPASS": password}, stdin=subprocess.DEVNULL, capture_output=True, text=True)
            if answer.returncode == 0:
                return answer.stdout.strip()
            self.say(f"No SSH yet: {answer.stderr.strip()}")
            time.sleep(10)
        return ""


def own_kernels(folder: Path) -> list[str]:
    """The versions of the kernels that the build made, from the names of their packages: linux-image-6.18.70-studio-rpi-v8_1_arm64.deb"""
    return [path.name.removeprefix("linux-image-").split("_")[0] for path in sorted(folder.glob("linux-image-*.deb"))]


def check(pi: Pi, values: settings.Values, image_size: int) -> list[str]:
    """Returns everything that is wrong, as sentences."""
    problems = []
    user, password = values["FIRST_USER_NAME"], values["FIRST_USER_PASS"]
    has_animation = values["SPLASH"] in THEMES
    if has_animation:
        pi.watch_for = parse_colour(values["SPLASH_BACKGROUND"])
    if not pi.wait(r"(?m)^\S+ login: ", 1500):
        raise Failed("The Pi never asked for a login.")
    pi.say("Asks for a login")
    pi.watch_for = None
    if has_animation and pi.animation < 3:
        problems.append("The boot animation wasn't shown.")

    if not pi.log_in(user, password):
        raise Failed("\n".join([*problems, f'Logging in as "{user}" with the password didn\'t work.']))
    pi.say("Logged in")
    position = pi.type(CHECKS)
    if not pi.wait(r"<failed=[^$<>]*>", 900, position):
        raise Failed("The Pi didn't answer any more after logging in.")
    answers = dict(re.findall(r"<(\w+)=([^$<>]*)>", pi.text[position:]))
    failed = answers["failed"].split()
    pi.say(f"Name: {answers['name']}. Kernel: {answers['kernel']}. System: {int(answers['disk']) / 1e9:.1f} GB. Failed services: {', '.join(failed) or 'none'}")

    if answers["name"] != values["TARGET_HOSTNAME"]:
        problems.append(f'The name of the Pi is "{answers["name"]}" instead of "{values["TARGET_HOSTNAME"]}".')
    if values["KERNEL"] == "custom" and "v8" not in (settings.split_list(values["KERNEL_MODELS"]) or ["v8"]):
        pi.say("Your own kernel isn't tested: it's for another model than the emulator")
    elif values["KERNEL"] == "custom" and answers["kernel"] not in (own := own_kernels(pi.results.parent / "kernel")):  # Next to output/start-test
        problems.append(f'The Pi runs the kernel {answers["kernel"]}, and not the one you made: {", ".join(own) or "there is none in output/kernel"}.')
    if int(answers["disk"]) <= image_size:
        problems.append("The system wasn't made as large as the SD card.")
    for service in failed:
        if re.fullmatch(r"session-\w+\.scope", service):
            pi.say(f"{service} is a login that took too long, because the emulator is slow")
        elif service in EMULATOR_ONLY:
            pi.say(f"{service} can't work here: {EMULATOR_ONLY[service]}")
        else:
            problems.append(f"The service {service} failed.")
            pi.wait("<shown>", 120, pi.type(f"journalctl -b --no-pager -n 30 -u '{service}'; echo '<'shown'>'\n"))  # For the log

    # A fixed address doesn't fit in the emulator's network
    if values["ENABLE_SSH"] == "1" and values["PUBKEY_ONLY_SSH"] != "1" and not values["STATIC_IP"]:
        if not (address := re.search(r"169\.254\.\d+\.\d+", answers["addresses"])):
            problems.append("The Pi didn't get an address on the network.")
        elif (name := pi.ssh(user, password, address[0])) != answers["name"]:
            problems.append(f'SSH gave the wrong answer: "{name}".' if name else "Logging in over SSH with the password didn't work.")
        else:
            pi.say("SSH works")
    return problems


def get_ready(pi: Pi) -> None:
    """Raspberry Pi OS 12 (bookworm) restarts by itself at the very first start, before it asks for a login."""
    with suppress(Ended):
        pi.wait("login: ", 900)
        raise Failed("The Pi didn't restart after it got itself ready.")
    pi.say("Got itself ready, and restarted")


def restart(pi: Pi) -> None:
    pi.press("ctrl", "alt", "delete")
    try:
        pi.process.wait(300)
    except subprocess.TimeoutExpired:
        raise Failed("The Pi didn't restart.") from None
    pi.say("Restarting")


def main() -> int:
    number, image_size, work, results = int(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))  # So the emulator stops too
    values = settings.load(PROJECT / "config.env").values
    print(f"\nStart {number}", flush=True)
    pi = None
    try:
        pi = Pi(sys.argv[5:], work, results, number)
        if number == 0:
            get_ready(pi)
            return 0
        problems = check(pi, values, image_size)
        if not problems and number == 1:
            restart(pi)
    except Failed as problem:
        problems = [str(problem)]
        if pi:
            pi.press("esc")  # Shows the messages behind the boot animation
            time.sleep(5)
            pi.look()
    if problems:
        print("\n".join(["", *problems, f"The pictures of the screen and serial-{number}.log in {results} show what happened."]), file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
