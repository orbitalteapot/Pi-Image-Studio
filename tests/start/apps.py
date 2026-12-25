"""Starts Docker apps the way a Pi does it, and checks that their web pages answer and that you
can log in. Downloads several GB and changes the computer it runs on, so it's made for GitHub.

    sudo python3 tests/start/apps.py [APP...]

Without names it takes all of them, one after the other."""

import base64
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "builder"))
from piimage import prepare, settings  # noqa: E402
from piimage.apps import APPS  # noqa: E402

USER, NAME, PASSWORD = "pi", "localhost", 'it\'s "7$ \\ø'
COMPOSE = Path("/opt/compose")
PATIENCE = 600


def ask(url: str, body: dict | None = None, method: str | None = None, **headers: str) -> int:
    """Only the status. 0 when nobody answers."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"Content-Type": "application/json", "X-CSRF-TOKEN": "1", **headers}, method=method)
    trust = ssl._create_unverified_context()  # The apps make their own certificates, and this is only on this computer
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=trust))
    try:
        return opener.open(request, timeout=20).status
    except urllib.error.HTTPError as error:
        return error.code
    except OSError:
        return 0


def log_in(app: str, password: str) -> int:
    if app == "portainer":
        return ask("https://localhost:9443/api/auth", {"username": "admin", "password": password})
    if app == "pihole":
        return ask("http://localhost:8053/api/auth", {"password": password})
    if app == "frigate":
        return ask("https://localhost:8971/api/login", {"user": USER, "password": password})
    if app == "wireguard":
        return ask("http://localhost:51821/api/auth/password", {"username": USER, "password": password * max(1, -(-12 // len(password))), "remember": False})
    if app == "nextcloud":
        login = base64.b64encode(f"{USER}:{password}".encode()).decode()
        return ask(f"http://localhost:8081/remote.php/dav/files/{USER}/", method="PROPFIND", Authorization=f"Basic {login}")
    raise ValueError(f"How do you log in to {app}?")


def run(*command: str | Path, **options) -> str:
    return subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True, **options).stdout


def wait(what: str, ready) -> None:
    end = time.monotonic() + PATIENCE
    while not ready():
        if time.monotonic() > end:
            raise RuntimeError(what)
        time.sleep(3)


def install(app: str, folder: Path) -> None:
    """What the build does: builder/piimage/prepare.py and builder/stage-custom/03-apps"""
    values = settings.defaults() | {"FIRST_USER_NAME": USER, "FIRST_USER_PASS": PASSWORD, "TARGET_HOSTNAME": NAME, "SPLASH": "none", "APPS": app}
    project = folder / "project"
    project.mkdir()
    prepare.prepare(values, project, folder / "prepared")
    shutil.rmtree(COMPOSE / app, ignore_errors=True)
    shutil.copytree(folder / "prepared/rootfs/opt/compose" / app, COMPOSE / app)
    secret = folder / "password"
    secret.write_text(PASSWORD + "\n")
    environment = os.environ | {"FIRST_USER_NAME": USER, "TARGET_HOSTNAME": NAME, "TIMEZONE_DEFAULT": "Europe/Oslo", "PASSWORD_FILE": str(secret)}
    for script in (f"{app}.sh", f"{app}.password.sh"):
        if (ROOT / "builder/apps" / script).exists():
            run("bash", "-e", ROOT / "builder/apps" / script, env=environment)


def containers(app: str) -> list[dict]:
    names = run("docker", "compose", "ps", "--all", "--quiet", cwd=COMPOSE / app).split()
    return json.loads(run("docker", "inspect", *names)) if names else []


def try_app(app: str) -> None:
    with tempfile.TemporaryDirectory() as folder:
        install(app, Path(folder))
    if (COMPOSE / app / "before-start").exists():
        run("sh", "-e", "before-start", cwd=COMPOSE / app)
    run("docker", "compose", "up", "--detach", "--quiet-pull", cwd=COMPOSE / app)
    if APPS[app].link:
        page = APPS[app].link.format(host="localhost", user=USER)
        wait(f"{page} doesn't answer", lambda: 200 <= ask(page) < 400)
    if APPS[app].password:
        wait("Logging in with the right password doesn't work", lambda: 200 <= log_in(app, PASSWORD) < 300)
        if not 400 <= (status := log_in(app, "wrong " + PASSWORD)) < 500:
            raise RuntimeError(f"Logging in with a wrong password gives {status}")
    before = {box["Id"]: box["RestartCount"] for box in containers(app)}
    time.sleep(20)
    for box in containers(app):
        if not box["State"]["Running"] or box["RestartCount"] != before.get(box["Id"]):
            raise RuntimeError(f"{box['Name'].strip('/')} doesn't keep running")


def show(app: str) -> None:
    """What happened, for the log. The start of it says more than the same line a hundred times."""
    subprocess.run(["docker", "compose", "ps", "--all"], cwd=COMPOSE / app)
    for box in containers(app):
        print(f"--- {box['Name'].strip('/')}, started again {box['RestartCount']} times")
        for health in box["State"].get("Health", {}).get("Log", [])[-1:]:
            print(f"Its last health check ended with {health['ExitCode']}: {health['Output'].strip()}")
        lines = subprocess.run(["docker", "logs", box["Id"]], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace").stdout.splitlines()
        print("\n".join(lines if len(lines) <= 200 else [*lines[:150], "...", *lines[-50:]]), flush=True)
    subprocess.run(["ss", "--listening", "--tcp", "--udp", "--numeric", "--processes"])


def main() -> int:
    chosen = sys.argv[1:] or [key for key, app in APPS.items() if app.container]
    COMPOSE.mkdir(parents=True, exist_ok=True)
    failed = []
    for app in chosen:
        start = time.monotonic()
        try:
            try_app(app)
            print(f"{app} works ({time.monotonic() - start:.0f} seconds)", flush=True)
        except (RuntimeError, subprocess.CalledProcessError) as error:
            failed.append(app)
            print(f"{app} DOESN'T WORK: {error}", flush=True)
            show(app)
        # The next one needs the room
        subprocess.run(["docker", "compose", "down", "--volumes", "--rmi", "all"], cwd=COMPOSE / app, capture_output=True)
    print("Didn't work: " + ", ".join(failed) if failed else "All of them work.")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
