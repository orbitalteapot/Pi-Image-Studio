# Pi Image Studio

**Make your own Raspberry Pi OS, with your login, Wi-Fi, apps and boot animation already in it.**
Write it to an SD card, turn the Pi on, and it's ready. No screen or keyboard needed.

![Pi Image Studio in the browser: choose a boot animation and see it on a screen before you build](docs/studio.png)

- **Easy**: choose everything in your browser, with a live preview. You don't need to edit any files.
- **Always up to date**: every image is built with Raspberry Pi's newest official build tool and up-to-date packages.
- **Works on Windows, macOS and Linux**: as an app, or in your browser. The only thing you need is Docker.

[The app](#the-app-no-terminal-needed) · [Make an image](#make-an-image) · [What you can choose](#what-you-can-choose) · [Move to a new image](#move-to-a-new-image) · [Updates](#keep-your-pi-up-to-date) · [Share an image](#make-an-image-for-other-people) · [Help](#if-something-goes-wrong)

## The app: no terminal needed

Download Pi Image Studio for your computer and open it:

| Your computer | Download |
| --- | --- |
| Windows | [Pi-Image-Studio-Windows.exe](https://github.com/orbitalteapot/Pi-Image-Studio/releases/latest/download/Pi-Image-Studio-Windows.exe) |
| Mac | [Pi-Image-Studio-Mac.dmg](https://github.com/orbitalteapot/Pi-Image-Studio/releases/latest/download/Pi-Image-Studio-Mac.dmg) |
| Ubuntu, Debian and similar | [Pi-Image-Studio-Linux-amd64.deb](https://github.com/orbitalteapot/Pi-Image-Studio/releases/latest/download/Pi-Image-Studio-Linux-amd64.deb) |
| Other Linux | [Pi-Image-Studio-Linux-x86_64.AppImage](https://github.com/orbitalteapot/Pi-Image-Studio/releases/latest/download/Pi-Image-Studio-Linux-x86_64.AppImage) |

What is new in each version is on the [releases page](https://github.com/orbitalteapot/Pi-Image-Studio/releases).

The app needs Docker, and helps you to get it. Docker Desktop is free for personal use. The first start takes a few minutes. The app also tells you when there is a new version of it. For that it asks GitHub once a day, and sends nothing about you. You can turn that off in the Help menu.

Your settings and images are in the folder "Pi Image Studio" in your Documents. On a Mac, or if your Documents are in OneDrive, it is in your home folder. **File > Open your project folder** takes you there.

<details>
<summary><b>Your computer warns about the app</b></summary>

The app isn't signed, because the certificates for that cost money every year. So your computer doesn't know who made it. Only go on if you downloaded it with one of the links above.

- **Windows** says "Windows protected your PC". Choose **More info**, then **Run anyway**. If Smart App Control is on, Windows can block the app completely. Then use the terminal, as described below.
- **Mac**: drag the app to Applications and open it. macOS refuses the first time. Choose **Done**, open **System Settings > Privacy & Security**, scroll down and choose **Open Anyway**.
- **Linux, AppImage**: right-click the file, open its properties and allow it to run as a program. Then open it.

</details>

**In a hurry?** The [releases page](https://github.com/orbitalteapot/Pi-Image-Studio/releases) also has ready-made images. Write one to a card, and fill in your own password and Wi-Fi in one file on it.

Would you rather not install an app? Everything also works in your browser:

## Make an image

**1. Install Docker** and start it: [Docker Desktop](https://docs.docker.com/get-started/get-docker/) on Windows and macOS, or [Docker Engine](https://docs.docker.com/engine/install/) on Linux. You need about 12 GB of free disk space, 35 GB for an image with a desktop, or 60 GB for "Desktop + apps". Your own kernel needs about 15 GB more.

**2. Download this project**: [get the ZIP file](https://github.com/orbitalteapot/Pi-Image-Studio/archive/refs/heads/main.zip) and unpack it, or use `git clone https://github.com/orbitalteapot/Pi-Image-Studio.git`. Then open a terminal in the folder that has `compose.yaml` in it, and type:

```sh
docker compose up
```

**3. Open <http://localhost:8080>**, choose what you want, and press **Build image**. The first build usually takes 30 to 60 minutes, or one to two hours with a desktop. After that it's much quicker, because the base system is reused for up to a week.

**4. Write it to an SD card.** When the build is done, Studio shows what to do. The image is in the `output` folder, with the same guide in `START-HERE.html`.

A new image never replaces an older one. A second one on the same day gets `-2` in its name. Each image has its own guide next to it, and a file that ends in `.info` with every package in it. **Images** at the top of Studio shows them all, and lets you delete the ones you don't need.

> [!WARNING]
> The image, `config.env` and the `setups` folder contain your passwords. Git ignores them, but don't share them. To make an image you can share, see [below](#make-an-image-for-other-people).

## What you can choose

### A starting point

Pick one and change anything you like afterwards.

| Starting point | What you get |
| --- | --- |
| **Clean and simple** | Raspberry Pi OS with your settings, nothing extra |
| **Home server** | Docker, a shared folder and a control panel in the browser |
| **Smart home** | Home Assistant, MQTT and Node-RED |
| **Kiosk** | One web page on the whole screen, from power-on |
| **Media centre** | Kodi on the TV, AirPlay and a folder for your films |
| **Maker** | Desktop with everything for sensors, cameras and Python |
| **Coding** | Desktop with VS Code, Git, Python, Node.js and Docker |
| **Retro games** | Desktop with RetroArch and a folder for your games |

### A boot animation

Fifteen to choose from, in your own colours and with your own text or logo. You can also use your own animated GIF.

![The fifteen boot animations with their names: Orbit, Horizon, Aurora, Constellation, Ring, Pulse, Wave, Berry, Teapot, Heartbeat, Equaliser, Warp, Code rain, Terminal and Glitch](docs/animations.gif)

### Apps

33 apps that are set up for you, such as Home Assistant, Pi-hole, Nextcloud, Immich, Jellyfin, Kodi, Tailscale, a shared folder and VS Code. Apps that run in Docker are downloaded the first time the Pi has internet.

![Choosing apps in Pi Image Studio, with the size of each one](docs/apps.png)

### Your own kernel

The kernel is the core of the system. Raspberry Pi's own is right for almost everyone. Build your own if you need something it doesn't have, such as real time for motors and live audio, another file system, a newer version of Linux, or a patch for your screen.

![All options of the kernel in Pi Image Studio, with a search and an explanation of each one](docs/kernel.png)

Go to **Kernel** in Studio and choose **Build your own**:

- **Version**: the list comes from Raspberry Pi, so new versions show up by themselves.
- **Popular changes**: switches for what many people want.
- **All kernel options**: like `make menuconfig`, but in your browser. About 7,000 options, with a search and explanations. Studio lists everything you change, and you can undo it one by one.
- **Build only the kernel**: for a Pi that already runs. Studio shows how to install it.

The first build of a kernel takes an hour or more for each kind of Pi. After that, a small change takes minutes. Only what you changed is saved, so your choices also work with the next version. If a version can't do something you chose, Studio tells you.

Your own kernel isn't part of the Pi's normal updates. For security fixes, build it again now and then. More about that, about patches and about going back is in [customize/kernel](customize/kernel/README.md).

### A newer or older Raspberry Pi OS

You always get the newest version, also when Raspberry Pi moves to a new one. The build then looks first if your apps exist for it, and tells you what is missing. If you need an older version, choose it in **Your Pi**, under **More options**. This project is tested most with the newest one. On "bookworm", the version before "trixie", the desktop keeps Raspberry Pi's own look, and a few extra programs are left out.

### And the rest

- **Look**: desktop background, dark mode, a dock, and a dashboard that greets you when you log in.
- **Network**: Wi-Fi, a fixed IP address, or a hotspot made by the Pi itself.
- **Hardware**: I2C, SPI, serial port, fan, a turned screen and more.
- **Your extras**: any other package, and lines for `config.txt`, such as `dtoverlay=imx219` for a camera. See [below](#add-your-own-packages-files-and-commands).
- **Security**: automatic updates, a firewall, SSH keys (as many as you like) and blocking of repeated wrong passwords.

<details>
<summary><b>Good to know about some of the apps</b></summary>

- **Tailscale or WireGuard?** With both you can reach your home from anywhere. Tailscale is the easy one: type `tailscale up` on the Pi and open the link. WireGuard needs no account, but you have to forward UDP port 51820 to the Pi in your router, and some internet providers make that impossible.
- **WireGuard** wants a password of at least 12 characters. If yours is shorter, repeat it until it has at least 12.
- **Immich** has no account at first, and whoever makes the first one is in charge. So make yours right away.
- **Memory**: Nextcloud needs a Pi with 2 GB, Immich and Frigate need 4 GB each. Immich also recognises people and things if the Pi has 8 GB.

</details>

## Move to a new image

Your things don't have to stay behind on the old SD card. Write the new image to **another** card and start the Pi with it. Then put the old card in a USB card reader, connect it to the Pi, and type this on the Pi:

```sh
pi-restore
```

It shows what it found and asks before it copies anything: your files, the shared folder, the data of your apps and your Wi-Fi networks. Nothing on the old card is changed. If a file is different on both, you get the old one, and the other is kept in the folder `pi-restore-kept`.

To make a backup, connect a USB drive and type `pi-backup`. Nothing on the drive is erased, and `pi-restore` can read it later. A backup has your passwords in it, so keep the drive in a safe place.

<details>
<summary><b>Make a backup every week</b></summary>

Type `sudo crontab -e` and add this line, with the folder where your drive is:

```
0 3 * * 0 /usr/local/bin/pi-backup /mnt/usb
```

Old backups aren't deleted, so remove them yourself now and then.

</details>

## Keep your Pi up to date

Security updates for the system install themselves every day, unless you turn that off. Apps in Docker don't get those. To update everything, type this on the Pi now and then:

```sh
pi-update
```

It updates the system, asks if it should go on with your apps, and says what happened. If one app can't be updated, it still does the others. An app that you stopped stays as it is.

A big new version of an app can change its data, and then there is no way back. So connect a USB drive and type `pi-backup` first. Nextcloud, Immich and a few others stay on the version number that is in `/opt/compose/<app>/compose.yaml`. To go to the next one, read what its makers say about it, change the number yourself, and type `pi-update apps`.

Turn on **Update apps in Docker every week** in Studio, and the Pi updates the apps itself in the night to Monday. `journalctl -u pi-update` shows what happened.

## Do you have more than one Pi?

Keep a setup for each one, such as "living-room" and "workshop". Click the name at the top of Studio to switch, or to start a new setup as a copy of the one you have. Each setup has its own settings, passwords, logo, animation, desktop background and kernel options. Everything else in the `customize` folder is shared by all of them.

## Make an image for other people

Turn on **Make an image for other people** under **Your Pi**. Your password, Wi-Fi and SSH keys are then left out, so you can share the image. Whoever uses it does this once:

1. Write the image to an SD card, take the card out and put it back in the computer.
2. Open the drive called **bootfs**, and in it the file **pi-setup.txt**. If Windows asks to format a drive, choose **Cancel**.
3. Fill in a password and the Wi-Fi, and save the file.
4. Put the card in the Pi and turn it on.

Until there is a password, nobody can log in and nothing else starts. If something in the file isn't right, the screen says what, and so does the file `pi-setup-problem.txt` on the card.

Everything in your `customize` folder is in the image too, so check that there are no passwords in it.

## Add your own packages, files and commands

Go to **Your extras** in Studio:

- **Extra packages**: names from [packages.debian.org](https://packages.debian.org), such as `git python3-pip`. Studio looks if they exist before the long part of the build. If you made a typing mistake, it says which name is wrong.
- **Extra lines for config.txt**: many HATs, cameras and screens need one. They come after the other settings, for every model. Write `[pi5]` above lines that are only for a Pi 5.

In `config.env` they are `EXTRA_PACKAGES="git python3-pip"` and `EXTRA_CONFIG="dtoverlay=imx219; dtparam=audio=off"`, with a `;` between two lines. Each setup has its own.

Everything in the `customize` folder also goes into the image, for all your setups:

| Put it here | What happens |
| --- | --- |
| `customize/packages.txt` | More packages, one per line |
| `customize/files/` | Copied to the same place on the Pi: `customize/files/etc/motd` becomes `/etc/motd` |
| `customize/apps/` | Your own Docker apps: one folder for each, with a `compose.yaml` in it |
| `customize/setup.sh` | Runs inside the image while it is built, as root |
| `customize/first-boot.sh` | Runs once on the Pi, the first time it has internet |
| `customize/splash/` | Your own `logo.png`, or `animation.gif` for the animation "Your own" (`SPLASH="custom"`) |
| `customize/wallpaper.jpg` | Your own desktop background, if you choose "Your own" there too (`WALLPAPER="custom"`) |
| `customize/kernel/` | Options and patches for [your own kernel](#your-own-kernel) |

## Prefer the terminal?

| Command | What it does |
| --- | --- |
| `docker compose run --rm pi` | Build the image. Asks a few questions the first time |
| `docker compose run --rm pi setup` | Answer the questions again |
| `docker compose run --rm pi check` | Check your settings without building |
| `docker compose run --rm pi preview` | Save the boot animation as `output/boot-preview.webp` |
| `docker compose run --rm pi kernel` | Build only your own kernel, for a Pi that already runs |
| `docker compose run --rm pi setups` | List your setups, if you have more than one Pi |
| `docker compose run --rm pi use workshop` | Switch to another setup, or start a new one |

Your settings are in `config.env`, which you can also edit yourself. Other setups wait in the `setups` folder. [config.example.env](config.example.env) explains all of them. Environment variables with the same names win over the file, which is useful in CI: `docker compose run --rm -e FIRST_USER_PASS pi`.

## If something goes wrong

<details>
<summary><b>While building</b></summary>

- **The build failed.** The message says why, and `output/build.log` has everything. Download errors are often temporary, so try again first: it continues after the last finished step. Does it look like a mistake in Pi Image Studio? Choose **Report this** in Studio. It opens GitHub with the details filled in, without your passwords, names and addresses.
- **You want to start from scratch, or free up disk space.** `docker compose down --volumes` deletes the saved base system. Your settings and images are kept.
- **"Permission denied" on Linux.** Put `sudo` in front: `sudo docker compose up`.
- **"This computer can't run Raspberry Pi programs yet"** on Linux: run `sudo modprobe binfmt_misc`.
- **Port 8080 is used by another program.** Change the first 8080 in [compose.yaml](compose.yaml), and open that address instead.

</details>

<details>
<summary><b>On the Pi</b></summary>

- **You can't reach `<name>.local`.** The first start takes a few minutes. If it still doesn't work, find the Pi's IP address in your router and use that instead.
- **The animation never ends.** Press Esc to see the messages behind it. To always see them, choose **Text** as the boot screen.
- **The kiosk doesn't show your page.** Log in with SSH and run `journalctl -t pi-kiosk`. You can change the address in `/etc/default/pi-kiosk`. If the page has its own certificate, such as Cockpit or a NAS, set `KIOSK_FLAGS=--ignore-certificate-errors` there. Then run `sudo systemctl restart pi-kiosk`.
- **`pi-restore` doesn't find your old card.** Wait a few seconds after you connect it, and try another USB port. If the old Pi still starts with that card, shut it down properly first.
- **The Wi-Fi doesn't work, or you have a new router.** You don't need a new image. Turn the Pi off and put its card in your computer. Open the drive called **bootfs**, and in it the file **pi-wifi.txt**. If Windows asks to format a drive, choose **Cancel**. Fill in the Wi-Fi, save the file, and start the Pi with the card again. The Pi takes your password out of the file afterwards. If something in it isn't right, `pi-wifi-problem.txt` on the card says what. On an image for other people the file is called `pi-setup.txt`. A Pi that makes its own hotspot doesn't have the file.
- **The firewall blocks something you added yourself.** Open its port in `customize/first-boot.sh`, for example `ufw allow 8080/tcp`. Docker apps don't need this: Docker opens their ports itself.

</details>

## More

<details>
<summary><b>Coming from the video or an older version?</b></summary>

The project used to be configured in `docker-compose.yml` or `debian/env.list`. Now `docker compose up` is all you need. If you have an old `env.list`, copy it to `config.env`: the names are the same, and settings that are no longer used are ignored.

What else is different:

- Images are the newest Raspberry Pi OS instead of 10 "Buster", which no longer gets updates.
- 64-bit is the default. Choose 32-bit for a Pi 1, 2, Zero or Zero W.
- You get one image, the type you chose, instead of one for each type.

</details>

<details>
<summary><b>How it works</b></summary>

The container runs [pi-gen](https://github.com/RPi-Distro/pi-gen), the tool Raspberry Pi uses to make the official images, and adds a last step ([builder/stage-custom](builder/stage-custom)) with your choices. It is privileged because building a disk image means mounting one. Studio only listens on your own computer.

| Where | What |
| --- | --- |
| [builder/piimage/settings.py](builder/piimage/settings.py) | Every setting. Studio, the terminal and the checks all use this list |
| [builder/piimage/apps.py](builder/piimage/apps.py), [builder/apps](builder/apps) | The apps and the starting points |
| [builder/piimage/themes.py](builder/piimage/themes.py) | The boot animations |
| [builder/piimage/first_start.py](builder/piimage/first_start.py) | Sets up an image for other people, on the Pi itself |
| [builder/piimage/images.py](builder/piimage/images.py) | The names of finished images, and the page with all of them |
| [builder/piimage/report.py](builder/piimage/report.py) | "Report this", and what is left out of it |
| [builder/piimage/own_wifi.py](builder/piimage/own_wifi.py) | Corrects the Wi-Fi of your own image with `pi-wifi.txt`, on the Pi itself |
| [builder/piimage/kernel.py](builder/piimage/kernel.py), [builder/kernel](builder/kernel) | Your own kernel. The menu uses the kernel's own code to read its options, so it works with new versions too |
| [builder/studio](builder/studio) | The web page |
| [desktop](desktop) | The app around it, made with Electron |
| [tests/start](tests/start) | Starts a finished image in an emulator, and every Docker app |

Every build uses the newest pi-gen from Raspberry Pi's repository. If a new version ever breaks something, choose **Advanced → Raspberry Pi's build tool → Tested**. That is the version in the [Dockerfile](Dockerfile), and a [weekly check on GitHub](.github/workflows/update-pi-gen.yml) suggests an update when images built with a newer one work: they are started in an emulator, twice.

Every week, GitHub also looks if Raspberry Pi has a newer system than the [ready-made images](https://github.com/orbitalteapot/Pi-Image-Studio/releases), and then makes a draft with new ones. And it opens the menu of the newest kernels, to see if that still works. Once a month it downloads all Docker apps, starts them and logs in, and looks for newer versions of what this project uses. If a check fails, there is one issue about it.

GitHub pauses these checks when nothing has happened in the repository for 60 days. After 45 quiet days there is an issue about it. Merge a waiting pull request then, or switch the checks on again in the Actions tab when they have stopped.

You can also start **Ready-made images**, **Desktop app**, **Kernel** and **Apps** yourself in the Actions tab. The first two can make a draft release, which you check and publish yourself. **Kernel** builds an image with its own kernel and starts it in an emulator, and **Apps** starts the Docker apps you choose.

To run the tests: `docker compose run --rm --entrypoint python3 pi -m unittest discover -s tests`

To use Studio in a real browser, with a pretended build, you also need Node.js. Do this in the folder [tests/studio](tests/studio): `npm ci`, `npx playwright-core install chromium-headless-shell` and `npm test`.

</details>

[MIT licence](LICENSE). This is a community project. It isn't made or endorsed by Raspberry Pi Ltd.
