"""Turns the settings and the customize/ folder into the files that go into the image.

pi-gen runs shell scripts, so everything difficult (escaping, pictures, passwords)
is done here, and stage-custom only has to copy the result.
"""

import re
import shlex
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageOps

from . import own_wifi
from .apps import APPS
from .first_start import OURS, form
from .rules import network_file, wifi_name, wifi_password
from .settings import PACKAGE, SETTINGS, Values, chosen_apps, is_used, split_lines, split_list
from .splash import Splash, find_file, kiosk_still, wallpaper
from .themes import THEMES

BUILDER = Path(__file__).resolve().parent.parent
PICTURES = (".jpg", ".jpeg", ".png", ".webp")
COMPOSE_FILES = ("compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml")

# Extra packages for a setting: (is it on?, packages)
FEATURES = (
    (lambda v: v["SPLASH"] in THEMES, "plymouth plymouth-label"),
    (lambda v: v["KIOSK_URL"], "cage chromium wlr-randr curl fonts-liberation fonts-noto-color-emoji fonts-droid-fallback fonts-noto-core polkitd"),
    (lambda v: v["FIREWALL"] == "1", "ufw"),
    (lambda v: v["FAIL2BAN"] == "1", "fail2ban python3-systemd"),
    (lambda v: v["AUTO_UPDATES"] == "1", "unattended-upgrades"),
    (lambda v: v["REDUCE_WRITES"] == "1", "systemd-zram-generator"),
)


class ProjectError(Exception):
    """Something the user can fix in the customize folder. Shown as it is."""


def effective(values: Values) -> Values:
    """The settings as the image gets them: those that don't apply are back to their default."""
    return {name: values[name] if is_used(setting, values) else setting.default for name, setting in SETTINGS.items()}


# ---- What is in customize/ ----


def read_text(path: Path) -> bytes:
    """As Linux wants it. Windows has other line endings, and PowerShell writes UTF-16."""
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        data = data.decode("utf-16", "replace").encode()
    return data.removeprefix(b"\xef\xbb\xbf").replace(b"\r", b"")


def package_list(path: Path) -> list[str]:
    """The names in packages.txt, checked because they end up in a command."""
    if not path.is_file():
        return []
    text = read_text(path).decode("utf-8", "replace")
    names = " ".join(line.split("#")[0] for line in text.splitlines()).split()
    for name in names:
        if not re.fullmatch(PACKAGE, name):
            raise ProjectError(f'"{name}" in customize/packages.txt isn\'t a package name. Write one name per line, '
                               "in small letters, such as python3-pip. You can search on https://packages.debian.org")
    return names


def own_packages(values: Values, project: Path) -> dict[str, str]:
    """The packages that the user asks for, and where they are written."""
    label = SETTINGS["EXTRA_PACKAGES"].label
    return dict.fromkeys(package_list(project / "customize/packages.txt"), "customize/packages.txt") | dict.fromkeys(split_list(values["EXTRA_PACKAGES"]), f"{label} (EXTRA_PACKAGES)")


def script(path: Path) -> bytes | None:
    """A script from customize/, if there is anything but comments in it."""
    if not path.is_file():
        return None
    text = read_text(path)
    return text if any(line.strip() and not line.strip().startswith(b"#") for line in text.splitlines()) else None


def compose_file(folder: Path) -> Path | None:
    return next((folder / name for name in COMPOSE_FILES if (folder / name).is_file()), None)


def own_apps(project: Path) -> list[Path]:
    """The Docker apps in customize/apps/<name>/"""
    folder = project / "customize/apps"
    apps = [path for path in sorted(folder.iterdir()) if path.is_dir() and not path.name.startswith(".")] if folder.is_dir() else []
    for app in apps:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", app.name):
            raise ProjectError(f'The folder customize/apps/{app.name} needs a simpler name: only letters, numbers, - and _.')
        if not compose_file(app):
            raise ProjectError(f"The folder customize/apps/{app.name} needs a file called compose.yaml, which tells Docker what to run.")
    return apps


