"""Sets up an image that was made for other people. Runs on the Pi, and only needs Python itself.

Whoever uses the image fills in pi-setup.txt, on the part of the SD card that Windows and macOS
also see. This runs early at every start (pi-setup.service), and everything else waits for it.
As long as there is no password, it doesn't end: it shows on the screen what to do, and nothing
else starts. Afterwards the file is an empty form again, to change the Wi-Fi for example.

Everything here can be done twice, because the power can go at any moment.
"""

import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import textwrap
import time
import traceback
from collections.abc import Iterable
from contextlib import suppress
from pathlib import Path
from typing import TextIO

from .rules import (check_country, check_hostname, check_keyboard, check_password, check_time_zone, check_wifi_name, check_wifi_password, countries,
                    country_names, keyboards, network_file, time_zones, usual_keyboard, usual_time_zone, wifi_name, wifi_password)

ROOT = Path("/")
FORM = "boot/firmware/pi-setup.txt"
PROBLEM = "boot/firmware/pi-setup-problem.txt"
OURS = "usr/local/lib/pi-image"
DONE = "var/lib/pi-image/setup.done"
SECRET = Path("/run/pi-image-setup")  # In memory, never on the card

# What is in the form: how a sentence about it starts, and what checks it
FIELDS = {
    "password": ("The password", check_password),
    "wifi name": ("The Wi-Fi name", check_wifi_name),
    "wifi password": ("The Wi-Fi password", check_wifi_password),
    "country": ("The country", check_country),
    "name": ("The name", check_hostname),
    "time zone": ("The time zone", check_time_zone),
    "keyboard": ("The keyboard", check_keyboard),
}

OTHER_NAMES = {"uk": "GB", "united kingdom": "GB", "great britain": "GB", "england": "GB", "scotland": "GB", "wales": "GB", "usa": "US"}

Answers = dict[str, str]


# ---- The form ----


def form(settings: dict[str, str], done: bool = False) -> bytes:
    """pi-setup.txt. Notepad keeps the encoding when the file starts with a mark (BOM), and older ones need Windows line endings."""
    if done:
        top = """\
        # This Pi is set up, and your password is no longer in this file.
        #
        # To change something, such as the Wi-Fi, fill it in after the = sign, save this
        # file, and start the Pi with this card. What you leave empty stays as it is."""
    else:
        top = """\
        # Welcome to your Raspberry Pi!
        #
        # Fill in your answers after the = signs, and save this file. Then put the card
        # in your Pi and turn it on. You have to choose a password, the rest is optional.
        # Lines that start with # are only explanations."""
    password = f"""
        # You log in with the username {settings['FIRST_USER_NAME']} and this password.
        # Example: password = correct horse battery staple
        password ="""
    wifi = "" if settings["DISABLE_WIFI"] == "1" else """
        # Your Wi-Fi. Leave it empty if you use a network cable.
        # Example: wifi name = My home
        wifi name =
        wifi password ="""
    rest = f"""
        # Your country, as two letters. Examples: GB, US, DE, NO
        country ={'' if done else ' ' + settings['WPA_COUNTRY']}

        # The name of your Pi on the network.
        name ={'' if done else ' ' + settings['TARGET_HOSTNAME']}

        # These follow your country, unless you fill them in.
        # Examples: time zone = Europe/London and keyboard = gb
        time zone =
        keyboard ="""
    text = "\n\n".join(textwrap.dedent(part).strip("\n") for part in (top, password, wifi, rest) if part)
    return (text + "\n").replace("\n", "\r\n").encode("utf-8-sig")


def decode(data: bytes) -> str:
    """Windows also writes UTF-16, with or without a mark at the start."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    if b"\0" in data[:2]:
        return data.decode("utf-16-be" if data[0] == 0 else "utf-16-le")
    return data.decode("utf-8-sig")


def letters(text: str) -> str:
    return re.sub("[^a-z]", "", text.lower())


def unquote(value: str) -> str:
    """Also without the curly quotes that a Mac makes. Spaces between the quotes stay."""
    return value[1:-1] if len(value) > 1 and value[0] + value[-1] in ('""', "''", "“”", "‘’", "„“", "””") else value


def parse(text: str, fields: Iterable[str] = FIELDS) -> tuple[Answers, list[str]]:
    """What was filled in, and what can't be understood. Never repeats a line, because it can have a password in it."""
    names = {letters(name): name for name in fields}
    answers, problems = {}, []
    for number, line in enumerate(re.split(r"\r\n|\r|\n", text), 1):
        line = line.strip().strip("\0")
        if not line or line.startswith("#"):
            continue
        key, separator, value = re.fullmatch(r"([^=:]*)([=:]?)(.*)", line, re.DOTALL).groups()
        name = names.get(letters(key))
        if not separator or not name:
            problems.append(f'Line {number} isn\'t clear. Start it with a name that is in the file already, such as "{next(iter(fields))} =". An explanation starts with #.')
        elif value := unquote(value.strip()):
            answers[name] = value
    return answers, problems


