"""Helps .github/workflows/ready-made.yml:

    new <owner/name>                       "true" if Raspberry Pi has a newer system than our newest images
    settings <starting point>              the settings for "docker compose run"
    release <folder> <owner/name> <tag>    writes what goes with the images: SHA256SUMS, a list for Raspberry Pi Imager and the text

The folder has a <starting point>.json for every image, with what pi-gen wrote about it.
"""

import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "builder"))
from piimage.apps import PRESETS  # noqa: E402

LIST = "pi-image-studio.rpi-imager-manifest"  # Raspberry Pi Imager opens a file with this ending
# In the images for everyone, "your settings" aren't in it
ABOUT = {key: preset.description for key, preset in PRESETS.items()} | {"basic": "Raspberry Pi OS Lite with a boot animation, nothing extra"}
# Pictures that are in Raspberry Pi Imager itself
ICONS = {"smarthome": "cat_home_automation", "media": "cat_media_players"}
PIGEN = "https://github.com/RPi-Distro/pi-gen"
# What Raspberry Pi Imager shows, with every model there is
OFFICIAL = "https://downloads.raspberrypi.com/os_list_imagingutility_v4.json"
# If that can't be read. A Zero 2 W has the processor of a Pi 3.
DEVICES = {"Raspberry Pi 5": ("Also Pi 500", "pi5-64bit"), "Raspberry Pi 4": ("Also Pi 400", "pi4-64bit"),
           "Raspberry Pi 3": ("", "pi3-64bit"), "Raspberry Pi Zero 2 W": ("", "pi3-64bit")}
# The first line only shows when you edit the release. GitHub doesn't remember this choice in a draft
TEXT = """\
<!-- Before you publish: turn off "Set as the latest release". The download links of the app need that name. -->
Ready-made images for {models}. They are Raspberry Pi OS Lite with extras, made with [Pi Image Studio](https://github.com/{repository}). Nobody's password is in them: you choose your own.

{images}

## Put one on your Pi

1. Download an image below. You don't have to unpack it.
2. Open [Raspberry Pi Imager](https://www.raspberrypi.com/software/) and choose your Pi. Choose **Use custom**, pick the file, and write it to your SD card. If Imager asks to customise it, choose no.
3. Take the card out of your computer and put it back in. Open the drive called **bootfs**. If Windows asks to format a drive, choose **Cancel**.
4. Open the file **pi-setup.txt** in it. Fill in a password and your Wi-Fi, and save the file:

   ```
   password = correct horse battery staple

   wifi name = My home
   wifi password = the password of your Wi-Fi

   country = GB
   ```
5. Put the card in your Pi and turn it on. The first start takes a few minutes.
6. Log in with the username **pi** and your password. From another computer: `ssh pi@raspberrypi.local`

If something in pi-setup.txt isn't right, the screen says what. It's also in the file pi-setup-problem.txt on the card.

## The other files

- **SHA256SUMS** lets you check that a download is complete: `sha256sum --check --ignore-missing SHA256SUMS`
- **{list}** shows these images in Raspberry Pi Imager 2, which then also downloads them for you. Open the file with Imager.

These images are not made by Raspberry Pi. The source code of the programs in them is in the package archives of [Raspberry Pi](https://archive.raspberrypi.com/debian/) and [Debian](https://snapshot.debian.org).
"""


def settings(key: str) -> dict[str, str]:
    preset = PRESETS[key]
    return preset.values | {"SHARE_IMAGE": "1", "FIRST_USER_NAME": "pi", "ARCH": "arm64", "IMG_NAME": preset.label.lower().replace(" ", "-")}


def is_new(refs: str, releases: list[dict]) -> bool:
    """If Raspberry Pi made an image with a newer pi-gen after our newest images. refs is what "git ls-remote" says.
    pi-gen gets a tag for every image, such as 2026-12-24-raspios-trixie-arm64, also when nothing changed."""
    ours = [release for release in releases if release["tag_name"].startswith("images-")]
    dates = [match[1] for release in ours if (match := re.match(r"images-(\d{4}-\d\d-\d\d)", release["tag_name"]))]
    if not dates or any(release["draft"] for release in ours):
        return False  # One that waits is enough. And the first time, a person decides
    names = dict(reversed(line.split()) for line in refs.splitlines())
    tags = {}  # Only of the newest system: the older ones have a branch with their name
    for name, commit in names.items():
        match = re.fullmatch(r"refs/tags/(\d{4}-\d\d-\d\d)-raspios-([a-z]+)-arm64", name)
        if match and f"refs/heads/{match[2]}-arm64" not in names:
            tags[match[1]] = names.get(f"{name}^{{}}", commit)
    return bool(tags) and min(date for date, commit in tags.items() if commit == tags[max(tags)]) > max(dates)


