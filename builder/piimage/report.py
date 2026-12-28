"""The link "Report this" on the page of a build that failed: a new issue on GitHub with the facts filled in.

Issues are public, so what you typed in the settings stays out of it. Everything that looks like an
address, a key or a password does too, because your own scripts can print anything.
"""

import base64
import ipaddress
import json
import re
import shlex
import subprocess
from collections.abc import Iterable, Sequence
from html import escape
from pathlib import Path
from urllib.parse import quote, quote_plus, urlencode

from . import VERSION
from .build import git, release_of, tested_pigen
from .rules import wifi_name, wifi_password
from .settings import KERNEL_SOURCE, SETTINGS, Values

NEW_ISSUE = "https://github.com/orbitalteapot/Pi-Image-Studio/issues/new"
FORM = "problem.yml"  # In .github/ISSUE_TEMPLATE. The names in facts() are the fields in it
REMOVED = "[removed]"
LONGEST_LINE = 300

# Typed by the user, but the same for many people. Every other text is removed, also of settings that don't exist yet
HARMLESS = {"OS_VERSION", "WPA_COUNTRY", "LOCALE_DEFAULT", "KEYBOARD_KEYMAP", "KERNEL_MODELS", "BLANK_MINUTES", "FAN_PIN", "COMPRESSION_LEVEL"}
# Their parts say something about you too, such as the name of your server or laptop
WITH_PARTS = ("PUBKEY_SSH_FIRST_USER", "KIOSK_URL", "APT_PROXY", "KERNEL_SOURCE")
COMMON_PARTS = {"http", "https", "file", "github.com", "gitlab.com", "linux", "localhost", "index.html"}
# Where a build downloads things. Every other address may be yours
PUBLIC = ("debian.org", "raspberrypi.com", "raspberrypi.org", "raspbian.org", "github.com", "githubusercontent.com", "docker.com", "docker.io", "nodesource.com", "tailscale.com", "kernel.org",
          "pypi.org", "pythonhosted.org", "npmjs.org", "ghcr.io", "netplan.io")

# The part called "keep" stays
PATTERNS = [re.compile(pattern, re.IGNORECASE) for pattern in (
    r"-----BEGIN .*",
    r"(?:ssh|ecdsa|sk)-[a-z0-9@.-]+\s+AAAA.*",
    r"AAAA[a-z0-9+/=]{16,}",
    r"rp[a-z]ak_[\w-]+",  # Raspberry Pi Connect
    r"\$(?:y|gy|[1-7][a-z]?)\$[^\s:]+",  # A password as Linux saves it
    r"(?P<keep>--?[\w-]*(?:pass|psk|secret|token|key(?!ring|board))[\w-]*[ =])\S+",
    r"(?P<keep>(?:pass|psk|secret|token|api_?key|credential)[\w-]*[\"']?\s*[:=]).*",  # wifi_password = ..., "token": ...
    r"(?P<keep>://)[^\s/@]+@",
    r"(?P<keep>\bwith url: )\S+",  # Python, about a part of the address
    r"(?:\[removed\]|[\w.+-]+)@(?![\w.-]*\.(?:service|timer|socket|target)\b)[\w-]+(?:\.[\w-]+)*",
    r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b",
    r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}",
    r"(?P<keep>[/\\](?:home|Users)[/\\])[^\s/\\:'\"]+",
    r"(?<![\w/.-])(?![0-9a-f]{40}\b)(?=\S*\d)[a-z0-9+=_-]{40,}",  # Keys and tokens. 40 is the commit of something
)]
IPV6 = re.compile(r"(?<![\w:.])[0-9a-f:]*:[0-9a-f:.]*(?!\w)", re.IGNORECASE)
ADDRESS = re.compile(r"""(?P<keep>\b[a-z][a-z0-9+.-]*://|(?<![\w:/])//)(?P<host>[^\s/:'"]+)[^\s'"]*""", re.IGNORECASE)

