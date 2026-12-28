"""Every setting there is: its name, default, explanation and rules.

This is the only place where settings are defined. Studio, the questions in the
terminal, the checks, config.example.env and the build all use this list.
"""

import grp
import ipaddress
import os
import pwd
import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import ssh_keys
from .apps import APPS, PRESETS, with_docker
from .rules import (WIFI_PASSWORD, ZONEINFO, check_country, check_hostname, check_keyboard, check_password, check_time_zone, check_wifi_name,  # noqa: F401
                    check_wifi_password, countries, country_names, keyboards, matches, time_zones, usual_keyboard, usual_time_zone)
from .themes import THEMES, missing_letters

LOCALES = Path("/usr/share/i18n/SUPPORTED")

# From older versions of this project. Accepted in config.env, but they do nothing now.
RETIRED = {"RELEASE", "USE_QCOW2", "BASE_QCOW2_SIZE", "STAGE_LIST", "KEYBOARD_LAYOUT"}

# Versions of Raspberry Pi OS without /boot/firmware, which our own stage needs
TOO_OLD = {"wheezy", "jessie", "stretch", "buster", "bullseye"}
KERNEL_SOURCE = "https://github.com/raspberrypi/linux"

# As for apt: a name, and what you can write after it: python3-pip, zlib1g:armhf, vim=2:9.1.1230-2
PACKAGE = r"[a-z0-9][a-z0-9+.-]*(:[a-z0-9]+)?([=/][A-Za-z0-9.+:~-]+)?"
CONFIG_LINE = r"#.*|\[[^\[\]]+\]|(include|initramfs) \S.*|\w+(:\d)?=(\S.*)?"
CONFIG_LINE_LENGTH = 98  # The Pi ignores what comes after that

Values = dict[str, str]


@dataclass(frozen=True)
class Setting:
    name: str
    label: str
    kind: str = "text"  # text, secret, bool, choice, colour, list, words (with spaces between them), lines (with ; between them)
    default: str = ""
    help: str = ""
    options: tuple[tuple[str, str, str], ...] = ()  # value, label, explanation
    check: Callable[[str], str | None] | None = None  # Returns what is wrong, or None
    placeholder: str = ""
    advanced: bool = False
    # Only shown and used when another setting has one of these values
    needs: tuple[str, tuple[str, ...]] | None = None
    # pi-gen uses it in its own stages, so changing it means a full rebuild
    base: bool = False
    # Not used in an image for other people (SHARE_IMAGE)
    personal: bool = False


@dataclass(frozen=True)
class Group:
    key: str
    label: str
    help: str
    settings: tuple[Setting, ...]


# ---- Rules. Each returns the end of a sentence that starts with the setting's name. ----


@lru_cache
def locales() -> list[str]:
    """Languages that use UTF-8, which is all pi-gen can generate"""
    lines = (line.split() for line in LOCALES.read_text().splitlines())
    return sorted({parts[0] for parts in lines if len(parts) == 2 and parts[1] == "UTF-8"})


def check_user(value: str) -> str | None:
    if value in ("", "yourusername"):
        return "is missing: choose a username"
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", value):
        return "must start with a small letter and can only contain small letters, numbers, - and _"
    taken = {user.pw_name for user in pwd.getpwall()} | {group.gr_name for group in grp.getgrall()}
    # In the image, but maybe not in this container
    taken |= {"gpio", "i2c", "spi", "input", "render", "netdev", "docker", "messagebus", "avahi", "lightdm", "ssh", "sshd", "polkitd"}
    return f'can\'t be "{value}": the system already uses that name' if value in taken else None


def is_edge(address: ipaddress.IPv4Address, network: ipaddress.IPv4Network) -> bool:
    """The first address is the network itself, and the last one means every device in it."""
    return address in (network.network_address, network.broadcast_address)


def check_ip(value: str) -> str | None:
    try:
        ipaddress.IPv4Interface(value)
    except ValueError:
        return "must be an address and network size, such as 192.168.1.50/24"
    if "/" not in value:
        return "needs the network size at the end, usually /24: " + value + "/24"
    # Python also reads /255.255.255.0, but NetworkManager doesn't
    if not re.fullmatch(r"[0-9.]+/([1-9]|[12][0-9]|30)", value):
        return "must be an address and network size, such as 192.168.1.50/24"
    if is_edge(ipaddress.IPv4Interface(value).ip, ipaddress.IPv4Interface(value).network):
        return "is the first or last address of the network, and no device can have those. Choose one in between"
    return None


