"""The questions and the progress display for people who use the terminal."""

import os
import re
import shutil
import sys
import threading
import time
import unicodedata
from functools import partial
from getpass import getpass
from pathlib import Path

try:
    import readline  # noqa: F401  Arrow keys work in input()
except ImportError:
    pass

from .apps import APPS, PRESETS, with_docker
from .kernel import patches, read_options
from .prepare import make_splash, own_apps, package_list
from .settings import SETTINGS, Values, country_names, keyboards, locales, problem_with, region_defaults, split_list, time_zones
from .setups import all_names, in_use
from .splash import SplashError

RUN = "docker compose run --rm pi"


def paint(code: str, text: str) -> str:
    fancy = sys.stdout.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"
    return f"\x1b[{code}m{text}\x1b[0m" if fancy else text


bold, quiet, red, green, yellow, cyan = (partial(paint, code) for code in ("1", "2", "31", "32", "33", "36"))


# ---- Asking ----


def ask(question: str, current: str = "") -> str:
    """Enter keeps what is in [brackets]."""
    return input(f"{question}{f' [{current}]' if current else ''}: ").strip() or current


def yes_no(question: str, default: bool) -> bool:
    while True:
        answer = ask(f"{question} [{'Y/n' if default else 'y/N'}]").lower()
        if not answer:
            return default
        if answer[0] in "yn":
            return answer[0] == "y"


def wrong(message: str) -> None:
    print(f"  {red(message)}")


def ask_setting(name: str, question: str, values: Values) -> None:
    """Repeats until the answer is valid."""
    while True:
        answer = ask(question, values[name])
        message = problem_with(name, answer)
        if not message:
            values[name] = answer
            return
        wrong(f"That {message}.")


def ask_secret(name: str, question: str, values: Values) -> None:
    """Same, but hidden and typed twice."""
    while True:
        answer = getpass(f"{question}{' [Enter = keep the current one]' if values[name] else ''}: ")
        if not answer and values[name]:
            return
        if message := problem_with(name, answer):
            wrong(f"That {message}.")
        elif answer and getpass("  Type it again: ") != answer:
            wrong("Those didn't match. Try again.")
        else:
            values[name] = answer
            return


def choose(options: list[tuple[str, str, str]], current: str) -> str:
    """options: value, label, explanation. Returns a value."""
    values = [value for value, _, _ in options]
    width = max(len(label) for _, label, _ in options)
    for number, (_, label, text) in enumerate(options, 1):
        print(f"  {number:>2}  {label:<{width}}  {quiet(text)}".rstrip())
    while True:
        answer = ask("Choose a number", str(values.index(current) + 1) if current in values else "1")
        if answer.isascii() and answer.isdigit() and 1 <= int(answer) <= len(values):
            return values[int(answer) - 1]
        wrong(f"Type a number from 1 to {len(values)}.")


# Other names people type for these countries
COUNTRY_ALIASES = {"uk": "GB", "united kingdom": "GB", "great britain": "GB", "england": "GB", "scotland": "GB", "wales": "GB",
                   "usa": "US", "america": "US", "united states of america": "US", "holland": "NL", "the netherlands": "NL", "czechia": "CZ",
                   "south korea": "KR", "north korea": "KP", "norge": "NO", "sverige": "SE", "danmark": "DK", "suomi": "FI", "deutschland": "DE",
                   "osterreich": "AT", "schweiz": "CH", "suisse": "CH", "espana": "ES", "italia": "IT", "brasil": "BR", "polska": "PL", "turkiye": "TR"}


def plain(text: str) -> str:
    """Small letters without accents, so Türkiye and turkiye are the same"""
    letters = unicodedata.normalize("NFKD", text.casefold().replace("ø", "o").replace("ł", "l"))
    return " ".join("".join(letter for letter in letters if not unicodedata.combining(letter)).replace("_", " ").split())