# The places where programs write the name of a server, also one without dots such as "nas"
_QUOTE, _HOST = "[('\"\u2018\u201c]*", r"(?P<host>[^\W\d_][\w.-]*|\d[\w-]*[^\W\d][\w.-]*)"
SERVERS = [re.compile(pattern, re.IGNORECASE) for pattern in (
    rf"(?P<keep>\bresolv(?:e|ing)\s+(?:(?:the\s+)?(?:host(?:name)?|server|address|proxy)(?:\s+(?:address|name))?(?:\s+for)?:?\s+{_QUOTE}|[('\"\u2018]|(?=[\w-]+(?:\s\(|\.\.\.)))){_HOST}",
    rf"(?P<keep>\bconnect(?:ing|ed|ion)?\s+(?:to|with|from|(?:closed|reset|refused)\s+by)\s+(?:(?:the\s+)?(?:remote\s+)?(?:host|server|address)\s+)?{_QUOTE}){_HOST}",
    rf"(?P<keep>host(?:name)?['\"]?\s*(?:=|:\s)\s*{_QUOTE}|\b(?:look\s+up|unknown\s+host|bad\s+address|lookup|ENOTFOUND|EAI_AGAIN|resolution\s+for)\s+{_QUOTE}|\b(?:host(?:\s*name)?|added|certificate\s+of|server\s+(?:at|on))\s+['\"\u2018]){_HOST}",
    rf"(?P<keep>\bgetaddrinfo\(|\b(?:ping|traceroute\s+to)\s+(?=[\w-]+\s\()|--- (?=[\w-]+ ping\b)|\b(?:at|tcp|udp)\s+(?!(?:line|Makefile|Kconfig):|\d{{4}}-)(?=[\w-]*[a-z][\w-]*:\d)){_HOST}",
    rf"(?P<keep>\bhost\s+){_HOST}(?=\s+port\b)",
    rf"(?P<keep>(?<![\w.-])){_HOST}(?=(?:\s+(?:port\s+)?\d+)?:\s+(?:Name or service not known|Temporary failure in name resolution|No address associated|nodename nor servname|Unknown host))",
    rf"(?P<keep>['\"]){_HOST}(?=['\"],\s*\d{{2,5}}\b)",  # ('nas', 80)
    rf"(?P<keep>\(){_HOST}(?=\)(?:\||\.\.\.))",  # wget
    rf"(?P<keep>(?<![\w/.-])){_HOST}(?=:/[^/\s])",  # nas:/photos
    rf"(?P<keep>(?<![\w/.-])(?!(?:Get|Hit|Ign|Err|line|Makefile|Kconfig):))(?P<host>[^\W\d_][\w-]*|\d[\w-]*[^\W\d][\w-]*)(?=:\d{{2,5}}\b(?!:))",  # nas:8080, but not main.c:12
)]
# What can come there without being a server
NO_SERVER = {"a", "an", "the", "your", "it", "bus", "d-bus", "system", "server", "host", "hostname", "address", "localhost", "local", "remote", "socket", "port", "docker", "daemon", "key", "dbus", "failed", "removed", "at", "on"}

# Every other word with dots may be a server too, unless it ends like a file, a unit or an error of Python
DOTTED = re.compile(r"(?<![\w-])[\w-]+(?:\.[\w-]+)+")
FILES = set("""asc bak bin buildinfo builtin bz2 cfg changes cnf conf config cpio cpp crt css csv dat db dbg deb defconfig defs desktop diff dsc dtb dtbo dts dtsi elf env example fat fuse gif git gpg gz html ids img ini iso jpeg jpg js json key ko lds list lock log
    lz4 map modinfo nmconnection old order orig otf patch pem php plymouth png postinst postrm preinst prerm pyc rules sample script service sig sock socket sources sqlite svg swap symvers tar target template tgz theme timer
    tmp toml ttf txt udeb unstripped webp whl woff woff2 xml xz yaml yml zst device mount path scope slice automount wants requires""".split())
# These are also the end of an address, such as hansen.sh. In a path it is a file, and these are the names that are in every log
FILES_AND_ADDRESSES = {"ac", "am", "build", "cc", "in", "info", "la", "link", "md", "mk", "network", "new", "pl", "pub", "py", "rs", "sh", "so", "zip"}
KNOWN_FILE = re.compile(r"(?:\d\d-run(?:-chroot)?|build|common|first-boot|functions|prerun|setup)\.sh|lib[\w+-]+\.so|Makefile\.\w+|README\.md|setup\.py", re.IGNORECASE)
PYTHON = re.compile(r"[a-z_][a-z0-9_.]*\.(?:[A-Z]\w*(?:Error|Exception|Warning|Expired|Timeout|Connection)|\w*error)|(?:self|os|sys|subprocess|shutil)\.\w+(?=\()")


def forms(value: str) -> set[str]:
    """All the ways in which programs write the same text."""
    text = json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1], repr(value)[1:-1], escape(value)
    data = base64.b64encode(value.encode()).decode().rstrip("="), value.encode().hex()
    shell = shlex.quote(value)[1:-1] if shlex.quote(value) != value else value, re.sub(r"([^\w@%+=:,./-])", r"\\\1", value), re.sub(r"(\W)", r"\\\1", value, flags=re.ASCII)
    return {value, *text, *data, *shell, quote(value), quote(value, safe=""), quote_plus(value), wifi_name(value), wifi_password(value)["psk"]}


def secrets_of(values: Values, setup: str) -> list[str]:
    found = {setup}
    for name, setting in SETTINGS.items():
        value = values[name].strip()
        if setting.kind == "lines":
            found |= {line.strip() for line in value.split(";")}
        elif setting.kind in ("text", "secret") and value != setting.default and name not in HARMLESS:
            found.add(value)
            if name in WITH_PARTS:
                found |= {part for part in re.split(r"[\s/\\@:,;?&=#\"']+", value) if len(part) > 3 and part.lower() not in COMMON_PARTS}
    return sorted(filter(None, found), key=len, reverse=True)


