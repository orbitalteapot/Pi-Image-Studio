"""The apps you can tick, and the presets.

An app is a list of packages, and optionally builder/apps/<key>.sh, which runs in the
image after the packages are installed. What needs the login password is in
builder/apps/<key>.password.sh, which runs after that. Apps that aren't in the Raspberry Pi or Debian
archives run in Docker from builder/apps/<key>/compose.yaml instead. Docker downloads
those the first time the Pi starts.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class App:
    label: str
    description: str
    group: str
    packages: tuple[str, ...] = ()
    recommends: bool = False  # Also install what the packages recommend. Often much bigger
    megabytes: int = 0  # Roughly how much bigger the image gets. For an app in Docker: room on the card, if it needs more than most
    desktop: bool = False  # Needs the desktop
    only_64bit: bool = False
    container: bool = False  # Runs in Docker
    password: bool = False  # Uses the login password, in <key>.password.sh
    ports: tuple[str, ...] = ()  # Opened in the firewall
    # How to open it. {host} and {user} are filled in
    link: str = ""
    usage: str = ""


APPS: dict[str, App] = {
    # ---- Server ----
    "docker": App("Docker", "Run apps in containers", "Server", ("docker.io", "docker-cli", "docker-compose", "apparmor", "ca-certificates", "git"),
                  megabytes=300, usage="docker run --rm hello-world"),
    "cockpit": App("Cockpit", "See and manage your Pi in the browser", "Server", ("cockpit",), recommends=True, megabytes=125,
                   ports=("9090/tcp",), link="https://{host}:9090", usage="Your browser warns about the certificate the first time. That's expected"),
    "samba": App("Shared folder", "Open the Pi's files from Windows, macOS and phones", "Server", ("samba", "wsdd2"), megabytes=46, password=True,
                 ports=("137:138/udp", "139,445/tcp", "5357/tcp", "3702/udp", "5355/tcp", "5355/udp"),
                 link="smb://{host}/Shared", usage=r"Windows: \\{host}\Shared. On the Pi itself: /srv/shared"),
    "nginx": App("Web server", "Host your own website with nginx", "Server", ("nginx",), megabytes=2, ports=("80/tcp",),
                 link="http://{host}", usage="Put your pages in the folder \"website\""),
    "syncthing": App("Syncthing", "Keep folders the same on all your devices", "Server", ("syncthing",), megabytes=21, password=True,
                     ports=("8384/tcp", "22000/tcp", "22000/udp", "21027/udp"), link="http://{host}:8384"),
    "printer": App("Print server", "Share a USB printer with the whole house", "Server", ("cups", "cups-browsed", "printer-driver-gutenprint"),
                   recommends=True, megabytes=240, only_64bit=True, ports=("631/tcp",), link="http://{host}:631"),
    "portainer": App("Portainer", "Manage Docker in the browser", "Server", container=True, password=True, ports=("9443/tcp",),
                     link="https://{host}:9443", usage="Log in as admin, with the password of your Pi. Your browser warns about the certificate the first time"),
    "uptimekuma": App("Uptime Kuma", "Get a message when a website or device goes down", "Server", container=True, ports=("3001/tcp",),
                      link="http://{host}:3001"),
    "nextcloud": App("Nextcloud", "Your own cloud for files, calendar and contacts. Needs 2 GB of memory", "Server", container=True, password=True, only_64bit=True,
                     megabytes=5000, ports=("8081/tcp",), link="http://{host}:8081",
                     usage="Log in with your username and password. The folder \"Shared\" in it is /srv/shared on the Pi"),
    "tailscale": App("Tailscale", "Reach your Pi from anywhere, without changing your router", "Server", container=True, ports=("41641/udp",),
                     usage="Log in on the Pi, type \"tailscale up\" and open the link it shows. Then install Tailscale on your phone and computer too"),
    "wireguard": App("WireGuard", "Your own VPN, to reach your home network from anywhere", "Server", container=True, password=True, only_64bit=True,
                     ports=("51820/udp", "51821/tcp"), link="http://{host}:51821",
                     usage="Log in with your username and password. If the password has fewer than 12 characters, repeat it until it has at least 12. "
                           "In your router, forward UDP port 51820 to the Pi"),
    # ---- Smart home ----
    "homeassistant": App("Home Assistant", "Control lights, heating and everything else", "Smart home", container=True, only_64bit=True,
                         ports=("8123/tcp",), link="http://{host}:8123"),
    "pihole": App("Pi-hole", "Block ads on your whole network", "Smart home", container=True, password=True, ports=("53", "8053/tcp"),
                  link="http://{host}:8053/admin", usage="Then set the Pi's address as DNS server in your router"),
    "frigate": App("Frigate", "Security cameras that recognise people. Needs 4 GB of memory", "Smart home", container=True, password=True, only_64bit=True,
                   megabytes=10000, ports=("8971/tcp",), link="https://{host}:8971",
                   usage="Log in with your username and password, and add your cameras in the settings. Your browser warns about the certificate the first time"),
    "nodered": App("Node-RED", "Connect things by drawing lines between boxes", "Smart home", container=True, ports=("1880/tcp",),
                   link="http://{host}:1880", usage="It has no password until you set one"),
    "mosquitto": App("MQTT", "Messages between sensors and smart home apps, with Mosquitto", "Smart home", ("mosquitto", "mosquitto-clients"),
                     megabytes=2, password=True, ports=("1883/tcp",), usage="Server {host}, port 1883, with your username and password"),
    # ---- Media ----
    "kodi": App("Kodi", "Media centre for your TV", "Media", ("kodi",), recommends=True, megabytes=850,
                usage="Starts on the TV by itself with Lite. On the desktop it's in the menu. To see your films, choose Videos, Files, Add videos, and pick their folder"),
    "jellyfin": App("Jellyfin", "Stream your own films and music, like a private Netflix", "Media", container=True, only_64bit=True,
                    ports=("8096/tcp", "7359/udp"), link="http://{host}:8096", usage="Put films in /srv/shared, and choose the folder /media when Jellyfin asks"),
    "immich": App("Immich", "Your own photo library, like Google Photos. Needs 4 GB of memory, or 8 GB to recognise people", "Media", container=True, only_64bit=True,
                  megabytes=8000, ports=("2283/tcp",), link="http://{host}:2283",
                  usage="Make your account right away, because the first one is in charge. Then log in with the Immich app on your phone"),
    "dlna": App("TV media server", "Smart TVs find your films and music by themselves", "Media", ("minidlna",), megabytes=174,
                ports=("8200/tcp", "1900/udp"), usage="Choose your Pi as a source on the TV. Put films in /srv/shared/Films and music in /srv/shared/Music"),
    "airplay": App("AirPlay speaker", "Play sound from an iPhone or Mac", "Media", ("shairport-sync",), megabytes=13,
                   ports=("5000/tcp", "6000:6009/udp"), usage="Choose your Pi in the AirPlay menu"),
    "vlc": App("VLC", "Plays almost any video", "Media", ("vlc",), recommends=True, megabytes=100, desktop=True),
    "retro": App("Retro games", "RetroArch for NES, SNES, Mega Drive and Game Boy. Bring your own games", "Media",
                 ("retroarch", "libretro-nestopia", "libretro-snes9x", "libretro-mgba", "libretro-gambatte", "libretro-genesisplusgx"),
                 megabytes=850, desktop=True, usage="Put games in the folder \"Games\""),
    # ---- Coding ----
    "python": App("Python tools", "pip, venv and pipx", "Coding", ("python3-pip", "python3-venv", "pipx"), megabytes=10, usage="python3 -m venv myproject"),
    "git": App("Git and GitHub", "Version control, and the gh command", "Coding", ("git", "gh"), megabytes=85, usage="gh auth login"),
    "nodejs": App("Node.js", "JavaScript, with npm", "Coding", ("nodejs", "npm"), megabytes=170, usage="node --version"),
    "vscode": App("Visual Studio Code", "The popular code editor", "Coding", ("code",), megabytes=1100, desktop=True, only_64bit=True),
    "thonny": App("Thonny", "Python for beginners, also for the Pico", "Coding", ("thonny",), megabytes=122, desktop=True),
    "scratch": App("Scratch", "Learn to code with blocks", "Coding", ("scratch3",), megabytes=650, desktop=True),
    # ---- Hardware ----
    "gpio": App("GPIO tools", "Python and commands for sensors, HATs, Pico and ESP boards", "Hardware",
                ("python3-gpiozero", "python3-lgpio", "python3-smbus2", "python3-spidev", "python3-serial", "i2c-tools", "minicom", "picotool", "esptool"),
                megabytes=20, usage="pinout"),
    "camera": App("Camera", "Take pictures and video, also from Python", "Hardware", ("rpicam-apps", "python3-picamera2"), megabytes=470,
                  usage="rpicam-still -o test.jpg"),
    # ---- Extras ----
    "terminal": App("Better terminal", "btop, fastfetch, tmux, duf and ncdu", "Extras", ("btop", "fastfetch", "tmux", "duf", "ncdu"), megabytes=8, usage="btop"),
    "backup": App("Backup tools", "restic and rclone, for disks and cloud storage", "Extras", ("restic", "rclone"), megabytes=90, usage="restic version"),
}


@dataclass(frozen=True)
class Preset:
    label: str
    description: str
    values: dict[str, str] = field(default_factory=dict)


# Only the listed settings change. The login, network and region stay as they are.
PRESETS: dict[str, Preset] = {
    "basic": Preset("Clean and simple", "Raspberry Pi OS with your settings, nothing extra",
                    {"IMAGE_TYPE": "lite", "APPS": "", "KIOSK_URL": "", "SPLASH": "orbit"}),
    "server": Preset("Home server", "Docker, a shared folder and a control panel in the browser",
                     {"IMAGE_TYPE": "lite", "APPS": "docker cockpit samba terminal", "KIOSK_URL": "", "SPLASH": "ring", "SPLASH_COLOR": "#3ba7ff",
                      "FAIL2BAN": "1", "REDUCE_WRITES": "1"}),
    "smarthome": Preset("Smart home", "Home Assistant, MQTT and Node-RED",
                        {"IMAGE_TYPE": "lite", "ARCH": "arm64", "APPS": "homeassistant mosquitto nodered terminal", "KIOSK_URL": "", "SPLASH": "pulse",
                         "SPLASH_COLOR": "#18bcf2", "REDUCE_WRITES": "1"}),
    "kiosk": Preset("Kiosk", "One web page on the whole screen, from power-on",
                    {"IMAGE_TYPE": "lite", "APPS": "", "KIOSK_URL": "https://example.com", "SPLASH": "wave", "SPLASH_COLOR": "#8b7bff", "REDUCE_WRITES": "1"}),
    "media": Preset("Media centre", "Kodi on the TV, AirPlay and a folder for your films",
                    {"IMAGE_TYPE": "lite", "APPS": "kodi airplay samba", "KIOSK_URL": "", "SPLASH": "equaliser", "SPLASH_COLOR": "#ff8a3d"}),
    "maker": Preset("Maker", "Desktop with everything for sensors, cameras and Python",
                    {"IMAGE_TYPE": "desktop", "APPS": "gpio camera python thonny git terminal", "KIOSK_URL": "", "SPLASH": "berry", "SPLASH_COLOR": "#e0245e",
                     "ENABLE_I2C": "1", "ENABLE_SPI": "1"}),
    "coding": Preset("Coding", "Desktop with VS Code, Git, Python, Node.js and Docker",
                     {"IMAGE_TYPE": "desktop", "ARCH": "arm64", "APPS": "vscode git python nodejs docker terminal", "KIOSK_URL": "", "SPLASH": "terminal",
                      "SPLASH_COLOR": "#4ade80", "DARK_MODE": "1"}),
    "retro": Preset("Retro games", "Desktop with RetroArch and a folder for your games",
                    {"IMAGE_TYPE": "desktop", "APPS": "retro samba", "KIOSK_URL": "", "SPLASH": "glitch", "SPLASH_COLOR": "#ff2e88", "DARK_MODE": "1"}),
}


def with_docker(apps: list[str]) -> list[str]:
    """Adds Docker if one of the apps needs it."""
    return ["docker", *apps] if "docker" not in apps and any(APPS[app].container for app in apps) else apps
