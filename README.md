[![CI](https://github.com/orbitalteapot/youtube-pi-image-gen/actions/workflows/build.yml/badge.svg)](https://github.com/orbitalteapot/youtube-pi-image-gen/actions/workflows/build.yml)

# Pi Image Generator

Make your own Raspberry Pi OS image with your username, Wi-Fi, SSH key, packages and files already in it. Write it to an SD card, start the Pi and log in. No screen or keyboard needed.

Works on Windows, macOS and Linux. The only thing you need is Docker.

## Make an image

**1. Install Docker** and start it: [Docker Desktop](https://docs.docker.com/get-started/get-docker/) on Windows and macOS, or [Docker Engine](https://docs.docker.com/engine/install/) on Linux.

**2. Download this project**

```sh
git clone https://github.com/orbitalteapot/youtube-pi-image-gen.git
cd youtube-pi-image-gen
```

**3. Run it**

```sh
docker compose run --rm pi
```

The first time, it asks a few questions (username, Wi-Fi and so on), then builds the image. When it is done, your image is in the `output` folder.

**4. Write it to an SD card** with [Raspberry Pi Imager](https://www.raspberrypi.com/software/): choose your Pi, then **Use custom**, then the image. Skip the customisation step, since your settings are already in the image.

Put the card in your Pi and turn it on. After a few minutes you can log in:

```sh
ssh yourname@raspberrypi.local
```

> [!WARNING]
> `config.env` and the finished image contain your passwords. Git ignores both, but don't share them.

## Add your own packages, files and commands

Everything in the `customize` folder goes into the image:

| Put it here | What happens |
| --- | --- |
| `customize/packages.txt` | These packages are installed, one per line |
| `customize/files/` | Copied to the same place on the Pi: `customize/files/etc/motd` becomes `/etc/motd` |
| `customize/setup.sh` | Runs inside the image at the end, as root |

Then run `docker compose run --rm pi` again. The base system from your last build is reused for a week, so this is much quicker than the first time.

## Change your settings

| Command | What it does |
| --- | --- |
| `docker compose run --rm pi` | Build the image |
| `docker compose run --rm pi setup` | Answer the questions again |
| `docker compose run --rm pi check` | Check your settings without building |

You can also edit `config.env` yourself. [config.example.env](config.example.env) explains every setting, including a few that the questions leave out.

Environment variables with the same names win over `config.env`. This is useful in CI: `docker compose run --rm -e FIRST_USER_PASS pi`.

## If something goes wrong

**The build failed.** The last lines on the screen usually say why, and `output/build.log` has everything. Download errors are often temporary, so try again first.

**You want to see everything while it builds.** Run `docker compose run --rm -e VERBOSE=1 pi`.

**You want to start from scratch, or free up disk space.** `docker compose down --volumes` deletes the saved base system. Your settings and images are kept.

**"This computer can't run Raspberry Pi programs yet"** on Linux: run `sudo modprobe binfmt_misc`.

**You can't reach `raspberrypi.local`.** Wait a few minutes after the first start. If it still doesn't work, find the Pi's IP address in your router and use that instead.

## Coming from the video or an older version?

The project used to be configured in `docker-compose.yml` or `debian/env.list`. Now you only need the command above. If you have an old `env.list`, you can copy it to `config.env`: the names are the same, and settings that are no longer used are ignored.

What else is different:

- Images are Raspberry Pi OS 13 "Trixie" instead of 10 "Buster", which no longer gets updates.
- 64-bit is the default. Choose 32-bit for a Pi 1, 2, Zero or Zero W.
- You get one image, the type you chose, instead of one for each type.

## How it works

The container runs [pi-gen](https://github.com/RPi-Distro/pi-gen), the tool Raspberry Pi uses to make the official images, and adds a last step ([builder/stage-custom](builder/stage-custom)) with your settings. The container is privileged because building a disk image means mounting one.

The pi-gen version is pinned in the [Dockerfile](Dockerfile). Run the tests with `tests/run.sh`.