def check_addresses(value: str) -> str | None:
    try:
        for item in re.split(r"[ ,]+", value.strip()):
            ipaddress.IPv4Address(item)
    except ValueError:
        return "must be an address such as 192.168.1.1"
    return None


def check_page(value: str) -> str | None:
    if value.rstrip("/") == PRESETS["kiosk"].values["KIOSK_URL"]:
        return "is still the example. Type the address of the page you want to show"
    rule = r"(https?|file)://[!#-%'-;=?-\[\]_a-z~&@]+"
    return None if re.fullmatch(rule, value) else "must be a web address that starts with http:// or https://"


def check_apps(value: str) -> str | None:
    unknown = [app for app in split_list(value) if app not in APPS]
    return f"has no app called {', '.join(unknown)}. Choose from: {', '.join(APPS)}" if unknown else None


def check_text(longest: int) -> Callable[[str], str | None]:
    def check(value: str) -> str | None:
        if not value.isprintable():
            return "can't contain line breaks or control characters"
        return f"is too long: use at most {longest} characters" if len(value) > longest else None

    return check


def check_splash_text(value: str) -> str | None:
    joined = value.replace("\u200d", "")  # Joins emoji, as in a family
    if problem := check_text(40)(joined):
        return problem
    return "has letters that can't be drawn here. Use other letters, or leave it empty" if missing_letters(value) else None


def check_os_version(value: str) -> str | None:
    if value in TOO_OLD:
        return "is too old: it starts in another way. Choose bookworm or newer"
    return None if re.fullmatch("[a-z]{3,20}", value) else "must be newest, or the name of a version such as bookworm"


def check_kernel_version(value: str) -> str | None:
    return None if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/+-]{0,99}", value) and ".." not in value else "must be recommended, or a branch, tag or commit such as rpi-6.18.y"


def check_packages(value: str) -> str | None:
    wrong = next((name for name in split_list(value) if not re.fullmatch(PACKAGE, name)), None)
    return f'can\'t have "{wrong}". Write the names in small letters with spaces between them, such as git python3-pip' if wrong else None


def check_config_lines(value: str) -> str | None:
    for line in split_lines(value):
        if not line.isprintable() or not re.fullmatch(CONFIG_LINE, line):
            return f'can\'t have "{line}". Write each line like dtoverlay=imx219, or [pi5] for lines that are only for a Pi 5'
        if len(line.encode()) > CONFIG_LINE_LENGTH and not line.startswith("#"):
            return f'can\'t have "{line[:30]}...", because it\'s too long. The Pi only reads the first {CONFIG_LINE_LENGTH} characters of a line'
    return None


def split_list(value: str) -> list[str]:
    return [item for item in re.split(r"[ ,]+", value.strip()) if item]


def split_lines(value: str) -> list[str]:
    """config.env has one line for each setting, so there is a ; between the lines of this one."""
    return [line.strip() for line in value.split(";") if line.strip()]


ON_OFF = matches("[01]", "must be 1 (on) or 0 (off)")
COLOUR = matches("#[0-9A-Fa-f]{6}", "must be a colour such as #00e5a0")


def switch(name: str, label: str, help: str = "", default: str = "0", **more) -> Setting:
    return Setting(name, label, "bool", default, help, check=ON_OFF, **more)


OWN_KERNEL = ("KERNEL", ("custom",))
SPLASH_ON = ("SPLASH", tuple(THEMES))
DESKTOP = ("IMAGE_TYPE", ("desktop", "full"))

