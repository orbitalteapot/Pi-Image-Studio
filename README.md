[![CI](https://github.com/orbitalteapot/youtube-pi-image-gen/actions/workflows/build.yml/badge.svg)](https://github.com/orbitalteapot/youtube-pi-image-gen/actions/workflows/build.yml)

# Pi Image Generator

Make your own Raspberry Pi OS: with your login, Wi-Fi, apps, look and boot animation already in it. Write it to an SD card, turn the Pi on, and it's ready. No screen or keyboard needed.

![Pi Image Studio, with the boot animations on the left and a live preview on the right](docs/studio.webp)

Works on Windows, macOS and Linux. The only thing you need is Docker.

## Make an image

**1. Install Docker** and start it: [Docker Desktop](https://docs.docker.com/get-started/get-docker/) on Windows and macOS, or [Docker Engine](https://docs.docker.com/engine/install/) on Linux. You need about 12 GB of free disk space, 35 GB for an image with a desktop, or 60 GB for "Desktop + apps".

**2. Download this project**: [get the ZIP file](https://github.com/orbitalteapot/youtube-pi-image-gen/archive/refs/heads/main.zip) and unpack it, or use `git clone https://github.com/orbitalteapot/youtube-pi-image-gen.git`. Then open a terminal in the folder that has `compose.yaml` in it, and type:

```sh
docker compose up
```

**3. Open <http://localhost:8080>**, choose what you want, and press **Build image**. The first build usually takes 30 to 60 minutes, or one to two hours with a desktop. After that it's much quicker, because the base system is reused for a week.

**4. Write it to an SD card.** When the build is done, Studio shows what to do. The image is in the `output` folder, with the same guide in `START-HERE.html`.

> [!WARNING]
> The image and `config.env` contain your passwords. Git ignores both, but don't share them.

Prefer the terminal? `docker compose run --rm pi` asks a few questions and builds the image, without a browser.

## What you can choose

- **A starting point**: home server, smart home, kiosk, media centre, maker, coding or retro games. You can change everything afterwards.
- **28 apps**, such as Docker, Home Assistant, Pi-hole, Jellyfin, Kodi, Node-RED, a shared folder and VS Code. They are set up and ready when the Pi starts.
- **A boot animation** in your own colours, with your own text or logo. The preview shows what you get.
- **A kiosk** that shows one web page on the whole screen, from power-on.
- **The look**: desktop background, dark mode, a dock, and a dashboard that greets you when you log in.
- **Network**: Wi-Fi, a fixed IP address, or a hotspot made by the Pi itself.
- **Hardware**: I2C, SPI, serial port, fan, a turned screen and more.
- **Security**: automatic updates, a firewall, SSH keys and blocking of repeated wrong passwords.

![The fifteen boot animations, moving](docs/animations.webp)

You can also use your own animated GIF.

## Add your own packages, files and commands

Everything in the `customize` folder goes into the image:

| Put it here | What happens |
| --- | --- |
| `customize/packages.txt` | These packages are installed, one per line |
| `customize/files/` | Copied to the same place on the Pi: `customize/files/etc/motd` becomes `/etc/motd` |
| `customize/apps/` | Your own Docker apps: one folder for each, with a `compose.yaml` in it |
| `customize/setup.sh` | Runs inside the image while it is built, as root |
| `customize/first-boot.sh` | Runs once on the Pi, the first time it has internet |
| `customize/splash/` | Your own `logo.png`, or `animation.gif` for the animation "Your own" (`SPLASH="custom"`) |
| `customize/wallpaper.jpg` | Your own desktop background, if you choose "Your own" there too (`WALLPAPER="custom"`) |

## In the terminal

| Command | What it does |
| --- | --- |
| `docker compose run --rm pi` | Build the image. Asks a few questions the first time |
| `docker compose run --rm pi setup` | Answer the questions again |
| `docker compose run --rm pi check` | Check your settings without building |
| `docker compose run --rm pi preview` | Save the boot animation as `output/boot-preview.webp` |

Your settings are in `config.env`, which you can also edit yourself. [config.example.env](config.example.env) explains all of them. Environment variables with the same names win over the file, which is useful in CI: `docker compose run --rm -e FIRST_USER_PASS pi`.

## If something goes wrong

### While building

- **The build failed.** The message says why, and `output/build.log` has everything. Download errors are often temporary, so try again first: it continues after the last finished step.
- **You want to start from scratch, or free up disk space.** `docker compose down --volumes` deletes the saved base system. Your settings and images are kept.
- **"Permission denied" on Linux.** Put `sudo` in front: `sudo docker compose up`.
- **"This computer can't run Raspberry Pi programs yet"** on Linux: run `sudo modprobe binfmt_misc`.
- **Port 8080 is used by another program.** Change the first 8080 in [compose.yaml](compose.yaml), and open that address instead.

### On the Pi

- **You can't reach `<name>.local`.** The first start takes a few minutes. If it still doesn't work, find the Pi's IP address in your router and use that instead.
- **The animation never ends.** Press Esc to see the messages behind it. To always see them, choose **Text** as the boot screen.
- **The kiosk doesn't show your page.** Log in with SSH and run `journalctl -t pi-kiosk`. You can change the address in `/etc/default/pi-kiosk`. If the page has its own certificate, such as Cockpit or a NAS, set `KIOSK_FLAGS=--ignore-certificate-errors` there. Then run `sudo systemctl restart pi-kiosk`.
- **The firewall blocks something you added yourself.** Open its port in `customize/first-boot.sh`, for example `ufw allow 8080/tcp`. Docker apps don't need this: Docker opens their ports itself.

## Coming from the video or an older version?

The project used to be configured in `docker-compose.yml` or `debian/env.list`. Now `docker compose up` is all you need. If you have an old `env.list`, copy it to `config.env`: the names are the same, and settings that are no longer used are ignored.

What else is different:

- Images are Raspberry Pi OS 13 "Trixie" instead of 10 "Buster", which no longer gets updates.
- 64-bit is the default. Choose 32-bit for a Pi 1, 2, Zero or Zero W.
- You get one image, the type you chose, instead of one for each type.

## How it works

The container runs [pi-gen](https://github.com/RPi-Distro/pi-gen), the tool Raspberry Pi uses to make the official images, and adds a last step ([builder/stage-custom](builder/stage-custom)) with your choices. It is privileged because building a disk image means mounting one. Studio only listens on your own computer.

| Where | What |
| --- | --- |
| [builder/piimage/settings.py](builder/piimage/settings.py) | Every setting. Studio, the terminal and the checks all use this list |
| [builder/piimage/apps.py](builder/piimage/apps.py), [builder/apps](builder/apps) | The apps and the starting points |
| [builder/piimage/themes.py](builder/piimage/themes.py) | The boot animations |
| [builder/studio](builder/studio) | The web page |

Every build uses the newest pi-gen from Raspberry Pi's repository. If a new version ever breaks something, choose **Advanced → Raspberry Pi's build tool → Tested**. That is the version in the [Dockerfile](Dockerfile), and a [weekly check on GitHub](.github/workflows/update-pi-gen.yml) suggests an update when images built with a newer one work.

To run the tests: `docker compose run --rm --entrypoint python3 pi -m unittest discover -s tests`

This is a community project. It isn't made or endorsed by Raspberry Pi Ltd.
