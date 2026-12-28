"""Runs pi-gen and reports what happens as events:

    plan  the steps and how long they usually take     log   one line of output
    step  a step starts, so the previous one is done   note  something you should know
    done  the image is ready
"""

import fcntl
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from contextlib import closing, contextmanager, suppress
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from . import images, packages, ssh_keys
from .apps import APPS
from .prepare import BUILDER, all_apps, effective, own_packages, prepare
from .settings import SETTINGS, TOO_OLD, Values, keyboards
from .start_page import write_start_page

WORK = Path("/work")
PIGEN = Path("/pi-gen")  # The versions this project was tested with
PIGEN_URL = "https://github.com/RPi-Distro/pi-gen"
PIGEN_BRANCHES = {"arm64": "arm64", "armhf": "master"}
PREPARED = Path("/run/pi-image")
PROGRAMS = Path("/usr/local/bin")
DEBOOTSTRAP = Path("/usr/share/debootstrap/scripts")
KEYS = Path("/usr/share/keyrings")
BINFMT = Path("/proc/sys/fs/binfmt_misc")
WEEK = 7 * 24 * 3600
# To install programs in this container. It can be stopped at any moment. So files are safe on the disk before dpkg says
# so, and without a pty dpkg stops together with apt. After REPAIR, apt does the rest of what was stopped the last time.
REPAIR = ["dpkg", "--configure", "-a"]
APT = ["apt-get", "-o", "Acquire::Retries=3", "-o", "Dpkg::Options::=--no-force-unsafe-io", "-o", "Dpkg::Use-Pty=0"]
INSTALL = ["install", "--yes", "--no-install-recommends", "--fix-broken"]

Emit = Callable[[dict], None]

# Text, and how many seconds it takes the first time on an ordinary PC
STEPS = {
    "prepare": ("Getting things ready", 20),
    "stage0": ("Downloading the base system", 720),
    "stage1": ("Making it bootable", 90),
    "stage2": ("Installing Raspberry Pi OS Lite", 840),
    "stage3": ("Installing the desktop", 1500),
    "stage4": ("Installing desktop apps", 900),
    "stage5": ("Installing recommended apps", 1500),
    "stage-custom": ("Adding your apps, settings and files", 300),
    "export-image": ("Creating the image file", 600),
}
STAGES = {"lite": 3, "desktop": 5, "full": 6}  # How many of pi-gen's stages
GIGABYTES = {"lite": 12, "desktop": 35, "full": 60}  # Free space a full build may need

# File signatures and masks are the ones pi-gen's build-docker.sh uses
EMULATORS = {
    "arm64": ("qemu-aarch64", rb"\x7fELF\x02\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\xb7\x00"),
    "armhf": ("qemu-arm", rb"\x7fELF\x01\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\x28\x00"),
}

# What went wrong, in plain words. The end of the log is searched for these.
REASONS = (
    (r"(?:E|Error): Unable to locate package (\S+)", r'There is no package called "\1". Check the spelling of your extra packages.'),
    (r"(?:E|Error): Package '(\S+)' has no installation candidate", r'The package "\1" isn\'t available for this system. Remove it from your extra packages.'),
    (r"(?:E|Error): Version '(\S+)' for '(\S+)' was not found",
     r'Version \1 of the package "\2" isn\'t available. Write only the name to get the newest one.'),
    (r"No space left on device", "The disk is full. Make room on your computer, or give Docker more disk space in its settings."),
    (r"Temporary failure resolving|Could not resolve|Failed to fetch|Failed getting release|Couldn't download|Connection timed out|Unable to connect",
     "A download failed. Check your internet connection and try again."),
    (r"Could not reach APT_PROXY", "The download cache in APT_PROXY doesn't answer. Start it, or make the setting empty."),
    (r"Required dependencies not installed", "Raspberry Pi's build tool needs a program that this version of the project doesn't have. Download the newest version of this project."),
    (r"signed by unknown key|NO_PUBKEY", "This project is too old for this version of Raspberry Pi OS: it doesn't know the signature on the downloads. Download the newest version of this project."),
    (r"unknown filesystem type|losetup failed", "This computer's system can't create disk images from Docker. Update Docker and restart your computer."),
)