def all_apps(values: Values, project: Path) -> list[str]:
    """The chosen apps, with Docker when one of them or customize/apps needs it."""
    apps = chosen_apps(values)
    return ["docker", *apps] if own_apps(project) and "docker" not in apps else apps


def own_wallpaper(project: Path) -> Path:
    if path := find_file(project / "customize", "wallpaper", PICTURES):
        return path
    raise ProjectError("You chose your own desktop background, but there is no picture called customize/wallpaper.jpg or customize/wallpaper.png.")


def shared_files(project: Path) -> list[str]:
    """What goes from customize/ into an image for other people, and could have a password in it."""
    files = project / "customize/files"
    found = ["customize/files"] if any(path.is_file() and path.name not in (".gitkeep", ".DS_Store") for path in files.rglob("*")) else []
    found += ["customize/apps"] if own_apps(project) else []
    return found + [f"customize/{name}" for name in ("setup.sh", "first-boot.sh") if script(project / "customize" / name)]


def make_splash(values: Values, project: Path) -> Splash | None:
    return Splash.from_settings(values, project / "customize/splash") if values["SPLASH"] in THEMES else None


def check_project(values: Values, project: Path) -> list[str]:
    """Finds mistakes in customize/ before the long build starts. Raises ProjectError or SplashError,
    and returns what may be a mistake."""
    values = effective(values)
    package_list(project / "customize/packages.txt")
    own_apps(project)
    make_splash(values, project)
    if values["WALLPAPER"] == "custom":
        own_wallpaper(project)
    homes = project / "customize/files/home"
    notes = [f"customize/files/home/{path.name} isn't your home folder, because your username is {values['FIRST_USER_NAME']}."
            for path in (sorted(homes.iterdir()) if homes.is_dir() else []) if path.is_dir() and path.name != values["FIRST_USER_NAME"]]
    if values["KERNEL"] == "custom":
        from .kernel import check_files  # Not above, because it needs this module
        notes += check_files(project)
    if values["SHARE_IMAGE"] == "1" and (own := shared_files(project)):
        notes.append(f"Everyone who gets this image also gets what is in {', '.join(own)}. Make sure that there are no passwords or keys in it.")
    return notes


# ---- Files for the image ----


def write(path: Path, content: str | bytes, mode: int = 0o644) -> None:
    make_folders(path.parent)
    path.touch(mode=0o600)
    path.write_bytes(content.encode() if isinstance(content, str) else content)
    path.chmod(mode)


def make_folders(folder: Path) -> None:
    for path in reversed((folder, *folder.parents)):
        if not path.exists():
            path.mkdir()
            path.chmod(0o755)


def network_profiles(values: Values) -> dict[str, str]:
    """File name -> NetworkManager profile."""
    automatic = {"method": "auto"}
    fixed = automatic
    if values["STATIC_IP"]:
        gateway = values["STATIC_GATEWAY"].strip()
        servers = split_list(values["STATIC_DNS"]) or [gateway]
        fixed = {"method": "manual", "address1": f"{values['STATIC_IP']},{gateway}", "dns": "".join(f"{server};" for server in servers)}
    on_wifi = values["STATIC_DEVICE"] == "wifi"

    profiles = {}
    if values["WPA_ESSID"]:
        wifi = {"mode": "infrastructure", "ssid": wifi_name(values["WPA_ESSID"])}
        if values["WPA_HIDDEN"] == "1":
            wifi["hidden"] = "true"
        security = [("wifi-security", wifi_password(values["WPA_PASSWORD"]))] if values["WPA_PASSWORD"] else []
        profiles["wifi"] = network_file("wifi", ("wifi", wifi), *security, ("ipv4", fixed if on_wifi else automatic), ("ipv6", automatic))
    if values["STATIC_IP"] and not on_wifi:
        profiles["ethernet"] = network_file("ethernet", ("ipv4", fixed), ("ipv6", automatic))
    if values["HOTSPOT_NAME"]:
        profiles["hotspot"] = network_file(
            "hotspot",
            ("wifi", {"mode": "ap", "band": "bg", "ssid": wifi_name(values["HOTSPOT_NAME"])}),
            ("wifi-security", {**wifi_password(values["HOTSPOT_PASSWORD"]), "proto": "rsn", "pairwise": "ccmp", "group": "ccmp"}),
            ("ipv4", {"method": "shared", "address1": "10.42.0.1/24"}),
            ("ipv6", {"method": "disabled"}))
    return profiles


