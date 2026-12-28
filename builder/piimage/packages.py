"""Looks before the build if packages exist: the ones that you ask for, and in another version of
Raspberry Pi OS than the tested one also those of the apps and settings.

Without this, you would hear about a spelling mistake when the base system is finished. And Debian
renames and removes packages, so then you wouldn't know which app a missing one belongs to."""

import gzip
import hashlib
import json
import lzma
import re
import time
import urllib.request
import zlib
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from difflib import get_close_matches
from functools import partial
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError

from .apps import APPS
from .prepare import FEATURES
from .settings import Values

DAY = 24 * 3600
# The image also gets the packages of the other one, for what doesn't exist for its own
OTHER = {"arm64": "armhf", "armhf": "arm64"}
# Where another package has the same thing in some versions
SAME = {"docker-cli": "docker.io", "systemd-zram-generator": "rpi-swap"}
NEEDED = {"docker-compose", "chromium"}  # Besides the first package of an app or a feature
DESKTOP = "rpd-wayland-core"  # What desktop.sh knows how to change


class Missing(Exception):
    """The build can't work with these packages. Shown as it is."""


def lists(pigen: Path, release: str, arch: str) -> list[str]:
    """Where the image's own apt looks for packages. Read from pi-gen, which has a file for it in one of two formats."""
    found = []  # (only for these architectures, addresses, versions, parts)
    for path in sorted((pigen / "stage0/00-configure-apt/files").glob("*.*")):
        if path.suffix == ".list":
            for line in re.finditer(r"(?m)^deb +(?:\[.*?arch=([\w,]+).*?\] +)?(\S+) +(\S+) +(.+)", path.read_text()):
                found.append(line.groups(""))
        elif path.suffix == ".sources":
            for block in re.split(r"\n\s*\n", path.read_text()):
                fields = dict(re.findall(r"(?m)^([\w-]+): *(.+)", block))
                found.append([fields.get(name, "") for name in ("Architectures", "URIs", "Suites", "Components")])
    return [f"{address.rstrip('/')}/dists/{version.replace('RELEASE', release)}/{part}/binary-{arch}/Packages"
            for only, addresses, versions, parts in found if not only or arch in re.split("[ ,]+", only)
            for address in addresses.split() for version in versions.split() for part in parts.split()]


def read_names(text: str) -> set[str]:
    """The names in a package list of an archive, also the ones that a package has as an extra."""
    names = set(re.findall(r"(?m)^Package: (\S+)", text))
    for provides in re.findall(r"(?m)^Provides: (.+)", text):
        names |= {item.split()[0] for item in provides.split(",") if item.strip()}
    return names


def download(opener: urllib.request.OpenerDirector, address: str) -> str:
    for ending, unpack in ((".xz", lzma.decompress), (".gz", gzip.decompress)):  # Not every archive has both
        try:
            with opener.open(address + ending, timeout=20) as answer:
                return unpack(answer.read()).decode("utf-8", "replace")
        except HTTPError as error:
            if error.code != 404:
                raise
    return ""  # Such as a new version that has no updates yet


def available(pigen: Path, release: str, arch: str, proxy: str, work: Path) -> set[str] | None:
    """Every package there is, or None if that isn't known."""
    addresses = lists(pigen, release, arch)
    memory = work / f"packages-{release}-{arch}-{hashlib.sha256(' '.join(addresses).encode()).hexdigest()[:8]}.json"
    try:
        if time.time() - memory.stat().st_mtime < DAY:
            return set(json.loads(memory.read_text()))
    except (OSError, ValueError):
        pass
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy} if proxy else None))
    names = set()
    try:
        with ThreadPoolExecutor(8) as pool:
            for address, text in zip(addresses, pool.map(partial(download, opener), addresses)):
                if not text and f"/{release}/main/" in address:  # Then this isn't the place where it is
                    return None
                names |= read_names(text)
    except (OSError, EOFError, HTTPException, lzma.LZMAError, zlib.error):
        return None
    if not names:
        return None
    memory.write_text(json.dumps(sorted(names)))
    return names


