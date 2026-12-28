"""Looks if the packages of every app and feature exist in the version of Raspberry Pi OS that this
project is tested with. Runs in the container, with the versions of pi-gen that are in it:

    docker compose run --rm --entrypoint python3 pi tests/packages.py [arm64|armhf]"""

import sys
import tempfile
from pathlib import Path

from support import values

from piimage import build, packages
from piimage.apps import APPS
from piimage.prepare import FEATURES


def missing(arch: str) -> list[str]:
    pigen, _ = build.tested_pigen(arch)
    release = build.release_of(pigen)
    if not release:
        return [f"pi-gen for {arch} doesn't say which version of Debian it makes, or in another way than release_of() in build.py expects."]
    with tempfile.TemporaryDirectory() as folder:
        known = packages.available(pigen, release, arch, values()["APT_PROXY"], Path(folder))
    if known is None:
        return [f"Couldn't download the list of packages of {release} for {arch}."]
    print(f"{release}, {arch}: {len(known)} packages")
    wanted = [(app.label, name) for app in APPS.values() if arch == "arm64" or not app.only_64bit for name in app.packages]
    wanted += [("One of the settings", name) for _, names in FEATURES for name in names.split()]
    return [f"{label} needs {name}, which isn't in {release} for {arch}." for label, name in wanted if name not in known]


if __name__ == "__main__":
    problems = [problem for arch in sys.argv[1:] or build.PIGEN_BRANCHES for problem in missing(arch)]
    print("\n".join(problems) or "Everything is there.")
    sys.exit(bool(problems))
