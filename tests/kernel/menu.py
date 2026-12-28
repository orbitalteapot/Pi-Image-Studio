"""Opens the settings menu of real kernels, and changes an option in it: the version that Raspberry Pi
uses now and the newest one there is, for every model. Downloads 2 GB for each, and runs in the container:

    docker compose run --rm --entrypoint python3 pi tests/kernel/menu.py [VERSION...]"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from support import values

from piimage import kernel, settings

LOOK_FOR = "BTRFS_FS"  # A file system that every kernel for the Pi has, as a module


def show(event: dict) -> None:
    if event["type"] == "step":
        print(f"  {event['label']}", flush=True)


def find(menu: kernel.Menu) -> dict:
    return next(item for item in menu.search(LOOK_FOR)["items"] if item["name"] == LOOK_FOR)


def check(version: str, arch: str, model: str) -> str:
    """Tries what someone does in Studio. Returns what is wrong, or nothing."""
    with tempfile.TemporaryDirectory() as folder:
        chosen = values(ARCH=arch, KERNEL="custom", KERNEL_VERSION=version, KERNEL_MODELS=model)
        menu = kernel.Menu.open(chosen, Path(folder), show, model)
        try:
            info = menu.info()
            print(f"  {info['name']} is {info['version']}, with {info['visible']} options")
            if info["visible"] < 1000 or len(menu.page()["items"]) < 5:
                return "The menu is almost empty."
            before = find(menu)
            other = next(value for value in before["allowed"] if value != before["value"])
            if LOOK_FOR not in menu.set(LOOK_FOR, other)["changed"] or find(menu)["value"] != other:
                return f"{LOOK_FOR} stayed {before['value']} instead of {other}."
            if kernel.read_options(Path(folder)).get(LOOK_FOR) != other:
                return "The change isn't in kernel.config."
        finally:
            menu.close()
    return ""


def main() -> int:
    found = kernel.versions(settings.KERNEL_SOURCE)
    versions = sys.argv[1:] or list(dict.fromkeys((found["recommended"], found["branches"][0]["name"])))
    problems = []
    for version in versions:
        for arch in ("arm64", "armhf"):
            for model in (item["key"] for item in kernel.models(arch)):
                print(f"{version}, {arch}, {model}", flush=True)
                try:
                    problem = check(version, arch, model)
                except (kernel.KernelError, LookupError, StopIteration) as error:
                    problem = f"{type(error).__name__}: {error}"
                problems += [f"{version}, {arch}, {model}: {problem}"] if problem else []
    print("\n".join(["", *problems]) if problems else "\nThe menu works.")
    return bool(problems)


if __name__ == "__main__":
    sys.exit(main())
