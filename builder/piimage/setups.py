"""Several setups in one project, for people with more than one Pi.

config.env, and your own pictures and kernel options in customize/, always are the setup in use. The others wait in
setups/<name>/, and setups/in-use.txt has the name of the one in use. Without that folder there
is one setup, called "My Pi".

A switch can stop halfway: Ctrl+C, a full disk, a power cut. So the setup you leave is complete
in setups/ before anything changes, and in-use.txt has a second line until everything is in its
place. With that, finish() can always do the rest.
"""

import os
import re
import shutil
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

from . import build, images
from .build import give_to_user

FIRST_NAME = "My Pi"
BUILDING = "An image is being built. You can change your setups when it's ready."
LONGEST = 40
LEAVING = "leaving: "  # In in-use.txt. A name can't have a colon, so nobody types this by accident
# Windows keeps these for itself
RESERVED = re.compile(r"con|prn|aux|nul|(com|lpt)[0-9¹²³]", re.IGNORECASE)
# Also the options of your own kernel, in customize/kernel/kernel.config
PICTURES = {"logo": "customize/splash", "animation": "customize/splash", "wallpaper": "customize", "kernel": "customize/kernel"}


class SetupError(Exception):
    """Something the user can choose differently. Shown as it is."""


# ---- Names ----


def tidy(name: str) -> str:
    return " ".join(unicodedata.normalize("NFC", name).split())


def problem_with(name: str) -> str | None:
    if not name:
        return "Type a name."
    if len(name) > LONGEST:
        return f"This name is too long. Use at most {LONGEST} characters."
    if not all(letter in " -_" or unicodedata.category(letter)[0] in "LMN" for letter in name) or not name[0].isalnum():
        return "Use only letters, numbers, spaces, - and _, and start with a letter or a number."
    if RESERVED.fullmatch(name):
        return f"Windows can't have a folder called “{name}”. Choose another name."
    return None


def same(name: str) -> str:
    """Windows and macOS see no difference between Workshop and workshop."""
    return unicodedata.normalize("NFC", tidy(name).casefold())


def find(name: str, names: list[str]) -> str | None:
    return next((other for other in names if other == name), None) or next((other for other in names if same(other) == same(name)), None)


def free_name(name: str, taken: list[str]) -> str:
    number, found = 2, name
    while find(found, taken):
        ending = f" {number}"
        number, found = number + 1, name[:LONGEST - len(ending)].rstrip() + ending
    return found


# ---- What there is ----


def folders(project: Path) -> dict[str, Path]:
    """The setups that aren't in use, and where they are."""
    place = project / "setups"
    found = sorted(place.iterdir(), key=lambda path: same(path.name)) if place.is_dir() else []
    return {tidy(path.name): path for path in found if path.is_dir() and not problem_with(tidy(path.name))}


def marker(project: Path) -> list[str]:
    """The setup in use, and during a switch also the one that you leave."""
    try:
        first, *more = (project / "setups/in-use.txt").read_text(encoding="utf-8-sig", errors="replace").strip().splitlines()
    except (FileNotFoundError, ValueError):
        return []
    names = [tidy(first), *(tidy(line.removeprefix(LEAVING)) for line in more[:1] if line.startswith(LEAVING))]
    return [] if any(map(problem_with, names)) else names


def in_use(project: Path) -> str:
    return (marker(project) or [free_name(FIRST_NAME, list(folders(project)))])[0]


def all_names(project: Path) -> list[str]:
    current = in_use(project)
    return sorted([current, *(name for name in folders(project) if same(name) != same(current))], key=same)


# ---- Files ----


def own_pictures(project: Path) -> list[Path]:
    return [path for stem, folder in PICTURES.items() if (project / folder).is_dir()
            for path in sorted((project / folder).iterdir()) if path.stem.lower() == stem and path.is_file()]


def sync(path: Path) -> None:
    """Waits until a file or a folder is really on the disk."""
    with suppress(OSError):  # Not every kind of folder can do this
        number = os.open(path, os.O_RDONLY)
        try:
            os.fsync(number)
        finally:
            os.close(number)