GROUPS: tuple[Group, ...] = (
    Group("image", "Your Pi", "What to build, and for which model", (
        Setting("IMAGE_TYPE", "System", "choice", "lite", options=(
            ("lite", "Lite", "No desktop. Best for servers and projects, and fastest to build"),
            ("desktop", "Desktop", "The Raspberry Pi desktop with a web browser"),
            ("full", "Desktop + apps", "Everything, including LibreOffice. Slowest to build"))),
        Setting("OS_VERSION", "Raspberry Pi OS version", default="newest", advanced=True, base=True, check=check_os_version,
                help="newest = what Raspberry Pi uses now, also when there is a new one. Or the name of an older version, such as bookworm"),
        Setting("ARCH", "Model", "choice", "arm64", base=True, options=(
            ("arm64", "Pi 3, 4, 5, Zero 2 W", "64-bit. Also Pi 400 and 500"),
            ("armhf", "Pi 1, 2, Zero, Zero W", "32-bit. Works on every model, but a kiosk, the Chromium browser and apps in Docker need a Pi 2 or newer"))),
        Setting("TARGET_HOSTNAME", "Name on the network", default="raspberrypi", help="You reach your Pi at <name>.local",
                check=check_hostname),
        switch("SHARE_IMAGE", "Make an image for other people", "Without your password, Wi-Fi and keys. Whoever uses it fills in their own in the file pi-setup.txt on the SD card"),
    )),
    Group("login", "Login", "The account you log in with", (
        Setting("FIRST_USER_NAME", "Username", check=check_user, placeholder="kari", base=True),
        Setting("FIRST_USER_PASS", "Password", "secret", check=check_password, personal=True),
        switch("AUTOLOGIN", "Log in automatically", "No password on the screen connected to the Pi. SSH still asks for it"),
        switch("PASSWORDLESS_SUDO", "Never ask for a password with sudo", advanced=True, base=True),
    )),
    Group("region", "Region", "Decides the time, the keyboard and the Wi-Fi channels", (
        Setting("WPA_COUNTRY", "Country", default="GB", help="Two-letter code", base=True, check=check_country),
        Setting("TIMEZONE_DEFAULT", "Time zone", default="Europe/London", base=True, check=check_time_zone),
        Setting("LOCALE_DEFAULT", "Language", default="en_GB.UTF-8", base=True,
                check=lambda v: None if v in locales() else "isn't a known language. Examples: en_GB.UTF-8, nb_NO.UTF-8"),
        Setting("KEYBOARD_KEYMAP", "Keyboard", default="gb", base=True, check=check_keyboard),
    )),
    Group("network", "Network", "Leave Wi-Fi empty if you use a network cable", (
        Setting("WPA_ESSID", "Wi-Fi name", check=check_wifi_name, personal=True),
        Setting("WPA_PASSWORD", "Wi-Fi password", "secret", check=check_wifi_password, help="Leave empty for an open network", personal=True),
        switch("WPA_HIDDEN", "The Wi-Fi name is hidden", advanced=True, personal=True),
        Setting("STATIC_IP", "Fixed IP address", placeholder="192.168.1.50/24", check=check_ip, advanced=True, personal=True, help="Empty = automatic, which suits most people"),
        Setting("STATIC_GATEWAY", "Router address", placeholder="192.168.1.1", check=check_addresses, advanced=True, personal=True),
        Setting("STATIC_DNS", "DNS servers", placeholder="1.1.1.1 9.9.9.9", check=check_addresses, advanced=True, personal=True, help="Empty = the router"),
        Setting("STATIC_DEVICE", "Fixed address applies to", "choice", "cable", advanced=True, personal=True,
                options=(("cable", "Network cable", ""), ("wifi", "Wi-Fi", ""))),
        Setting("HOTSPOT_NAME", "Create a hotspot called", check=check_wifi_name, advanced=True, personal=True,
                help="The Pi makes its own Wi-Fi network instead of joining one"),
        Setting("HOTSPOT_PASSWORD", "Hotspot password", "secret", check=WIFI_PASSWORD, advanced=True, personal=True),
    )),
    Group("ssh", "Remote access", "Log in from another computer", (
        switch("ENABLE_SSH", "SSH", "Log in with: ssh <username>@<name>.local", "1", base=True),
        Setting("PUBKEY_SSH_FIRST_USER", "Your public key", help="Optional. The whole line from a file like ~/.ssh/id_ed25519.pub. Several keys: put a comma between them",
                base=True, personal=True, placeholder="ssh-ed25519 AAAA...", needs=("ENABLE_SSH", ("1",)), check=ssh_keys.check),
        switch("PUBKEY_ONLY_SSH", "Only allow the key", "Safer: SSH never accepts the password", base=True, personal=True, needs=("ENABLE_SSH", ("1",))),
        Setting("CONNECT_KEY", "Raspberry Pi Connect key", "secret", advanced=True, personal=True, placeholder="rpuak_...",
                help="Reach your Pi from any browser. Get the key at connect.raspberrypi.com and start the Pi within six hours: it works once",
                check=matches("rp[a-z]ak_[A-Za-z0-9_-]+", "doesn't look like a Connect key. It should start with rpuak_ or rpoak_")),
    )),
    Group("boot", "Boot screen", "What the Pi shows while it starts", (
        Setting("SPLASH", "Animation", "choice", "orbit", options=(
            *((key, theme.label, theme.description) for key, theme in THEMES.items()),
            ("default", "Raspberry Pi", "Leave it the way Raspberry Pi OS has it"),
            ("text", "Text", "Show all the messages, useful for finding problems"))),
        Setting("SPLASH_COLOR", "Colour", "colour", "#00e5a0", check=COLOUR, help="Also for the welcome text and the desktop"),
        Setting("SPLASH_BACKGROUND", "Background", "colour", "#0a0c14", check=COLOUR),
        Setting("SPLASH_TEXT", "Text", check=check_splash_text, needs=SPLASH_ON, help="Shown under the animation. Empty = no text", placeholder="My Pi"),
        switch("SPLASH_PROGRESS", "Progress bar", default="1", needs=SPLASH_ON),
    )),
    Group("look", "Look and feel", "Make it yours after it has started", (
        switch("WELCOME", "Welcome dashboard", "Shows temperature, memory, disk and address when you log in", "1"),
        Setting("WELCOME_TEXT", "Welcome text", check=check_text(24), help="In big letters above the dashboard. Empty = the Pi's name, or Hello in an image for other people", needs=("WELCOME", ("1",))),
        switch("COLOR_PROMPT", "Colourful command line", "A clearer prompt with the folder and git branch", "1"),
        Setting("WALLPAPER", "Desktop background", "choice", "match", needs=DESKTOP, options=(
            ("match", "Match the boot screen", "Made from the same colours"),
            ("custom", "Your own", "The picture customize/wallpaper.jpg or .png"),
            ("plain", "One colour", "The background colour of the boot screen"),
            ("default", "Raspberry Pi", "Leave it as it is"))),
        switch("DARK_MODE", "Dark desktop", needs=DESKTOP),
        switch("DESKTOP_ACCENT", "Use the boot screen's colour on the desktop", "For window titles and selected text", needs=DESKTOP),
        Setting("DESKTOP_STYLE", "Taskbar", "choice", "top", needs=DESKTOP, options=(
            ("top", "At the top", ""), ("bottom", "At the bottom", ""),
            ("dock", "Dock", "Large icons at the bottom, like on a Mac"), ("both", "Taskbar and dock", ""))),
        Setting("BLANK_MINUTES", "Turn the screen off after", default="0", needs=DESKTOP, help="Minutes without activity. 0 = never",
                check=matches("[0-9]{1,3}", "must be a number of minutes, or 0 for never")),
    )),
    Group("kiosk", "Kiosk", "Turn the Pi into a screen that shows one web page", (
        Setting("KIOSK_URL", "Web page", placeholder="https://example.com", help="Fills the whole screen as soon as the Pi starts. Doesn't work on Pi 1, Zero and Zero W. Empty = off", check=check_page),
        Setting("KIOSK_ZOOM", "Zoom", "choice", "1", advanced=True, options=(
            ("1", "100%", ""), ("1.25", "125%", ""), ("1.5", "150%", ""), ("2", "200%", ""), ("3", "300%", ""))),
        switch("KIOSK_CURSOR", "Show the mouse pointer", advanced=True),
        switch("KIOSK_DARK", "Ask web pages for their dark design", advanced=True),
    )),
    Group("apps", "Apps", "Installed and ready when the Pi starts", (
        Setting("APPS", "Apps", "list", check=check_apps, help="Names separated by spaces. Docker is added when an app needs it",
                options=tuple((key, app.label, app.description) for key, app in APPS.items())),
    )),
    Group("hardware", "Hardware", "Connect sensors, screens and other parts", (
        switch("ENABLE_I2C", "I2C", "For many sensors and small displays"),
        switch("ENABLE_SPI", "SPI", "For displays, LED strips and radio modules"),
        switch("ENABLE_1WIRE", "1-Wire", "For DS18B20 temperature sensors, on GPIO 4"),
        Setting("SERIAL_PORT", "Serial port", "choice", "default", help="On GPIO 14 and 15", options=(
            ("default", "Leave as it is", ""),
            ("device", "For a device", "Free for a GPS or another serial device"),
            ("console", "For logging in", "Log in with a serial cable, even without a network or screen"))),
        Setting("SCREEN_ROTATION", "Turn the picture", "choice", "0", help="If your screen is mounted sideways. Doesn't turn Kodi", options=(("0", "Normal", ""), ("90", "90° right", ""), ("180", "Upside down", ""), ("270", "90° left", ""))),
        Setting("FAN_PIN", "Fan on GPIO", placeholder="14", advanced=True, help="Starts the fan at 60 °C. Pi 5 controls its own fan without this",
                check=lambda v: None if v.isascii() and v.isdigit() and 2 <= int(v) <= 27 else "must be a GPIO number from 2 to 27"),
        switch("DISABLE_BLUETOOTH", "Turn Bluetooth off"),
        switch("DISABLE_WIFI", "Turn Wi-Fi off", advanced=True),
        switch("DISABLE_LEDS", "Turn the lights on the board off"),
        switch("PCIE_GEN3", "Faster NVMe on Pi 5", "PCIe Gen 3. Works with most drives, but isn't officially supported", advanced=True),
        switch("USB_FULL_POWER", "Full USB power on Pi 5", "Only with a power supply that gives 5 amps", advanced=True),
    )),
    Group("kernel", "Kernel", "The core of the system. Raspberry Pi's own is right for almost everyone", (
        Setting("KERNEL", "Kernel", "choice", "standard", options=(
            ("standard", "Raspberry Pi's own", "Ready-made, and updated together with the rest of the system"),
            ("custom", "Build your own", "Choose the version and every option. Adds an hour or more to the first build"))),
        Setting("KERNEL_VERSION", "Version", default="recommended", needs=OWN_KERNEL, check=check_kernel_version, placeholder="rpi-6.18.y",
                help="recommended = the one Raspberry Pi uses now, also when there is a new one. Or a branch, tag or commit"),
        Setting("KERNEL_MODELS", "For", needs=OWN_KERNEL, placeholder="2712", check=matches(r"[a-z0-9-]+([ ,]+[a-z0-9-]+)*", "must be names such as v8 or 2712"),
                help="v8 = Pi 3, 4 and Zero 2 W. 2712 = Pi 5. Empty = every model that the image works on. One is faster to build"),
        Setting("KERNEL_SOURCE", "Source code", default=KERNEL_SOURCE, needs=OWN_KERNEL, advanced=True, help="A Git repository with Linux for the Raspberry Pi",
                check=matches(r"https://[A-Za-z0-9.-]+(:[0-9]+)?/[A-Za-z0-9._~/-]+", "must be an address that starts with https://")),
    )),
    Group("system", "Security and reliability", "Good habits for a Pi that is always on", (
        switch("AUTO_UPDATES", "Install security updates automatically", "Every day, for the system itself. To update apps in Docker, type pi-update on the Pi", default="1"),
        switch("APP_UPDATES", "Update apps in Docker every week", "In the night to Monday. A new version of an app can change its data, so also make backups with pi-backup"),
        switch("FIREWALL", "Firewall", "Blocks incoming connections, except SSH and the apps you chose"),
        switch("FAIL2BAN", "Block repeated wrong passwords", "Uses Fail2ban", needs=("ENABLE_SSH", ("1",))),
        switch("REDUCE_WRITES", "Make the SD card last longer", "Extra memory comes from compression only, never from the card"),
        switch("KEEP_LOGS", "Keep logs after a restart", "Normally they are only in memory. Helps to find out why a Pi stopped", advanced=True),
    )),
    Group("extras", "Your extras", "For what the other settings don't have", (
        Setting("EXTRA_PACKAGES", "Extra packages", "words", placeholder="git python3-pip", check=check_packages,
                help="Programs from Debian and Raspberry Pi, with spaces between them. You can search on https://packages.debian.org"),
        Setting("EXTRA_CONFIG", "Extra lines for config.txt", "lines", placeholder="dtoverlay=imx219; dtparam=audio=off", check=check_config_lines,
                help="Many HATs, cameras and screens need one. Put a ; between two lines"),
    )),
    Group("advanced", "Advanced", "Most people never need these", (
        Setting("IMG_NAME", "Image file name", help="Empty = the Pi's name", advanced=True, check=matches(r"[A-Za-z0-9._-]{1,100}", "can only contain letters, numbers, dots, - and _, and at most 100 of them")),
        Setting("DEPLOY_COMPRESSION", "Compression", "choice", "xz", advanced=True, options=(
            ("xz", "xz", "Smallest file"), ("gz", "gz", "Faster"), ("zip", "zip", ""), ("none", "None", "Fastest, but a very large file"))),
        Setting("COMPRESSION_LEVEL", "Compression level", default="6", help="0 is fastest, 9 is smallest", advanced=True, check=matches("[0-9]", "must be a number from 0 to 9")),
        Setting("PIGEN_VERSION", "Raspberry Pi's build tool", "choice", "newest", advanced=True, needs=("OS_VERSION", ("newest",)), options=(
            ("newest", "Newest", "The latest pi-gen from Raspberry Pi, every time you build"),
            ("tested", "Tested", "The version this project was tested with. Try it if a build suddenly stops working"))),
        switch("ENABLE_CLOUD_INIT", "Include cloud-init", advanced=True, base=True),
        Setting("APT_PROXY", "Download cache", placeholder="http://192.168.1.10:3142", help="Address of apt-cacher-ng or similar", advanced=True, base=True,
                check=matches(r"http://[A-Za-z0-9.:_-]+/?", "must look like http://192.168.1.10:3142")),
    )),
)

