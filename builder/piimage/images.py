"""The finished images in output/. Next to each one are its own guide (.html) and what pi-gen says is in it (.info).
START-HERE.html is the guide of the newest one. The packages of your own kernel, in output/kernel, aren't images."""

import json
import re
import shutil
from contextlib import suppress
from pathlib import Path

ENDINGS = (".img", ".img.xz", ".img.gz", ".zip")
# What build.py calls them. Other files in the folder aren't ours
NAME = re.compile(r"[A-Za-z0-9._-]+-(?P<type>lite|desktop|full)-(?P<arch>arm64|armhf)-\d{4}-\d\d-\d\d(-\d+)?(?P<ending>\.img(\.xz|\.gz)?|\.zip)")
START_HERE = "START-HERE.html"
SETUPS = ".images.json"  # Which setup each image was made with


def beside(image: Path, ending: str) -> Path:
    """The file with the same name and another ending."""
    return image.with_name(image.name.removesuffix(NAME.fullmatch(image.name)["ending"]) + ending)


def free_name(folder: Path, name: str) -> Path:
    """An image never replaces another one, or its guide: the second one of a day gets -2."""
    ending = NAME.fullmatch(name)["ending"]
    first, number, found = name.removesuffix(ending), 2, folder / name
    while any(beside(found, other).exists() for other in (*ENDINGS, ".html", ".info")):
        found = folder / f"{first}-{number}{ending}"
        number += 1
    return found


def find(project: Path, name: str) -> Path | None:
    path = project / "output" / name
    return path if NAME.fullmatch(name) and path.is_file() and not path.is_symlink() else None


def all_images(project: Path) -> list[Path]:
    """The newest one first."""
    folder = project / "output"
    found = [path for path in (folder.iterdir() if folder.is_dir() else []) if find(project, path.name)]
    return sorted(found, key=lambda path: (path.stat().st_mtime, path.name), reverse=True)


def setups(project: Path) -> dict[str, str]:
    with suppress(OSError, ValueError, AttributeError):
        saved = json.loads((project / "output" / SETUPS).read_text(encoding="utf-8"))
        return {name: setup for name, setup in saved.items() if isinstance(setup, str) and find(project, name)}
    return {}


def save_setups(project: Path, names: dict[str, str]) -> None:
    (project / "output" / SETUPS).write_text(json.dumps(names, ensure_ascii=False, indent=1), encoding="utf-8")


def remember(image: Path, project: Path, setup: str) -> None:
    save_setups(project, setups(project) | {image.name: setup})


def rename_setup(project: Path, name: str, to: str) -> None:
    if name in (names := setups(project)).values():
        save_setups(project, {image: to if setup == name else setup for image, setup in names.items()})


def describe(project: Path) -> list[dict]:
    names, found = setups(project), []
    for path in all_images(project):
        name, about = NAME.fullmatch(path.name), path.stat()
        found.append({"file": path.name, "type": name["type"], "arch": name["arch"], "made": about.st_mtime, "bytes": about.st_size,
                      "setup": names.get(path.name, ""), "guide": beside(path, ".html").is_file()})
    return found


def delete(project: Path, image: Path) -> None:
    """With what belongs to it, unless the same image is also there with another ending: you can unpack a .img.xz.
    START-HERE.html becomes the guide of the newest image that is left."""
    start, guide = project / "output" / START_HERE, beside(image, ".html")
    was_newest = start.is_file() and guide.is_file() and start.read_bytes() == guide.read_bytes()
    names = setups(project)  # Without the ones that are gone, so before that
    image.unlink()
    if names.pop(image.name, None):
        save_setups(project, names)
    if any(beside(image, ending).exists() for ending in ENDINGS):
        return
    guide.unlink(missing_ok=True)
    beside(image, ".info").unlink(missing_ok=True)
    if was_newest:
        if newest := next((other for path in all_images(project) if (other := beside(path, ".html")).is_file()), None):
            shutil.copyfile(newest, start)
        else:
            start.unlink()