def kiosk_settings(values: Values) -> str:
    """Read by systemd, which removes these backslashes again."""
    url = re.sub(r'([\\"$`])', r"\\\1", values["KIOSK_URL"])
    yes_no = {"1": "yes", "0": "no"}
    return f"""\
# Kiosk settings. After a change: sudo systemctl restart pi-kiosk
KIOSK_URL="{url}"
# 0, 90, 180 or 270
KIOSK_ROTATE={values["SCREEN_ROTATION"]}
# 1 = normal size, 1.5 = 50% larger
KIOSK_ZOOM={values["KIOSK_ZOOM"]}
# Show the mouse pointer: yes or no
KIOSK_CURSOR={yes_no[values["KIOSK_CURSOR"]]}
# Ask web pages for their dark design: yes or no
KIOSK_DARK={yes_no[values["KIOSK_DARK"]]}
# Extra options for the browser
KIOSK_FLAGS=
"""


def copy_app(source: Path, target: Path) -> None:
    """Copies a compose folder. Windows can't store file modes, so only "executable" is kept."""
    compose = compose_file(source)
    for path in sorted(source.rglob("*")):
        place = target / ("compose.yaml" if path == compose else path.relative_to(source))
        if path.is_symlink():
            make_folders(place.parent)
            place.unlink(missing_ok=True)
            place.symlink_to(path.readlink())
        elif path.is_dir():
            make_folders(place)
        elif path.is_file():
            write(place, path.read_bytes(), 0o755 if path.stat().st_mode & 0o100 else 0o644)


def write_wallpaper(values: Values, project: Path, path: Path) -> None:
    if values["WALLPAPER"] == "match":
        picture = wallpaper(values["SPLASH_COLOR"], values["SPLASH_BACKGROUND"])
    else:
        source = own_wallpaper(project)
        try:
            with Image.open(source) as original:
                picture = ImageOps.exif_transpose(original).convert("RGB")
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            raise ProjectError(f"Couldn't read the picture customize/{source.name}: {error}") from error
        picture.thumbnail((3840, 2160))
    make_folders(path.parent)
    picture.save(path, "JPEG", quality=92)
    path.chmod(0o644)


def write_rootfs(values: Values, project: Path, apps: list[str], root: Path) -> None:
    for name, profile in network_profiles(values).items():
        write(root / f"etc/NetworkManager/system-connections/{name}.nmconnection", profile, 0o600)

    splash = make_splash(values, project)
    if splash:
        from .plymouth import write_theme
        folder = root / "usr/share/plymouth/themes/pi-image"
        make_folders(folder)
        write_theme(splash, folder, upside_down=values["SCREEN_ROTATION"] == "180")

    if values["WALLPAPER"] in ("match", "custom") and values["IMAGE_TYPE"] != "lite":
        write_wallpaper(values, project, root / "usr/share/pi-image/wallpaper")

    if values["WELCOME"] == "1":
        from .banner import banner
        name = "Hello" if values["SHARE_IMAGE"] == "1" else values["TARGET_HOSTNAME"]  # Other people can change the name
        text = banner(values["WELCOME_TEXT"] or name, values["SPLASH_COLOR"])
        write(root / "usr/local/share/pi-image/banner", text.rstrip("\n") + "\n")

    if values["KIOSK_URL"]:
        write(root / "etc/default/pi-kiosk", kiosk_settings(values))
        if splash:
            picture = root / "usr/local/share/pi-kiosk/splash.png"
            make_folders(picture.parent)
            turned = values["SCREEN_ROTATION"] in ("90", "270")
            kiosk_still(splash, *((1080, 1920) if turned else (1920, 1080))).save(picture)
            picture.chmod(0o644)

    for key in apps:
        if APPS[key].container:
            copy_app(BUILDER / "apps" / key, root / "opt/compose" / key)
    for app in own_apps(project):
        copy_app(app, root / "opt/compose" / app.name)