SETTINGS: dict[str, Setting] = {setting.name: setting for group in GROUPS for setting in group.settings}

# These must have a value. Everything else may be empty.
REQUIRED = {"FIRST_USER_NAME", "FIRST_USER_PASS"} | {s.name for s in SETTINGS.values() if s.default}


# ---- Checking ----


def is_used(setting: Setting, values: Values) -> bool:
    if setting.personal and values.get("SHARE_IMAGE") == "1":
        return False
    return setting.needs is None or values.get(setting.needs[0], "") in setting.needs[1]


def breaks_the_file(value: str) -> str | None:
    # Also the unusual line breaks, as parse() would split there
    return "can't contain line breaks" if "\0" in value or len(f"{value}.".splitlines()) > 1 else None


def problem_with(name: str, value: str) -> str | None:
    """What is wrong with one value, or None."""
    setting = SETTINGS[name]
    if problem := breaks_the_file(value):
        return problem
    if not value and name not in REQUIRED:
        return None
    if setting.kind == "choice" and value not in (allowed := [option[0] for option in setting.options]):
        return f"must be {', '.join(allowed[:-1])} or {allowed[-1]}"
    return setting.check(value) if setting.check else None


def check(values: Values) -> dict[str, str]:
    """All problems: setting name -> message."""
    problems = {}
    if values["SHARE_IMAGE"] == "1":  # What is left out can't be wrong either
        values = {name: setting.default if setting.personal else values[name] for name, setting in SETTINGS.items()}
    for name, setting in SETTINGS.items():
        if is_used(setting, values) and (message := problem_with(name, values[name])):
            problems[name] = message

    def also(name: str, message: str) -> None:
        problems.setdefault(name, message)

    if values["ENABLE_SSH"] == "1" and values["PUBKEY_ONLY_SSH"] == "1" and not values["PUBKEY_SSH_FIRST_USER"]:
        also("PUBKEY_SSH_FIRST_USER", "is needed when only the key is allowed. Otherwise you can't log in")
    if values["WPA_PASSWORD"] and not values["WPA_ESSID"]:
        also("WPA_ESSID", "is missing, but there is a Wi-Fi password")
    if values["STATIC_IP"] and not values["STATIC_GATEWAY"]:
        also("STATIC_GATEWAY", "is needed with a fixed IP address. It's usually your router's address")
    if values["STATIC_IP"] and not problems.keys() & {"STATIC_IP", "STATIC_GATEWAY"}:
        gateway, fixed = split_list(values["STATIC_GATEWAY"]), ipaddress.IPv4Interface(values["STATIC_IP"])
        if len(gateway) != 1 or ipaddress.IPv4Address(gateway[0]) not in fixed.network:
            also("STATIC_GATEWAY", "must be one address in the same network as the fixed IP address")
        elif gateway[0] == str(fixed.ip):
            also("STATIC_IP", "is the address of your router. Choose another one for the Pi")
        elif is_edge(ipaddress.IPv4Address(gateway[0]), fixed.network):
            also("STATIC_GATEWAY", "is the first or last address of the network, and no router can have those. It usually ends in .1")
    if values["STATIC_IP"] and values["STATIC_DEVICE"] == "wifi" and not values["WPA_ESSID"]:
        also("STATIC_DEVICE", "is Wi-Fi, but there is no Wi-Fi name")
    if values["HOTSPOT_NAME"] and values["WPA_ESSID"]:
        also("HOTSPOT_NAME", "can't be used together with a Wi-Fi name: the Pi can join a network or make one")
    if values["HOTSPOT_NAME"] and not values["HOTSPOT_PASSWORD"]:
        also("HOTSPOT_PASSWORD", "is missing: choose one, so strangers can't join")
    if values["HOTSPOT_NAME"] and "pihole" in split_list(values["APPS"]):
        also("HOTSPOT_NAME", "can't be used together with Pi-hole: both want to answer DNS questions")
    if values["SERIAL_PORT"] != "default" and values["FAN_PIN"].lstrip("0") in ("14", "15"):
        also("FAN_PIN", "can't be 14 or 15 together with the serial port, which uses those pins")
    for name, pins in {"ENABLE_1WIRE": (4,), "ENABLE_I2C": (2, 3), "ENABLE_SPI": (7, 8, 9, 10, 11)}.items():
        if values[name] == "1" and values["FAN_PIN"].lstrip("0") in map(str, pins):
            also("FAN_PIN", f"can't be {values['FAN_PIN']} together with {SETTINGS[name].label}, which uses that pin")
    if values["DISABLE_WIFI"] == "1" and (values["WPA_ESSID"] or values["HOTSPOT_NAME"]):
        also("DISABLE_WIFI", "is on, but you also asked for a Wi-Fi network")
    if "APPS" not in problems and (message := problem_with_apps(values)):
        problems["APPS"] = message
    return problems