def tidy(answers: Answers) -> None:
    """Accepts Norway for NO, and doesn't care about capitals."""

    def find(name: str, options: dict[str, str]) -> None:
        if name in answers:
            codes = {label.casefold(): code for code, label in options.items()} | {code.casefold(): code for code in options}
            answers[name] = codes.get(answers[name].casefold(), answers[name])

    if "country" in answers:
        answers["country"] = OTHER_NAMES.get(answers["country"].lower(), answers["country"])
    find("country", country_names())
    find("time zone", {zone: zone.replace("_", " ") for zone in time_zones()})
    find("keyboard", {**keyboards(), "gb": "uk"})


def check(answers: Answers, first: bool) -> list[str]:
    problems = []
    for name, (label, rule) in FIELDS.items():
        value = answers.get(name, "")
        if not value and not (first and name == "password"):
            continue
        broken = "\0" in value or len(f"{value}.".splitlines()) > 1
        if message := "has a character that can't be used" if broken else rule(value):
            problems.append(f"{label} {message}.")
    if answers.get("wifi password") and not answers.get("wifi name"):
        problems.append("The Wi-Fi name is missing, but there is a Wi-Fi password.")
    return problems


# ---- Setting up ----


def write(path: Path, content: str | bytes, mode: int = 0o644) -> None:
    """After a power cut there is either the old file or the new one, never half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(path.name + ".new")
    new.unlink(missing_ok=True)
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "wb") as file:
        file.write(content.encode() if isinstance(content, str) else content)
        if path.exists():
            os.fchown(file.fileno(), path.stat().st_uid, path.stat().st_gid)
        file.flush()
        os.fsync(file.fileno())
    new.replace(path)


def change(path: Path, pattern: str, line: str) -> None:
    """Replaces the lines that match in a file, if there is one."""
    if path.is_file():
        write(path, re.sub(pattern.encode(), lambda _: line.encode(), path.read_bytes(), flags=re.MULTILINE), path.stat().st_mode & 0o777)


def run(*command: str | Path, check: bool = True, **options) -> None:
    subprocess.run(command, check=check, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **options)


def read_settings() -> dict[str, str]:
    """What the maker of the image chose"""
    return dict(item.split("=", 1) for item in shlex.split((ROOT / OURS / "settings").read_text()))


def set_name(name: str) -> None:
    old = (ROOT / "etc/hostname").read_text().strip()
    change(ROOT / "var/www/html/index.html", f"^<title>{re.escape(old)}</title>$", f"<title>{name}</title>")
    change(ROOT / "etc/hosts", r"^127\.0\.1\.1.*", f"127.0.1.1\t\t{name}")
    change(ROOT / "etc/minidlna.conf", "^friendly_name=.*", f"friendly_name={name}")
    for app in ROOT.glob("opt/compose/*/.env"):
        change(app, "^PI_NAME=.*", f"PI_NAME={name}")
    write(ROOT / "etc/hostname", name + "\n")
    socket.sethostname(name)


def set_time_zone(zone: str) -> None:
    write(ROOT / "etc/timezone", zone + "\n")
    link = ROOT / "etc/localtime.new"
    link.unlink(missing_ok=True)
    link.symlink_to(f"/usr/share/zoneinfo/{zone}")
    link.replace(ROOT / "etc/localtime")
    for app in ROOT.glob("opt/compose/*/.env"):
        change(app, "^TIMEZONE=.*", f"TIMEZONE={zone}")


def current_country() -> str:
    found = re.search(r"ieee80211_regdom=(\w+)", (ROOT / "boot/firmware/cmdline.txt").read_text())
    return found[1] if found else ""


def set_country(country: str) -> None:
    """Which Wi-Fi channels are allowed. The Pi reads cmdline.txt when it starts, so for this time it's also set directly."""
    path = ROOT / "boot/firmware/cmdline.txt"
    options = [option for option in path.read_text().split() if not option.startswith("cfg80211.ieee80211_regdom=")]
    write(path, " ".join([*options, f"cfg80211.ieee80211_regdom={country}"]) + "\n")
    run("modprobe", "cfg80211", check=False)
    run("iw", "reg", "set", country, check=False)


def set_keyboard(keyboard: str, user: str) -> None:
    """Without checking if it worked: a Pi with another keyboard is better than one that doesn't start."""
    run("raspi-config", "nonint", "do_configure_keyboard", keyboard, check=False, env=os.environ | {"SUDO_USER": user})


