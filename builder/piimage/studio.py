"""Pi Image Studio: the web page for choosing settings, seeing the boot animation and building.

Only for the person at this computer. The page is a few static files in builder/studio/,
which talk to the JSON functions below. The build runs as its own program, so it goes on
when the browser is closed.
"""

import hashlib
import io
import json
import os
import re
import select
import signal
import socket
import subprocess
import sys
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import count
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

from PIL import Image, ImageOps

from . import build, images, report, settings, setups
from .apps import APPS, PRESETS
from .build import BuildError, Stopped
from .prepare import PICTURES as WALLPAPER_TYPES
from .prepare import has_wifi_file
from .settings import SETTINGS, Values, country_of_zone
from .splash import ANIMATION_TYPES, BEST_MOMENT, LOGO_TYPES, Splash, SplashError, find_file, to_rgba, wallpaper
from .themes import THEMES

BUILDER = Path(__file__).resolve().parent.parent
PAGES = BUILDER / "studio"
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                 ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml"}

LOCAL_HOST = re.compile(r"(localhost|127\.0\.0\.1|\[::1\])(:\d{1,5})?", re.IGNORECASE)
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; "
          "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
# The guide of an image has its style and picture inside, and its links open anywhere. It can't do anything here
GUIDE_POLICY = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; "
                "sandbox allow-popups allow-popups-to-escape-sandbox")
MAX_JSON = 256 * 1024
MAX_OPTIONS = 2 * 1024 * 1024  # The complete .config of a kernel
MAX_UPLOAD = 25 * 1024 * 1024
MAX_PIXELS = 50_000_000
MAX_ANIMATION_PIXELS = 200_000_000  # All frames together

SECRETS = [name for name, setting in SETTINGS.items() if setting.kind == "secret"]
KERNEL = [setting.name for group in settings.GROUPS if group.key == "kernel" for setting in group.settings]
ONLY_KERNEL = {"ARCH", "OS_VERSION", "APT_PROXY", *KERNEL}  # What matters when you don't make an image

# Roughly how much of the SD card the system uses, in megabytes
SYSTEM_SIZE = {"lite": 2900, "desktop": 5000, "full": 11500}
KIOSK_SIZE = 750
CONTAINER_SIZE = 2000  # An app that Docker downloads later, with room for its updates and data


class Refused(Exception):
    """An answer that isn't 200. The message is shown to the user."""

    def __init__(self, status: int, message: str, **more) -> None:
        super().__init__(message)
        self.status, self.body = status, {"error": message, **more}


# ---- Settings ----


def public(values: Values) -> Values:
    return {name: value for name, value in values.items() if name not in SECRETS}


def saved_secrets(values: Values) -> list[str]:
    return [name for name in SECRETS if values[name]]


def describe_groups() -> list[dict]:
    return [{"key": group.key, "label": group.label, "help": group.help, "settings": [{
        "name": s.name, "label": s.label, "kind": s.kind, "default": s.default, "help": s.help, "placeholder": s.placeholder, "advanced": s.advanced, "personal": s.personal,
        "options": [{"value": value, "label": label, "help": text} for value, label, text in s.options],
        "needs": [s.needs[0], list(s.needs[1])] if s.needs else None,
    } for s in group.settings]} for group in settings.GROUPS]


def describe_apps() -> list[dict]:
    names = ("label", "description", "group", "megabytes", "desktop", "only_64bit", "container", "link", "usage")
    return [{"key": key, **{name: getattr(app, name) for name in names}} for key, app in APPS.items()]


def summary(values: Values) -> list[dict]:
    """What will be built, in a few short lines."""

    def chosen(name: str) -> str:
        return next((label for value, label, _ in SETTINGS[name].options if value == values[name]), values[name])

    share = values["SHARE_IMAGE"] == "1"
    if share:  # What was filled in before is still in config.env, but not in the image
        values = {name: SETTINGS[name].default if SETTINGS[name].personal else value for name, value in values.items()}
    network = "Chosen in pi-setup.txt" if share else "Network cable"
    if values["WPA_ESSID"]:
        network = f"Wi-Fi “{values['WPA_ESSID']}”" + ("" if values["WPA_PASSWORD"] else ", without a password")
    elif values["HOTSPOT_NAME"]:
        network = f"Makes the hotspot “{values['HOTSPOT_NAME']}”"
    access = "Off"
    if values["ENABLE_SSH"] == "1":
        key, key_only = values["PUBKEY_SSH_FIRST_USER"], values["PUBKEY_ONLY_SSH"] == "1"
        access = "SSH with " + ("key only" if key_only else "password or key" if key else "password")
    apps = [APPS[key].label for key in settings.chosen_apps({"APPS": values["APPS"]})] if not settings.check_apps(values["APPS"]) else []
    in_config = sum(not line.startswith("#") for line in settings.split_lines(values["EXTRA_CONFIG"]))
    lines = [
        ("System", chosen("IMAGE_TYPE") + ("" if values["OS_VERSION"] == "newest" else f", {values['OS_VERSION']}")),
        ("Works on", chosen("ARCH")),
        ("Name", values["TARGET_HOSTNAME"] + ".local"),
        ("Login", (values["FIRST_USER_NAME"] or "Not chosen yet") + (", with the password in pi-setup.txt" if share else "")),
        ("Network", network),
        ("Remote access", access),
        ("Region", settings.country_names().get(values["WPA_COUNTRY"], values["WPA_COUNTRY"])),
        ("Boot screen", chosen("SPLASH")),
        ("Kernel", "" if values["KERNEL"] == "standard" else "Your own, " + ("Raspberry Pi's current version" if values["KERNEL_VERSION"] == "recommended" else values["KERNEL_VERSION"])),
        ("Kiosk", re.sub(r"^https?://", "", values["KIOSK_URL"])),
        ("Apps", ", ".join(apps) or "None"),
        ("Extra packages", " ".join(settings.split_list(values["EXTRA_PACKAGES"]))),
        ("config.txt", f"{in_config} line{'s' * (in_config > 1)} of your own" if in_config else ""),
    ]
    return [{"label": label, "value": value} for label, value in lines if value]