# Tried first by the programs that look for computers to break into
WELL_KNOWN = {"password", "passw0rd", "raspberry", "raspberrypi", "qwerty", "admin", "letmein", "welcome", "changeme", "secret", "test", "iloveyou"}


def advice(values: Values) -> dict[str, str]:
    """What you can choose, but may not want: setting name -> one or two sentences."""
    password = values["FIRST_USER_PASS"].lower()
    with_password = values["ENABLE_SSH"] == "1" and not (values["PUBKEY_ONLY_SSH"] == "1" and values["PUBKEY_SSH_FIRST_USER"])
    if values["SHARE_IMAGE"] == "1" or not with_password or not password or problem_with("FIRST_USER_PASS", values["FIRST_USER_PASS"]):
        return {}
    word = password.strip("0123456789!.?-_ ")  # raspberry123
    if len(password) >= 8 and word and len(set(password)) > 3 and not {password, word} & (WELL_KNOWN | {values["FIRST_USER_NAME"].lower(), values["TARGET_HOSTNAME"].lower()}):
        return {}
    more = "" if values["FAIL2BAN"] == "1" else f" It also helps to turn on “{SETTINGS['FAIL2BAN'].label}”."
    return {"FIRST_USER_PASS": f"This password is easy to guess, and everyone on your network can try it because SSH is on. Four words that don't belong together are safer.{more}"}


