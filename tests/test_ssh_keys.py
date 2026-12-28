"""Public SSH keys. These were made with ssh-keygen, and the secret halves are gone."""

import base64
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import ProjectTest, settings, values

from piimage import build, prepare, ssh_keys

ED25519 = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIKxxJnMtGbeX+4atBSTg6vIzaZEDQERPp33Rx0zgVTEV kari@laptop"
RSA = ("ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQC4BjHLEI1Wc/5UDpVV3O6rhlkR3wgJewHRYIkbOgLIi8GV6bD0Cj1gYN1QLNO1cw6bDpmOxo9XOMf3hvaDsjWuYtZt"
       "lFbLpQmuFl5uTy2YZLtxg6hPaEbtTUscwI1/bFbnTTsQg1deqzwVAWNEzwJnIj39rX7kDgTaTNwV6U1o4r8OHdwf1QHNS0LDORDzsp48bEtT76GAu7txo5yh5j4io6tKaP"
       "A8gp7wi6YTtZi2js1dFi6++dA2T/aWqaiBD8Crfup+3zm9FbeqPoV7IzOIxPZBShom140iV8mSZaXybgPTjk5s4+geZhUGosY0mhpK4ZyDfWITvtizARIUmWJN my work pc, new")
ECDSA = (
    "ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTYAAABBBHv1K4lH1iYhbx2VkjQO64EweneUvWQ5Eigh2Kr7EnBJqQoJ6fcB7WRy4kpsm17Xsv3mGZmNJ5ZhQfz+/zygPUc= e256",
    "ecdsa-sha2-nistp384 AAAAE2VjZHNhLXNoYTItbmlzdHAzODQAAAAIbmlzdHAzODQAAABhBGkiMoIxVYHqjuEu49kx8y+pmhHGXdpnEr5pHk4s4edD7Gx11K3O78Brjq"
    "A7jdOXixIW5/Ij07CNP7Q8RG6mGdbBe+fkegEBDxG9rpx2gITZ1WPwST1jvc9sfe6tsBD83w== e384",
    "ecdsa-sha2-nistp521 AAAAE2VjZHNhLXNoYTItbmlzdHA1MjEAAAAIbmlzdHA1MjEAAACFBAESFktlrW7jP/dC+HmdmKvVz0V/IxOLWnxFluogmLA+uky7REgHpVdYC+"
    "LLMDXj/bTCzJ4m6vnbXBoxOhKzpOJ+3AF9dhgue3ZgCMoxVrHHKpuJ03Cwy7U68fFlGsN+iu70juanKn6ZJRs7x3hUT9RNspSJikkQsn9sT/i2JWPHPEdU+Q== e521",
)


def made_of(kind: str, *parts: bytes) -> str:
    data = b"".join(len(part).to_bytes(4) + part for part in (kind.encode(), *parts))
    return f"{kind} {base64.b64encode(data).decode()}"


# These need a security key to make
SECURITY_KEYS = (made_of("sk-ssh-ed25519@openssh.com", b"x" * 32, b"ssh:"), made_of("sk-ecdsa-sha2-nistp256@openssh.com", b"nistp256", b"\x04" + b"x" * 64, b"ssh:"))

# Windows writes the first one for a work or school account. The others would make a file if something ran them
COMMENTS = ("azuread\\kari@LAPTOP-7F3", r"CORP\new\tab", "$(touch ran)", "`touch ran`", '"; touch ran; "', "'; touch ran; '", "' $(touch ran) \"", "&& touch ran #", "| touch ran", "> ran",
            "${x:=$(touch ran)}", "a[$(touch ran)]", "Kari's \"new\" laptop $HOME", "Åse 🍓 *", "!!", "100% \\", "-n -e \\c", '"', "'", "\\", "$", "=x")