def estimate_size(values: Values) -> int:
    size = SYSTEM_SIZE.get(values["IMAGE_TYPE"], 0)
    if values["KIOSK_URL"] and values["IMAGE_TYPE"] == "lite":
        size += KIOSK_SIZE
    if not settings.check_apps(values["APPS"]):
        size += sum(APPS[key].megabytes or CONTAINER_SIZE * APPS[key].container for key in settings.chosen_apps(values))
    return size


@lru_cache
def new_zone_names() -> dict[str, str]:
    """Browsers still say Asia/Calcutta when they mean Asia/Kolkata."""
    try:
        links = [line.split() for line in (settings.ZONEINFO / "tzdata.zi").read_text().splitlines() if line.startswith("L ")]
    except FileNotFoundError:
        return {}
    return {old: new for _, new, old in links if old not in country_of_zone()}


# ---- The user's own pictures ----

# Kind: the folder in customize/, the file types that count, and Pillow's name -> ending for new files
PICTURES = {
    "logo": ("splash", LOGO_TYPES, {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}, "PNG, JPG or WebP"),
    "animation": ("splash", ANIMATION_TYPES, {"GIF": ".gif", "WEBP": ".webp", "PNG": ".png"}, "GIF, WebP or animated PNG"),
    "wallpaper": ("", WALLPAPER_TYPES, {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}, "JPG, PNG or WebP"),
}


def check_picture(kind: str, data: bytes) -> str:
    """Opens the picture to see if it really is one. Returns the ending for the file name."""
    *_, endings, names = PICTURES[kind]
    try:
        with Image.open(io.BytesIO(data), formats=list(endings)) as image:
            width, height, frames = image.width, image.height, getattr(image, "n_frames", 1)
            if width * height > MAX_PIXELS:
                raise Refused(422, f"This picture is too large ({width} x {height}). Make it smaller and try again.")
            if kind == "animation" and frames == 1:
                raise Refused(422, "This picture doesn't move. Use it as your logo instead.")
            if kind == "animation" and width * height * frames > MAX_ANIMATION_PIXELS:
                raise Refused(422, f"This animation is too large ({width} x {height}, {frames} frames). Around 600 x 600 is plenty.")
            if kind == "animation":
                image.seek(frames - 1)
            image.load()
            if kind == "logo" and not to_rgba(image).getchannel("A").getbbox():
                raise Refused(422, "This picture is completely transparent, so there is nothing to show.")
            return endings[image.format]
    except (OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError) as error:
        raise Refused(422, f"This file can't be used. Choose a {names} picture.") from error


class Pictures:
    """Files that the user dropped on the page. They end up in customize/."""

    def __init__(self, project: Path) -> None:
        self.project = project
        self.folder = project / "customize"
        self.lock = threading.Lock()

    def find(self, kind: str) -> Path | None:
        folder, types, *_ = PICTURES[kind]
        return find_file(self.folder / folder, kind, types)

    def present(self) -> dict[str, bool]:
        return {kind: self.find(kind) is not None for kind in PICTURES}

    def version(self) -> tuple:
        """Changes when a picture changes, so that old previews aren't used again."""
        files = [self.find(kind) for kind in PICTURES]
        return tuple((str(file), file.stat().st_mtime_ns) if file else None for file in files)

    def add(self, kind: str, data: bytes) -> None:
        target = self.folder / PICTURES[kind][0] / (kind + check_picture(kind, data))
        with self.lock:
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(f".{kind}.upload")
            temporary.write_bytes(data)
            owner = self.project.stat()  # Not root, who the container runs as
            with suppress(PermissionError):
                for path in (target.parent, temporary):
                    os.chown(path, owner.st_uid, owner.st_gid)
            while old := self.find(kind):
                old.unlink()
            temporary.replace(target)

    def remove(self, kind: str) -> None:
        with self.lock:
            while old := self.find(kind):
                old.unlink()

    def problems(self, values: Values) -> dict[str, str]:
        found = {}
        if values["SPLASH"] == "custom" and not (self.find("logo") or self.find("animation")):
            found["SPLASH"] = "needs your own picture. Add a logo or an animation, or choose another one"
        if settings.is_used(SETTINGS["WALLPAPER"], values) and values["WALLPAPER"] == "custom" and not self.find("wallpaper"):
            found["WALLPAPER"] = "needs your own picture. Add one, or choose another background"
        return found


# ---- Previews ----


class Previews:
    """Draws at most two pictures at a time and remembers the latest ones."""

    REMEMBER = 96
    WAITING = 12

    def __init__(self) -> None:
        self.pictures: OrderedDict[tuple, bytes] = OrderedDict()
        self.lock = threading.Lock()
        self.queue = threading.BoundedSemaphore(self.WAITING)
        self.pens = threading.BoundedSemaphore(2)

    def find(self, key: tuple) -> bytes | None:
        with self.lock:
            if key in self.pictures:
                self.pictures.move_to_end(key)
            return self.pictures.get(key)

    def get(self, key: tuple, draw: Callable[[], bytes], wanted: Callable[[], bool]) -> bytes | None:
        """None when the browser stopped waiting, for example because the colour changed again."""
        if picture := self.find(key):
            return picture
        if not self.queue.acquire(blocking=False):
            raise Refused(503, "Too many pictures at once. Try again in a moment.")
        try:
            with self.pens:
                if not wanted():
                    return None
                picture = self.find(key) or draw()
        finally:
            self.queue.release()
        with self.lock:
            self.pictures[key] = picture
            while len(self.pictures) > self.REMEMBER:
                self.pictures.popitem(last=False)
        return picture


def picture_bytes(image: Image.Image, kind: str, **options) -> bytes:
    out = io.BytesIO()
    image.save(out, kind, **options)
    return out.getvalue()