def turn_on_wifi() -> None:
    """Also when somebody turned it off on the Pi itself, because NetworkManager remembers that."""
    run("rfkill", "unblock", "wifi", check=False)
    change(ROOT / "var/lib/NetworkManager/NetworkManager.state", "^WirelessEnabled=false$", "WirelessEnabled=true")


def set_wifi(name: str, password: str) -> None:
    """The same profile as prepare.network_profiles makes"""
    automatic = {"method": "auto"}
    security = [("wifi-security", wifi_password(password))] if password else []
    profile = network_file("wifi", ("wifi", {"mode": "infrastructure", "ssid": wifi_name(name)}), *security, ("ipv4", automatic), ("ipv6", automatic))
    write(ROOT / "etc/NetworkManager/system-connections/wifi.nmconnection", profile, 0o600)
    turn_on_wifi()


def set_password(password: str, settings: dict[str, str]) -> None:
    """Of the Pi itself and of the apps that use the same one."""
    SECRET.mkdir(mode=0o700, exist_ok=True)
    file = SECRET / "password"
    try:
        write(file, password + "\n", 0o600)
        environment = os.environ | settings | {
            "HOME": "/root", "PASSWORD_FILE": str(file),
            "TARGET_HOSTNAME": (ROOT / "etc/hostname").read_text().strip(), "TIMEZONE_DEFAULT": (ROOT / "etc/timezone").read_text().strip(),
        }
        for script in sorted((ROOT / OURS / "apps").glob("*.password.sh")):
            print(f"Setting the password of {script.name.split('.')[0]}", flush=True)
            try:
                run("bash", "-e", script, env=environment, stdin=subprocess.DEVNULL)
            except subprocess.CalledProcessError as error:
                if not (ROOT / DONE).exists():
                    raise
                # Such as an app that was removed. That mustn't stop someone who forgot the password from getting back in
                print(f"That didn't work, so it keeps the password it had: {error.output}", flush=True)
    finally:
        shutil.rmtree(SECRET)
    run("chpasswd", input=f"{settings['FIRST_USER_NAME']}:{password}\n")


def set_up(answers: Answers, settings: dict[str, str]) -> None:
    country = answers.get("country", "")
    if country and country != current_country():
        answers = {"time zone": usual_time_zone(country), "keyboard": usual_keyboard(country)} | answers
    if name := answers.get("name"):
        set_name(name)
    if zone := answers.get("time zone"):
        set_time_zone(zone)
    if (keyboard := answers.get("keyboard")) and f'XKBLAYOUT="{keyboard}"' not in (ROOT / "etc/default/keyboard").read_text():
        set_keyboard(keyboard, settings["FIRST_USER_NAME"])
    if answers.get("wifi name"):
        set_wifi(answers["wifi name"], answers.get("wifi password", ""))
    # After the time zone and the keyboard, which look at what it was
    if country and country != current_country():
        set_country(country)
    if settings["DISABLE_WIFI"] != "1":
        run("rfkill", "unblock", "wifi", check=False)
    # The image doesn't have these keys, because then every Pi would use the same ones
    run("ssh-keygen", "-A")
    if shutil.which("make-ssl-cert") and not (ROOT / "etc/ssl/private/ssl-cert-snakeoil.key").exists():
        run("make-ssl-cert", "generate-default-snakeoil", "--force-overwrite")
    if "password" in answers:
        set_password(answers["password"], settings)


def replace_form(path: Path, content: bytes) -> None:
    """Takes the passwords off the card."""
    if path.exists():
        with open(path, "r+b") as file:
            file.write(b" " * path.stat().st_size)
            file.flush()
            os.fsync(file.fileno())
    write(path, content)


def renew_form(settings: dict[str, str], done: bool) -> None:
    replace_form(ROOT / FORM, form(settings, done))


def has_card() -> bool:
    """If the part of the card with the form could be opened. Without it, its folder is empty."""
    return (ROOT / "boot/firmware/cmdline.txt").exists()


def attempt(first: bool) -> list[str]:
    """Reads the form and does what it says. Returns what is wrong with it."""
    if not has_card():
        return ["The Pi can't open the drive bootfs on its own card. Turn the Pi off and on again. If that doesn't help, write the image to the card once more."]
    settings = read_settings()
    path = ROOT / FORM
    try:
        text = decode(path.read_bytes()) if path.exists() else ""
    except UnicodeDecodeError:
        return ["pi-setup.txt has letters that the Pi can't read. Save the file again, and choose UTF-8 as its encoding."]
    if not text.strip():  # Deleted by accident, or the power went while it was written
        renew_form(settings, done=not first)
    answers, problems = parse(text)
    if not first and not answers and not problems:
        return []
    tidy(answers)
    if problems := problems + check(answers, first):
        return problems
    print("Setting up: " + ", ".join(answers), flush=True)
    set_up(answers, settings)
    os.sync()
    write(ROOT / DONE, "")  # Before the form is cleared. Otherwise a power cut in between would leave a Pi that asks again
    os.sync()
    renew_form(settings, done=True)
    os.sync()
    return []