def similar(name: str, known: set[str]) -> str | None:
    """The package that was probably meant: one mistake away, or else one that looks like it."""
    letters = "-abcdefghijklmnopqrstuvwxyz0123456789+."
    # The first letter is almost always right, so that one comes last
    parts = [(name[:place], name[place:]) for place in (*range(1, len(name) + 1), 0)]
    swapped = (start + end[1] + end[0] + end[2:] for start, end in parts if len(end) > 1)
    added = (start + letter + end for start, end in parts for letter in letters)
    removed = (start + end[1:] for start, end in parts if end)
    replaced = (start + letter + end[1:] for start, end in parts if end for letter in letters)
    near = (found for tries in (swapped, added, removed, replaced) for found in tries if found in known)
    return next(near, None) or next(iter(get_close_matches(name, known, 1, 0.8)), None)


def check_own(wanted: dict[str, str], arch: str, release: str, names: Callable[[str], set[str] | None]) -> None:
    """Raises Missing when a package doesn't exist. wanted: name -> where it is written. names gives every
    package for an architecture, and is only asked when it matters, because that can be a download."""

    def exists(name: str, arch: str) -> bool:
        # A - at the end means to apt that the package has to go, and a + that it should stay
        return (known := names(arch)) is None or name in known or (name[-1] in "+-" and name[:-1] in known)

    problems = []
    for written, place in wanted.items():
        name, _, only = re.split("[=/]", written)[0].partition(":")
        if any(exists(name, each) for each in ([only] if only in OTHER else [arch, OTHER[arch]])):
            continue
        guess = similar(name, names(arch) or set())
        problems.append(f'There is no package called "{name}" in Raspberry Pi OS {release}. '
                        + (f'Did you mean "{guess}"? ' if guess else "You can search on https://packages.debian.org. ") + f"Change it in {place}.")
    if problems:
        raise Missing(" ".join(problems))


def lacking(names: Sequence[str], known: set[str]) -> tuple[list[str], str]:
    """What isn't there, and the one that it can't work without."""
    missing = [name for name in names if name not in known and SAME.get(name) not in known]
    return missing, next((name for name in missing if name == names[0] or name in NEEDED), "")


def fit(values: Values, apps: list[str], release: str, known: set[str], prepared: Path) -> list[str]:
    """Leaves out what this version doesn't have, and returns what to tell about that. Raises Missing when
    something can't work without it."""
    system = f"Raspberry Pi OS {release}"
    notes = []
    for key in apps:
        missing, needed = lacking(APPS[key].packages, known)
        if needed:
            raise Missing(f"{APPS[key].label} isn't available for {system}. Remove it from your apps, or choose another version of Raspberry Pi OS.")
        if missing:
            notes.append(f"{system} doesn't have {', '.join(missing)}, so {APPS[key].label} comes without that.")
    for names in (names.split() for is_on, names in FEATURES if is_on(values)):
        missing, needed = lacking(names, known)
        if needed:
            raise Missing(f"{system} doesn't have the package {needed}, which one of your settings needs. Choose another version of Raspberry Pi OS.")
        if missing:
            notes.append(f"{system} doesn't have {', '.join(missing)}, which one of your settings uses. It may not work completely.")
    if values["IMAGE_TYPE"] != "lite" and DESKTOP not in known:
        notes.append(f"The desktop of {system} is made in another way, so it keeps Raspberry Pi's own look. Your background, colours and taskbar are not used.")

    ours = {name for app in APPS.values() for name in app.packages} | {name for _, names in FEATURES for name in names.split()}
    for path in (prepared / "packages-lean", prepared / "packages-full"):
        path.write_text(" ".join(name for name in path.read_text().split() if name in known or name not in ours) + "\n")
    return notes