def write_programs(root: Path, *names: str) -> None:
    """Copies what runs on the Pi itself."""
    for name in ("__init__.py", "first_start.py", "rules.py", *names):
        write(root / OURS / "piimage" / name, (BUILDER / "piimage" / name).read_bytes())


def has_wifi_file(values: Values) -> bool:
    """If the Wi-Fi can be corrected with a file on the card. An image for other people has pi-setup.txt for that."""
    return values["SHARE_IMAGE"] != "1" and values["DISABLE_WIFI"] != "1" and not values["HOTSPOT_NAME"]


def write_wifi_file(values: Values, root: Path) -> None:
    write_programs(root, "own_wifi.py")
    for path in (own_wifi.FORM, own_wifi.EMPTY):
        write(root / path, own_wifi.form(values))


def write_first_start(values: Values, apps: list[str], shell: str, root: Path) -> None:
    """What sets up an image for other people on the Pi, with their own pi-setup.txt."""
    folder = root / OURS
    write_programs(root)
    for key in apps:
        if (source := BUILDER / f"apps/{key}.password.sh").exists():
            write(folder / "apps" / source.name, read_text(source))
    write(folder / "settings", re.sub("(?m)^APT_PROXY=.*\n", "", shell))  # An address in your own network
    write(root / "boot/firmware/pi-setup.txt", form(values))


def password_hash(password: str) -> str:
    result = subprocess.run(["openssl", "passwd", "-6", "-stdin"], input=password.encode(), capture_output=True, check=True)
    return result.stdout.decode().strip()


def prepare(values: Values, project: Path, out: Path) -> None:
    """Writes everything stage-custom needs to a new folder that only root can read."""
    values = effective(values)
    customize = project / "customize"
    apps = all_apps(values, project)

    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(mode=0o700, parents=True)
    (out / "rootfs").mkdir()
    (out / "rootfs").chmod(0o755)

    # KERNEL also means something to Raspberry Pi's own scripts: they would leave every new kernel out of the boot folder
    shell = {name: value for name, value in values.items() if SETTINGS[name].kind != "secret" and name != "KERNEL"}
    shell |= {
        "HAS_DESKTOP": "0" if values["IMAGE_TYPE"] == "lite" else "1",
        "HAS_SPLASH": "1" if values["SPLASH"] in THEMES else "0",
        "CHOSEN_APPS": " ".join(apps),
        "OPEN_PORTS": " ".join(dict.fromkeys(port for key in apps for port in APPS[key].ports)),
    }
    settings = "".join(f"{name}={shlex.quote(value)}\n" for name, value in shell.items())
    write(out / "settings", settings)

    share = values["SHARE_IMAGE"] == "1"
    write(out / "password.hash", ("!" if share else password_hash(values["FIRST_USER_PASS"])) + "\n", 0o600)  # ! = nobody can log in
    if not share and any(APPS[key].password for key in apps):
        write(out / "password", values["FIRST_USER_PASS"] + "\n", 0o600)
    if values["CONNECT_KEY"]:
        write(out / "connect.key", values["CONNECT_KEY"], 0o600)

    lean = [name for is_on, names in FEATURES if is_on(values) for name in names.split()]
    lean += [name for key in apps if not APPS[key].recommends for name in APPS[key].packages]
    full = [name for key in apps if APPS[key].recommends for name in APPS[key].packages]
    full += own_packages(values, project)
    write(out / "packages-lean", " ".join(dict.fromkeys(lean)) + "\n")
    write(out / "packages-full", " ".join(dict.fromkeys(full)) + "\n")

    if lines := split_lines(values["EXTRA_CONFIG"]):
        # The first [all] ends what is only for one model, the last one does that for what comes later
        write(out / "config-lines", "\n".join(["", "[all]", "# Your own lines", *lines, "[all]", ""]))
    for name in ("setup.sh", "first-boot.sh"):
        if content := script(customize / name):
            write(out / name, content)

    write_rootfs(values, project, apps, out / "rootfs")
    if share:
        write_first_start(values, apps, settings, out / "rootfs")
    elif has_wifi_file(values):
        write_wifi_file(values, out / "rootfs")
