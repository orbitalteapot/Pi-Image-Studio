import io
import json
import os
import re
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

from support import ROOT, ProjectTest, values

from piimage import cli, settings, terminal


def answering(answers: list[str], secrets: list[str]):
    """Runs with these answers typed in. Returns the patches and what was printed."""
    return mock.patch("builtins.input", side_effect=answers), mock.patch.object(terminal, "getpass", side_effect=secrets), redirect_stdout(io.StringIO())


class Wizard(ProjectTest):
    def ask(self, start: settings.Values, new: bool, answers: list[str], secrets: list[str]) -> settings.Values:
        typed, hidden, printed = answering(answers, secrets)
        with typed as asked, hidden as passwords, printed:
            result = terminal.wizard(start, self.project, new)
        self.assertEqual((asked.call_count, passwords.call_count), (len(answers), len(secrets)), "Not all answers were used")
        return result

    def test_first_time(self):
        found = self.ask(settings.defaults(), True, [
            "",  # Model
            "2",  # Home server
            "Kari", "kari",
            "norge", "",
            "", "Café 🍓",
            "",  # SSH
            "",  # Animation
            "3 99", "3 git", "",
        ], ["one", "two", "p$a \"x\" ", "p$a \"x\" ", "short", "longenough 1", "longenough 1"])
        self.assertEqual(settings.check(found), {})
        expected = {"FIRST_USER_NAME": "kari", "FIRST_USER_PASS": 'p$a "x" ', "WPA_COUNTRY": "NO", "TIMEZONE_DEFAULT": "Europe/Oslo", "KEYBOARD_KEYMAP": "no",
                    "WPA_ESSID": "Café 🍓", "WPA_PASSWORD": "longenough 1", "APPS": "docker cockpit terminal git", "SPLASH": "ring", "ENABLE_SSH": "1"}
        self.assertEqual({name: found[name] for name in expected}, expected)

    def test_enter_keeps_everything(self):
        before = values(TARGET_HOSTNAME="mypi", WPA_ESSID="Home", WPA_PASSWORD="hunter22", APPS="git", ENABLE_I2C="1", SPLASH="wave", ENABLE_SSH="0",
                        TIMEZONE_DEFAULT="Europe/Oslo")
        self.assertEqual(self.ask(before, False, [""] * 10, ["", ""]), before)

    def test_an_image_for_other_people_needs_no_password(self):
        before = values(SHARE_IMAGE="1", FIRST_USER_PASS="")
        self.assertEqual(self.ask(before, False, [""] * 8, []), before)

    def test_another_wifi_network_needs_another_password(self):
        before = values(WPA_ESSID="Home", WPA_PASSWORD="hunter22")
        found = self.ask(before, False, ["", "", "", "", "", "", "Cafe", "y", "", "", ""], ["", ""])
        self.assertEqual((found["WPA_ESSID"], found["WPA_PASSWORD"]), ("Cafe", ""))

    def test_mistakes_in_config_env_can_be_repaired(self):
        found = self.ask(values(WPA_COUNTRY="UK", KEYBOARD_KEYMAP="x"), False, ["", "", "", "", "", "n", "", "", ""], [""])
        self.assertEqual((found["WPA_COUNTRY"], found["KEYBOARD_KEYMAP"]), ("GB", "gb"))
        self.assertEqual(settings.check(found), {})

    def test_old_models_only_get_what_works(self):
        found = self.ask(settings.defaults(), True, ["2", "3", "https://example.com", "https://example.org", "kari", "us", "", "n", "", "", "homeassistant", ""], ["x", "x"])
        self.assertEqual((found["ARCH"], found["KIOSK_URL"], found["APPS"]), ("armhf", "https://example.org", ""))
        self.assertEqual(settings.check(found), {})


class Searching(unittest.TestCase):
    def test_countries(self):
        names = settings.country_names()
        for typed, code in (("no", "NO"), ("Norway", "NO"), ("norw", "NO"), ("united states", "US"), ("niger", "NE")):
            self.assertEqual(terminal.search(typed, names), [code], typed)
        for name, code in terminal.COUNTRY_ALIASES.items():
            self.assertIn(code, names)
            self.assertEqual(terminal.plain(name), name)

    def test_time_zones(self):
        zones = {name: name for name in settings.time_zones()}
        self.assertEqual(terminal.search("oslo", zones), ["Europe/Oslo"])
        self.assertEqual(terminal.search("buenos aires", zones), ["America/Argentina/Buenos_Aires"])


class Screen(io.StringIO):
    """A terminal that remembers what is on it."""

    def isatty(self) -> bool:
        return True

    def lines(self) -> list[str]:
        shown = [""]
        for part in re.split(r"(\x1b\[\d*F|\x1b\[J|\x1b\[K|\n)", self.getvalue()):
            if up := re.fullmatch(r"\x1b\[(\d+)F", part):
                shown = shown[:-int(up[1]) - 1] + [""]  # Good enough: what is below is always drawn again
            elif part == "\n":
                shown.append("")
            else:
                shown[-1] += re.sub(r"\x1b\[[?\d]*[a-zA-Z]", "", part)
        return shown