def chosen_apps(values: Values) -> list[str]:
    return with_docker(list(dict.fromkeys(split_list(values["APPS"]))))


def problem_with_apps(values: Values) -> str | None:
    chosen = chosen_apps(values)
    if values["IMAGE_TYPE"] == "lite" and (names := [APPS[key].label for key in chosen if APPS[key].desktop]):
        return f"has {', '.join(names)}, which needs the desktop. Change the system, or remove the app"
    if values["ARCH"] == "armhf" and (names := [APPS[key].label for key in chosen if APPS[key].only_64bit]):
        return f"has {', '.join(names)}, which only works on 64-bit models"
    if values["KIOSK_URL"] and values["IMAGE_TYPE"] == "lite" and "kodi" in chosen:
        return "has Kodi, but the screen is already used by the kiosk"
    return None


# ---- Reading and writing config.env ----


@dataclass
class Loaded:
    values: Values
    errors: list[str]  # Lines that can't be understood
    notes: list[str]


def defaults() -> Values:
    return {name: setting.default for name, setting in SETTINGS.items()}


def tidy(values: Values) -> None:
    """Accepts yes/no, lower-case country codes and the like."""
    for name, setting in SETTINGS.items():
        value = values[name]
        if setting.kind == "bool":
            values[name] = {"yes": "1", "y": "1", "true": "1", "on": "1", "no": "0", "n": "0", "false": "0", "off": "0"}.get(value.lower(), value)
        elif setting.kind in ("choice", "list"):
            values[name] = value.lower()
        if not values[name] and setting.default and setting.kind in ("bool", "choice", "colour"):
            values[name] = setting.default
    values["WPA_COUNTRY"] = values["WPA_COUNTRY"].upper()
    values["OS_VERSION"] = values["OS_VERSION"].lower()
    values["PUBKEY_SSH_FIRST_USER"] = ", ".join(filter(None, map(str.strip, values["PUBKEY_SSH_FIRST_USER"].splitlines())))


