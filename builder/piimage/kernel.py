"""Your own kernel: its versions, the menu with its options, and building it.

Everything is generic. The versions come from the Git repository, the models from pi-gen, and the
options from the kernel itself: its own parser is linked with builder/kernel/menu.c. A new version of
Linux or a new Pi needs no change here.

In /work/kernel, so that the next time is quicker:
    tools/      the compilers, as downloaded packages      ccache/     what was compiled before
    linux/      the source code, always clean + patches    packages/   the finished .deb files
    menu/       for the menu, one folder for every model   build/      for compiling, the same
"""

import fcntl
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Iterable, Iterator
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import build
from .build import BuildError, Emit, Stopped, clean_line, give_to_user, stop_group
from .prepare import BUILDER, read_text
from .settings import KERNEL_SOURCE, SETTINGS, Values, split_list

OPTIONS_FILE = "customize/kernel/kernel.config"
RECIPE = 3  # Change it when packages have to be built again because of a change in this file
OLDEST = (5, 15)  # The compilers here can't build much older versions, and their options can't be shown

# For compiling for every model, on an ordinary PC and on an ARM computer. The last line is for options
# that you can choose: other ways to compress, and BTF.
TOOLS = ("bc bison build-essential ccache cpio debhelper fakeroot flex git kmod libdw-dev libelf-dev libssl-dev lsb-release patch python3 rsync "
         "gcc-aarch64-linux-gnu gcc-arm-linux-gnueabihf libc6-dev-arm64-cross libc6-dev-armhf-cross "
         "lz4 lzop pahole xz-utils zstd").split()

# The kernels that Raspberry Pi has now. Others get the name of their package.
MODELS = {
    ("arm64", "v8"): "Pi 3, 4 and Zero 2 W",
    ("arm64", "2712"): "Pi 5",
    ("armhf", "v6"): "Pi 1, Zero and Zero W",
    ("armhf", "v7"): "Pi 2, 3 and Zero 2 W",
    ("armhf", "v7l"): "Pi 4 in 32-bit mode",
    ("armhf", "v8"): "Pi 4 and 5",
}
# The file with Raspberry Pi's own options. That of another model is bcm<model>_defconfig
DEFAULTS = {"v6": ("arm", "bcmrpi"), "v7": ("arm", "bcm2709"), "v7l": ("arm", "bcm2711"), "v8": ("arm64", "bcm2711"), "2712": ("arm64", "bcm2712")}
# The chips that only this kernel is for. The name of a newer one starts with its chip, and v8 is for all others
CHIPS = {"v6": ("2708",), "v7": ("2709", "2710")}
COMPILERS = {"arm64": "aarch64-linux-gnu-", "arm": "arm-linux-gnueabihf-"}

CLOSED = "The kernel options were closed. Open them again."

# What went wrong, in plain words. The output is searched for these.
REASONS = (
    (r"Killed signal|^Killed$", "Docker doesn't have enough memory for this. Close other programs, or give Docker more memory in its settings."),
    (r"No space left on device", "The disk is full. Make room on your computer, or give Docker more disk space in its settings."),
)


class KernelError(BuildError):
    """Something about the kernel that didn't work. Shown as it is."""


def place(*parts: str) -> Path:
    return build.WORK.joinpath("kernel", *parts)