def put(project: Path, target: Path, content: Path | str) -> None:
    """Writes a file in one go: you find the old one or the new one, never a half one."""
    temporary = project / "setups/.new"
    temporary.unlink(missing_ok=True)
    os.close(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))  # It may have passwords
    if isinstance(content, str):
        temporary.write_text(content, encoding="utf-8")
        temporary.chmod(0o644)
    else:
        shutil.copyfile(content, temporary)
        with suppress(PermissionError):
            shutil.copystat(content, temporary)  # Also the time, which tells Studio to draw new previews
    give_to_user(project, temporary)
    sync(temporary)
    temporary.replace(target)
    sync(target.parent)


def mark(project: Path, name: str, leaving: str = "") -> None:
    put(project, project / "setups/in-use.txt", f"{name}\n" + (f"{LEAVING}{leaving}\n" if leaving else ""))


def remove(folder: Path) -> None:
    """The first step is one that can't stop halfway, so half a setup is never in the list."""
    trash = folder.with_name(".removed")
    folder.rename(trash)
    shutil.rmtree(trash)


# ---- Changing ----


@contextmanager
def alone(project: Path) -> Iterator[None]:
    """Only one program at a time, and not during a build, which reads the same files."""
    if build.WORK.is_dir():
        with build.only_one(BUILDING):
            finish(project)
            yield
    else:
        finish(project)
        yield


def finish(project: Path) -> None:
    """Does the rest of a switch."""
    place = project / "setups"
    if (place / ".removed").exists():
        shutil.rmtree(place / ".removed")
    if len(names := marker(project)) < 2:
        return
    current, left = names
    if (place / ".left").exists():
        if old := folders(project).get(find(left, list(folders(project))) or ""):
            old.rename(place / free_name(left, all_names(project)))  # Put there by hand, so keep it
        (place / ".left").rename(place / left)
    others = folders(project)
    if left in others and current in others:  # Otherwise it's new, and what you see now is its start
        waiting = {path.name: path for path in others[current].iterdir() if path.is_file()}
        used = []
        for name, path in waiting.items():
            folder = "" if name == "config.env" else PICTURES.get(path.stem.lower())
            if folder is not None:
                target = project / folder / name
                if not target.parent.is_dir():
                    target.parent.mkdir(parents=True)
                    give_to_user(project, target.parent.parent, target.parent)
                put(project, target, path)
                used.append(target)
        for picture in own_pictures(project):
            if not any(picture.samefile(path) for path in used):  # On Windows, logo.PNG is logo.png
                picture.unlink()
        if "config.env" not in waiting:
            (project / "config.env").unlink(missing_ok=True)
        remove(others[current])
    mark(project, current)


def recover(project: Path) -> None:
    if len(marker(project)) > 1:
        with alone(project):
            pass


def switch(project: Path, name: str, new: bool = False) -> None:
    """Opens a setup, or starts a new one as a copy of the setup in use. Call this, rename() and delete() inside alone()."""
    current, others = in_use(project), folders(project)
    if new:
        check_new(name, all_names(project))
    elif same(name) == same(current):
        return
    elif found := find(name, list(others)):
        name = found
    else:
        raise SetupError(f"There is no setup called “{name}”.")
    place = project / "setups"
    place.mkdir(exist_ok=True)
    left = place / ".left"
    if left.exists():  # From a switch that never really began
        shutil.rmtree(left)
    left.mkdir(mode=0o700)
    give_to_user(project, place, left)
    config = project / "config.env"
    for path in [config] * config.exists() + own_pictures(project):
        put(project, left / path.name, path)
    mark(project, name, current)
    finish(project)


def rename(project: Path, name: str, to: str) -> None:
    check_new(to, [other for other in all_names(project) if same(other) != same(name)])
    images.rename_setup(project, find(name, all_names(project)) or name, to)
    if same(name) == same(in_use(project)):
        (project / "setups").mkdir(exist_ok=True)
        give_to_user(project, project / "setups")
        mark(project, to)
    else:
        existing(project, name).rename(project / "setups" / to)


def delete(project: Path, name: str) -> None:
    if same(name) == same(in_use(project)):
        raise SetupError("You're using this setup. Switch to another one first, and then delete it.")
    remove(existing(project, name))


def existing(project: Path, name: str) -> Path:
    others = folders(project)
    if not (found := find(name, list(others))):
        raise SetupError(f"There is no setup called “{name}”.")
    return others[found]


def check_new(name: str, taken: list[str]) -> None:
    if problem := problem_with(name):
        raise SetupError(problem)
    if other := find(name, taken):
        raise SetupError(f"You already have a setup called “{other}”.")