def parse(text: str) -> Loaded:
    """Reads NAME="value" lines. Values are taken literally: nothing is expanded
    and only the outer quotes are removed."""
    values, errors, notes = defaults(), [], []
    for number, line in enumerate(text.removeprefix("\ufeff").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)", line)
        if not match:
            errors.append(f'Line {number} should look like NAME="value".')
            continue
        name, value = match[1], match[2].strip()
        if name in RETIRED:
            notes.append(f"{name} is no longer used and was ignored.")
        elif name not in SETTINGS:
            errors.append(f"Line {number}: there is no setting called {name}. See config.example.env for the names.")
        elif value[:1] in ('"', "'") and (len(value) < 2 or value[-1] != value[0]):
            errors.append(f"Line {number}: the value of {name} must end with a quote. Put comments on their own line.")
        else:
            values[name] = value[1:-1] if value[:1] in ('"', "'") else value
    return Loaded(values, errors, notes)


def load(path: Path, environment: dict[str, str] | None = None) -> Loaded:
    """Defaults, then config.env, then environment variables (for CI)."""
    try:
        data = path.read_bytes() if path.exists() else b""
        # PowerShell writes UTF-16
        loaded = parse(data.decode("utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8"))
    except UnicodeDecodeError:
        loaded = parse("")
        loaded.errors.append("config.env has to be saved as UTF-8 text.")
    for name in SETTINGS:
        if value := (os.environ if environment is None else environment).get(name):
            loaded.values[name] = value
    tidy(loaded.values)
    return loaded