def ask_if_new(repository: str) -> bool:
    refs = subprocess.run(["git", "ls-remote", "--exit-code", PIGEN], check=True, capture_output=True, text=True).stdout
    releases = subprocess.run(["gh", "api", "--paginate", f"repos/{repository}/releases", "--jq", ".[] | {tag_name, draft}"],
                              check=True, capture_output=True, text=True).stdout
    return is_new(refs, [json.loads(line) for line in releases.splitlines()])


def read_devices(official: dict) -> dict[str, tuple[str, str]]:
    """Every model that Raspberry Pi's own 64-bit system works on, also those that are newer than this file"""
    system = next(item for item in official["os_list"] if re.fullmatch(r"Raspberry Pi OS.*64-bit\)", item["name"]) and "Legacy" not in item["name"])
    return {device["name"]: (device["description"], tag) for device in official["imager"]["devices"] for tag in device["tags"] if tag in system["devices"]}


def devices() -> dict[str, tuple[str, str]]:
    try:
        with urllib.request.urlopen(OFFICIAL, timeout=60) as answer:
            return read_devices(json.load(answer)) or DEVICES
    except (OSError, ValueError, LookupError, TypeError, StopIteration) as problem:
        print(f"::warning::Couldn't read the list of models, so a new Pi may be missing: {problem!r}")
        return DEVICES


def models(names: list[str]) -> str:
    """As in a sentence: a Raspberry Pi 5, 4, 3 or Zero 2 W"""
    *most, last = [name.removeprefix("Raspberry Pi ") for name in names]
    return f"a Raspberry Pi {', '.join(most)} or {last}"


def imager_list(images: dict[str, dict], address: str, website: str, devices: dict[str, tuple[str, str]]) -> dict:
    """As in doc/json-schema of https://github.com/raspberrypi/rpi-imager. init_format "none" means that Imager doesn't offer to customise it."""
    return {
        "imager": {"devices": [{"name": name, "description": text, "tags": [tag], "matching_type": "exclusive", "architecture": "armv8"}
                               for name, (text, tag) in devices.items()]},
        "os_list": [{
            "name": PRESETS[key].label,
            "description": f"{ABOUT[key]}. Fill in pi-setup.txt on the card before you start the Pi",
            "icon": f"icons/{ICONS.get(key, 'cat_raspberry_pi_os')}.png",
            "url": f"{address}/{image['image_filename']}",
            **{name: image[name] for name in ("extract_size", "extract_sha256", "image_download_size", "image_download_sha256", "release_date")},
            "website": website, "init_format": "none", "architecture": "armv8", "devices": sorted({tag for _, tag in devices.values()}),
        } for key, image in images.items()],
    }


def write_release(folder: Path, repository: str, tag: str) -> None:
    images = {key: json.loads(path.read_text()) for key in PRESETS if (path := folder / f"{key}.json").exists()}
    website = f"https://github.com/{repository}"
    known = devices()
    (folder / "SHA256SUMS").write_text("".join(f"{image['image_download_sha256']}  {image['image_filename']}\n" for image in images.values()))
    (folder / LIST).write_text(json.dumps(imager_list(images, f"{website}/releases/download/{tag}", website, known), indent=2) + "\n")
    table = ["| | What it is | File |", "|---|---|---|"]
    table += [f"| **{PRESETS[key].label}** | {ABOUT[key]} | {image['image_filename']}, {round(image['image_download_size'] / 1e6)} MB |" for key, image in images.items()]
    (folder / "notes.md").write_text(TEXT.format(models=models(list(known)), repository=repository, list=LIST, images="\n".join(table)))


if __name__ == "__main__":
    command, *arguments = sys.argv[1:]
    if command == "new":
        print("true" if ask_if_new(*arguments) else "false")
    elif command == "settings":
        print("\n".join(f"-e{name}={value}" for name, value in settings(*arguments).items()))
    else:
        write_release(Path(arguments[0]), *arguments[1:])
