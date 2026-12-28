"""Corrects the Wi-Fi of your own image, so you don't have to build it again. Runs on the Pi, and only needs Python itself.

Whoever has the SD card fills in pi-wifi.txt, on the part that Windows and macOS also see. This runs
before the network starts (pi-wifi.service). The Pi never waits for an answer, and afterwards the file
is an empty form again. An image for other people has pi-setup.txt instead (first_start.py).
"""

import io
import os
import re
import textwrap
import traceback
from configparser import ConfigParser, Error
from contextlib import suppress
from pathlib import Path

from . import first_start
from .first_start import OURS, Answers, check, current_country, decode, has_card, parse, replace_form, run, set_country, tidy, write, write_problem
from .rules import network_file, wifi_name, wifi_password

FORM = "boot/firmware/pi-wifi.txt"
PROBLEM = "boot/firmware/pi-wifi-problem.txt"
EMPTY = f"{OURS}/pi-wifi.txt"  # The empty form
PROFILE = "etc/NetworkManager/system-connections/wifi.nmconnection"  # From prepare.network_profiles
FIELDS = ("wifi name", "wifi password", "country")


def form(settings: dict[str, str]) -> bytes:
    """pi-wifi.txt. first_start.form says why it looks like this."""
    fixed = settings["STATIC_IP"] if settings["STATIC_DEVICE"] == "wifi" else ""
    address = f"""
        # With another name, the Pi gets an automatic address instead of {fixed.split('/')[0]}.""" if fixed else ""
    text = textwrap.dedent(f"""\
        # Doesn't the Wi-Fi of your Pi work, or do you have a new router?
        #
        # Fill in what has to change after the = signs, save this file, and start the Pi
        # with this card. What you leave empty stays as it is. The Pi then takes your
        # answers out of this file again.

        # Example: wifi name = My home{address}
        wifi name =

        # If the network has no password, write: none
        wifi password =

        # Your country, as two letters. It decides which Wi-Fi channels the Pi can use.
        # Examples: GB, US, DE, NO
        country =
        """)
    return text.replace("\n", "\r\n").encode("utf-8-sig")


def read_profile() -> ConfigParser:
    """The Wi-Fi as it is now. If there isn't any, everything is there but the name."""
    start = network_file("wifi", ("wifi", {"mode": "infrastructure"}), ("ipv4", {"method": "auto"}), ("ipv6", {"method": "auto"}))
    path = first_start.ROOT / PROFILE
    for text in (path.read_text(errors="replace") if path.exists() else "", ""):  # The second time without it, if it can't be read
        profile = ConfigParser(delimiters="=", comment_prefixes="#", strict=False, interpolation=None)
        profile.optionxform = str
        profile.read_string(start)
        with suppress(Error):
            profile.read_string(text)
            break
    return profile


def current_name(profile: ConfigParser) -> str:
    """NetworkManager writes a name as text or as bytes."""
    name = profile.get("wifi", "ssid", fallback="")
    return bytes(int(byte) for byte in name.split(";")[:-1]).decode(errors="ignore") if re.fullmatch(r"(\d{1,3};)+", name) else name


def correct(answers: Answers) -> list[str]:
    """Does what the form says. Returns what is wrong with it."""
    profile = read_profile()
    name, password, country = (answers.get(field, "") for field in FIELDS)
    old_name, is_open = current_name(profile), password.lower() == "none"
    if is_open:
        password = ""
    problems = check({"wifi name": name or old_name, "wifi password": password, "country": country}, first=False)
    if is_open and not (name or old_name):
        problems.append("The Wi-Fi name is missing.")
    if name and not password and not is_open and not profile.has_section("wifi-security"):
        problems.append("The Wi-Fi password is missing. If the network has no password, write: none.")
    if problems:
        return problems

    if name and name != old_name:
        profile["wifi"]["ssid"] = wifi_name(name)
        profile["ipv4"] = {"method": "auto"}  # A fixed address belongs to the old network
    if password:
        profile["wifi-security"] = wifi_password(password)
    elif is_open:
        profile.remove_section("wifi-security")
    if name or password or is_open:
        text = io.StringIO()
        profile.write(text, space_around_delimiters=False)
        write(first_start.ROOT / PROFILE, text.getvalue(), 0o600)
        run("rfkill", "unblock", "wifi", check=False)
    if country and country != current_country():
        set_country(country)
    return []


def attempt() -> list[str]:
    path = first_start.ROOT / FORM
    try:
        text = decode(path.read_bytes()) if path.exists() else ""
    except UnicodeDecodeError:
        return ["pi-wifi.txt has letters that the Pi can't read. Save the file again, and choose UTF-8 as its encoding."]
    answers, problems = parse(text, FIELDS)
    tidy(answers)
    if problems := problems + (correct(answers) if answers and not problems else []):
        return problems
    if answers:
        print("Changed: " + ", ".join(answers), flush=True)
        os.sync()  # Before the answers are gone
    replace_form(path, (first_start.ROOT / EMPTY).read_bytes())
    os.sync()
    return []


def main() -> None:
    if not has_card():
        print("The drive bootfs can't be opened, so there is no pi-wifi.txt.")
        return
    try:
        problems = attempt()
    except Exception as error:
        traceback.print_exc()
        problems = [f"Something went wrong in the Pi itself, not with your answers. The Pi says: {error}"]
    for problem in problems:
        print(problem, flush=True)
    write_problem(problems, False, FORM, PROBLEM)


if __name__ == "__main__":
    main()