def render(values: Values | None = None) -> str:
    """config.env with an explanation of every setting. Without values: the example."""
    chosen = values or defaults()
    lines = [
        "# Settings for your Raspberry Pi image.",
        "#",
        '# Easiest: run "docker compose up" and open http://localhost:8080',
        "# By hand: copy config.example.env to config.env and fill it in.",
        "#",
        '# Write every setting as NAME="value". Everything between the outer quotes is',
        "# used exactly as written, so passwords may contain any character.",
        "# 1 = on, 0 = off",
    ]
    for group in GROUPS:
        lines += ["", "", f"# ---- {group.label} ----", f"# {group.help}"]
        for setting in group.settings:
            lines += ["", f"# {setting.label}" + (f". {setting.help}" if setting.help else "")]
            if setting.options:
                width = max(len(option[0]) for option in setting.options)
                lines += [f"#   {key:<{width}}  {label}" + (f": {text}" if text else "") for key, label, text in setting.options]
            elif setting.placeholder:
                lines.append(f"# Example: {setting.placeholder}")
            lines.append(f'{setting.name}="{chosen[setting.name]}"')
    return "\n".join(lines) + "\n"


def save(path: Path, values: Values) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.unlink(missing_ok=True)
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.write(render(values))
    owner = path.parent.stat()
    try:
        os.chown(temporary, owner.st_uid, owner.st_gid)
    except PermissionError:
        pass
    temporary.replace(path)


# ---- Suggestions ----


@lru_cache
def country_of_zone() -> dict[str, str]:
    lines = (ZONEINFO / "zone.tab").read_text().splitlines()
    return {line.split("\t")[2]: line.split("\t")[0] for line in lines if line and not line.startswith("#")}


def region_defaults(country: str) -> Values:
    """Good starting points for a country"""
    languages = [name for name in (f"en_{country}.UTF-8", f"en_{country}") if name in locales()]
    return {
        "TIMEZONE_DEFAULT": usual_time_zone(country),
        "LOCALE_DEFAULT": languages[0] if languages else "en_GB.UTF-8",
        "KEYBOARD_KEYMAP": usual_keyboard(country),
    }


def for_country(values: Values, country: str) -> Values:
    """What to change when you choose another country: only what still belongs to the one before, so nothing that you chose yourself."""
    old = values["WPA_COUNTRY"] if values["WPA_COUNTRY"] in countries() else SETTINGS["WPA_COUNTRY"].default
    before, zone = region_defaults(old), country_of_zone().get(values["TIMEZONE_DEFAULT"])
    changes = {name: value for name, value in region_defaults(country).items() if values[name] == before[name] or problem_with(name, values[name])}
    if zone == country:  # A country can have more than one
        changes.pop("TIMEZONE_DEFAULT", None)
    elif zone == old:
        changes["TIMEZONE_DEFAULT"] = usual_time_zone(country)
    return changes