def search(answer: str, options: dict[str, str]) -> list[str]:
    """The codes that fit best: the code itself, the whole name, or else a part of it."""
    wanted = plain(answer)
    for fits in (
        lambda code, name: wanted == plain(code),
        lambda code, name: wanted in (plain(name), plain(code).split("/")[-1]),
        lambda code, name: plain(name).startswith(wanted) or plain(code).startswith(wanted),
        lambda code, name: wanted in plain(name) or wanted in plain(code),
    ):
        if found := [code for code, name in options.items() if fits(code, name)]:
            return found
    return []


def ask_search(question: str, current: str, options: dict[str, str], hint: str, aliases: dict[str, str] | None = None) -> str:
    """Type a code, a name or a part of it. Returns the code."""
    aliases = aliases or {}
    while True:
        answer = ask(question, options[current] if options.get(current, current) != current else current)
        if current in options and answer in (current, options[current]):
            return current
        found = [aliases[plain(answer)]] if plain(answer) in aliases else search(answer, options)
        if len(found) != 1:
            found += {code for alias, code in aliases.items() if alias.startswith(plain(answer)) and code not in found}
        if len(found) == 1:
            if plain(found[0]) != plain(answer):
                print(f"  {quiet(options[found[0]])}")
            return found[0]
        if found:
            names = [f"{options[code]} ({code})" if options[code] != code else code for code in found]
            wrong("Which one? " + ", ".join(names[:8]) + (f" and {len(names) - 8} more" if len(names) > 8 else ""))
        else:
            wrong(f"Nothing found. {hint}")


# ---- The wizard ----


def fits(values: Values, arch: str) -> bool:
    return values.get("ARCH", arch) == arch


def heading(title: str, text: str = "") -> None:
    print(f"\n{bold(title)}" + (f"  {quiet(text)}" if text else ""))


def ask_preset(values: Values, new: bool) -> None:
    heading("What will your Pi do?", "You can change everything afterwards")
    keep = [] if new else [("", "Keep what I have", "Your current settings")]
    presets = [(key, preset.label, preset.description) for key, preset in PRESETS.items() if fits(preset.values, values["ARCH"])]
    if key := choose(keep + presets, "basic" if new else ""):
        values.update(PRESETS[key].values)
    if key == "kiosk":
        values["KIOSK_URL"] = "https://"
        ask_setting("KIOSK_URL", "Which web page should it show?", values)


def ask_region(values: Values, new: bool) -> None:
    heading("Where are you?", "For the time, the keyboard and the Wi-Fi channels")
    country = ask_search("Country", values["WPA_COUNTRY"], country_names(), "Type a country or its two-letter code, such as Norway or NO.", COUNTRY_ALIASES)
    if new or country != values["WPA_COUNTRY"]:
        values.update(region_defaults(country), WPA_COUNTRY=country)
    print(f"  Time zone {values['TIMEZONE_DEFAULT']}, language {values['LOCALE_DEFAULT']}, keyboard {keyboards().get(values['KEYBOARD_KEYMAP'], 'unknown')}")
    if not yes_no("Is that right?", True):
        zones, languages = ({name: name for name in names} for names in (time_zones(), locales()))
        values["TIMEZONE_DEFAULT"] = ask_search("Time zone", values["TIMEZONE_DEFAULT"], zones, "Type the nearest large city, such as Chicago.")
        values["LOCALE_DEFAULT"] = ask_search("Language", values["LOCALE_DEFAULT"], languages, "Examples: en_GB.UTF-8, nb_NO.UTF-8")
        values["KEYBOARD_KEYMAP"] = ask_search("Keyboard", values["KEYBOARD_KEYMAP"], keyboards(), "Examples: gb, us, German")