def cleaner(values: Values, setup: str = ""):
    """A function that removes everything private from a text."""
    private = secrets_of(values, setup)
    # A short one, such as the name "pi" or the password "a", is part of too many other words
    long = {form for value in private if len(value) > 3 for form in forms(value)}
    short = {value for value in private if len(value) <= 3}
    rules = [re.escape(form) for form in sorted(long, key=len, reverse=True)] + [rf"(?<![^\W_]){re.escape(value)}(?![^\W_])" for value in short]
    own = re.compile("|".join(rules), re.IGNORECASE) if rules else None

    def clean(text: str) -> str:
        if own:
            text = own.sub(REMOVED, text)
        for pattern in PATTERNS:
            text = pattern.sub(lambda match: match.groupdict().get("keep", "") + REMOVED, text)
        for pattern in (ADDRESS, *SERVERS):
            text = pattern.sub(lambda match: match[0] if is_public(match["host"]) else match["keep"] + REMOVED, text)
        text = DOTTED.sub(lambda match: match[0] if is_public(match[0]) or is_harmless(match) else REMOVED, text)
        return IPV6.sub(lambda match: REMOVED if is_ipv6(match[0]) else match[0], text)

    return clean


def is_public(host: str) -> bool:
    host = host.lower().rstrip(".")
    return host in NO_SERVER or f".{host}".endswith(tuple(f".{public}" for public in PUBLIC))


def is_harmless(match: re.Match) -> bool:
    """For a word with dots."""
    name, ending = match[0], match[0].rpartition(".")[2].lower()
    if not ending.isalpha() and not ending.startswith("xn--"):
        return True  # A version, or a package such as python3.13-minimal
    if re.fullmatch(r"(?:\d+\.){2,}\w+", name):
        return True  # 1.3.dfsg
    if ending in FILES_AND_ADDRESSES:
        in_path = match.string[max(0, match.start() - 1):match.start()] == "/" and match.string[match.end():match.end() + 1] != "/"  # A folder can have the name of a website
        return bool(KNOWN_FILE.fullmatch(name)) or in_path and name.count(".") == 1
    return ending in FILES or len(ending) == 1 or bool(PYTHON.match(match.string, match.start()))


def is_ipv6(text: str) -> bool:
    try:
        return bool(ipaddress.IPv6Address(text.rstrip(".:") if not text.endswith("::") else text))
    except ValueError:
        return False


def version_of(project: Path) -> str:
    try:  # The folder belongs to someone else than the container, which Git doesn't like
        return f"{VERSION}, commit {git('-c', 'safe.directory=*', '-C', project, 'rev-parse', '--short', 'HEAD', seconds=5).strip()}"
    except (OSError, subprocess.SubprocessError):
        return VERSION  # From a ZIP file, or in the app


def label(values: Values, name: str) -> str:
    return next((text for value, text, _ in SETTINGS[name].options if value == values[name]), "")


def facts(values: Values, project: Path, commit: str, only: str) -> dict[str, str]:
    """Without anything that you typed yourself. A kernel is only named when it's one of Raspberry Pi."""
    version = values["OS_VERSION"]
    if version == "newest":
        version = f"newest (tested with {release_of(tested_pigen(values['ARCH'])[0]) or 'unknown'})"
    kernel = "Raspberry Pi's own"
    if values["KERNEL"] == "custom":
        known = re.fullmatch(r"recommended|rpi-\d+\.\d+\.y|stable_\d{8}|[0-9a-f]{40}", values["KERNEL_VERSION"])
        kernel = f"Built from Raspberry Pi's source, {known[0] if known else 'another version'}" if values["KERNEL_SOURCE"] == KERNEL_SOURCE else "Built from another source"
    return {
        "version": version_of(project),
        "system": "Only the kernel" if only == "kernel" else f"{label(values, 'IMAGE_TYPE')}, {version}",
        "model": label(values, "ARCH"),
        "kernel": kernel,
        "pigen": commit or "Unknown, it didn't get that far",
    }


def link(about: dict[str, str], message: str, lines: Sequence[str], clean, longest: int) -> str:
    """As many of the last lines as fit in an address of this length."""
    lines = [clean(line[:10 * LONGEST_LINE])[:LONGEST_LINE] for line in lines]  # Cleaning a very long one takes minutes
    message = " ".join(clean(message).split())
    fields = {"template": FORM, "title": message[:100], **about, "message": message[:LONGEST_LINE]}

    def address(log: Iterable[str]) -> str:
        return f"{NEW_ISSUE}?{urlencode({**fields, 'log': chr(10).join(log)})}"

    while lines and len(address(lines)) > longest:
        lines = lines[1:]
    return address(lines)
