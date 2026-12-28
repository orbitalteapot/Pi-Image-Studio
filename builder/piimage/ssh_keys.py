"""Public SSH keys, one after another on one line: "ssh-ed25519 AAAA... kari@laptop, ssh-rsa AAAA... kari@pc".

A key that isn't complete looks fine, but SSH ignores it. Then nobody can log in, so this looks inside.
"""

import base64
import re

# A key starts with its type and then a long word. A comment can have a comma or a word such as "ssh-rsa" too
START = re.compile(r"(?:ssh|ecdsa|sk)-[a-z0-9@.-]+\s+(?=AAAA|[A-Za-z0-9+/]{16})")
SEPARATORS = " \t\r\n,;"

# What comes after the type: how many bytes, or None for any length
PARTS = {
    "ssh-ed25519": (32,),
    "ssh-rsa": (None, None),
    "ecdsa-sha2-nistp256": (8, 65),
    "ecdsa-sha2-nistp384": (8, 97),
    "ecdsa-sha2-nistp521": (8, 133),
    "sk-ssh-ed25519@openssh.com": (32, None),
    "sk-ecdsa-sha2-nistp256@openssh.com": (8, 65, None),
}
SMALLEST_RSA = 1024 // 8  # SSH refuses smaller ones

INCOMPLETE = "isn't complete. Copy the whole line again"
STRANGE = "doesn't look like a public key. It should start with ssh-ed25519 or ssh-rsa"


def split(text: str) -> list[str]:
    """The keys, each as one line for the file authorized_keys."""
    starts = [match.start() for match in START.finditer(text)]
    if not starts or text[:starts[0]].strip(SEPARATORS):
        starts.insert(0, 0)
    keys = (" ".join(text[start:end].strip(SEPARATORS).split()) for start, end in zip(starts, [*starts[1:], None]))
    return [key for key in keys if key]


def parts_of(data: bytes) -> list[bytes] | None:
    """Every part has its length in front of it. None when they don't end where the key ends."""
    parts = []
    while data:
        end = 4 + int.from_bytes(data[:4])
        if len(data) < end:
            return None
        parts.append(data[4:end])
        data = data[end:]
    return parts


def problem_with(key: str) -> str | None:
    """What is wrong with one key, or None."""
    if "PRIVATE KEY" in key:
        return "is the private key, which nobody else should have. Use the file that ends in .pub"
    # The comment can be anything on one line, such as azuread\kari@PC. Nothing runs it: build.py and prepare.py pass it on as text
    if not (match := re.fullmatch(r"((?:ssh|ecdsa|sk)-[a-z0-9@.-]+) ([A-Za-z0-9+/=]+)( [^\x00-\x1f\x7f-\x9f]*)?", key)):
        return STRANGE
    kind = match[1]
    if kind == "ssh-dss":
        return "is of an old type (ssh-dss) that SSH doesn't accept any more. Make a new one with ssh-keygen"
    try:
        parts = parts_of(base64.b64decode(match[2], validate=True))
    except ValueError:
        return INCOMPLETE
    if not parts:
        return INCOMPLETE
    if parts[0] != kind.encode():
        return "has something wrong in it. Copy the whole line again"
    # Not every type there will ever be is known here
    expected = PARTS.get(kind)
    if expected and (len(parts) != 1 + len(expected) or any(not part or size not in (None, len(part)) for size, part in zip(expected, parts[1:]))):
        return INCOMPLETE
    if kind == "ssh-rsa" and len(parts[2].lstrip(b"\0")) < SMALLEST_RSA:
        return "is too short to be safe, so SSH doesn't accept it. Make a new one with ssh-keygen"
    return None


def check(text: str) -> str | None:
    keys = split(text)
    for number, key in enumerate(keys, 1):
        if problem := problem_with(key):
            return f"number {number} {problem}" if len(keys) > 1 else problem
    return None if keys else STRANGE