def ask_wifi(values: Values, new: bool) -> None:
    if values["HOTSPOT_NAME"] or values["DISABLE_WIFI"] == "1" or values["SHARE_IMAGE"] == "1":
        return
    heading("Wi-Fi")
    if not yes_no("Connect to your Wi-Fi?", new or bool(values["WPA_ESSID"])):
        values.update(WPA_ESSID="", WPA_PASSWORD="")
        return
    before = values["WPA_ESSID"]
    while True:
        ask_setting("WPA_ESSID", "Wi-Fi name", values)
        if values["WPA_ESSID"]:
            break
        wrong("Type the name of your network, exactly as you see it on your phone.")
    if values["WPA_ESSID"] != before:
        values["WPA_PASSWORD"] = ""
    while True:
        ask_secret("WPA_PASSWORD", "Wi-Fi password", values)
        if values["WPA_PASSWORD"] or yes_no("You typed no password. Is it an open network?", False):
            return


def ask_splash(values: Values, project: Path) -> None:
    heading("Boot animation", f'You can see it afterwards with "{RUN} preview"')
    while True:
        values["SPLASH"] = choose(list(SETTINGS["SPLASH"].options), values["SPLASH"])
        try:
            make_splash(values, project)
            return
        except SplashError as error:
            wrong(str(error))


def ask_apps(values: Values) -> None:
    lite, old = values["IMAGE_TYPE"] == "lite", values["ARCH"] == "armhf"
    available = [key for key, app in APPS.items() if not (app.desktop and lite or app.only_64bit and old)]
    chosen = [key for key in split_list(values["APPS"]) if key in available]
    heading("Apps")
    width = max(len(APPS[key].label) for key in available)
    group = ""
    for number, key in enumerate(available, 1):
        if APPS[key].group != group:
            group = APPS[key].group
            print(f"  {quiet(group)}")
        print(f"  {number:>2}  {APPS[key].label:<{width}}  {quiet(APPS[key].description)}")
    while True:
        print(f"  Chosen: {bold(', '.join(APPS[key].label for key in with_docker(chosen))) if chosen else 'none'}")
        answer = split_list(ask("Type numbers to add or remove apps, or press Enter when it's right"))
        if not answer:
            break
        picked = [available[int(item) - 1] if item.isascii() and item.isdigit() and 1 <= int(item) <= len(available) else item.lower() for item in answer]
        if unknown := [item for item in picked if item not in available]:
            wrong(f"There is no app {', '.join(unknown)}. Type numbers from the list, such as 1 3.")
            continue
        for key in picked:
            if key in chosen:
                chosen.remove(key)
            else:
                chosen.append(key)
    values["APPS"] = " ".join(chosen)


def wizard(values: Values, project: Path, new: bool) -> Values:
    """Asks the few things that matter most. Everything else keeps its value."""
    values = dict(values)
    print("\n" + bold("Let's make your Raspberry Pi image."))
    print("Press Enter to accept the suggestion in [brackets].")

    heading("Which Raspberry Pi is it for?")
    values["ARCH"] = choose(list(SETTINGS["ARCH"].options), values["ARCH"])
    ask_preset(values, new)
    heading("Your login")
    ask_setting("FIRST_USER_NAME", "Username", values)
    if values["SHARE_IMAGE"] != "1":
        ask_secret("FIRST_USER_PASS", "Password", values)
    ask_region(values, new)
    ask_wifi(values, new)
    heading("Remote access")
    values["ENABLE_SSH"] = "1" if yes_no("Log in from another computer with SSH?", values["ENABLE_SSH"] == "1") else "0"
    ask_splash(values, project)
    ask_apps(values)
    return values


# ---- Showing settings ----


def sentences(problems: dict[str, str]) -> list[str]:
    return [f"{SETTINGS[name].label} {message}. ({name})" for name, message in problems.items()]


def show_problems(problems: list[str]) -> None:
    print(f"\n{red('Please fix this:')}", file=sys.stderr)
    for problem in problems:
        print(f"  - {problem}", file=sys.stderr)
    print(f'\nEdit config.env, run "{RUN} setup", or open Studio with "docker compose up".', file=sys.stderr)