# ---- Building ----


class Build:
    """Runs "pi-image build --json" or "pi-image kernel --json" and remembers what it said, so that a page that is
    opened later can show everything from the start."""

    def __init__(self, project: Path, command: list[str]) -> None:
        self.project, self.command = project, command
        self.changed = threading.Condition()
        self.numbers = count(int(time.time() * 1000))  # Keeps rising when Studio restarts, also for pages that were open
        self.steps: list[dict] = []  # Everything except log lines
        self.log: deque[dict] = deque(maxlen=3000)
        self.process: subprocess.Popen | None = None
        self.reader: threading.Thread | None = None
        self.state = "idle"  # idle, running, done, failed, stopped
        self.uses_kernel = False
        self.setup = ""  # The one that was built
        self.values: Values = {}
        self.only = ""
        self.pigen = ""  # The commit
        self.stopping = False

    def add(self, event: dict) -> None:
        with self.changed:
            event = {"id": next(self.numbers), "at": round(time.time(), 1), **event}
            (self.log if event["type"] == "log" else self.steps).append(event)
            if event["type"] in ("done", "failed", "stopped"):
                self.state = event["type"]
            self.changed.notify_all()

    def after(self, last: int) -> list[dict]:
        with self.changed:
            return sorted((e for e in (*self.steps, *self.log) if e["id"] > last), key=lambda e: e["id"])

    def start(self, values: Values, only: str = "") -> None:
        with self.changed:
            if self.state == "running":
                raise Refused(409, "A build is already running.")
            # What you see on the page is what gets built, also when the container has settings in its environment
            environment = {name: value for name, value in os.environ.items() if name not in SETTINGS}
            environment["PROJECT_DIR"] = str(self.project)
            self.process = subprocess.Popen([*self.command, only or "build", "--json"], cwd=self.project, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, start_new_session=True, text=True, encoding="utf-8", errors="replace")
            self.steps.clear()
            self.log.clear()
            self.state, self.stopping, self.uses_kernel = "running", False, values["KERNEL"] == "custom"
            self.values, self.only, self.pigen = values, only, ""
            self.add({"type": "started", "values": public(values), "only": only, "wifi_file": has_wifi_file(values)})
            self.reader = threading.Thread(target=self.read, args=(self.process,), daemon=True)
            self.reader.start()

    def read(self, process: subprocess.Popen) -> None:
        result = None
        with process.stdout as lines:
            for line in lines:
                try:
                    event = json.loads(line)
                    kind = event["type"]
                except (ValueError, KeyError, TypeError):
                    event, kind = {"type": "log", "line": line.rstrip()}, "log"
                if kind in ("done", "failed"):
                    result = event  # Told when the program has cleaned up, so a new build can start right away
                elif kind in ("plan", "step", "log", "note"):
                    if found := re.fullmatch("pi-gen ([0-9a-f]{40})", event.get("line", "")):
                        self.pigen = found[1]
                    self.add(event)
        code = process.wait()
        if result and (result["type"] == "done" or not self.stopping):
            self.add(result)
        elif self.stopping:
            self.add({"type": "stopped"})
        else:
            self.add({"type": "failed", "message": f"The build stopped unexpectedly (code {code}).", "log": [e["line"] for e in list(self.log)[-25:]]})

    def stop(self) -> None:
        with self.changed:
            if self.state == "running" and not self.stopping:
                self.stopping = True
                self.process.terminate()
                self.add({"type": "stopping"})

    def result(self) -> dict:
        """What it said at the end, or nothing yet."""
        with self.changed:
            return self.steps[-1] if self.state in ("done", "failed") else {}

    def forget(self) -> None:
        with self.changed:
            self.steps.clear()
            self.log.clear()
            self.state = "idle"

    def close(self, patience: float = 50) -> None:
        """compose.yaml gives us a minute to clean up."""
        self.stop()
        if self.reader:
            self.reader.join(patience)


# ---- The options of your own kernel ----


def engine():
    """kernel.py. Not at the top, because most people never need it."""
    from . import kernel
    return kernel