def save(path: Path, content: str | bytes) -> None:
    """Never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f"{path.name}.new")
    new.write_bytes(content.encode() if isinstance(content, str) else content)
    new.replace(path)


def read_json(path: Path) -> dict:
    with suppress(OSError, ValueError):
        if isinstance(found := json.loads(path.read_text()), dict):
            return found
    return {}


def give_folder(project: Path, folder: Path) -> None:
    give_to_user(project, *(path for path in (folder.parent, folder, *folder.glob("*")) if path != project))


@contextmanager
def alone(purpose: str) -> Iterator[None]:
    """There is one copy of the source code, so only one thing at a time can use it."""
    place().mkdir(parents=True, exist_ok=True)
    with open(place("lock"), "a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.seek(0)
            raise KernelError("The kernel options are open in Studio. Close them there, and try again." if lock.read() == "menu" else
                              "A kernel is being built. Try again when it's ready.") from None
        lock.truncate(0)
        lock.write(purpose)
        lock.flush()
        yield


class Job:
    """Runs programs one after another and passes on what they say. Can be stopped from another thread."""

    def __init__(self, emit: Emit, log: Path | None = None, stop: threading.Event | None = None):
        self.emit = emit
        self.log = log
        self.stop = stop or threading.Event()

    def check(self) -> None:
        if self.stop.is_set():
            raise Stopped

    def step(self, label: str) -> None:
        self.check()
        self.emit({"type": "step", "label": label})

    def say(self, line: str) -> None:
        self.emit({"type": "log", "line": line})
        if self.log and not re.search(r"\d%(?!.*done)", line):  # Not every percent of a download
            with open(self.log, "a", encoding="utf-8") as file:
                file.write(line + "\n")

    def run(self, *command: str | Path, failed: str, folder: Path | str = "/", environment: dict[str, str] | None = None) -> list[str]:
        """Returns all lines. Raises KernelError(failed) when the program doesn't work."""
        self.check()
        lines: list[str] = []
        # Text, because Git shows its progress with \r and that has to count as the end of a line.
        # Its own process group, so everything it started can be stopped at once.
        process = subprocess.Popen(command, cwd=folder, env=environment or tidy_environment(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", start_new_session=True)
        threading.Thread(target=self.watch, args=(process,), daemon=True).start()
        try:
            for raw in process.stdout:
                lines.append(line := clean_line(raw.encode("utf-8", "replace")))
                self.say(line)
            process.wait()
        finally:
            if process.poll() is None:
                stop_group(process)
            process.stdout.close()
        self.check()
        if process.returncode:
            raise KernelError(reason(lines, failed), first_error(lines))
        return lines

    def watch(self, process: subprocess.Popen) -> None:
        while process.poll() is None:
            if self.stop.wait(0.2):
                stop_group(process)


def tidy_environment(**more: str) -> dict[str, str]:
    """Without the settings, because they may be secret and these programs write files. And without what
    can differ between Studio and the terminal, because then ccache wouldn't find anything."""
    kept = {name: value for name, value in os.environ.items() if name not in SETTINGS and not re.match("KBUILD|KCONFIG|CONFIG_|MAKE|MFLAGS|CCACHE|LANG|LC_", name)}
    return kept | {"LC_ALL": "C.UTF-8", "GIT_TERMINAL_PROMPT": "0"} | more


def first_error(lines: list[str]) -> list[str]:
    """Several files are compiled at once, so what went wrong isn't always at the end."""
    found = next((number for number, line in enumerate(lines) if re.search(r"\berror: |\*\*\* \[|undefined reference|^(E|fatal|ERROR): ", line)), len(lines))
    return lines[max(0, found - 12):found + 13]


def reason(lines: list[str], failed: str) -> str:
    end = first_error(lines) + lines[-50:]
    return next((text for pattern, text in REASONS if any(re.search(pattern, line) for line in end)), failed)


# ---- Versions ----


def newest_first(name: str) -> list[int]:
    return [-int(number) for number in re.findall(r"\d+", name)]


def remote(source: str) -> tuple[dict[str, str], str, bool]:
    """The branches and tags of a repository with their commits, the name of its main branch, and whether
    this is new. Without internet it's what was found the last time."""
    saved = read_json(place("versions.json"))
    try:
        found = build.git("ls-remote", "--symref", "--", source, "HEAD", "refs/heads/*", "refs/tags/*", seconds=30)
    except (OSError, subprocess.SubprocessError) as error:
        if re.search("not found|could not read Username|not a git repository|does not exist|does not appear", str(getattr(error, "stderr", "") or "")):
            raise KernelError(f"There is no public Git repository at {source}. Check the address of the source code.") from None
        if last := saved.get(source):
            return last["refs"], last["head"], False
        raise KernelError(f"Couldn't reach {urlsplit(source).hostname or source} for the versions of the kernel. Check your internet connection.") from None
    refs, head = {}, ""
    for line in found.splitlines():
        value, _, name = line.partition("\t")
        if value.startswith("ref: refs/heads/") and name == "HEAD":
            head = value.removeprefix("ref: refs/heads/")
        elif name != "HEAD":
            refs[name] = value
    if not refs:
        raise KernelError(f"The Git repository at {source} is empty.")
    others = {key: value for key, value in list(saved.items())[-4:] if key != source}
    save(place("versions.json"), json.dumps(others | {source: {"refs": refs, "head": head}}))
    return refs, head, True


def is_raspberry_pi(source: str) -> bool:
    return source.rstrip("/").removesuffix(".git").lower() == KERNEL_SOURCE.lower()


def versions(source: str) -> dict:
    """What there is to choose from."""
    refs, head, fresh = remote(source)
    branches = [name.removeprefix("refs/heads/") for name in refs if name.startswith("refs/heads/")]
    tags = [name.removeprefix("refs/tags/") for name in refs if name.startswith("refs/tags/") and not name.endswith("^{}")]
    if not is_raspberry_pi(source):
        branches.sort(key=lambda name: (name != head, name))
        return {"recommended": head, "fresh": fresh, "tags": sorted(tags, key=newest_first)[:12],
                "branches": [{"name": name, "kind": "recommended" if name == head else "other"} for name in branches[:50]]}
    # Not rpi-r.9.y or rpi-4.4.y_rebase, and not very old ones
    now = newest_first(head)
    oldest = max(OLDEST, (-now[0] - 1, 0)) if now else OLDEST
    real = sorted((name for name in branches if re.fullmatch(r"rpi-\d+\.\d+\.y", name) and tuple(map(int, re.findall(r"\d+", name))) >= oldest), key=newest_first)
    return {"recommended": head, "fresh": fresh, "tags": sorted((tag for tag in tags if re.fullmatch(r"stable_\d{8}", tag)), key=newest_first)[:12],
            "branches": [{"name": name, "kind": "recommended" if name == head else "newer" if newest_first(name) < now else "older"} for name in real]}


def find_commit(source: str, version: str) -> tuple[str, str, bool]:
    """The name and the commit of a version, and whether GitHub was asked."""
    if re.fullmatch("[0-9a-f]{40}", version):
        return version[:12], version, True
    refs, head, fresh = remote(source)
    if version == "recommended":
        version = head
    for name in (f"refs/heads/{version}", f"refs/tags/{version}^{{}}", f"refs/tags/{version}"):
        if name in refs:
            return version, refs[name], fresh
    if re.fullmatch("[0-9a-f]{7,39}", version):
        if commit := next((commit for commit in refs.values() if commit.startswith(version)), None):
            return commit[:12], commit, fresh
        raise KernelError(f"Write the whole commit, with all 40 letters and numbers, instead of {version}.")
    raise KernelError(f'The source code of the kernel has no version called "{version}". Choose another one, or write "recommended".')


# ---- Models ----


@dataclass(frozen=True)
class Target:
    """A kernel for one group of models."""
    key: str  # As in the name of Raspberry Pi's package, such as v8
    label: str
    system: str  # arm64 or armhf, what the image is

    @property
    def folder(self) -> str:
        return f"{self.system}-{self.key}"

    @property
    def chips(self) -> tuple[str, ...]:
        return CHIPS.get(self.key) or tuple(re.findall(r"^\d+", self.key))

    @property
    def options(self) -> tuple[str, str]:
        """Where Raspberry Pi's own options are: the architecture and the file."""
        if known := DEFAULTS.get(self.key):
            return known
        names = [(arch, f"bcm{self.key}") for arch in (("arm64", "arm") if self.system == "arm64" else ("arm", "arm64"))]
        return next((name for name in names if options_file(*name).exists()), names[0])


def options_file(arch: str, name: str) -> Path:
    return place("linux", "arch", arch, "configs", f"{name}_defconfig")


def targets(arch: str, version: str = "newest", pigen: str = "newest") -> list[Target]:
    """Of the pi-gen that the image is made with, as in choose_pigen in build.py, but only what is on this computer."""
    folders = () if (version, pigen) == ("newest", "tested") else (build.WORK / "pi-gen" / f"{version}-{arch}", build.WORK / "pi-gen" / arch)
    # The newest one can have another version already
    found = (folder for folder in folders if (folder / ".complete").exists() and version in ("newest", build.release_of(folder)))
    pigen = next(found, build.tested_pigen(arch)[0])
    try:
        text = (pigen / "stage0/02-firmware/01-packages").read_text()
    except OSError:
        text = ""
    keys = re.findall(r"(?m)^\s*linux-image-rpi-([a-z0-9-]+)", text) or [key for system, key in MODELS if system == arch]
    return [Target(key, MODELS.get((arch, key), f"Kernel {key}"), arch) for key in dict.fromkeys(keys)]


def models(arch: str, version: str = "newest", pigen: str = "newest") -> list[dict[str, str]]:
    """version is that of Raspberry Pi OS. An older one can have other models."""
    return [{"key": target.key, "label": target.label} for target in targets(arch, version, pigen)]


def every_target(values: Values) -> list[Target]:
    return targets(values["ARCH"], values["OS_VERSION"], values["PIGEN_VERSION"])


def chosen_targets(values: Values) -> list[Target]:
    every = every_target(values)
    wanted = split_list(values["KERNEL_MODELS"])
    if unknown := [key for key in wanted if key not in {target.key for target in every}]:
        raise KernelError(f"There is no kernel called {' or '.join(unknown)} for this image. Choose from: {', '.join(target.key for target in every)}.")
    return [target for target in every if not wanted or target.key in wanted]


# ---- The options you chose ----


class Text(str):
    """The value of an option that is a text, also when it looks like a number."""


def parse_options(text: str) -> dict[str, str]:
    """From kernel.config or a complete .config. The names are without CONFIG_."""
    options: dict[str, str] = {}
    for line in text.splitlines():
        if off := re.fullmatch(r"\s*#\s*(?:CONFIG_)?([A-Za-z0-9_]+) is not set\s*", line):
            options[off[1]] = "n"
        elif found := re.fullmatch(r"\s*(?:CONFIG_)?([A-Za-z0-9_]+)\s*=\s*(.*?)\s*", line):
            name, value = found.groups()
            quoted = re.fullmatch(r'"((?:[^"\\]|\\.)*)"', value)
            options.pop(name, None)  # The last one counts, also for the order
            options[name] = Text(re.sub(r"\\(.)", r"\1", quoted[1])) if quoted else value
    return options


def option_line(name: str, value: str) -> str:
    if value == "n" and not isinstance(value, Text):
        return f"# CONFIG_{name} is not set\n"
    if not isinstance(value, Text) and re.fullmatch(r"[ym]|-?\d+|0[xX][0-9a-fA-F]+", value):
        return f"CONFIG_{name}={value}\n"
    escaped = re.sub(r'(["\\])', r"\\\1", value)
    return f'CONFIG_{name}="{escaped}"\n'


def strange_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#") and not parse_options(line)]


def options_text(project: Path) -> str:
    path = project / OPTIONS_FILE
    return read_text(path).decode("utf-8", "replace") if path.is_file() else ""


def read_options(project: Path) -> dict[str, str]:
    return parse_options(options_text(project))


def write_options(project: Path, options: dict[str, str]) -> None:
    path = project / OPTIONS_FILE
    if options:
        save(path, "# The options that you changed in the kernel. All others are the ones Raspberry Pi uses.\n"
             + "".join(option_line(name, value) for name, value in sorted(options.items())))
        give_folder(project, path.parent)
    else:
        path.unlink(missing_ok=True)


def fixed(target: Target) -> dict[str, str]:
    """The Pi finds the right kernel by the end of its name."""
    return {"LOCALVERSION": Text(f"-studio-rpi-{target.key}"), "LOCALVERSION_AUTO": "n"}


def combine(base: str, options: dict[str, str]) -> str:
    """A .config with other options. They come last, because of two options that exclude each other the last one counts."""
    kept = "".join(f"{line}\n" for line in base.splitlines() if not parse_options(line).keys() & options.keys())
    return kept + "".join(option_line(name, value) for name, value in options.items())


# ---- Own patches ----


def patches(project: Path) -> list[Path]:
    folder = project / "customize/kernel"
    return sorted(path for path in folder.glob("*.patch") if path.is_file() and not path.name.startswith("."))


def fingerprint(paths: Iterable[Path]) -> str:
    return hashlib.sha256(b"".join(path.name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest() for path in paths)).hexdigest()


def check_files(project: Path) -> list[str]:
    """What may be a mistake in customize/kernel."""
    notes = [f'"{line[:60]}" in {OPTIONS_FILE} isn\'t a kernel option, so it does nothing. An option looks like CONFIG_BTRFS_FS=y' for line in strange_lines(options_text(project))[:3]]
    folder = project / "customize/kernel"
    others = [path.name for path in sorted(folder.glob("*")) if path.suffix.lower() in (".diff", ".patch", ".txt") and path not in patches(project) and not path.name.startswith(".")]
    return notes + [f"customize/kernel/{name} isn't used. The name of a patch has to end with .patch" for name in others]


# ---- Tools and source code ----


def get_tools(job: Job, proxy: str = "") -> None:
    """Installs the compilers in this container. The packages are kept, so the next container doesn't need internet for them."""
    asked = subprocess.run(["dpkg-query", "-W", "-f", "${Package} ${db:Status-Status}\n", *TOOLS], capture_output=True, text=True)
    if {f"{name} installed" for name in TOOLS} <= set(asked.stdout.splitlines()):
        return
    job.step("Installing the tools to build a kernel")
    codename = platform.freedesktop_os_release().get("VERSION_CODENAME", "debian")
    folder = place("tools", f"{codename}-{platform.machine()}")
    for name in ("lists", "archives"):
        (folder / name / "partial").mkdir(parents=True, exist_ok=True)
    apt = [*build.APT, "-o", f"Dir::State::Lists={folder}/lists", "-o", f"Dir::Cache::Archives={folder}/archives", "-o", "APT::Keep-Downloaded-Packages=true",
           *(["-o", f"Acquire::http::Proxy={proxy}"] if proxy else [])]
    failed = "Couldn't install the tools to build a kernel. Check your internet connection and try again."
    environment = tidy_environment(DEBIAN_FRONTEND="noninteractive")
    install = [*apt, *build.INSTALL, *TOOLS]
    with suppress(KernelError):
        job.run(*build.REPAIR, failed=failed, environment=environment)
    if (folder / ".complete").exists():
        with suppress(KernelError):  # The kept packages may be too old for a new version of this container
            job.run(*install, failed=failed, environment=environment)
            return
        (folder / ".complete").unlink()
    job.run(*apt, "update", failed=failed, environment=environment)
    job.run(*install, failed=failed, environment=environment)
    (folder / ".complete").touch()
    subprocess.run([*apt, "autoclean"], capture_output=True, env=environment)


def get_source(source: str, name: str, commit: str, own: list[Path], job: Job) -> Path:
    """Linux at this commit, with your patches. Only downloads what isn't there yet."""
    folder = place("linux")
    marker = folder / ".git/studio.json"  # Says what is there now. Empty as long as it isn't complete
    wanted = {"commit": commit, "patches": fingerprint(own)}
    if read_json(marker) == wanted:
        return folder

    def git(*command: str | Path, failed: str) -> list[str]:
        return job.run("git", "-C", folder, *command, failed=failed)

    broken = "The source code of the kernel couldn't be prepared."
    folder.mkdir(parents=True, exist_ok=True)
    for left in (*folder.glob(".git/*.lock"), *folder.glob(".git/refs/studio/*.lock"), *folder.glob(".git/objects/pack/tmp_*")):
        left.unlink()  # From a download that was stopped. Nothing else uses this folder
    if not marker.exists():
        shutil.rmtree(folder / ".git", ignore_errors=True)
        job.run("git", "init", "--quiet", folder, failed=broken)
        # Versions that aren't used any more are removed when there are a few downloads
        for option in ("gc.autoPackLimit=6", "gc.autoDetach=false", "gc.pruneExpire=now", "gc.reflogExpireUnreachable=now", "core.logAllRefUpdates=false"):
            git("config", *option.split("="), failed=broken)
    save(marker, "{}")

    if commit not in (before := saved_versions(folder)):
        job.step("Downloading the source code of Linux")
        # Only the differences with the versions that are there already
        git("fetch", "--progress", "--depth", "1", "--no-tags", "--", source, f"+{commit}:refs/studio/{commit}",
            failed=f"The source code of the kernel ({name}) couldn't be downloaded. Check your internet connection and try again.")
        for old in before[1:]:  # The last one stays, for going back and forth between two
            git("update-ref", "-d", f"refs/studio/{old}", failed=broken)
    job.step("Preparing the source code")
    git("-c", "advice.detachedHead=false", "checkout", "--force", "--quiet", "--detach", commit, failed=broken)
    git("clean", "-ffdxq", failed=broken)
    for path in own:
        job.say(f"Adding {path.name}")
        job.run("patch", "--strip=1", "--forward", "--batch", "--no-backup-if-mismatch", "--reject-file=-", "--input", path.resolve(), folder=folder,
                failed=f"Your patch customize/kernel/{path.name} doesn't fit this version of the kernel ({name}). Get it for this version, choose another version, or remove the patch.")
    save(marker, json.dumps(wanted))
    return folder


def saved_versions(folder: Path) -> list[str]:
    """The commits that were downloaded completely, newest first."""
    found = build.git("-C", folder, "for-each-ref", "--sort=-committerdate", "--format=%(refname:lstrip=2)", "refs/studio", seconds=60)
    return found.split()


def linux_version(folder: Path) -> str:
    """Such as 6.18.70, from the top of the Makefile."""
    parts = dict(re.findall(r"(?m)^(VERSION|PATCHLEVEL|SUBLEVEL|EXTRAVERSION)[ \t]*=[ \t]*(\S*)", (folder / "Makefile").read_text(errors="replace")[:2000]))
    return ".".join(parts.get(name) or "0" for name in ("VERSION", "PATCHLEVEL", "SUBLEVEL")) + parts.get("EXTRAVERSION", "")


class Tree:
    """The source code together with a folder for one kernel, in which everything is made."""

    def __init__(self, target: Target, folder: Path, name: str, job: Job):
        self.target, self.folder, self.name, self.job = target, folder, name, job
        self.arch, self.options = target.options
        self.source = place("linux")
        self.config = folder / ".config"
        # What was compiled for another version or by another compiler gives strange mistakes. ccache still has most of it
        version = linux_version(self.source)
        if [int(number) for number in re.findall(r"\d+", version)] < list(OLDEST):
            raise KernelError(f"{name} is Linux {version}, which is too old to build here. Choose version {'.'.join(map(str, OLDEST))} or a newer one.")
        mark = f"{version.rsplit('.', 1)[0]} {platform.freedesktop_os_release().get('VERSION_CODENAME')} {platform.machine()}"
        if not (folder / "studio-version").exists() or (folder / "studio-version").read_text() != mark:
            shutil.rmtree(folder, ignore_errors=True)
            save(folder / "studio-version", mark)

    def environment(self) -> dict[str, str]:
        ccache = {"CCACHE_DIR": str(place("ccache")), "CCACHE_MAXSIZE": "8G"}
        # So 32-bit programs get their quick way to ask for the time on a 64-bit kernel too, like with Raspberry Pi's
        other = {"CROSS_COMPILE_COMPAT": COMPILERS["arm"]} if self.arch == "arm64" else {}
        # An empty LOCALVERSION: no + behind the name of the kernel
        return tidy_environment(ARCH=self.arch, CROSS_COMPILE=COMPILERS[self.arch], LOCALVERSION="", KBUILD_BUILD_USER="studio", KBUILD_BUILD_HOST="pi-image", **ccache, **other)

    def make(self, *goals: str, failed: str, **more: str) -> list[str]:
        return self.job.run("make", "--no-print-directory", "-C", self.source, f"O={self.folder}", f"CC=ccache {COMPILERS[self.arch]}gcc", *goals,
                            failed=failed, environment=self.environment() | more)

    def defaults(self) -> str:
        """Raspberry Pi's own options for this version, as a complete .config."""
        if not options_file(self.arch, self.options).exists():
            what = f"the {self.target.label}" if self.target.key in DEFAULTS else f"models with the kernel {self.target.key}"
            raise KernelError(f"{self.name} has no kernel for {what}. Choose another version, or only other models.")
        self.make("-s", f"{self.options}_defconfig", failed="The options of the kernel couldn't be read.")
        return self.config.read_text(errors="replace")

    def choose(self, options: dict[str, str]) -> list[str]:
        """Writes the .config with your options. Returns what this kernel doesn't do as you asked, in plain words."""
        self.config.write_text(combine(self.defaults(), options | fixed(self.target)))
        self.make("-s", "olddefconfig", failed="The options of the kernel couldn't be read.")
        result = parse_options(self.config.read_text(errors="replace"))
        refused = {name: value for name, value in options.items() if name not in fixed(self.target) and result.get(name, "n") != value}
        return [f"This kernel always has the name -studio-rpi-{self.target.key}, so your own {name} was left out." for name in options if name in fixed(self.target)] \
            + self.explain(refused, result) if refused or options.keys() & fixed(self.target).keys() else []

    def explain(self, refused: dict[str, str], result: dict[str, str]) -> list[str]:
        known = self.known(refused)
        notes, items = [], None
        if known:
            with suppress(KernelError), Program.make(self) as program:  # Only to say why, so the build goes on without it
                program.ask("base", self.config)
                items = program.named(known)
        for name, value in refused.items():
            item = (items or {}).get(name, {})
            if name not in known:
                if value != "n":
                    notes.append(f"This kernel has no option CONFIG_{name}, so it was left out.")
            elif value == "n":
                notes.append(f"CONFIG_{name} stays on" + (f", because {item['by']} needs it." if item.get("by") else ". This kernel always has it."))
            elif result.get(name, "n") == "n":
                why = f"it needs {item['needs']}" if item.get("needs") else "it can't be chosen by itself. Other options switch it on" if items is not None and not item \
                    else "it doesn't go together with your other options"
                notes.append(f"CONFIG_{name} was left out, because {why}.")
            else:
                notes.append(f"CONFIG_{name} became {result[name]} instead of {value}, because this kernel doesn't allow that.")
        return notes

    def known(self, names: Iterable[str]) -> set[str]:
        """Which options this version has at all."""
        found = subprocess.run(["grep", "-rhoE", "--include=Kconfig*", rf"^\s*(menu)?config\s+({'|'.join(names)})\s*$", self.source],
                               capture_output=True, text=True, errors="replace").stdout
        return {line.split()[-1] for line in found.splitlines()}


# ---- The menu ----


class Program:
    """builder/kernel/menu.c, linked with the parser of this kernel. Every question gets one answer."""

    @classmethod
    def make(cls, tree: Tree) -> "Program":
        """Raises KernelError when a new version of Linux has changed too much."""
        failed = "The options of this version can't be shown, because it's newer than this project knows. You can still build it, also with the options you chose before."
        parser = tree.source / "scripts/kconfig"
        saved, binary = tree.folder / "studio-environment", tree.folder / "studio-menu"
        # The options depend on the compiler and more, which the Makefiles find out. This writes down
        # everything that "make menuconfig" would get.
        target = "studio-config: ; $(if $(Kconfig),@KCONFIG_FILE=$(Kconfig) env -0 > $(STUDIO_ENVIRONMENT),@$(MAKE) $(build)=scripts/kconfig $@)"
        saved.unlink(missing_ok=True)
        tree.make("-s", f"--eval={target}", f"STUDIO_ENVIRONMENT={saved}", "studio-config", failed=failed)
        objects = [path for path in sorted((tree.folder / "scripts/kconfig").glob("*.o")) if path.name != "conf.o"]
        tree.job.run("gcc", "-O1", "-w", "-I", parser, "-I", tree.source / "scripts/include", "-I", tree.folder / "scripts/kconfig", "-o", binary,
                     BUILDER / "kernel/menu.c", *objects, failed=failed)
        try:
            environment = dict(line.split("=", 1) for line in saved.read_text(errors="surrogateescape").split("\0") if "=" in line)
            return cls([str(binary), environment.pop("KCONFIG_FILE")], tree.folder, environment)
        except (OSError, KeyError):
            raise KernelError(failed) from None

    def __init__(self, command: list[str], folder: Path, environment: dict[str, str]):
        with open(folder / "studio-messages", "w") as messages:
            self.process = subprocess.Popen(command, cwd=folder, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=messages, start_new_session=True)
        self.menus: list[list] = []
        try:
            self.answer()
            self.menus = self.ask("index")
        except BaseException:
            self.close()
            raise
        self.places: dict[str, list[int]] = {}  # An option can be in the menu more than once
        self.group: dict[str, int] = {}  # Of an option that is one of a choice
        for number, name, _label, choice in self.menus:
            if name:
                self.places.setdefault(name, []).append(number)
                if choice:
                    self.group[name] = choice

    def __enter__(self) -> "Program":
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def answer(self) -> dict | list:
        try:
            answer = json.loads(self.process.stdout.readline())
        except (OSError, ValueError):
            raise KernelError(CLOSED) from None
        if isinstance(answer, dict) and "error" in answer:
            raise KernelError("The kernel doesn't have this menu or option.")
        return answer

    def ask(self, *words: object) -> dict | list:
        try:
            self.process.stdin.write(" ".join(map(str, words)).encode() + b"\n")
            self.process.stdin.flush()
        except (OSError, ValueError):
            raise KernelError(CLOSED) from None
        return self.answer()

    def values(self, names: Iterable[str]) -> dict[str, str | None]:
        return self.ask("values", *names)

    def named(self, names: Iterable[str]) -> dict[str, dict]:
        """The options with these names. Of an option with several places, the place where you can change it."""
        found: dict[str, dict] = {}
        for item in self.ask("items", *(number for name in names for number in self.places.get(name, []))):
            if item["name"] not in found or found[item["name"]]["locked"] and not item["locked"]:
                found[item["name"]] = item
        return found

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        for pipe in (self.process.stdin, self.process.stdout):
            with suppress(OSError):
                pipe.close()


@dataclass(frozen=True)
class Quick:
    """A friendly switch for a few options together."""
    key: str
    label: str
    help: str
    options: dict[str, str]
    models: tuple[str, ...] | None = None


QUICK = (
    Quick("realtime", "Real time", "Reacts within a fraction of a millisecond, for motors, machines and live audio. Everything else gets a little slower.", {"PREEMPT_RT": "y"}),
    Quick("timer", "Faster timer", "Looks 1000 times per second if a program has to wait or go on. Smoother for games and audio, but it uses a little more power.", {"HZ_1000": "y"}),
    Quick("pages", "Memory pages of 4 KB", "For programs that don't work with the larger pages of the Pi 5, such as Wine and some databases. Everything else gets a little slower.",
          {"ARM64_4K_PAGES": "y"}, ("2712",)),
    Quick("disks", "Disks of old computers", "Reads the disks of Amiga, BeOS, BSD, Minix, OS/2 and QNX.",
          dict.fromkeys(("AFFS_FS", "BEFS_FS", "HPFS_FS", "MINIX_FS", "QNX4FS_FS", "QNX6FS_FS", "UFS_FS", "ROMFS_FS"), "m")),
    Quick("network", "More for routers", "Encryption between network cards (MACsec), GENEVE tunnels, several network ports as one (team), and quicker packets for programs (XDP).",
          {**dict.fromkeys(("MACSEC", "GENEVE", "NET_TEAM", "NET_TEAM_MODE_ACTIVEBACKUP", "NET_TEAM_MODE_LOADBALANCE", "NET_TEAM_MODE_ROUNDROBIN", "NET_SCH_FQ_PIE"), "m"), "XDP_SOCKETS": "y"}),
    Quick("problems", "Find problems", "For people who write programs or drivers: follow what the kernel and programs do, step by step.",
          dict.fromkeys(("DYNAMIC_DEBUG", "KPROBES", "KPROBE_EVENTS", "UPROBE_EVENTS", "FUNCTION_TRACER", "FTRACE_SYSCALLS", "BPF_SYSCALL"), "y")),
)


class Menu:
    """The options of one kernel, for one group of models. Every change is saved in kernel.config."""

    def __init__(self, project: Path, target: Target, folder: Path, defaults: str, program: Program, about: dict):
        self.project, self.target, self.program, self.about = project, target, program, about
        self.held = ExitStack()  # What has to be let go at the end
        self.busy = threading.RLock()
        self.file = folder / "studio.config"
        self.base = combine(defaults, fixed(target))
        self.options = {name: value for name, value in read_options(project).items() if name not in fixed(target)}
        self.file.write_text(self.base)
        program.ask("base", self.file)
        self.offered = {quick.key: options for quick in QUICK if (options := self.possible(quick))}
        self.load_options(self.options)
        program.ask("changed")

    @classmethod
    def open(cls, values: Values, project: Path, emit: Emit, model: str = "", stop: threading.Event | None = None) -> "Menu":
        """Takes a few minutes the first time. Set stop, or raise Stopped in emit, to stop it."""
        job = Job(emit, stop=stop)
        every = chosen_targets(values)
        target = next((target for target in every if target.key == model), None if model else every[0])
        if not target:
            raise KernelError(f"There is no kernel called {model} in this image.")
        with ExitStack() as held:
            held.enter_context(alone("menu"))
            job.step("Looking for the version")
            address, version = values["KERNEL_SOURCE"] or KERNEL_SOURCE, values["KERNEL_VERSION"] or "recommended"
            name, commit, fresh = find_commit(address, version)
            get_tools(job, values["APT_PROXY"])
            source = get_source(address, name, commit, patches(project), job)
            job.step("Reading the options")
            tree = Tree(target, place("menu", target.folder), name, job)
            defaults = tree.defaults()
            program = held.enter_context(Program.make(tree))
            about = {"version": linux_version(source), "name": name, "commit": commit, "model": target.key, "fresh": fresh,
                     "models": [{"key": other.key, "label": other.label} for other in every]}
            menu = cls(project, target, tree.folder, defaults, program, about)
            job.check()
            menu.held = held.pop_all()
            return menu

    def close(self) -> None:
        with suppress(OSError):
            self.program.process.kill()  # Also ends a question that another thread is asking
        with self.busy:
            self.held.close()

    # What there is to see

    def info(self) -> dict:
        with self.busy:
            return self.about | {"visible": self.program.ask("info")["visible"]}

    def finish(self, item: dict) -> dict:
        """What the C program doesn't know."""
        item["options"] = [self.finish(option) for option in item.get("options", [])]
        item["chosen"] = item["name"] in self.options or any(option["chosen"] for option in item["options"])
        if item["name"] in fixed(self.target):
            item |= {"locked": True, "allowed": [item["value"]] if item["allowed"] else []}
        if item["kind"] != "choice":
            del item["options"]
        return item

    def page(self, id: int = 0) -> dict:
        with self.busy:
            page = self.program.ask("page", int(id))
            page["items"] = [self.finish(item) for item in page["items"]]
            return page

    def search(self, text: str) -> dict:
        """The best ones first. All words have to be in the name or the text."""
        words = [word.removeprefix("config_") for word in text.lower().split()][:8]
        found = []
        for number, name, label, _choice in self.program.menus if words else []:
            low_name, low_label = (name or "").lower(), label.lower()
            if not all(word in low_name or word in low_label for word in words):
                continue
            whole, first = "_".join(words), words[0]
            rank = (0 if whole == low_name else 1 if low_name.startswith(whole) else 2 if re.search(rf"\b{re.escape(' '.join(words))}\b", low_label) else
                    3 if all(re.search(rf"(?:\b|_){re.escape(word)}", f"{low_name} {low_label}") for word in words) else 4)
            found.append((rank, not low_label.startswith(first), len(low_name or low_label), number))
        found.sort()
        with self.busy:
            items: dict[object, dict] = {}
            for item in self.program.ask("items", *(entry[-1] for entry in found[:200])) if found else []:
                key = item["name"] or item["id"]
                if key not in items or items[key]["locked"] and not item["locked"]:
                    items[key] = item
            return {"items": [self.finish(item) for item in list(items.values())[:100]], "more": len(items) > 100 or len(found) > 200}

    def chosen(self) -> dict:
        """What you changed, and the names that this version doesn't have."""
        with self.busy:
            items = self.program.named(self.options)
            return {"items": [self.finish(items[name]) for name in sorted(items)], "missing": sorted(self.options.keys() - self.program.places.keys())}

    def help(self, name: str) -> dict:
        with self.busy:
            item = self.item(name)
            answer = self.program.ask("help", item["id"])
            return {"name": name, "label": item["label"], "text": answer["text"].strip("\n"), "needs": answer["needs"], "by": item["by"],
                    "where": " > ".join(page["title"] for page in item["path"][1:])}

    def item(self, name: str) -> dict:
        if not (found := self.program.named([name])):
            raise KernelError(f"This kernel has no option called {name}.")
        return found[name]

    # Changing something

    def load_options(self, options: dict[str, str]) -> None:
        self.file.write_text(combine(self.base, options))
        self.program.ask("load", self.file)

    def granted(self, wanted: dict[str, str]) -> bool:
        now = self.program.values(wanted)
        return all(now[name] == value for name, value in wanted.items())

    def without(self, options: dict[str, str], names: Iterable[str]) -> dict[str, str]:
        """Of a choice only one option can be on, so the others go too."""
        groups = {self.program.group[name] for name in names if name in self.program.group}
        return {name: value for name, value in options.items() if name not in names and self.program.group.get(name) not in groups}

    def result(self, options: dict[str, str]) -> dict:
        self.options = options
        write_options(self.project, options)
        return {"changed": self.program.ask("changed"), "options": dict(options)}

    def change(self, wanted: dict[str, str]) -> dict | None:
        """None when this kernel doesn't allow it. Then nothing is changed."""
        options = self.without(self.options, wanted)
        # What is the default anyway isn't written down, so that a new version can have another one
        self.load_options(options)
        now = self.program.values(wanted)
        for more in ({name: value for name, value in wanted.items() if now[name] != value}, wanted):
            self.load_options(options | more)
            if self.granted(wanted):
                return self.result(options | more)
        self.load_options(self.options)
        return None

    def set(self, name: str, value: str) -> dict:
        with self.busy:
            if name in fixed(self.target):
                raise KernelError("The name of the kernel can't be changed, because the Pi finds the right kernel by its name.")
            item = self.item(name)
            value = self.check(item, str(value))
            if result := self.change({name: value}):
                return result
            raise KernelError(f"“{item['label']}” can't be {named_value(value)} together with your other options.")

    def check(self, item: dict, value: str) -> str:
        label = f"“{item['label']}”"
        if item["locked"] and value != item["value"]:
            if item["by"]:
                raise KernelError(f"{label} stays on, because {item['by']} needs it.")
            raise KernelError(f"{label} can't be changed now. It needs: {item['needs']}." if item["needs"] else f"{label} can't be changed in this kernel.")
        if item["type"] in ("bool", "tristate"):
            if value not in item["allowed"]:
                if value == "n" and item["name"] in self.program.group:
                    raise KernelError(f"One of these has to be on. Choose another one instead of {label}.")
                if value == "n" and item["by"]:
                    raise KernelError(f"{label} stays on, because {item['by']} needs it.")
                needs = self.program.ask("help", item["id"])["needs"]
                raise KernelError(f"{label} can only be a module, unless these are built in: {needs}." if value == "y" and needs else
                                  f"{label} can't be {named_value(value)}.")
            return value
        if item["type"] == "string":
            if len(value) > 2000 or re.search(r"[\x00-\x1f\x7f]", value):
                raise KernelError(f"{label} has to be one line of text.")
            return Text(value)
        value = value.strip()
        base = 16 if item["type"] == "hex" else 10
        if not re.fullmatch(r"0[xX][0-9a-fA-F]+" if base == 16 else r"-?\d+", value):
            raise KernelError(f"{label} has to be a number" + (" that starts with 0x." if base == 16 else "."))
        if item["range"] and not int(item["range"][0], base) <= int(value, base) <= int(item["range"][1], base):
            raise KernelError(f"{label} has to be from {item['range'][0]} to {item['range'][1]}.")
        return value if base == 16 else str(int(value))

    def reset(self, name: str | None = None) -> dict:
        with self.busy:
            return self.replace(self.without(self.options, [name]) if name else {})

    def replace(self, options: dict[str, str]) -> dict:
        """Takes your options as they are, also what only matters for another model or version of the kernel."""
        with self.busy:
            options = {name: value for name, value in options.items() if name not in fixed(self.target)}
            self.load_options(options)
            return self.result(options)

    def load(self, text: str) -> dict:
        """Takes over the options from a file, also from a complete .config. Only those that differ from the defaults are kept."""
        wanted = {name: value for name, value in parse_options(text).items() if name not in fixed(self.target)}
        if not wanted:
            raise KernelError("There are no kernel options in this file. Choose a file such as .config, with lines such as CONFIG_BTRFS_FS=y")
        with self.busy:
            self.load_options({})
            defaults = self.program.values(wanted)
            unknown = sorted(name for name, value in wanted.items() if defaults[name] is None and value != "n")
            # Not those without a line in the menu: they follow from the others
            wanted = {name: value for name, value in wanted.items() if name in self.program.places and not (value == "n" and name in self.program.group)}
            options: dict[str, str] = {}
            # First those that can be changed right away. Then the others often are right by themselves
            missing = {name: value for name, value in wanted.items() if defaults[name] != value}
            missing = {name: missing[name] for name, item in self.program.named(missing).items() if not item["locked"]} or missing
            while missing.keys() - options.keys():
                options |= missing
                self.load_options(options)
                now = self.program.values(wanted)
                missing = {name: value for name, value in wanted.items() if now[name] != value}
            # What this kernel doesn't allow would only give notes in every build
            left_out = sorted(name for name, value in missing.items() if value == "n" or now[name] == "n")
            options = {name: value for name, value in options.items() if name not in left_out}
            self.load_options(options)
            return {"chosen": len(options), "unknown": unknown, "left_out": left_out} | self.result(options)

    def export(self) -> str:
        """A complete .config, for example to build the same kernel somewhere else."""
        with self.busy:
            path = self.file.with_name("studio-export")
            self.program.ask("write", path)
            return path.read_text(errors="replace")

    # The friendly switches

    def possible(self, quick: Quick) -> dict[str, str] | None:
        """The options of a switch that this kernel has and allows. None when there is nothing to switch."""
        options = {name: value for name, value in quick.options.items() if name in self.program.places}
        if not options or quick.models and self.target.key not in quick.models or self.granted(options):
            return None
        self.load_options(options)
        now = self.program.values(options)
        self.load_options({})
        return {name: value for name, value in options.items() if now[name] == value} or None

    def quick(self) -> list[dict]:
        with self.busy:
            return [{"key": quick.key, "label": quick.label, "help": quick.help, "on": self.is_on(quick.key)} for quick in QUICK if quick.key in self.offered]

    def is_on(self, key: str) -> bool:
        now = self.program.values(self.offered[key])
        return all(now[name] in (value, "y") for name, value in self.offered[key].items())

    def set_quick(self, key: str, on: bool) -> dict:
        with self.busy:
            if key not in self.offered:
                raise KernelError("This kernel doesn't have that.")
            if not on:
                return self.replace(self.without(self.options, self.offered[key]))
            if result := self.change(self.offered[key]):
                return result
            raise KernelError("This doesn't go together with your other options. Set some of them back first.")


def named_value(value: str) -> str:
    return {"y": "on", "n": "off", "m": "a module"}.get(value, value)


# ---- Building ----


class Kernels:
    """The kernels for an image. Looks at the start which ones have to be built, and which are ready from the last time."""

    def __init__(self, values: Values, project: Path, flavours: list[str] | None = None):
        self.values = values = values if flavours is None else values | {"KERNEL_MODELS": " ".join(flavours)}
        self.project = project
        self.targets, self.every = chosen_targets(values), every_target(values)
        self.source = values["KERNEL_SOURCE"] or KERNEL_SOURCE
        self.name, self.commit, self.fresh = find_commit(self.source, values["KERNEL_VERSION"] or "recommended")
        self.options, self.patches = read_options(project), patches(project)
        chips = sorted(chip for target in self.every for chip in target.chips)  # See other_models
        same = [RECIPE, self.commit, fingerprint(self.patches), chips, sorted((name, value, isinstance(value, Text)) for name, value in self.options.items())]
        self.recipe = hashlib.sha256(json.dumps(same).encode()).hexdigest()
        self.missing = [target for target in self.targets if not self.ready(target)]

    @property
    def steps(self) -> dict[str, tuple[str, int]]:
        """Like STEPS in build.py: a text, and how many seconds it takes the first time."""
        if not self.missing:
            return {}
        each = 3600 * 4 // processors()
        return {"kernel-source": ("Downloading the source code of Linux", 420)} \
            | {f"kernel-{target.key}": (f"Building the kernel for {target.label}", each) for target in self.missing}

    def ready(self, target: Target) -> dict | None:
        """What was written down about the finished package, if it's still the right one."""
        made = read_json(place("packages", target.folder, "made.json"))
        if made.get("recipe") != self.recipe:
            return None
        # Without a file: this version has no kernel for these models. That is only fine when nobody asked for it
        fine = place("packages", target.folder, made["file"]).is_file() if made["file"] else not self.values["KERNEL_MODELS"]
        return made if fine else None

    def finish(self, target: Target, file: str, notes: list[str]) -> None:
        """Writes down what there is now, and removes older packages."""
        folder = place("packages", target.folder)
        save(folder / "made.json", json.dumps({"recipe": self.recipe, "file": file, "notes": notes}))
        for old in folder.glob("*.deb"):
            if old.name != file:
                old.unlink()

    def build(self, emit: Emit, log: Path | None = None) -> list[Path]:
        with alone("build"):
            if not self.fresh:
                emit({"type": "note", "text": f"Couldn't ask {urlsplit(self.source).hostname} for the newest kernel, so this is {self.name} from the last time."})
            if self.missing:
                self.make(emit, log)
            notes: dict[str, list[str]] = {}
            made = [self.ready(target) for target in self.targets]
            for target, about in zip(self.targets, made, strict=True):
                for note in about["notes"]:
                    notes.setdefault(note, []).append(target.label)
            for note, labels in notes.items():
                emit({"type": "note", "text": note if len(labels) == len(self.targets) else f"{note} ({', '.join(labels)})"})
            ready = {target: place("packages", target.folder, about["file"]) for target, about in zip(self.targets, made, strict=True) if about["file"]}
            others = [target.label for target in self.every if target not in ready]
            # The recommended version is the one of the newest Raspberry Pi OS
            same = self.values["KERNEL_VERSION"] in ("", "recommended") and self.values["OS_VERSION"] == "newest" and is_raspberry_pi(self.source)
            if others and (self.patches or not same):
                emit({"type": "note", "text": f"Raspberry Pi's kernel stays for {', '.join(others)}, but with the overlays of your own kernel, because there is one folder for all of them. "
                                              "If a screen or sound card doesn't work there, build your own kernel for it too."})
            return list(ready.values())

    def make(self, emit: Emit, log: Path | None) -> None:
        # The steps of a build have a key. The others are only a line in the log
        job = Job(lambda event: emit({"type": "log", "line": event["label"]} if event["type"] == "step" else event), log)
        emit({"type": "step", "key": "kernel-source"})
        folders = {target: place("build", target.folder, "linux") for target in self.missing}
        needed = 3 * (not place("linux/.git/studio.json").exists()) + sum(4 for folder in folders.values() if not folder.exists())
        if (free := shutil.disk_usage(build.WORK).free // 1024**3) < needed:
            emit({"type": "note", "text": f"Docker has {free} GB of free disk space. Your own kernel may need about {needed} GB."})
        get_tools(job, self.values["APT_PROXY"])
        get_source(self.source, self.name, self.commit, self.patches, job)
        absent = [target for target in self.targets if not options_file(*target.options).exists()]
        left_to_raspberry_pi = absent if not self.values["KERNEL_MODELS"] and len(absent) < len(self.targets) else []
        trees = [Tree(target, folder, self.name, job) for target, folder in folders.items() if target not in left_to_raspberry_pi]
        notes = [tree.choose(self.options) for tree in trees]  # All of them first, so a mistake shows early
        for tree, left_out in zip(trees, notes, strict=True):
            emit({"type": "step", "key": f"kernel-{tree.target.key}"})
            self.package(tree, left_out)
        for target in left_to_raspberry_pi:  # Last, because it removes an older package. A build that fails shouldn't cost you that
            self.finish(target, "", [f"{self.name} doesn't have this kernel, so Raspberry Pi's own stays."])

    def package(self, tree: Tree, notes: list[str]) -> None:
        target, folder = tree.target, tree.folder.parent
        for old in (*folder.glob("*.deb"), *folder.glob("*.changes"), *folder.glob("*.buildinfo")):
            old.unlink()
        # The number rises, so that this package replaces one with the same version of Linux
        version = f"{linux_version(tree.source)}-{datetime.now():%Y%m%d%H%M}"
        yours = " Your own options or patches may be the reason: try it without them." if self.options or self.patches else ""
        tree.make(f"-j{processors()}", "bindeb-pkg", f"KDEB_PKGVERSION={version}", "KDEB_COMPRESS=none", "DPKG_FLAGS=-d", f"KBUILD_DEBARCH={target.system}",
                  DEB_BUILD_PROFILES="pkg.linux-upstream.nokernelheaders pkg.linux-upstream.nokerneldbg",
                  failed=f"The kernel for {target.label} couldn't be built.{yours} The first error is in the lines above.")
        found = [path for path in folder.glob("linux-image-*.deb") if "-dbg_" not in path.name]
        if len(found) != 1:
            raise KernelError(f"The kernel for {target.label} was built, but there is no package with it.")
        place("packages", target.folder).mkdir(parents=True, exist_ok=True)
        path = finish_package(found[0], place("packages", target.folder), target, self.every, tree.job)
        self.finish(target, path.name, notes)
        for old in folder.glob("*.deb"):
            old.unlink()


def processors() -> int:
    """How many files to compile at once. Each one can take about 1 GB of memory."""
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 1024**3
    return max(1, min(len(os.sched_getaffinity(0)), memory + 1))


# Every kernel puts its overlays in the same folder, also a kernel for other models, and new firmware does that again
# for all kernels. So they are put back afterwards: those of your own kernels, and then those for the models that this
# Pi belongs to, because it uses them. That can also be Raspberry Pi's kernel. While an image is made, uname says
# something about another computer. Raspberry Pi's script only takes the newest kernel for the same models.
PUT_BACK = """\
	running="$(uname -r)"
	for image in /boot/vmlinuz-*-studio-rpi-* $(ischroot || echo "/boot/vmlinuz-*-rpi-${running##*-rpi-}"); do
		[ ! -e "$image" ] || DEB_MAINT_PARAMS=configure run-parts --regex=raspi-firmware --arg="${image#/boot/vmlinuz-}" --arg="$image" /etc/kernel/postinst.d || true
	done
"""
ON_TRIGGER = f"""\
#!/bin/sh
if [ "$1" = triggered ]; then
{PUT_BACK}\
	exit 0
fi
"""
TRIGGERS = "interest-noawait /boot\ninterest-noawait /usr/lib/raspi-firmware\n"

# Added to what the package does after it's installed. dpkg doesn't trigger a new package for its own files
AFTER_INSTALL = """\
[ "$1" != configure ] || dpkg-trigger --no-await /boot
newest="$(find /boot -maxdepth 1 -name "vmlinuz-*-rpi-{key}" | sort -V | tail -n 1)"
if [ "$1" = configure ] && [ "$newest" != "/boot/vmlinuz-{version}" ]; then
	echo "Your Pi keeps using the kernel ${{newest#/boot/vmlinuz-}}, because its version is higher. To use this one:"
	echo "  sudo apt purge linux-image-${{newest#/boot/vmlinuz-}}"
	echo "  sudo dpkg-reconfigure linux-image-{version}"
fi
exit 0
"""

# And after it's removed. Raspberry Pi's scripts leave a kernel without drivers in the boot folder when
# there is still another one, so that one gets its place back.
AFTER_REMOVE = """\
if [ "$1" = remove ] && [ -d /etc/kernel/postinst.d ]; then
	newest="$(find /boot -maxdepth 1 -name "vmlinuz-*-rpi-{key}" | sort -V | tail -n 1)"
	[ -z "$newest" ] || DEB_MAINT_PARAMS=configure run-parts --arg="${{newest#/boot/vmlinuz-}}" --arg="$newest" /etc/kernel/postinst.d
{put_back}\
fi
exit 0
"""


def other_models(file: Path, target: Target, every: list[Target]) -> bool:
    """Whether this device tree is for a Pi that starts with another kernel."""
    if target.chips:
        return not file.name.startswith(tuple(f"bcm{chip}" for chip in target.chips))
    return file.name.startswith(tuple(f"bcm{chip}" for other in every for chip in other.chips))


def finish_package(source: Path, folder: Path, target: Target, every: list[Target], job: Job) -> Path:
    """Tells apt what this kernel is, so it can take the place of Raspberry Pi's own and the other way round."""
    work = source.with_suffix("")
    shutil.rmtree(work, ignore_errors=True)
    failed = "The package with the kernel couldn't be made."
    job.run("dpkg-deb", "--raw-extract", source, work, failed=failed)
    control = work / "DEBIAN/control"
    version = source.name.removeprefix("linux-image-").split("_")[0]
    settings = (work / f"boot/config-{version}").read_text(errors="replace")
    studio = f"linux-image-studio-rpi-{target.key}"
    fields = {
        # Programs such as wireguard would otherwise get Raspberry Pi's kernel back
        "Provides": studio + (", wireguard-modules (= 1.0.0)" if re.search("(?m)^CONFIG_WIREGUARD=", settings) else ""),
        # Only one of these at a time. A Pi starts the highest version, also when you want to go back to a lower one
        "Conflicts": f"{studio}, linux-image-rpi-{target.key}",
        "Replaces": studio,
    }
    lines = control.read_text().rstrip("\n").split("\n")
    at = next(number for number, line in enumerate(lines) if line.startswith("Description:"))
    lines[at:at] = [f"{name}: {value}" for name, value in fields.items()]
    control.write_text("\n".join(lines) + "\n")
    for name, more in (("postinst", AFTER_INSTALL), ("postrm", AFTER_REMOVE)):
        script = work / "DEBIAN" / name
        script.write_text(re.sub(r"(?m)^exit 0\s*\Z", "", script.read_text()) + more.format(key=target.key, version=version, put_back=PUT_BACK))
    script = work / "DEBIAN/postinst"
    script.write_text(ON_TRIGGER + script.read_text().removeprefix("#!/bin/sh\n"))
    (work / "DEBIAN/triggers").write_text(TRIGGERS)
    # Those of other models would replace the ones of the kernel that they use
    trees = [path for path in (work / f"usr/lib/linux-image-{version}").rglob("bcm*.dtb") if path.parent.name != "overlays"]
    others = [path for path in trees if other_models(path, target, every)]
    if len(others) < len(trees):  # A new model may have another name than its chip
        for path in others:
            path.unlink()
        if (sums := work / "DEBIAN/md5sums").exists():
            sums.write_text("".join(line for line in sums.read_text().splitlines(True) if (work / line.rstrip("\n").split(maxsplit=1)[1]).exists()))
    # Raspberry Pi's scripts stop without this file, and Linux doesn't put it in its package by itself
    overlays, readme = work / f"usr/lib/linux-image-{version}/overlays", place("linux/arch/arm/boot/dts/overlays/README")
    overlays.mkdir(parents=True, exist_ok=True)
    (overlays / "README").write_bytes(readme.read_bytes() if readme.exists() else b"")
    (overlays / "README").chmod(0o644)
    result = folder / source.name
    job.run("dpkg-deb", "--root-owner-group", "--build", work, folder / "new.partial", failed=failed)
    (folder / "new.partial").replace(result)
    shutil.rmtree(work)
    return result


def build_kernels(values: Values, project: Path, emit: Emit, log: Path | None = None, flavours: list[str] | None = None) -> list[Path]:
    """Builds what isn't ready yet, and returns the .deb files."""
    return Kernels(values, project, flavours).build(emit, log)


def hand_over(packages: list[Path], project: Path) -> list[Path]:
    """Copies the .deb files to output/kernel, to update a Pi that you already have."""
    folder = project / "output/kernel"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("linux-image-*.deb"):
        old.unlink()
    copies = [Path(shutil.copy(path, folder / path.name)) for path in packages]
    give_folder(project, folder)
    return copies