def show_summary(values: Values, project: Path) -> None:
    from .studio import summary
    lines = [(line["label"], line["value"]) for line in summary(values)]
    if len(all_names(project)) > 1:
        lines.insert(0, ("Setup", in_use(project)))
    if packages := package_list(project / "customize/packages.txt"):
        lines.append(("In packages.txt", " ".join(packages)))
    if values["KERNEL"] == "custom":
        for label, found in (("Kernel options", read_options(project)), ("Kernel patches", patches(project))):
            if found:
                lines.append((label, f"{len(found)} of your own"))
    if own := own_apps(project):
        lines.append(("Your containers", ", ".join(app.name for app in own)))
    width = max(len(label) for label, _ in lines)
    print()
    for label, value in lines:
        print(f"  {quiet(f'{label:<{width}}')}  {value}")
    print()


def show_done(values: Values, event: dict) -> None:
    """event is the last one of the build."""
    size = f"{event['megabytes'] / 1000:.1f} GB" if event["megabytes"] >= 1000 else f"{event['megabytes']} MB"
    took = duration(event["minutes"] * 60)
    print(f"\n{green(bold(f'Done in {took}!'))} Your image is {bold('output/' + event['image'])} ({size})\n")
    print(f"Open {bold('output/START-HERE.html')} in your browser. It shows what to do now. In short:\n")
    print("  1. Open Raspberry Pi Imager (https://www.raspberrypi.com/software/)")
    print('  2. Choose your Pi, then "Use custom" and pick the image. Skip the customisation')
    print("     step: your settings are already in the image.")
    share = values["SHARE_IMAGE"] == "1"
    if share:
        print("     Then put the card in the computer again, open the drive called bootfs, and")
        print("     fill in a password, and your Wi-Fi if you use that, in the file pi-setup.txt.")
    print("  3. Put the card in your Pi and turn it on. The first start takes a few minutes.")
    if values["ENABLE_SSH"] == "1":
        print(f"  4. Log in from another computer: {bold('ssh ' + values['FIRST_USER_NAME'] + '@' + values['TARGET_HOSTNAME'] + '.local')}")
    print("\nYour passwords aren't in the image, so you can share it. Send START-HERE.html along,\n"
          "because it has the steps for whoever uses it. What is in your customize folder is in the image too."
          if share else "\nThe image has your passwords in it, so don't share it.")


def show_kernel(event: dict) -> None:
    """event is the last one, when only the kernel was built."""
    many = len(event["kernel"]) > 1
    print(f"\n{green(bold('Your kernel is ready!'))} {'The packages are' if many else 'The package is'} in {bold('output/kernel')}:\n")
    for name in event["kernel"]:
        print(f"  {name}")
    print("\nThe next image you build gets it, if you chose to build your own kernel. To put it on a Pi that you")
    print(f"already have: copy {'the one for your model' if many else 'it'} to the Pi, and run this there, in the same folder:\n")
    print(f"  {bold('sudo apt install ./linux-image-*.deb && sudo reboot')}\n")


# ---- Progress ----