class KernelMenu:
    """The menu with all options of one kernel. Opening it can take minutes, so that happens in the
    background. What you change is in customize/kernel/kernel.config right away."""

    def __init__(self, project: Path) -> None:
        self.project = project
        self.file = project / "customize/kernel/kernel.config"
        self.lock = threading.RLock()
        self.numbers = count(int(time.time() * 1000))  # So a page knows if another tab opened another kernel
        self.opener: threading.Thread | None = None
        self.stop = threading.Event()  # For the menu that is opening
        self.forget()

    def forget(self, state: str = "closed", message: str = "") -> None:
        self.stop.set()
        self.state, self.message = state, message  # closed, opening, open, failed
        self.menu, self.info, self.wanted, self.setup, self.model = None, None, None, "", ""
        self.steps: list[str] = []
        self.line = ""
        self.number = next(self.numbers)

    def describe(self) -> dict:
        self.right_setup()
        with self.lock:
            return {"state": self.state, "steps": [*self.steps], "step": self.steps[-1] if self.steps else "", "line": self.line,
                    "message": self.message, "model": self.model, "info": self.info, "number": self.number}

    def right_setup(self) -> None:
        """The options belong to a setup, and the terminal can switch to another one."""
        with self.lock:  # Not while the setup gets another name
            if self.menu and self.setup != setups.in_use(self.project):
                self.close()

    def options_text(self) -> str:
        try:
            return self.file.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return ""

    def open(self, values: Values, model: str) -> None:
        wanted, setup = {name: values[name] for name in ("ARCH", "OS_VERSION", *KERNEL)}, setups.in_use(self.project)
        with self.lock:
            if self.state in ("opening", "open") and (self.wanted, self.setup) == (wanted, setup) and model in ("", self.info["model"] if self.info else self.model):
                return
            before = self.opener
            self.close()
            self.state, self.wanted, self.setup, self.model = "opening", wanted, setup, model
            self.stop = threading.Event()
            self.opener = threading.Thread(target=self.work, args=(values, model, self.stop, before), daemon=True)
            self.opener.start()

    def work(self, values: Values, model: str, stop: threading.Event, before: threading.Thread | None) -> None:
        def emit(event: dict) -> None:
            with self.lock:
                if stop.is_set():
                    raise Stopped
                if event["type"] == "step":
                    self.steps.append(event["label"])
                elif event["type"] == "log":
                    self.line = event["line"]

        menu, message = None, ""
        try:
            if before:
                before.join()
            emit({"type": "log", "line": ""})
            options = self.options_text()
            menu = engine().Menu.open(values, self.project, emit, model, stop)
            info = menu.info()
            with self.lock:
                if not stop.is_set():
                    if self.options_text() != options:  # Someone used a switch meanwhile
                        menu.replace(engine().read_options(self.project))
                    self.menu, self.info, self.state = menu, info, "open"
                    return
        except Stopped:
            pass
        except BuildError as error:
            message = str(error)
        except Exception as error:
            print(f"Studio: opening the kernel's options: {type(error).__name__}: {error}", file=sys.stderr)
            message = f"The options can't be shown: {error}"
        if menu:
            menu.close()
        with self.lock:
            if not stop.is_set():
                self.forget("failed", message)

    def close(self) -> None:
        """Also stops one that is still opening, but doesn't wait for it."""
        with self.lock:
            menu = self.menu
            self.forget()
        if menu:
            menu.close()

    def leave_source(self, patience: float = 20) -> None:
        """Before a build, which needs the same files."""
        self.close()
        if self.opener:
            self.opener.join(patience)
            if self.opener.is_alive():
                raise Refused(409, "The kernel's options are still being closed. Try again in a moment.")

    def ask(self, number: object, action: Callable) -> dict:
        """action(menu), for a page that shows the options of this kernel."""
        self.right_setup()
        menu = self.menu
        if not menu:
            raise Refused(409, "The kernel's options aren't open any more.", closed=True)
        if str(number) != str(self.number):
            raise Refused(409, "The options of another kernel were opened, for example in another tab.", closed=True)
        try:
            return action(menu)
        except BuildError as error:
            if self.has_ended(menu, error):
                raise Refused(409, "The kernel's options aren't open any more.", closed=True) from error
            raise Refused(422, str(error)) from error

    def has_ended(self, menu, error: BuildError) -> bool:
        """The program behind a menu can stop by itself, for example when Docker has no memory left. It then has to be opened again."""
        if str(error) != engine().CLOSED:
            return False
        with self.lock:
            if self.menu is menu:
                self.close()
        return True

    def change(self, number: object, action: Callable) -> dict:
        """before is what POST /api/kernel/undo needs."""
        before = self.options_text()
        return {**self.ask(number, action), "before": before}

    def in_menu(self) -> dict[str, bool]:
        """The switches that the open menu has, and if they are on."""
        self.right_setup()
        menu = self.menu
        try:
            return {switch["key"]: switch["on"] for switch in menu.quick()} if menu else {}
        except BuildError as error:
            if not self.has_ended(menu, error):
                raise
            return {}

    def quick(self) -> list[dict]:
        """The switches for what many people want. A menu knows which ones do something in its kernel. Without one,
        and for the models that it isn't about, the file with your options says if they are on."""
        options = engine().read_options(self.project)
        with self.lock:
            known = self.in_menu()
            menu, model = self.menu, self.info["model"] if self.info else ""
        found = []
        for switch in engine().QUICK:
            # Not every kernel has all of them, so the ones that are there count
            chosen = {name: options[name] for name in switch.options if name in options}
            on = bool(chosen) and all(value in (switch.options[name], "y") for name, value in chosen.items())
            if not menu or on or switch.key in known or (switch.models and model not in switch.models):
                found.append({"key": switch.key, "label": switch.label, "help": switch.help, "models": switch.models, "on": known.get(switch.key, on)})
        return found

    def set_quick(self, key: str, on: bool) -> None:
        with self.lock:
            if not (switch := next((switch for switch in engine().QUICK if switch.key == key), None)):
                raise Refused(400, "There is no such switch.")
            if key in self.in_menu():
                self.ask(self.number, lambda menu: menu.set_quick(key, on))
                return
            if self.menu:  # It's about another model, and an open menu would undo this
                self.close()
            # Only a menu knows which options exclude each other. Here those are the ones with another number, such as HZ_300 and HZ_1000
            gone = {without_numbers(name) for name in switch.options} if on else set()
            options = {name: value for name, value in engine().read_options(self.project).items() if name not in switch.options and without_numbers(name) not in gone}
            engine().write_options(self.project, {**options, **switch.options} if on else options)


def without_numbers(name: str) -> str:
    return re.sub(r"\d+", "", name)


# ---- The web server ----