class BuildError(Exception):
    """The build can't start or didn't work. Shown as it is."""

    def __init__(self, message: str, log: list[str] | None = None):
        super().__init__(message)
        self.log = log or []


class Stopped(BaseException):
    """Someone pressed Ctrl+C or Stop."""


# ---- The parts of a build ----


@contextmanager
def only_one(refusal: str = "Another build is already running. Wait for it to finish, or stop it.") -> Iterator[None]:
    with open(WORK / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BuildError(refusal) from None
        yield


def can_run(arch: str) -> bool:
    # In an empty folder, because that is how the programs run in the build
    with tempfile.TemporaryDirectory() as probe:
        return subprocess.run(["arch-test", "-c", probe, arch], capture_output=True).returncode == 0


@contextmanager
def emulation(arch: str) -> Iterator[None]:
    """Lets this computer run the Pi's programs. Uses what is already there if it works,
    otherwise registers our own emulator until the build ends."""
    if not (BINFMT / "register").exists():
        subprocess.run(["mount", "-t", "binfmt_misc", "binfmt_misc", BINFMT], capture_output=True)
    if can_run(arch):
        yield
        return
    if not (BINFMT / "register").exists():
        raise BuildError("This computer can't run Raspberry Pi programs yet.\n"
                         'On Linux, run "sudo modprobe binfmt_misc" and try again. On Windows and macOS, update Docker Desktop.')
    qemu, magic = EMULATORS[arch]
    entry = BINFMT / f"{qemu}-pi-image"
    if entry.exists():
        entry.write_text("-1")
    mask = rb"\xff\xff\xff\xff\xff\xff\xff\x00\xff\xff\xff\xff\xff\xff\xff\xff\xfe\xff\xff\xff"
    try:
        (BINFMT / "register").write_bytes(f":{entry.name}:M::".encode() + magic + b":" + mask + f":/usr/bin/{qemu}:F".encode())
        if not can_run(arch):
            raise BuildError("Couldn't start the Raspberry Pi emulator (qemu).")
        yield
    finally:
        if entry.exists():
            entry.write_text("-1")


def base_key(values: Values, commit: str) -> str:
    """Changes when the reusable part of the system has to be built again."""
    base = [f"{name}={values[name]}" for name, setting in SETTINGS.items() if setting.base]
    return hashlib.sha256("\n".join([commit, *base]).encode()).hexdigest()


class Base:
    """The stages of pi-gen that are finished. The next build continues after them, also when
    this one fails halfway, or when you go from Lite to Desktop."""

    def __init__(self, key: str):
        self.file = WORK / "build/base.json"
        self.saved = {"key": key, "started": int(time.time()), "finished": 0}
        with suppress(OSError, ValueError):
            saved = json.loads(self.file.read_text())
            if saved["key"] == key and time.time() - saved["started"] < WEEK:
                self.saved = saved

    @property
    def finished(self) -> int:
        return self.saved["finished"]

    def clean(self) -> None:
        """Removes the stages that aren't finished, or belong to other settings."""
        self.save()  # First, so the next build finishes the job when this is stopped halfway
        for folder in (WORK / "build").glob("*"):
            number = re.fullmatch(r"stage(\d)", folder.name)
            if folder != self.file and not (number and int(number[1]) < self.finished):
                shutil.rmtree(folder) if folder.is_dir() and not folder.is_symlink() else folder.unlink()

    def finish(self, number: int) -> None:
        if number == self.finished:
            self.saved["finished"] = number + 1
            self.save()

    def save(self) -> None:
        self.file.parent.mkdir(exist_ok=True)
        self.file.write_text(json.dumps(self.saved))


def git(*command: str | Path, seconds: int) -> str:
    environment = os.environ | {"GIT_TERMINAL_PROMPT": "0"}
    # Not in the project folder: its own .git may point to a place that isn't in the container
    return subprocess.run(["git", *command], cwd="/", env=environment, check=True, capture_output=True, text=True, timeout=seconds).stdout


def pigen_branch(version: str, arch: str) -> str:
    """Raspberry Pi keeps the newest system in "arm64" and "master", and every older one in a branch with its name."""
    if version == "newest":
        return PIGEN_BRANCHES[arch]
    return f"{version}-arm64" if arch == "arm64" else version


def ask_github(*wanted: str) -> dict[str, str]:
    """Names of branches or tags of pi-gen, and their commits."""
    lines = git("ls-remote", "--exit-code", PIGEN_URL, *wanted, seconds=30).splitlines()
    return {name.split("/", 2)[2]: commit for commit, name in (line.split() for line in lines) if not name.endswith("^{}")}


def release_of(pigen: Path) -> str:
    """The Debian version that this pi-gen makes, such as trixie"""
    with suppress(OSError):
        if found := re.search(r"^export RELEASE=[\"']?\$\{RELEASE:-([a-z]+)\}", (pigen / "build.sh").read_text(), re.MULTILINE):
            return found[1]
    return ""


def download_pigen(folder: Path, branch: str, commit: str) -> tuple[Path, str]:
    """The newest pi-gen of a branch and its commit. Only downloaded when there is a new one."""
    marker = folder / ".complete"
    if not marker.exists() or marker.read_text() != commit:
        new = folder.with_name(f"{folder.name}.new")  # Keeps the last one until this one is complete
        shutil.rmtree(new, ignore_errors=True)
        git("clone", "--quiet", "--depth", "1", "--branch", branch, PIGEN_URL, new, seconds=300)
        commit = git("-C", new, "rev-parse", "HEAD", seconds=30).strip()
        (new / marker.name).write_text(commit)
        shutil.rmtree(folder, ignore_errors=True)
        new.rename(folder)
    return folder, commit


def newest_pigen(arch: str, version: str = "newest") -> tuple[Path, str]:
    """Raspberry Pi's newest pi-gen for a version of Raspberry Pi OS."""
    heads = ask_github("refs/heads/*")
    if version != "newest" and (branch := pigen_branch(version, arch)) in heads:
        return download_pigen(WORK / "pi-gen" / f"{version}-{arch}", branch, heads[branch])
    branch = pigen_branch("newest", arch)
    found = download_pigen(WORK / "pi-gen" / arch, branch, heads[branch])
    if version not in ("newest", release_of(found[0])):  # The newest one gets a branch with its name when there is a newer one
        if version == release_of(tested_pigen(arch)[0]):  # But that can take weeks
            return tested_pigen(arch)
        known = os_versions(arch)
        others = "".join(f", or {name}" for name in known["older"])
        raise BuildError(f'Raspberry Pi has no version of Raspberry Pi OS called "{version}" that can be built. Choose newest, which is {known["newest"]} now{others}.')
    return found


def tested_pigen(arch: str) -> tuple[Path, str]:
    return PIGEN / arch, os.environ.get(f"PIGEN_{arch.upper()}", "unknown")


def choose_pigen(values: Values, emit: Emit) -> tuple[Path, str]:
    arch, version = values["ARCH"], values["OS_VERSION"]
    tested = tested_pigen(arch)
    if version == "newest" and values["PIGEN_VERSION"] == "tested":
        return tested
    try:
        return newest_pigen(arch, version)
    except (OSError, subprocess.SubprocessError):
        note, problem = "Couldn't ask GitHub for the newest pi-gen", "Couldn't reach GitHub, which has what is needed to build Raspberry Pi OS {}. Check your internet connection and try again."
    except LookupError:  # The branch is gone
        note, problem = "Raspberry Pi keeps the newest pi-gen in another place now", "Raspberry Pi keeps what is needed to build Raspberry Pi OS {} in another place now. Download the newest version of this project."
    for folder in (WORK / "pi-gen" / f"{version}-{arch}", WORK / "pi-gen" / arch, tested[0]):
        if folder == tested[0]:
            last, which = tested, "that came with this project"
        elif (folder / ".complete").exists():
            last, which = (folder, (folder / ".complete").read_text()), "from your last build"
        else:
            continue
        if version in ("newest", release_of(folder)):
            emit({"type": "note", "text": f"{note}, so this image uses the version {which}."})
            return last
    raise BuildError(problem.format(version))


def os_versions(arch: str) -> dict:
    """The versions of Raspberry Pi OS that can be built: {"newest": "trixie", "older": ["bookworm"], "fresh": True}.
    fresh is False when GitHub can't be reached, and this is what it said the last time."""
    memory = WORK / f"os-versions-{arch}.json"
    tested = release_of(tested_pigen(arch)[0])  # Can always be built
    saved = {"commit": "", "newest": tested, "older": []}
    with suppress(OSError, ValueError):
        saved |= json.loads(memory.read_text())
    try:
        heads = ask_github("refs/heads/*")
        first = {}  # When each version came out. pi-gen has a tag for every image: 2026-12-24-raspios-trixie-arm64
        for tag in sorted(ask_github("refs/tags/*-raspios-*")):
            first.setdefault(tag.split("-")[4], tag)
        branch = pigen_branch("newest", arch)
        if heads[branch] != saved["commit"]:
            # Not in the folder of the builds, because one may be running
            with tempfile.TemporaryDirectory() as folder:
                saved["newest"] = release_of(download_pigen(Path(folder) / "pi-gen", branch, heads[branch])[0])
        older = [name for name in first if (name == tested or pigen_branch(name, arch) in heads) and name not in TOO_OLD and name != saved["newest"]]
        saved |= {"commit": heads[branch], "older": sorted(older, key=first.get, reverse=True)}
        memory.write_text(json.dumps(saved))
        fresh = True
    except (OSError, LookupError, subprocess.SubprocessError):
        fresh = False
    return {"newest": saved["newest"], "older": saved["older"], "fresh": fresh}


def make_ready(pigen: Path, proxy: str) -> None:
    """A newer or older pi-gen may need programs that this container doesn't have, and debootstrap only knows
    the versions of Debian that there were when it was made. They all work the same way."""
    release = release_of(pigen) or "sid"
    # The signatures of a newer Debian come with updates of this one
    missing = [] if any(KEYS.glob(f"debian-archive-{release}-*")) else ["debian-archive-keyring", "debootstrap"]
    needs = pigen / "depends"  # One line for each program, with the package it is in: mkdosfs:dosfstools
    for tool, _, package in (line.partition(":") for line in (needs.read_text().split() if needs.exists() else [])):
        if shutil.which(tool):
            continue
        if emulator := shutil.which(tool.removesuffix("-static")):  # Debian gave it another name
            (PROGRAMS / tool).symlink_to(emulator)
        else:
            missing.append(package or tool)
    if missing:  # When this doesn't work, pi-gen says what is wrong
        environment = os.environ | {"DEBIAN_FRONTEND": "noninteractive"} | ({"http_proxy": proxy} if proxy else {})
        for command in (REPAIR, [*APT, "update"], [*APT, *INSTALL, *missing]):
            subprocess.run(command, env=environment, stdin=subprocess.DEVNULL, capture_output=True)
    script = DEBOOTSTRAP / release
    if DEBOOTSTRAP.exists() and not script.exists():
        script.symlink_to("sid")


def check_release(values: Values, project: Path, pigen: Path, emit: Emit) -> None:
    """Looks first if the packages that the user asks for exist. This project is tested with one version of
    Raspberry Pi OS. For any other one, also looks what else it doesn't have."""
    arch, release, tested = values["ARCH"], release_of(pigen), release_of(tested_pigen(values["ARCH"])[0])
    if not release:
        return
    another = release != tested
    if another and values["OS_VERSION"] == "newest":
        emit({"type": "note", "text": f"Raspberry Pi has a new version: this image is Raspberry Pi OS {release}. This project was tested with {tested}. "
                                      f'If something doesn\'t work, choose {tested} as the version (OS_VERSION="{tested}").'})
    if another and values["ENABLE_CLOUD_INIT"] == "1" and not any(pigen.glob("stage*/*cloud-init*")):
        emit({"type": "note", "text": f"Raspberry Pi OS {release} doesn't come with cloud-init, so this image doesn't have it."})

    @lru_cache  # An archive that doesn't answer is only asked once
    def names(arch: str) -> set[str] | None:
        return packages.available(pigen, release, arch, values["APT_PROXY"], WORK)

    try:
        packages.check_own(own_packages(values, project), arch, release, names)
        if another and (known := names(arch)):
            for note in packages.fit(values, all_apps(values, project), release, known, PREPARED):
                emit({"type": "note", "text": note})
    except packages.Missing as problem:
        raise BuildError(str(problem)) from None


def pigen_environment(values: Values, project: Path, image_name: str, pigen: Path, commit: str) -> dict[str, str]:
    """pi-gen is set up with environment variables. The real password, hostname and Wi-Fi
    are added in our own stage, so changing those doesn't rebuild everything."""
    stages = STAGES[values["IMAGE_TYPE"]]
    # Settings given as environment variables may be secret, so pi-gen doesn't get those
    inherited = {name: value for name, value in os.environ.items() if name not in SETTINGS}
    passed_on = ("FIRST_USER_NAME", "WPA_COUNTRY", "ENABLE_SSH", "PUBKEY_ONLY_SSH", "PASSWORDLESS_SUDO", "ENABLE_CLOUD_INIT",
                 "TIMEZONE_DEFAULT", "LOCALE_DEFAULT", "KEYBOARD_KEYMAP", "APT_PROXY", "DEPLOY_COMPRESSION", "COMPRESSION_LEVEL")
    return inherited | {name: values[name] for name in passed_on} | {
        "PUBKEY_SSH_FIRST_USER": "\n".join(ssh_keys.split(values["PUBKEY_SSH_FIRST_USER"])),  # pi-gen makes authorized_keys of it
        "FIRST_USER_PASS": "replaced-later",
        "TARGET_HOSTNAME": "raspberrypi",
        # Without this, the Pi stops at first boot and asks for a new username
        "DISABLE_FIRST_BOOT_USER_RENAME": "1",
        "KEYBOARD_LAYOUT": keyboards()[values["KEYBOARD_KEYMAP"]],
        "GIT_HASH": commit,
        "IMG_NAME": image_name,
        "IMG_FILENAME": f"{image_name}-{date.today()}",
        "ARCHIVE_FILENAME": f"{image_name}-{date.today()}",
        "WORK_DIR": str(WORK / "build"),
        "DEPLOY_DIR": str(WORK / "deploy"),
        "STAGE_LIST": " ".join([*(str(pigen / f"stage{n}") for n in range(stages)), str(BUILDER / "stage-custom")]),
        # For our own stage
        "PREPARED_DIR": str(PREPARED),
        "CUSTOMIZE_DIR": str(project / "customize"),
    }


def choose_stages(pigen: Path, stages: int, finished: int) -> None:
    for old in pigen.glob("stage*/SKIP"):
        old.unlink()
    for old in pigen.glob("stage*/00-apt-update"):
        shutil.rmtree(old)
    if 0 < finished < stages:  # The saved package lists may be days old, and name files that are gone
        update = pigen / f"stage{finished}/00-apt-update"
        update.mkdir()
        (update / "00-run-chroot.sh").write_text("apt-get -o Acquire::Retries=3 update\n")
    for number in range(stages):
        (pigen / f"stage{number}/SKIP_IMAGES").touch()
        if number < finished:
            (pigen / f"stage{number}/SKIP").touch()


def stop_leftovers() -> None:
    """Ends programs that still run inside the unfinished system, such as gpg-agent.
    They would keep it mounted, and keep the log open so the build never ends."""
    inside = str(WORK / "build") + "/"
    for process in Path("/proc").glob("[0-9]*"):
        try:
            if os.readlink(process / "root").startswith(inside):
                os.kill(int(process.name), signal.SIGKILL)
        except (OSError, ValueError):
            pass  # Already gone


def run_pigen(pigen: Path, environment: dict[str, str]) -> Iterator[bytes]:
    """Runs pi-gen and yields its output. Raises CalledProcessError if it fails."""
    # Its own process group, so everything it started can be stopped at once
    process = subprocess.Popen(["./build.sh"], cwd=pigen, env=environment, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    threading.Thread(target=lambda: (process.wait(), stop_leftovers()), daemon=True).start()
    try:
        yield from process.stdout
        if process.wait():
            raise subprocess.CalledProcessError(process.returncode, "pi-gen")
    finally:
        if process.poll() is None:
            stop_group(process)
        process.stdout.close()


def stop_group(process: subprocess.Popen) -> None:
    """Asks everything to stop, and ends what is still there when pi-gen has stopped."""
    for sign, patience in ((signal.SIGTERM, 10), (signal.SIGKILL, 5)):
        with suppress(ProcessLookupError, subprocess.TimeoutExpired):
            os.killpg(process.pid, sign)
            process.wait(patience)


def release() -> None:
    """Unmounts and detaches everything a stopped build left behind."""
    stop_leftovers()
    build = WORK / "build"
    for _ in range(5):
        mounts = [line.split()[1].encode().decode("unicode_escape") for line in Path("/proc/self/mounts").read_text().splitlines()]
        inside = [mount for mount in mounts if mount.startswith(f"{build}/")]
        if not inside:
            break
        for mount in reversed(inside):
            subprocess.run(["umount", mount], capture_output=True)
        time.sleep(0.2)
    else:
        for mount in reversed(inside):
            subprocess.run(["umount", "--lazy", mount], capture_output=True)
    for image in build.glob("export-image/*.img"):
        found = subprocess.run(["losetup", "--noheadings", "--output", "NAME", "--associated", image], capture_output=True, text=True)
        for device in found.stdout.split():
            subprocess.run(["losetup", "--detach", device], capture_output=True)


def give_to_user(project: Path, *paths: Path) -> None:
    """Files we create should belong to whoever owns the project folder, not root."""
    owner = project.stat()
    for path in paths:
        try:
            os.chown(path, owner.st_uid, owner.st_gid)
        except OSError:
            pass  # Not possible on every kind of folder, and not needed there


# ---- Time ----


def read_timings() -> dict[str, dict[str, int]]:
    try:
        return json.loads((WORK / "timings.json").read_text())
    except (OSError, ValueError):
        return {}


class Steps:
    """Keeps track of which step is running and how long each one took."""

    def __init__(self, values: Values, finished: int | None, emit: Emit, kernels: dict[str, tuple[str, int]]):
        """finished is how many stages there are already, or None for only the kernels."""
        self.kind = f"{values['IMAGE_TYPE']}-{values['ARCH']}"
        self.kernels = f"kernel-{values['ARCH']}"  # They take as long for every type of image
        self.emit = emit
        self.current, self.started = "", 0.0
        took = {**read_timings().get(self.kind, {}), **read_timings().get(self.kernels, {})}
        base = [] if finished is None else [f"stage{n}" for n in range(finished, STAGES[values["IMAGE_TYPE"]])]
        self.keys = [*kernels] if finished is None else ["prepare", *kernels, *base, "stage-custom", "export-image"]
        # An ARM computer, such as a Mac with Apple silicon, doesn't need the emulator
        speed = 3 if platform.machine() in ("aarch64", "arm64") else 1
        steps = {key: (label, seconds // speed) for key, (label, seconds) in STEPS.items()} | kernels
        emit({"type": "plan", "reused": bool(finished), "steps": [
            {"key": key, "label": steps[key][0], "seconds": took.get(key, steps[key][1])} for key in self.keys]})

    def begin(self, key: str, clock: str = "") -> None:
        self.end()
        self.current, self.started = key, time.monotonic()
        self.emit({"type": "step", "key": key, "time": clock or f"{datetime.now():%H:%M:%S}"})

    def end(self) -> None:
        if self.current:
            timings = read_timings()
            timings.setdefault(self.kernels if self.current.startswith("kernel") else self.kind, {})[self.current] = max(1, round(time.monotonic() - self.started))
            self.current = ""
            (WORK / "timings.json").write_text(json.dumps(timings, indent=1))


# ---- The build ----


def clean_line(raw: bytes) -> str:
    """One line as you would see it: without colours, and only the end of a line that was rewritten."""
    line = raw.decode("utf-8", "replace").rstrip("\r\n").rsplit("\r", 1)[-1]
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x08\x0b-\x1f\x7f]", "", line)


def interesting(lines: Iterable[str]) -> list[str]:
    """The end of the log, without pi-gen telling which script it runs."""
    return [line for line in lines if not re.match(r"\[[\d:]{8}\] (Begin|End) ", line)][-25:]


UNKNOWN_REASON = "The build stopped with an error."


def why(lines: list[str], doing: str) -> str:
    """What to tell the user when pi-gen stopped. doing is the last thing it said it started."""
    for line in reversed(lines[-50:]):
        for pattern, reason in REASONS:
            if match := re.search(pattern, line):
                return match.expand(reason)
    if doing == "Running your setup.sh":
        return "Your customize/setup.sh stopped with an error."
    if doing == "Installing your kernel":
        return "Your own kernel couldn't be installed in the image."
    if doing.startswith("Installing packages"):
        return "Some of the packages couldn't be installed."
    if app := APPS.get(doing.removeprefix("Setting up ")):
        return f"Setting up {app.label} didn't work."
    return UNKNOWN_REASON


def build(values: Values, project: Path, emit: Emit) -> Path:
    """Builds the image and returns where it is. values must have passed the checks."""
    started = time.monotonic()
    values = effective(values)
    with only_one():
        output = project / "output"
        output.mkdir(exist_ok=True)
        log = WORK / "build.log"
        log.unlink(missing_ok=True)
        try:
            release()  # In case the last build was killed
            with emulation(values["ARCH"]):
                image = run(values, project, log, emit)
            from .setups import in_use  # Not above, because it needs this module
            images.remember(image, project, in_use(project))
            guide = images.beside(image, ".html")
            write_start_page(guide, values, all_apps(values, project), image.name, project)
            shutil.copyfile(guide, output / images.START_HERE)
            emit({"type": "done", "image": image.name, "megabytes": round(image.stat().st_size / 1e6), "minutes": round((time.monotonic() - started) / 60)})
            return image
        finally:
            release()
            shutil.rmtree(PREPARED, ignore_errors=True)  # Has passwords in it
            if log.exists():
                shutil.copy(log, output / "build.log")
            give_to_user(project, output, *output.iterdir())


def with_steps(steps: Steps) -> Emit:
    """For kernel.py, which only says which step begins."""
    return lambda event: steps.begin(event["key"]) if event["type"] == "step" else steps.emit(event)


def build_kernel(values: Values, project: Path, emit: Emit) -> list[Path]:
    """Builds only your own kernel, and returns the packages in output/kernel."""
    from .kernel import Kernels, hand_over  # Not above, because it needs this module
    started = time.monotonic()
    with only_one():
        output, log = project / "output", WORK / "build.log"
        output.mkdir(exist_ok=True)
        log.unlink(missing_ok=True)
        try:
            kernels = Kernels(effective(values | {"KERNEL": "custom"}), project)
            steps = Steps(values, None, emit, kernels.steps)
            packages = hand_over(kernels.build(with_steps(steps), log), project)
            steps.end()
        finally:
            if log.exists():
                shutil.copy(log, output / "build.log")
                give_to_user(project, output / "build.log")
            give_to_user(project, output)
        emit({"type": "done", "kernel": [path.name for path in packages], "version": packages[0].name.removeprefix("linux-image-").split("_")[0],
              "minutes": round((time.monotonic() - started) / 60)})
        return packages


def run(values: Values, project: Path, log: Path, emit: Emit) -> Path:
    arch, kind = values["ARCH"], values["IMAGE_TYPE"]
    pigen, commit = choose_pigen(values, emit)
    base = Base(base_key(values, commit))
    kernels = None
    if values["KERNEL"] == "custom":
        from .kernel import Kernels, hand_over
        kernels = Kernels(values, project)

    steps = Steps(values, base.finished, emit, kernels.steps if kernels else {})
    steps.begin("prepare")
    prepare(values, project, PREPARED)
    make_ready(pigen, values["APT_PROXY"])
    check_release(values, project, pigen, emit)
    base.clean()  # Not before, because a build that can't start shouldn't cost you the system that is ready
    if base.finished < STAGES[kind]:
        free = shutil.disk_usage(WORK).free // 1024**3
        if free < GIGABYTES[kind]:
            emit({"type": "note", "text": f"Docker has {free} GB of free disk space. This image may need about {GIGABYTES[kind]} GB."})
    shutil.rmtree(WORK / "deploy", ignore_errors=True)
    if kernels:  # Before the long part, so that a mistake shows early
        (PREPARED / "kernel").mkdir()
        for package in hand_over(kernels.build(with_steps(steps), log), project):
            shutil.copy(package, PREPARED / "kernel")
    choose_stages(pigen, STAGES[kind], base.finished)

    # So you don't share the one with your passwords by mistake
    name = values["IMG_NAME"] or values["TARGET_HOSTNAME"] + ("-to-share" if values["SHARE_IMAGE"] == "1" else "")
    environment = pigen_environment(values, project, f"{name}-{kind}-{arch}", pigen, commit)
    last: deque[str] = deque(maxlen=200)
    doing = ""
    try:
        with open(log, "ab", buffering=0) as file:
            version = f"pi-gen {commit}"
            file.write(f"{version}\n".encode())
            emit({"type": "log", "line": version})
            with closing(run_pigen(pigen, environment)) as output:
                for raw in output:
                    file.write(raw)
                    line = clean_line(raw)
                    last.append(line)
                    emit({"type": "log", "line": line})
                    if ended := re.fullmatch(r"\[[\d:]{8}\] End .*/stage(\d)", line):
                        base.finish(int(ended[1]))
                    if told := re.fullmatch(r"\[[\d:]{8}\] Note: (.*)", line):  # Our own stage has something to tell
                        emit({"type": "note", "text": told[1]})
                        continue
                    # Lines with a time say what the build is doing
                    if said := re.fullmatch(r"\[([\d:]{8})\] (?!End |Build failed)(.*)", line):
                        clock, doing = said.groups()
                        step = re.fullmatch(r"Begin .*/(stage\d|stage-custom|export-image)", doing)
                        if step and step[1] in steps.keys:
                            steps.begin(step[1], clock)
    except subprocess.CalledProcessError:
        reason = why(list(last), doing)
        tested, tested_commit = tested_pigen(arch)
        best, made = release_of(tested), release_of(pigen)
        if reason == UNKNOWN_REASON and made not in ("", best):
            reason += f' This project was tested with Raspberry Pi OS {best}, not with {made}. If this keeps happening, choose OS_VERSION="{best}".'
        elif reason == UNKNOWN_REASON and values["OS_VERSION"] == "newest" and commit != tested_commit:
            reason += (" Raspberry Pi's build tool is newer than the one this project was tested with. If this keeps happening, choose"
                       ' "Tested" for it under Advanced, or PIGEN_VERSION="tested" in config.env.')
        raise BuildError(reason, interesting(last)) from None

    found = [path for path in (WORK / "deploy").glob(f"{environment['IMG_FILENAME']}*") if path.name.endswith((".img", ".img.xz", ".img.gz", ".zip"))]
    if not found:
        raise BuildError("The build finished without creating an image. See output/build.log.", interesting(last))
    image = move_image(found[0], project / "output")
    for packages_inside in (WORK / "deploy").glob("*.info"):
        shutil.copyfile(packages_inside, images.beside(image, ".info"))
    steps.end()
    return image


def move_image(source: Path, folder: Path) -> Path:
    unfinished = folder / f"{source.name}.partial"
    try:
        shutil.move(source, unfinished)
        return unfinished.replace(images.free_name(folder, source.name))
    finally:
        unfinished.unlink(missing_ok=True)