def duration(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return "less than a minute"
    hours, rest = divmod(minutes, 60)
    parts = [f"{hours} hour{'s' * (hours > 1)}"] * (hours > 0) + [f"{rest} minute{'s' * (rest > 1)}"] * (rest > 0)
    return " and ".join(parts)


class Progress:
    """Turns pi-gen's thousands of lines into a few steps. The log has everything."""

    def __init__(self, verbose: bool = False):
        self.verbose = verbose
        self.live = sys.stdout.isatty() and os.environ.get("TERM") != "dumb" and not verbose
        self.steps: list[dict] = []
        self.current = -1
        self.began = self.started = 0.0  # The first and the current step
        self.line = ""
        self.drawn = 0  # How many lines of the moving part are on the screen
        self.redrawn = 0.0
        self.lock = threading.Lock()
        self.finished = threading.Event()
        self.result: dict = {}

    def __enter__(self) -> "Progress":
        if self.live:
            print("\x1b[?25l", end="")  # Hide the cursor
            threading.Thread(target=self.tick, daemon=True).start()
        return self

    def __exit__(self, error, *_) -> None:
        self.finished.set()
        with self.lock:
            self.erase()
            if self.live:
                self.finish_step(red("✗") if error else green("✓"))
                print("\x1b[?25h", end="", flush=True)
        self.live = False

    def tick(self) -> None:
        """Keeps the time going when nothing is printed."""
        while not self.finished.wait(1):
            with self.lock:
                if not self.finished.is_set():
                    self.draw()

    def __call__(self, event: dict) -> None:
        with self.lock:
            getattr(self, event["type"], lambda event: None)(event)

    # One function for every kind of event

    def plan(self, event: dict) -> None:
        self.steps = event["steps"]
        if event["reused"]:
            self.say("Using the system from your last build, so this will be quicker.")
        total = sum(step["seconds"] for step in self.steps)
        if total:
            self.say(f"This takes about {duration(total)}. Feel free to do something else.\n")

    def step(self, event: dict) -> None:
        self.erase()
        self.finish_step(green("✓"))
        self.current = next(number for number, step in enumerate(self.steps) if step["key"] == event["key"])
        self.started, self.line = time.monotonic(), ""
        self.began = self.began or self.started
        if self.live:
            self.draw()
        else:
            print(f"{event['time']}  {self.steps[self.current]['label']}", flush=True)

    def note(self, event: dict) -> None:
        self.say(f"{yellow('Note:')} {event['text']}")

    def log(self, event: dict) -> None:
        if self.verbose:
            print(event["line"], flush=True)
        elif event["line"].strip():
            self.line = re.sub(r"^\[[\d:]+\] ", "", event["line"].strip())
            if time.monotonic() - self.redrawn > 0.1:
                self.draw()

    def done(self, event: dict) -> None:
        self.result = event

    # Drawing

    def say(self, text: str) -> None:
        self.erase()
        print(text, flush=True)

    def finish_step(self, mark: str) -> None:
        if self.live and self.current >= 0:
            print(f"  {mark} {self.steps[self.current]['label']}  {quiet(duration(time.monotonic() - self.started))}")

    def position(self) -> tuple[float, float]:
        """How much is done (0 to 1), and how many seconds are left."""
        seconds = [step["seconds"] for step in self.steps]
        before, now, after = sum(seconds[:self.current]), seconds[self.current], sum(seconds[self.current + 1:])
        # This computer may be faster or slower than the estimate
        pace = min(5, max(0.2, (self.started - self.began) / before)) if before > 60 else 1
        expected = now * pace
        elapsed = time.monotonic() - self.started
        # A step that takes longer than expected slows down, but never looks finished
        fraction = min(0.9 * elapsed / expected, 1 - 0.1 * expected / max(elapsed, expected))
        left = after * pace + max(expected - elapsed, 0.1 * expected)
        return (before + fraction * now) / (before + now + after), left

    def erase(self) -> None:
        if self.drawn:
            print(f"\x1b[{self.drawn}F\x1b[J", end="", flush=True)
            self.drawn = 0

    def draw(self) -> None:
        if not self.live or self.current < 0:
            return
        done, left = self.position()
        width = shutil.get_terminal_size().columns - 1
        size = max(10, min(40, width - 48))
        full = round(done * size)
        bar = cyan("━" * full) + quiet("━" * (size - full))
        lines = [
            f"  {cyan('●')} {bold(self.steps[self.current]['label'][:width - 4])}",
            f"    {bar} {done:>4.0%}" + f"  about {duration(left)} left"[:max(0, width - size - 9)],
            f"    {quiet(self.line[:max(0, width - 4)])}",
        ]
        # In one go, so it doesn't flicker
        print((f"\x1b[{self.drawn}F" if self.drawn else "") + "".join(f"{line}\x1b[K\n" for line in lines), end="", flush=True)
        self.drawn, self.redrawn = len(lines), time.monotonic()