class Studio:
    def __init__(self, project: Path, command: list[str]) -> None:
        self.project = project
        self.config = project / "config.env"
        self.pictures = Pictures(project)
        self.previews = Previews()
        self.build = Build(project, command)
        self.kernel = KernelMenu(project)
        self.saving = threading.RLock()

    def saved(self) -> settings.Loaded:
        return settings.load(self.config, environment={})

    def merge(self, posted: object) -> Values:
        """The values on the page, plus the passwords it doesn't know."""
        if not isinstance(posted, dict):
            raise Refused(400, "The settings are missing.")
        values = self.saved().values
        for name, value in posted.items():
            if name not in SETTINGS:
                raise Refused(400, f"There is no setting called {name}.")
            if value is None and name in SECRETS:
                continue
            if not isinstance(value, str):
                raise Refused(400, f"{name} must be text.")
            if value.encode(errors="replace").decode() != value:
                raise Refused(400, f"{name} has a character that can't be saved.")
            values[name] = value
        settings.tidy(values)
        return values

    def problems(self, values: Values, only: object = None) -> dict[str, str]:
        found = {**self.pictures.problems(values), **settings.check(values)}
        if only == "kernel":  # Nobody has to choose a password for that
            unreadable = {name: problem for name, value in values.items() if (problem := settings.breaks_the_file(value))}
            found = {name: problem for name, problem in found.items() if name in ONLY_KERNEL} | unreadable
            if values["KERNEL"] != "custom":
                found["KERNEL"] = "must be “Build your own”"
        return {name: found[name] for name in SETTINGS if name in found}  # From top to bottom

    @contextmanager
    def page_shows(self, setup: str | None) -> Iterator[None]:
        """Another tab or the terminal can switch to another setup. A page that still shows the
        old one mustn't save its settings and pictures there."""
        with self.saving:
            if setup is not None and setups.tidy(setup) != (current := setups.in_use(self.project)):
                raise Refused(412, f"Another tab or the terminal opened the setup “{current}”. Reload this page to see it.", elsewhere=current)
            yield

    def version(self) -> str:
        """Changes when a setting in config.env does, also when you do that by hand. Not for another
        password: a page only sends the ones you type, so it can't put an old one back."""
        values = self.saved().values
        return hashlib.sha256(json.dumps([public(values), saved_secrets(values)]).encode()).hexdigest()[:16]

    def same_version(self, body: dict) -> None:
        if body.get("version", version := self.version()) != version:
            raise Refused(412, "Your settings were changed somewhere else. Reload this page to see them.", version=version)

    # Each of these answers one request: (query or body) -> JSON

    def start(self, _query: dict) -> dict:
        with self.saving:
            return self.everything()

    def everything(self) -> dict:
        setups.recover(self.project)
        loaded = self.saved()
        return {
            "groups": describe_groups(), "apps": describe_apps(),
            "presets": [{"key": key, "label": p.label, "description": p.description, "values": p.values} for key, p in PRESETS.items()],
            "values": public(loaded.values), "saved_secrets": saved_secrets(loaded.values),
            "new": not self.config.exists(), "notes": loaded.notes + loaded.errors,
            "countries": [{"code": code, "name": name} for code, name in settings.country_names().items()],
            "time_zones": settings.time_zones(), "country_of_zone": country_of_zone(), "locales": settings.locales(),
            "keyboards": [{"code": code, "name": name} for code, name in settings.keyboards().items()],
            "custom": self.pictures.present(), "build": {"state": self.build.state if self.build.setup == setups.in_use(self.project) else "idle"},
            **self.list_setups(), "version": self.version(),
        }

    def region(self, query: dict) -> dict:
        """Suggestions for a country, or for the time zone that the browser uses."""
        zone = query.get("time_zone", "")
        zone = new_zone_names().get(zone, zone)
        country = country_of_zone().get(zone) or query.get("country", "").upper()
        if country not in settings.countries():
            raise Refused(404, "Unknown country.")
        found = {"WPA_COUNTRY": country, **settings.region_defaults(country)}
        return {**found, "TIMEZONE_DEFAULT": zone} if zone in country_of_zone() else found

    def check(self, body: dict) -> dict:
        values = self.merge(body.get("values"))
        return {"problems": self.problems(values), "advice": settings.advice(values), "summary": summary(values), "megabytes": estimate_size(values)}

    def save(self, body: dict) -> dict:
        with self.saving:
            self.same_version(body)
            values = self.merge(body.get("values"))
            if problems := self.problems(values, body.get("only")):
                raise Refused(422, "Some settings need your attention.", problems=problems)
            settings.save(self.config, values)
            return {"problems": {}, "saved_secrets": saved_secrets(values), "version": self.version()}

    def start_build(self, body: dict) -> dict:
        if (only := body.get("only") or "") not in ("", "kernel"):
            raise Refused(400, "There is nothing with that name to build.")
        loaded = self.saved()
        if problems := self.problems(loaded.values, only):
            raise Refused(422, "Some settings need your attention.", problems=problems)
        if loaded.errors:
            raise Refused(422, "config.env has lines that can't be read. Save your settings here to repair it.")
        if self.build.state != "running" and loaded.values["KERNEL"] == "custom":
            self.kernel.leave_source()
        self.build.setup = setups.in_use(self.project)
        self.build.start(loaded.values, only)
        return {"state": self.build.state}

    def stop_build(self, _body: dict) -> dict:
        self.build.stop()
        return {"state": self.build.state}

    def report(self, query: dict) -> dict:
        """The address of a new issue on GitHub about the build that failed."""
        if self.build.state != "failed":
            raise Refused(404, "There is no failed build.")
        failure, values = self.build.result(), self.build.values
        lines = failure["log"] or [event["line"] for event in [*self.build.log][-25:]]
        about = report.facts(values, self.project, self.build.pigen, self.build.only)
        # Windows doesn't let the app open a longer address
        return {"url": report.link(about, failure["message"], lines, report.cleaner(values, self.build.setup), 2000 if query.get("app") == "1" else 4000)}

    def list_images(self, _query: dict) -> dict:
        return {"images": images.describe(self.project)}

    def delete_image(self, body: dict) -> dict:
        if image := images.find(self.project, text_in(body, "file", needed=True)):  # Otherwise someone else was first
            images.delete(self.project, image)
            if self.build.result().get("image") == image.name:
                self.build.forget()
        return self.list_images({})

    def guide(self, query: dict) -> bytes:
        image = images.find(self.project, query.get("file", ""))
        if not image or not (guide := images.beside(image, ".html")).is_file():
            raise Refused(404, "This image has no guide.")
        return guide.read_bytes()

    def list_setups(self) -> dict:
        return {"setup": setups.in_use(self.project), "setups": setups.all_names(self.project)}

    @contextmanager
    def changing_setups(self) -> Iterator[None]:
        if self.build.state == "running":
            raise Refused(409, setups.BUILDING)
        try:
            with setups.alone(self.project):
                yield
        except (setups.SetupError, BuildError) as error:
            raise Refused(409, str(error)) from error

    def open_setup(self, body: dict) -> dict:
        """First keeps what is on the page, also when it isn't ready for a build yet."""
        name = given_name(body, "name")
        with self.changing_setups():
            if body.get("new"):
                setups.check_new(name, setups.all_names(self.project))
            elif not setups.find(name, setups.all_names(self.project)):
                raise setups.SetupError(f"There is no setup called “{name}”.")
            if body.get("values") is not None:
                self.same_version(body)
                values = self.merge(body["values"])
                if broken := {name: problem for name, value in values.items() if (problem := settings.breaks_the_file(value))}:
                    raise Refused(422, "Some settings need your attention.", problems=broken)
                settings.save(self.config, values)
            self.kernel.close()
            setups.switch(self.project, name, new=bool(body.get("new")))
        return self.list_setups()

    def rename_setup(self, body: dict) -> dict:
        name, to = given_name(body, "name"), given_name(body, "to")
        with self.changing_setups(), self.kernel.lock:
            name = setups.find(name, setups.all_names(self.project)) or name
            setups.rename(self.project, name, to)
            for user in (self.build, self.kernel):
                if user.setup == name:
                    user.setup = to
        return self.list_setups()

    def delete_setup(self, body: dict) -> dict:
        name = given_name(body, "name")
        with self.changing_setups():
            name = setups.find(name, setups.all_names(self.project)) or name
            setups.delete(self.project, name)
            if self.build.setup == name:  # A new one with this name didn't build it
                self.build.setup = ""
        return self.list_setups()

    # The kernel. A menu number tells which kernel's options a page shows

    def os_versions(self, query: dict) -> dict:
        return build.os_versions(given_setting(query, "arch", "ARCH"))

    def kernel_versions(self, query: dict) -> dict:
        source = query.get("source") or settings.KERNEL_SOURCE
        if problem := settings.problem_with("KERNEL_SOURCE", source):
            raise Refused(400, f"{SETTINGS['KERNEL_SOURCE'].label} {problem}")
        with explained():
            return engine().versions(source)

    def kernel_models(self, query: dict) -> dict:
        asked = [given_setting(query, *names) for names in (("arch", "ARCH"), ("version", "OS_VERSION"), ("pigen", "PIGEN_VERSION"))]
        with explained():
            return {"models": engine().models(*asked)}

    def kernel_state(self, _query: dict) -> dict:
        patches = sorted(path.name for path in self.kernel.file.parent.glob("*.patch"))
        return {**self.kernel.describe(), "patches": patches, "chosen": len(engine().read_options(self.project))}

    def open_kernel(self, body: dict) -> dict:
        values = self.merge(body.get("values"))
        if problems := {name: problem for name, problem in self.problems(values, "kernel").items() if name in ONLY_KERNEL}:
            raise Refused(422, "Some settings need your attention.", problems=problems)
        if self.build.state == "running" and self.build.uses_kernel:
            raise Refused(409, "Your kernel is being built. You can change its options when that's done.", building=True)
        self.kernel.open(values, text_in(body, "model") or "")
        return self.kernel_state({})

    def close_kernel(self, _body: dict) -> dict:
        self.kernel.close()
        return self.kernel_state({})

    def kernel_page(self, query: dict) -> dict:
        if not (number := query.get("id", "0")).isdecimal():
            raise Refused(400, "id must be a number.")
        return self.kernel.ask(query.get("menu"), lambda menu: menu.page(int(number)))

    def kernel_search(self, query: dict) -> dict:
        return self.kernel.ask(query.get("menu"), lambda menu: menu.search(query.get("text", "")[:100]))

    def kernel_chosen(self, query: dict) -> dict:
        return self.kernel.ask(query.get("menu"), lambda menu: menu.chosen())

    def kernel_help(self, query: dict) -> dict:
        return self.kernel.ask(query.get("menu"), lambda menu: menu.help(query.get("name", "")))

    def kernel_export(self, query: dict) -> dict:
        return {"text": self.kernel.ask(query.get("menu"), lambda menu: menu.export())}

    def kernel_quick(self, _query: dict) -> dict:
        with explained():
            return {"quick": self.kernel.quick()}

    def set_quick(self, body: dict) -> dict:
        with explained():
            self.kernel.set_quick(text_in(body, "key", needed=True), body.get("on") is True)
        return {**self.kernel_quick({}), "chosen": len(engine().read_options(self.project))}

    def set_option(self, body: dict) -> dict:
        name, value = text_in(body, "name", needed=True), text_in(body, "value", needed=True)
        return self.kernel.change(body.get("menu"), lambda menu: menu.set(name, value))

    def reset_options(self, body: dict) -> dict:
        name = text_in(body, "name")
        return self.kernel.change(body.get("menu"), lambda menu: menu.reset(name))

    def load_options(self, body: dict) -> dict:
        text = text_in(body, "text", needed=True)
        return self.kernel.change(body.get("menu"), lambda menu: menu.load(text))

    def undo_options(self, body: dict) -> dict:
        options = engine().parse_options(text_in(body, "text", needed=True))
        return self.kernel.ask(body.get("menu"), lambda menu: menu.replace(options))

    # These answer with a picture: (content type, bytes), or None when nobody waits for it any more

    def preview(self, query: dict, wanted: Callable[[], bool]) -> tuple[str, bytes | None]:
        values = {name: query.get(name, SETTINGS[name].default) for name in ("SPLASH", "SPLASH_COLOR", "SPLASH_BACKGROUND", "SPLASH_TEXT", "SPLASH_PROGRESS")}
        for name, value in values.items():
            if problem := settings.problem_with(name, value):
                raise Refused(400, f"{SETTINGS[name].label} {problem}")
        if values["SPLASH"] not in THEMES:
            raise Refused(400, "This boot screen has no animation.")
        if values["SPLASH"] == "custom" and not (self.pictures.find("logo") or self.pictures.find("animation")):
            raise Refused(422, "Add a logo or an animation, and you see it here.")
        width, still = picture_width(query), query.get("still") == "1"

        def draw() -> bytes:
            splash = Splash.from_settings(values, self.pictures.folder / "splash")
            if still:
                return picture_bytes(splash.screen(round(splash.frame_count * BEST_MOMENT), width, width * 9 // 16, 0.6), "WEBP", quality=85)
            return splash.preview(width, width * 9 // 16)

        try:
            return "image/webp", self.previews.get((*values.values(), width, still, self.pictures.version()), draw, wanted)
        except SplashError as error:
            raise Refused(422, str(error)) from error

    def wallpaper(self, query: dict, wanted: Callable[[], bool]) -> tuple[str, bytes | None]:
        colours = [query.get(name, SETTINGS[name].default) for name in ("SPLASH_COLOR", "SPLASH_BACKGROUND")]
        if any(settings.COLOUR(colour) for colour in colours):
            raise Refused(400, "Colours look like #00e5a0.")
        own = self.pictures.find("wallpaper") if query.get("own") == "1" else None
        if query.get("own") == "1" and not own:
            raise Refused(404, "There is no picture yet.")
        width = picture_width(query)

        def draw() -> bytes:
            if own:
                with Image.open(own) as source:
                    source.draft("RGB", (width * 2, width * 2))
                    image = ImageOps.exif_transpose(source).convert("RGB")
            else:
                image = wallpaper(*colours)
            image.thumbnail((width, width))
            return picture_bytes(image, "JPEG", quality=85)

        return "image/jpeg", self.previews.get(("wallpaper", *colours, width, bool(own), self.pictures.version()), draw, wanted)


def given_name(body: dict, key: str) -> str:
    if not isinstance(name := body.get(key), str):
        raise Refused(400, "The name of the setup is missing.")
    return setups.tidy(name)


def text_in(body: dict, key: str, needed: bool = False) -> str | None:
    value = body.get(key)
    if not isinstance(value, str) and (needed or value is not None):
        raise Refused(400, f"{key} must be text.")
    return value


def given_setting(query: dict, key: str, name: str) -> str:
    if problem := settings.problem_with(name, value := query.get(key) or SETTINGS[name].default):
        raise Refused(400, f"{key} {problem}.")
    return value


@contextmanager
def explained() -> Iterator[None]:
    try:
        yield
    except BuildError as error:
        raise Refused(502, str(error)) from error


def picture_width(query: dict) -> int:
    try:
        return min(960, max(160, int(query.get("width", "640")))) // 32 * 32
    except ValueError:
        raise Refused(400, "width must be a number.") from None


class Handler(BaseHTTPRequestHandler):
    studio: Studio
    protocol_version = "HTTP/1.1"
    policy = POLICY
    server_version, sys_version = "PiImageStudio", ""
    timeout = 60

    PAGES = {"/": "index.html", **{f"/{file.name}": file.name for file in PAGES.glob("*") if file.suffix in CONTENT_TYPES}}
    READ = {"/api/start": Studio.start, "/api/region": Studio.region, "/api/os-versions": Studio.os_versions,
            "/api/build/report": Studio.report, "/api/images": Studio.list_images,
            "/api/kernel/versions": Studio.kernel_versions, "/api/kernel/models": Studio.kernel_models, "/api/kernel/state": Studio.kernel_state,
            "/api/kernel/page": Studio.kernel_page, "/api/kernel/search": Studio.kernel_search, "/api/kernel/chosen": Studio.kernel_chosen,
            "/api/kernel/help": Studio.kernel_help, "/api/kernel/quick": Studio.kernel_quick, "/api/kernel/export": Studio.kernel_export}
    DRAW = {"/api/preview.webp": Studio.preview, "/api/wallpaper.jpg": Studio.wallpaper}
    CHANGE = {"/api/check": Studio.check, "/api/save": Studio.save, "/api/build": Studio.start_build, "/api/stop": Studio.stop_build, "/api/images/delete": Studio.delete_image,
              "/api/setups/open": Studio.open_setup, "/api/setups/rename": Studio.rename_setup, "/api/setups/delete": Studio.delete_setup,
              "/api/kernel/open": Studio.open_kernel, "/api/kernel/close": Studio.close_kernel, "/api/kernel/set": Studio.set_option,
              "/api/kernel/reset": Studio.reset_options, "/api/kernel/quick": Studio.set_quick, "/api/kernel/load": Studio.load_options,
              "/api/kernel/undo": Studio.undo_options}
    LONG = ("/api/kernel/load", "/api/kernel/undo")

    def do_GET(self) -> None:
        self.answer(self.get)

    def do_POST(self) -> None:
        self.answer(self.post)

    def do_DELETE(self) -> None:
        self.answer(self.delete)

    def answer(self, route: Callable[[str], None]) -> None:
        self.policy = POLICY
        try:
            address = urlsplit(self.path)
            self.query = dict(parse_qsl(address.query, keep_blank_values=True))
            self.only_this_computer()
            route(address.path)
        except Refused as refused:
            # The rest of the request may not have been read, so don't use this connection again
            self.close_connection = True
            self.send(refused.status, "application/json", json.dumps(refused.body).encode())
            if refused.status == 413:
                self.skip_the_rest()
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except OSError as error:
            self.close_connection = True
            self.send(500, "application/json", json.dumps({"error": f"Something went wrong with a file: {error}"}).encode())
        except Exception as error:
            self.close_connection = True
            print(f"Studio: {self.command} {self.path.partition('?')[0]}: {type(error).__name__}: {error}", file=sys.stderr)
            more = "Try it again." if "Electron/" in self.headers.get("User-Agent", "") else "The terminal where you started it says more."  # The app has none
            self.send(500, "application/json", json.dumps({"error": f"Something went wrong in Studio ({type(error).__name__}). {more}"}).encode())

    def only_this_computer(self) -> None:
        """Other websites can also send requests to localhost. This turns them away."""
        host = self.headers.get("Host", "")
        if not LOCAL_HOST.fullmatch(host):
            raise Refused(403, "Open Studio at http://localhost:8080")
        if self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none") and urlsplit(self.path).path.startswith("/api/"):
            raise Refused(403, "This request came from another website.")
        if self.command != "GET":
            if self.headers.get("Origin", f"http://{host}").lower() != f"http://{host}".lower():
                raise Refused(403, "This request came from another website.")
            if self.headers.get("X-Pi-Image") != "1":
                raise Refused(403, "The X-Pi-Image header is missing.")

    def get(self, path: str) -> None:
        if path in self.PAGES:
            file = PAGES / self.PAGES[path]
            self.send(200, CONTENT_TYPES[file.suffix], file.read_bytes())
        elif path in self.READ:
            self.send_json(self.READ[path](self.studio, self.query))
        elif path in self.DRAW:
            kind, picture = self.DRAW[path](self.studio, self.query, self.still_there)
            if picture:
                self.send(200, kind, picture)
            else:
                self.close_connection = True
        elif path == "/api/images/guide":
            guide = self.studio.guide(self.query)
            self.policy = GUIDE_POLICY
            self.send(200, CONTENT_TYPES[".html"], guide)
        elif path == "/api/build/events":
            self.send_events()
        else:
            raise Refused(404, "There is nothing here.")

    def post(self, path: str) -> None:
        kind = path.removeprefix("/api/upload/")
        if path in self.CHANGE:
            try:
                body = json.loads(self.body(MAX_OPTIONS if path in self.LONG else MAX_JSON) or b"{}")
            except ValueError:
                raise Refused(400, "This isn't JSON.") from None
            if not isinstance(body, dict):
                raise Refused(400, "This isn't a JSON object.")
            with self.studio.page_shows(self.shown_setup() if path not in ("/api/stop", "/api/images/delete") else None):
                answer = self.CHANGE[path](self.studio, body)
            self.send_json(answer)
        elif kind in PICTURES and kind != path:
            data = self.body(MAX_UPLOAD)
            with self.studio.page_shows(self.shown_setup()):
                self.studio.pictures.add(kind, data)
            self.send_json({"custom": self.studio.pictures.present()})
        else:
            raise Refused(404, "There is nothing here.")

    def delete(self, path: str) -> None:
        kind = path.removeprefix("/api/upload/")
        if kind not in PICTURES or kind == path:
            raise Refused(404, "There is nothing here.")
        self.body(0)
        with self.studio.page_shows(self.shown_setup()):
            self.studio.pictures.remove(kind)
        self.send_json({"custom": self.studio.pictures.present()})

    def shown_setup(self) -> str | None:
        """The setup that the page shows."""
        name = self.headers.get("X-Pi-Setup")
        return None if name is None else unquote(name)

    def body(self, longest: int) -> bytes:
        length = self.headers.get("Content-Length", "0")
        if "Transfer-Encoding" in self.headers or not (length.isascii() and length.isdigit()):
            raise Refused(411, "The length of the request is missing.")
        if int(length) > longest:
            raise Refused(413, f"This is too large. The limit is {longest // 1024 // 1024} MB." if longest == MAX_UPLOAD else "This is too large.")
        data = self.rfile.read(int(length))
        if len(data) < int(length):
            raise ConnectionError("The browser stopped halfway")
        return data

    def skip_the_rest(self) -> None:
        """Closing the connection while the browser still sends would take our answer away from it."""
        end = time.monotonic() + 10
        with suppress(OSError):
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(2)
            while self.rfile.read1(65536) and time.monotonic() < end:
                pass

    def still_there(self) -> bool:
        """False when the browser closed the connection while its picture was waiting."""
        readable, _, _ = select.select([self.connection], [], [], 0)
        return not readable or bool(self.connection.recv(1, socket.MSG_PEEK))

    def send(self, status: int, kind: str, data: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, answer: dict) -> None:
        self.send(200, "application/json", json.dumps(answer, ensure_ascii=False).encode())

    def send_events(self) -> None:
        """Server-Sent Events: everything so far, then live. Every 15 seconds something, to notice closed browsers."""
        build = self.studio.build
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        last = self.headers.get("Last-Event-ID", "")
        last = int(last) if last.isascii() and last.isdigit() else 0
        text = f'data: {json.dumps({"type": "hello", "now": time.time(), "state": build.state})}\n\n'
        while True:
            for event in build.after(last):
                last = event["id"]
                text += f"id: {last}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            self.wfile.write((text or ": still here\n\n").encode())
            text = ""
            time.sleep(0.1)  # Collects lines that come right after each other
            with build.changed:
                build.changed.wait_for(lambda: bool(build.after(last)), timeout=15)

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", self.policy)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def log_message(self, *_args) -> None:
        pass  # The terminal stays quiet


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address) -> None:
        pass  # A browser that closes a connection isn't worth a message


def make_server(project: Path, host: str = "127.0.0.1", port: int = 8080, command: list[str] | None = None) -> Server:
    studio = Studio(project, command or [sys.executable, str(BUILDER / "pi-image")])
    server = Server((host, port), type("StudioHandler", (Handler,), {"studio": studio}))
    server.studio = studio
    return server


def serve(project: Path, host: str = "0.0.0.0", port: int = 8080) -> None:
    """Runs until Ctrl+C or "docker compose down". In the container it has to listen on all
    addresses. compose.yaml makes sure that only this computer can reach it."""
    server = make_server(project, host, port)

    def leave(*_args) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, leave)
    print(f"\n  Pi Image Studio is ready. Open this in your browser:\n\n    http://localhost:{port}\n\n  Press Ctrl+C here to close it.\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Closing Studio.", flush=True)
    finally:
        server.studio.kernel.close()
        server.studio.build.close()