class ShowingProgress(unittest.TestCase):
    PLAN = {"type": "plan", "reused": False, "steps": [{"key": "stage0", "label": "First", "seconds": 100}, {"key": "stage1", "label": "Second", "seconds": 300}]}

    def show(self, screen: io.StringIO, events: list[dict]) -> terminal.Progress:
        with redirect_stdout(screen), mock.patch.dict(os.environ, {"TERM": "xterm"}), terminal.Progress() as progress:
            for event in events:
                progress(event)
            self.during = screen.lines() if isinstance(screen, Screen) else []
        return progress

    def test_live(self):
        screen = Screen()
        self.show(screen, [self.PLAN, {"type": "step", "key": "stage0", "time": "12:00:00"}, {"type": "note", "text": "Little space"},
                           {"type": "step", "key": "stage1", "time": "12:01:00"}, {"type": "log", "line": "[12:01:01] Unpacking " + "x" * 200}])
        self.assertEqual([line for line in self.during if "First" in line], ["  ✓ First  less than a minute"])
        self.assertTrue(any("Second" in line for line in self.during))
        self.assertTrue(any("25%  about 1 minute left" in line for line in self.during), self.during)
        self.assertTrue(all(len(line) < 80 for line in self.during))
        self.assertIn("  ✓ Second  less than a minute", screen.lines())
        self.assertFalse(any("%" in line for line in screen.lines()))

    def test_plain(self):
        screen = io.StringIO()
        self.show(screen, [self.PLAN, {"type": "step", "key": "stage0", "time": "12:00:00"}, {"type": "log", "line": "noise"}])
        self.assertIn("about 7 minutes", screen.getvalue())
        self.assertTrue(screen.getvalue().endswith("\n12:00:00  First\n"))

    def test_late_steps_never_look_finished(self):
        progress = terminal.Progress()
        progress.steps, progress.current = self.PLAN["steps"], 1
        before = 0
        for elapsed in (0, 10, 250, 300, 400, 3000, 100000):
            with mock.patch.object(terminal.time, "monotonic", return_value=elapsed):
                done, left = progress.position()
            self.assertGreaterEqual(done, before)
            self.assertLess(done, 1)
            self.assertGreater(left, 0)
            before = done

    def test_time_left_follows_this_computer(self):
        progress = terminal.Progress()
        progress.steps, progress.current, progress.began, progress.started = self.PLAN["steps"], 1, 1000, 1200  # Twice as slow
        with mock.patch.object(terminal.time, "monotonic", return_value=1200):
            self.assertEqual(progress.position(), (0.25, 600))

    def test_durations(self):
        for seconds, text in ((5, "less than a minute"), (65, "1 minute"), (600, "10 minutes"), (3600, "1 hour"), (7500, "2 hours and 5 minutes")):
            self.assertEqual(terminal.duration(seconds), text)


class Commands(ProjectTest):
    def run_it(self, *arguments: str, **environment: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", ROOT / "builder/pi-image", *arguments], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              env={"PATH": os.environ["PATH"], "PROJECT_DIR": str(self.project), **environment})

    def test_check(self):
        result = self.run_it("check", FIRST_USER_NAME="ci", FIRST_USER_PASS="x", WPA_ESSID="Home", WPA_PASSWORD="secret-wifi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Your settings look good.", result.stdout)
        self.assertNotIn("secret", result.stdout)

    def test_check_finds_problems(self):
        result = self.run_it("check", FIRST_USER_NAME="Ci")
        self.assertEqual(result.returncode, 1)
        self.assertIn("(FIRST_USER_NAME)", result.stderr)
        self.assertIn("(FIRST_USER_PASS)", result.stderr)
        self.put("packages.txt", "Vim")
        result = self.run_it("check", FIRST_USER_NAME="ci", FIRST_USER_PASS="x")
        self.assertEqual(result.returncode, 1)
        self.assertIn('"Vim" in customize/packages.txt', result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_without_settings(self):
        for arguments in (["build"], ["check"], ["setup"]):
            result = self.run_it(*arguments)
            self.assertEqual(result.returncode, 1)
            self.assertIn("docker compose run --rm pi", result.stderr)

    def test_an_unreadable_file_is_left_alone(self):
        path = self.project / "config.env"
        path.write_bytes('WPA_ESSID="Blåbær"\n'.encode("cp1252"))
        with self.assertRaisesRegex(cli.BuildError, "UTF-8"):
            cli.setup(self.project)
        self.assertIn(b"WPA_ESSID", path.read_bytes())

    def test_json_failure(self):
        result = self.run_it("build", "--json")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["type"], "failed")

    def test_help(self):
        self.assertIn("preview", self.run_it("help").stdout)
        self.assertEqual(self.run_it("nonsense").returncode, 1)


if __name__ == "__main__":
    unittest.main()