class Keys(unittest.TestCase):
    def test_accepts_every_type(self):
        for key in (ED25519, RSA, *ECDSA, *SECURITY_KEYS, ED25519.rsplit(" ", 1)[0], made_of("ssh-newer-type@example.com", b"abc", b"")):
            self.assertIsNone(settings.problem_with("PUBKEY_SSH_FIRST_USER", key), key)
            self.assertEqual(ssh_keys.split(key), [key])

    def test_accepts_every_comment(self):
        for comment in COMMENTS:
            key = f"{ED25519.rsplit(' ', 1)[0]} {comment}"
            self.assertIsNone(settings.problem_with("PUBKEY_SSH_FIRST_USER", key), comment)
            self.assertEqual(ssh_keys.split(f"{key}\n{key}"), [key, key])

    def test_several(self):
        keys = [ED25519, RSA, ECDSA[0], SECURITY_KEYS[0]]
        for between in (", ", " ", ",", "; ", "  \t", "\n", "\r\n\r\n"):
            self.assertEqual(ssh_keys.split(between.join(keys)), keys, repr(between))
            self.assertIsNone(ssh_keys.check(between.join(keys)))
        self.assertEqual(ssh_keys.check(f"{ED25519}, {RSA[:200]}"), "number 2 isn't complete. Copy the whole line again")
        # The end of a line that was lost isn't a comment
        self.assertEqual(ssh_keys.split(f"{ED25519}{RSA}"), [ED25519, RSA])
        self.assertIn("number 2 is of an old type", ssh_keys.check(f"{ED25519}, {made_of('ssh-dss', b'x' * 128)}"))
        self.assertEqual(ssh_keys.check(f"hello, {ED25519}"), f"number 1 {ssh_keys.STRANGE}")

    def test_every_cut_is_noticed(self):
        for key in (ED25519, *ECDSA, *SECURITY_KEYS, RSA):
            whole = " ".join(key.split()[:2])
            for length in range(len(whole)):
                self.assertIsNotNone(ssh_keys.check(whole[:length]), whole[:length])

    def test_what_is_wrong(self):
        kind, data = ED25519.split()[:2]
        for key, problem in (
            ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJ me@pc", "isn't complete"), ("ssh-rsa A", "isn't complete"), (f"{kind} {data}AAAA", "isn't complete"),
            (f"ssh-rsa {data}", "something wrong in it"), (made_of("ssh-ed25519", b"x" * 31), "isn't complete"), (made_of("ssh-ed25519"), "isn't complete"),
            (made_of("ssh-rsa", b"\1\0\1", b"\0" + b"x" * 64), "too short"), (made_of("ecdsa-sha2-nistp256", b"nistp256", b"x" * 64), "isn't complete"),
            ("-----BEGIN OPENSSH PRIVATE KEY-----", "is the private key"), (data, "doesn't look like"), (f"{ED25519}\x1b[2J", "doesn't look like"), (", ", "doesn't look like"),
        ):
            self.assertIn(problem, ssh_keys.check(key) or "nothing", key)

    def test_in_config_env(self):
        """One key was all you could have, and more than one can come from an environment variable."""
        loaded = settings.parse(f'PUBKEY_SSH_FIRST_USER="{RSA}"\n').values
        settings.tidy(loaded)
        self.assertEqual(loaded["PUBKEY_SSH_FIRST_USER"], RSA)
        found = values(PUBKEY_SSH_FIRST_USER=f"{ED25519}\n\n{RSA}\n")
        settings.tidy(found)
        self.assertEqual(settings.check(found), {})
        self.assertEqual(settings.parse(settings.render(found)).values["PUBKEY_SSH_FIRST_USER"], f"{ED25519}, {RSA}")

    @unittest.skipUnless(shutil.which("ssh-keygen"), "ssh-keygen isn't here")
    def test_ssh_agrees(self):
        good = [ED25519, RSA, *ECDSA, *SECURITY_KEYS[:1], *(f"{ED25519.rsplit(' ', 1)[0]} {comment}" for comment in COMMENTS)]
        cut = [" ".join(key.split()[:2])[:-8] for key in good]
        with tempfile.TemporaryDirectory() as folder:
            for key in (*good, *cut):
                file = Path(folder, "key.pub")
                file.write_text(key + "\n")
                agrees = subprocess.run(["ssh-keygen", "-l", "-f", file], capture_output=True).returncode == 0
                self.assertEqual(ssh_keys.check(key) is None, agrees, key)


class Comments(ProjectTest):
    """The comment goes through config.env, the environment of pi-gen and a file that Bash reads. It has to stay a text everywhere."""

    SCRIPT = "stage2/01-sys-tweaks/01-run.sh"
    WRITES = 'echo "${PUBKEY_SSH_FIRST_USER}" >"${ROOTFS_DIR}"/home/"${FIRST_USER_NAME}"/.ssh/authorized_keys'  # In SCRIPT of pi-gen

    def bash(self, script: str, **environment: str) -> None:
        empty = self.temporary / "empty"
        empty.mkdir(exist_ok=True)
        environment |= {"PATH": os.environ["PATH"], "HOME": str(empty)}
        result = subprocess.run(["bash", "-euc", script], cwd=empty, env=environment, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stderr, list(empty.iterdir())), (0, "", []))  # The commands in COMMENTS make a file

    def test_nothing_runs(self):
        home = self.temporary / "rootfs/home/kari/.ssh"
        home.mkdir(parents=True)
        keys = [f"{ED25519.rsplit(' ', 1)[0]} {comment}" for comment in (*COMMENTS, " ".join(COMMENTS))]
        chosen = settings.parse(settings.render(values(PUBKEY_SSH_FIRST_USER=", ".join(keys), SPLASH="default"))).values
        settings.tidy(chosen)
        self.assertEqual(settings.check(chosen), {})
        self.bash(self.WRITES, **build.pigen_environment(chosen, self.project, "x", self.temporary, "") | {"ROOTFS_DIR": str(self.temporary / "rootfs")})
        self.assertEqual((home / "authorized_keys").read_text().splitlines(), keys)
        prepare.prepare(chosen, self.project, self.temporary / "prepared")
        self.bash(f'source "{self.temporary}/prepared/settings"; printf %s "$PUBKEY_SSH_FIRST_USER" > "{self.temporary}/found"')
        self.assertEqual((self.temporary / "found").read_text(), ", ".join(keys))

    def test_pigen_still_does_it_like_this(self):
        for pigen in (path.parents[2] for path in Path("/pi-gen").glob(f"*/{self.SCRIPT}")):
            used = [line.strip() for path in pigen.rglob("*") if path.is_file() and path.suffix != ".md" for line in path.read_text(errors="replace").splitlines() if "PUBKEY_SSH_FIRST_USER" in line]
            self.assertEqual(sorted(line for line in used if not line.startswith("echo \"Must")), sorted([
                'if [ -n "${PUBKEY_SSH_FIRST_USER}" ]; then', self.WRITES, "export PUBKEY_SSH_FIRST_USER", 'if [[ "${PUBKEY_ONLY_SSH}" = "1" && -z "${PUBKEY_SSH_FIRST_USER}" ]]; then']))


if __name__ == "__main__":
    unittest.main()
