"""A small menu that speaks like Menu in kernel.py, and lists of versions and models without the internet."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from piimage import kernel

MENUS = {0: ("All options", None), 1: ("General setup", 0), 2: ("Kernel Features", 0), 3: ("Device Drivers", 0), 4: ("Network device support", 3), 5: ("File systems", 0)}
MODELS = [{"key": "v8", "label": "Pi 3, 4 and Zero 2 W"}, {"key": "2712", "label": "Pi 5"}]


@dataclass(frozen=True)
class Option:
    menu: int
    label: str
    default: str = "n"
    type: str = "tristate"
    needs: str = ""
    choice: str = ""
    range: tuple[str, str] | None = None
    help: str = ""


OPTIONS = {
    "DEFAULT_HOSTNAME": Option(1, "Default hostname", "(none)", "string"),
    "HZ_100": Option(2, "100 HZ", type="bool", choice="Timer frequency"),
    "HZ_250": Option(2, "250 HZ", "y", "bool", choice="Timer frequency"),
    "HZ_1000": Option(2, "1000 HZ", type="bool", choice="Timer frequency"),
    "NR_CPUS": Option(2, "Maximum number of CPUs (2-4096)", "4", "int", range=("2", "4096")),
    "WIREGUARD": Option(4, "WireGuard secure network tunnel", "m"),
    "BLK_DEV_NVME": Option(3, "NVM Express block device", "m"),
    "BTRFS_FS": Option(5, "Btrfs filesystem support", "m", help="Btrfs is a general purpose copy-on-write filesystem.\n\nTo compile it as a module, choose M here."),
    "BTRFS_FS_POSIX_ACL": Option(5, "Btrfs POSIX Access Control Lists", "y", "bool", needs="BTRFS_FS"),
    # Long words shouldn't make the page wider than a phone
    "BTRFS_FS_REF_VERIFY_WITH_A_VERY_LONG_NAME_THAT_GOES_ON": Option(5, "Btrfs with the ref verify tool compiled in", type="bool", needs="BTRFS_FS_POSIX_ACL"),
}
CHOICE = 99
NUMBERS = {name: 100 + i for i, name in enumerate(OPTIONS)}


class Menu:
    @classmethod
    def open(cls, _values, project: Path, emit: Callable, model: str = "", _stop=None) -> "Menu":
        for label in ("Installing the tools", "Downloading Linux from GitHub", "Reading the options"):
            emit({"type": "step", "label": label})
            time.sleep(0.7)  # Long enough to see it, and to go to the settings and back
        return cls(project, model or "v8")

    def __init__(self, project: Path, model: str) -> None:
        self.project, self.model = project, model
        self.more = 0 if model == "v8" else 10  # Every kernel has its own numbers for the menus
        self.options = kernel.read_options(project)

    def close(self) -> None:
        pass

    def info(self) -> dict:
        return {"version": "6.18.70", "name": "rpi-6.18.y", "commit": "3f1c2ab90d", "model": self.model, "models": MODELS, "visible": len(OPTIONS)}

    # What there is

    def usable(self, name: str) -> bool:
        needs = OPTIONS[name].needs
        return not needs or self.value(needs) != "n"

    def value(self, name: str) -> str:
        option = OPTIONS[name]
        if not self.usable(name):
            return "n"
        if option.choice and "y" in (self.options.get(other) for other, one in OPTIONS.items() if one.choice == option.choice and other != name):
            return "n"
        return str(self.options.get(name, option.default))

    def path(self, menu: int) -> list[dict]:
        title, above = MENUS[menu]
        return [*(self.path(above) if above is not None else []), {"id": self.number(menu), "title": title}]

    def number(self, menu: int) -> int:
        return menu + self.more if menu else 0

    def item(self, name: str) -> dict:
        option, usable = OPTIONS[name], self.usable(name)
        allowed = {"bool": ["n", "y"], "tristate": ["n", "m", "y"]}.get(option.type, [])
        return {"id": NUMBERS[name], "kind": "option", "type": option.type, "name": name, "label": option.label, "value": self.value(name), "default": option.default,
                "allowed": allowed if usable else ["n"], "range": option.range, "locked": not usable, "chosen": name in self.options, "depth": int(bool(option.needs)),
                "page": False, "needs": "" if usable else option.needs, "by": ""}

    def found(self, name: str) -> dict:
        return {**self.item(name), "path": self.path(OPTIONS[name].menu)}

    def choice(self, label: str) -> dict:
        options = [self.item(name) for name, option in OPTIONS.items() if option.choice == label]
        return {**options[0], "id": CHOICE, "kind": "choice", "type": None, "name": None, "label": label, "chosen": any(option["chosen"] for option in options), "options": options,
                "value": next(option["name"] for option in options if option["value"] == "y"), "default": next(option["name"] for option in options if option["default"] == "y")}

    def page(self, id: int = 0) -> dict:
        if (menu := next((menu for menu in MENUS if self.number(menu) == id), None)) is None:
            raise kernel.KernelError("The kernel doesn't have this menu or option.")
        items = [{"id": self.number(number), "kind": "menu", "type": None, "name": None, "label": title, "value": "", "default": "", "allowed": [], "range": None, "locked": False,
                  "chosen": False, "depth": 0, "page": True, "needs": "", "by": ""} for number, (title, above) in MENUS.items() if above == menu]
        here = [name for name, option in OPTIONS.items() if option.menu == menu]
        items += [self.choice(label) for label in dict.fromkeys(OPTIONS[name].choice for name in here) if label]
        items += [self.item(name) for name in here if not OPTIONS[name].choice and self.usable(name)]
        return {"id": id, "title": MENUS[menu][0], "path": self.path(menu)[:-1], "items": items}

    def search(self, text: str) -> dict:
        words = text.lower().replace("config_", "").split()
        return {"items": [self.found(name) for name, option in OPTIONS.items() if words and all(word in f"{name} {option.label}".lower() for word in words)], "more": False}

    def chosen(self) -> dict:
        return {"items": [self.found(name) for name in self.options if name in OPTIONS], "missing": [name for name in self.options if name not in OPTIONS]}

    def help(self, name: str) -> dict:
        option = OPTIONS[name]
        return {"name": name, "label": option.label, "text": option.help, "needs": option.needs, "by": "", "where": MENUS[option.menu][0]}

    def export(self) -> str:
        return "".join(kernel.option_line(name, self.value(name)) for name in OPTIONS)

    # Changing something

    def replace(self, options: dict[str, str]) -> dict:
        before = {name: self.value(name) for name in OPTIONS}
        self.options = options
        kernel.write_options(self.project, options)
        return {"changed": [name for name in OPTIONS if self.value(name) != before[name]], "options": options}

    def without(self, names: list[str]) -> dict[str, str]:
        choices = {OPTIONS[name].choice for name in names if name in OPTIONS} - {""}
        return {name: value for name, value in self.options.items() if name not in names and not (name in OPTIONS and OPTIONS[name].choice in choices)}

    def set(self, name: str, value: str) -> dict:
        option = OPTIONS[name]
        if option.range and not (value.isdecimal() and int(option.range[0]) <= int(value) <= int(option.range[1])):
            raise kernel.KernelError(f"“{option.label}” must be a number from {option.range[0]} to {option.range[1]}.")
        return self.replace(self.without([name]) | ({} if value == option.default else {name: value}))

    def reset(self, name: str | None = None) -> dict:
        return self.replace(self.without([name]) if name else {})

    def load(self, text: str) -> dict:
        given = kernel.parse_options(text)
        options = {name: value for name, value in given.items() if name in OPTIONS and value != OPTIONS[name].default and not (OPTIONS[name].choice and value == "n")}
        return {"chosen": len(options), "unknown": sorted(given.keys() - OPTIONS.keys()), "left_out": [], **self.replace(options)}

    def quick(self) -> list[dict]:
        return [{"key": quick.key, "label": quick.label, "help": quick.help, "on": all(self.value(name) == value for name, value in quick.options.items())}
                for quick in kernel.QUICK if quick.options.keys() <= OPTIONS.keys()]

    def set_quick(self, key: str, on: bool) -> dict:
        options = next(quick.options for quick in kernel.QUICK if quick.key == key)
        return self.replace(self.without(list(options)) | (options if on else {}))


def versions(_source: str) -> dict:
    return {"recommended": "rpi-6.18.y", "fresh": True, "tags": ["stable_20261208", "stable_20261117"],
            "branches": [{"name": name, "kind": kind} for name, kind in (("rpi-7.4.y", "newer"), ("rpi-6.18.y", "recommended"), ("rpi-6.12.y", "older"))]}


def models(_arch: str, version: str = "newest", _pigen: str = "newest") -> list[dict]:
    return MODELS if version == "newest" else MODELS[:1]
