"""Rules that are also needed on the Pi itself, where first_start.py checks pi-setup.txt with
them. So this file only uses what comes with Python. Everything else is in settings.py.

Every check returns the end of a sentence that starts with the setting's name, or None.
"""

import re
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

ZONEINFO = Path("/usr/share/zoneinfo")
KEYBOARDS = Path("/usr/share/X11/xkb/rules/base.lst")


def matches(pattern: str, message: str) -> Callable[[str], str | None]:
    rule = re.compile(pattern, re.ASCII)
    return lambda value: None if rule.fullmatch(value) else message


# ---- Places and keyboards ----


@lru_cache
def countries() -> dict[str, str]:
    """Country code -> its first time zone"""
    found: dict[str, str] = {}
    for line in (ZONEINFO / "zone.tab").read_text().splitlines():
        if line and not line.startswith("#"):
            code, _, zone = line.split("\t")[:3]
            found.setdefault(code, zone)
    return found


@lru_cache
def country_names() -> dict[str, str]:
    lines = (ZONEINFO / "iso3166.tab").read_text(encoding="utf-8").splitlines()
    names = dict(line.split("\t")[:2] for line in lines if line and not line.startswith("#"))
    return {code: names.get(code, code) for code in countries()}


@lru_cache
def time_zones() -> list[str]:
    lines = (ZONEINFO / "zone.tab").read_text().splitlines()
    return sorted({"UTC"} | {line.split("\t")[2] for line in lines if line and not line.startswith("#")})


@lru_cache
def keyboards() -> dict[str, str]:
    """Keyboard code -> name, for example gb -> English (UK)"""
    found, active = {}, False
    for line in KEYBOARDS.read_text(encoding="utf-8").splitlines():
        if line.startswith("!"):
            active = line.split()[1:] == ["layout"]
        elif active and line.strip():
            code, name = line.split(maxsplit=1)
            found[code] = name.strip()
    return found


# Keyboards where you can type a password without switching alphabet first
LATIN = set("at be br ch cz de dk ee es fi fr gb hr hu ie is it lt lv nl no pl pt ro se si sk tr us".split())

# The largest part of a country with several time zones. The list on the computer starts with others
MAIN_ZONE = {"AU": "Australia/Sydney", "BR": "America/Sao_Paulo", "CA": "America/Toronto", "RU": "Europe/Moscow", "UA": "Europe/Kyiv"}


def usual_time_zone(country: str) -> str:
    return MAIN_ZONE.get(country) or countries().get(country, "UTC")


def usual_keyboard(country: str) -> str:
    return country.lower() if country.lower() in LATIN else "us"


# ---- Checks ----


WIFI_PASSWORD = matches(r"[ -~]{8,63}|[0-9A-Fa-f]{64}", "must have 8 to 63 characters, without accents or symbols like €")
check_hostname = matches(r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?", "can only contain letters, numbers and dashes, and can't start or end with a dash")


def check_password(value: str) -> str | None:
    if value in ("", "supersecretpassword"):
        return "is missing: choose a password"
    return "is too long: use at most 254 characters" if len(value.encode()) > 254 else None  # smbpasswd and openssl take no more


def check_wifi_name(value: str) -> str | None:
    if value == "yourssid":
        return "is still the example value. Leave it empty if you don't use Wi-Fi"
    return "is too long: Wi-Fi names have at most 32 characters" if len(value.encode()) > 32 else None


def check_wifi_password(value: str) -> str | None:
    return "is still the example value" if value == "yourwifipassword" else WIFI_PASSWORD(value)


def check_country(value: str) -> str | None:
    return None if value in countries() else "must be a two-letter country code, such as GB, US or NO"


def check_time_zone(value: str) -> str | None:
    return None if value in time_zones() else "isn't a known time zone. Examples: Europe/London, America/New_York"


def check_keyboard(value: str) -> str | None:
    return None if value in keyboards() else "isn't a known keyboard. Examples: gb, us, de, no"


# ---- Wi-Fi, as NetworkManager wants it ----


def network_file(name: str, *sections: tuple[str, dict[str, str]]) -> str:
    sections = (("connection", {"id": name, "type": name if name == "ethernet" else "wifi"}), *sections)
    return "\n".join(f"[{title}]\n" + "".join(f"{key}={value}\n" for key, value in lines.items()) for title, lines in sections)


def wifi_name(name: str) -> str:
    """As bytes, so spaces, emoji and semicolons all work."""
    return "".join(f"{byte};" for byte in name.encode())


def wifi_password(password: str) -> dict[str, str]:
    return {"key-mgmt": "wpa-psk", "psk": password.replace("\\", r"\\").replace(" ", r"\s")}
