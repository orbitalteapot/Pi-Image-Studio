"""Looks before the build if the packages exist in another version of Raspberry Pi OS than the tested one.

Debian renames and removes packages. Without this, you would hear about that when the base system is
finished, and not which app it belongs to."""

import gzip
import json
import re
import time
import urllib.request
from pathlib import Path

from .apps import APPS
from .prepare import FEATURES, package_list
from .settings import Values

# The same places as pi-gen uses
RASPBERRY_PI = ("http://archive.raspberrypi.com/debian", ("main",))
ARCHIVES = {"arm64": ("http://deb.debian.org/debian", ("main", "contrib", "non-free")),
            "armhf": ("http://raspbian.raspberrypi.com/raspbian", ("main", "contrib", "non-free", "rpi"))}
DAY = 24 * 3600
# Where another package has the same thing in some versions
SAME = {"docker-cli": "docker.io", "systemd-zram-generator": "rpi-swap"}
DESKTOP = "rpd-wayland-core"  # What desktop.sh knows how to change


class Missing(Exception):
    """The build can't work with this version. Shown as it is."""


def read_names(text: str) -> set[str]:
    """The names in a package list of an archive, also the ones that a package has as an extra."""
    names = set(re.findall(r"(?m)^Package: (\S+)", text))
    for provides in re.findall(r"(?m)^Provides: (.+)", text):
        names |= {item.split()[0] for item in provides.split(",") if item.strip()}
    return names


def available(release: str, arch: str, proxy: str, work: Path) -> set[str] | None:
    """Every package there is, or None if that isn't known."""
    memory = work / f"packages-{release}-{arch}.json"
    try:
        if time.time() - memory.stat().st_mtime < DAY:
            return set(json.loads(memory.read_text()))
    except (OSError, ValueError):
        pass
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy} if proxy else None))
    names = set()
    try:
        for address, parts in (RASPBERRY_PI, ARCHIVES[arch]):
            for part in parts:
                with opener.open(f"{address}/dists/{release}/{part}/binary-{arch}/Packages.gz", timeout=60) as answer:
                    names |= read_names(gzip.decompress(answer.read()).decode("utf-8", "replace"))
    except (OSError, EOFError):
        return None
    memory.write_text(json.dumps(sorted(names)))
    return names


def is_there(name: str, known: set[str]) -> bool:
    return name in known or SAME.get(name) in known


def fit(values: Values, project: Path, apps: list[str], release: str, known: set[str], prepared: Path) -> list[str]:
    """Leaves out what this version doesn't have, and returns what to tell about that. Raises Missing when
    something can't work without it. The first package of an app or a feature is the thing itself."""
    system = f"Raspberry Pi OS {release}"
    notes = []
    for key in apps:
        missing = [name for name in APPS[key].packages if not is_there(name, known)]
        if missing and missing[0] == APPS[key].packages[0]:
            raise Missing(f"{APPS[key].label} isn't available for {system}. Remove it from your apps, or choose another version of Raspberry Pi OS.")
        if missing:
            notes.append(f"{system} doesn't have {', '.join(missing)}, so {APPS[key].label} comes without that.")
    for is_on, names in FEATURES:
        if is_on(values) and not is_there(names.split()[0], known):
            raise Missing(f"{system} doesn't have the package {names.split()[0]}, which one of your settings needs. Choose another version of Raspberry Pi OS.")
    for name in package_list(project / "customize/packages.txt"):
        if re.split("[:=/]", name)[0] not in known:
            raise Missing(f'{system} has no package called "{name}". Check the spelling in customize/packages.txt.')
    if values["IMAGE_TYPE"] != "lite" and DESKTOP not in known:
        notes.append(f"The desktop of {system} is made in another way, so it keeps Raspberry Pi's own look. Your background, colours and taskbar are not used.")

    ours = {name for app in APPS.values() for name in app.packages} | {name for _, names in FEATURES for name in names.split()}
    for path in (prepared / "packages-lean", prepared / "packages-full"):
        path.write_text(" ".join(name for name in path.read_text().split() if name in known or name not in ours) + "\n")
    return notes