# ---- Telling what to do ----


NEW = "Welcome! This Raspberry Pi needs a password from you before it can start."
STEPS = """\
1. Turn the Pi off, and put its SD card in your computer.
2. Open the drive called bootfs, and in it the file pi-setup.txt. If Windows asks to format a drive, choose Cancel.
3. {fix}, and save the file.
4. Put the card back in the Pi, and turn it on."""


def message(problems: list[str]) -> list[str]:
    """What is on the screen, in paragraphs"""
    if problems == check({}, first=True):  # Nobody has filled in anything yet
        return [NEW, *STEPS.format(fix="Fill in a password, and your Wi-Fi if you use that").splitlines()]
    return ["Almost there! The Pi can't use the file pi-setup.txt yet:", *(f"* {problem}" for problem in problems),
            *STEPS.format(fix="Correct it").splitlines()]


def write_problem(problems: list[str], first: bool, form: str = FORM, problem: str = PROBLEM) -> None:
    """The same for someone without a screen. An empty list means that everything is fine."""
    path, name = ROOT / problem, Path(form).name
    if not has_card():
        return
    if not problems:
        path.unlink(missing_ok=True)
        return
    now = "Until then, nothing on the Pi starts." if first else "Until then, the Pi works as before."
    lines = [f"The Pi couldn't use {name} yet:", "", *(f"* {problem}" for problem in problems), "",
             f"Correct it in {name}, save that file, and start the Pi with this card. {now}", ""]
    text = "\r\n".join(lines).encode("utf-8-sig")
    if not path.exists() or path.read_bytes() != text:
        write(path, text)


def open_screen() -> TextIO:
    """Not as the terminal of this program, because then Ctrl+C would stop it."""
    return open("/dev/tty1", "w", encoding="utf-8", errors="replace", opener=lambda path, flags: os.open(path, flags | os.O_NOCTTY))


def enlarge() -> None:
    """Letters that you can read from the sofa, on a screen with enough room for them"""
    with open_screen() as screen:
        size = os.get_terminal_size(screen.fileno())
    if size.columns >= 160 and size.lines >= 45:
        run("setfont", "-C", "/dev/tty1", "/usr/share/consolefonts/Uni2-TerminusBold32x16.psf.gz", check=False)


def draw(paragraphs: list[str]) -> None:
    """Writes over what is there without erasing it first, so it doesn't flicker."""
    with open_screen() as screen:
        with suppress(OSError):
            columns = os.get_terminal_size(screen.fileno()).columns
        width = min(76, max(20, (columns or 80) - 4))
        lines = [line for text in paragraphs for line in
                 ["", *textwrap.wrap(text, width, subsequent_indent="   " if re.match(r"\d\.", text) else "  " if text[0] == "*" else "")]]
        screen.write("\x1b[?25l\x1b[H" + "".join(f"  {line}\x1b[K\n" for line in ["", *lines]) + "\x1b[J")


def hold(problems: list[str]) -> None:
    """Keeps the message on the screen until the Pi is turned off. Nothing else starts, because it waits for us."""
    with suppress(OSError):
        os.kill(1, signal.SIGRTMIN + 21)  # Asks systemd not to write on the screen
        Path("/proc/sys/kernel/printk").write_text("1")  # And the kernel
    for command in (["plymouth", "quit"], ["chvt", "1"]):  # Ends the boot animation
        with suppress(OSError):
            run(*command, check=False)
    while True:  # Also shows on a screen that is connected later
        with suppress(OSError):
            enlarge()
            draw(message(problems))
        time.sleep(5)


def main() -> None:
    first = not (ROOT / DONE).exists()
    try:
        problems = attempt(first)
    except Exception as error:
        traceback.print_exc()
        details = (getattr(error, "output", None) or str(error)).strip().splitlines()[-3:]
        problems = ["Something went wrong in the Pi itself, not with your answers. Try again. If it keeps happening, write the image to the card "
                    f"once more. The Pi says: {' '.join(details)}"]
    for problem in problems:
        print(problem, flush=True)
    with suppress(OSError):  # Then the screen still tells
        write_problem(problems, first)
    if problems and first:
        hold(problems)


if __name__ == "__main__":
    main()
