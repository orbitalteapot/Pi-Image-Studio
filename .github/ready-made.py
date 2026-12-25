"""Helps .github/workflows/ready-made.yml:

    settings <starting point>              the settings for "docker compose run"
    release <folder> <owner/name> <tag>    writes what goes with the images: SHA256SUMS, a list for Raspberry Pi Imager and the text

The folder has a <starting point>.json for every image, with what pi-gen wrote about it.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "builder"))
from piimage.apps import PRESETS  # noqa: E402

LIST = "pi-image-studio.rpi-imager-manifest"  # Raspberry Pi Imager opens a file with this ending
# In the images for everyone, "your settings" aren't in it
ABOUT = {key: preset.description for key, preset in PRESETS.items()} | {"basic": "Raspberry Pi OS Lite with a boot animation, nothing extra"}
# Pictures that are in Raspberry Pi Imager itself
ICONS = {"smarthome": "cat_home_automation", "media": "cat_media_players"}
# The names that Raspberry Pi's own list uses. A Zero 2 W has the processor of a Pi 3.
DEVICES = {"Raspberry Pi 5": ("Also Pi 500", "pi5-64bit"), "Raspberry Pi 4": ("Also Pi 400", "pi4-64bit"),
           "Raspberry Pi Zero 2 W": ("", "pi3-64bit"), "Raspberry Pi 3": ("", "pi3-64bit")}
TEXT = """\
Ready-made images for a Raspberry Pi 3, 4, 5 or Zero 2 W. They are Raspberry Pi OS Lite with extras, made with [Pi Image Studio](https://github.com/{repository}). Nobody's password is in them: you choose your own.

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


def imager_list(images: dict[str, dict], address: str, website: str) -> dict:
    """As in doc/json-schema of https://github.com/raspberrypi/rpi-imager. init_format "none" means that Imager doesn't offer to customise it."""
    return {
        "imager": {"devices": [{"name": name, "description": text, "tags": [tag], "matching_type": "exclusive", "architecture": "armv8"}
                               for name, (text, tag) in DEVICES.items()]},
        "os_list": [{
            "name": PRESETS[key].label,
            "description": f"{ABOUT[key]}. Fill in pi-setup.txt on the card before you start the Pi",
            "icon": f"icons/{ICONS.get(key, 'cat_raspberry_pi_os')}.png",
            "url": f"{address}/{image['image_filename']}",
            **{name: image[name] for name in ("extract_size", "extract_sha256", "image_download_size", "image_download_sha256", "release_date")},
            "website": website, "init_format": "none", "architecture": "armv8", "devices": sorted({tag for _, tag in DEVICES.values()}),
        } for key, image in images.items()],
    }


def write_release(folder: Path, repository: str, tag: str) -> None:
    images = {key: json.loads(path.read_text()) for key in PRESETS if (path := folder / f"{key}.json").exists()}
    website = f"https://github.com/{repository}"
    (folder / "SHA256SUMS").write_text("".join(f"{image['image_download_sha256']}  {image['image_filename']}\n" for image in images.values()))
    (folder / LIST).write_text(json.dumps(imager_list(images, f"{website}/releases/download/{tag}", website), indent=2) + "\n")
    table = ["| | What it is | File |", "|---|---|---|"]
    table += [f"| **{PRESETS[key].label}** | {ABOUT[key]} | {image['image_filename']}, {round(image['image_download_size'] / 1e6)} MB |" for key, image in images.items()]
    (folder / "notes.md").write_text(TEXT.format(repository=repository, list=LIST, images="\n".join(table)))


if __name__ == "__main__":
    command, *arguments = sys.argv[1:]
    if command == "settings":
        print("\n".join(f"-e{name}={value}" for name, value in settings(*arguments).items()))
    else:
        write_release(Path(arguments[0]), *arguments[1:])
