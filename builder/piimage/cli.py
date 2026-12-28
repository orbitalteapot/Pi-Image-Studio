"""The commands: docker compose run --rm pi [command]"""

import errno
import json
import os
import signal
import sys
import traceback
from pathlib import Path

from . import settings, setups, terminal
from .build import BuildError, Stopped, give_to_user
from .build import build as run_build
from .build import build_kernel
from .kernel import check_files
from .prepare import ProjectError, check_project, make_splash
from .splash import SplashError
from .terminal import RUN, green, red, yellow

HELP = f"""\
Usage: {RUN} [command]

  build    Build the image (default). Asks a few questions the first time.
  setup    Answer the questions again
  check    Check your settings without building
  kernel   Build only your own kernel, to update a Pi that you already have
  preview  Save the boot animation as output/boot-preview.webp
  setups   List your saved setups, if you have several Pis
  use      Switch to another setup, or start a new one: use workshop
  help     Show this text

Add "-e VERBOSE=1" before "pi" to see everything the build prints.
Easier, with everything in your browser: docker compose up
"""


def on_stop(*_args) -> None:
    for sign in (signal.SIGINT, signal.SIGTERM):  # Cleaning up mustn't be interrupted
        signal.signal(sign, signal.SIG_IGN)
    raise Stopped


def load(project: Path) -> tuple[settings.Loaded, list[str]]:
    """The settings, and everything that is wrong with them."""
    loaded = settings.load(project / "config.env")
    return loaded, loaded.errors + terminal.sentences(settings.check(loaded.values))


def is_new(project: Path) -> bool:
    return not (project / "config.env").exists() and not os.environ.get("FIRST_USER_NAME")


def setup(project: Path) -> bool:
    """Asks the questions. True if the person also wants to build."""
    loaded = settings.load(project / "config.env")
    new = not (project / "config.env").exists()
    if any("UTF-8" in problem for problem in loaded.errors):  # Nothing could be read, so saving would empty it
        raise BuildError("config.env has to be saved as UTF-8 text. Save it again with that encoding, or delete it to start over.")
    for problem in loaded.errors:
        print(f"{yellow('Note:')} {problem} This line will be removed.")
    values = terminal.wizard(loaded.values, project, new)
    settings.save(project / "config.env", values)
    print(f"\n{green('Saved to config.env.')} Everything else has a good default. You can change much more in Studio,")
    print('such as colours, a kiosk and hardware: run "docker compose up" and open http://localhost:8080')
    if problems := terminal.sentences(settings.check(values)):
        terminal.show_problems(problems)
        return False
    check_project(values, project)
    terminal.show_summary(values, project)
    for note in settings.advice(values).values():
        print(f"{yellow('Note:')} {note}\n")
    return terminal.yes_no("Build the image now?", True)


def build(project: Path) -> None:
    if is_new(project):
        if not sys.stdin.isatty():
            raise BuildError(f"There is no config.env yet. Create it by running: {RUN}")
        ask_and_build(project)
    else:
        build_image(checked(project), project)


def ask_and_build(project: Path) -> None:
    if setup(project):
        build_image(settings.load(project / "config.env").values, project)


def build_image(values: settings.Values, project: Path) -> None:
    with terminal.Progress(verbose=os.environ.get("VERBOSE") == "1") as progress:
        run_build(values, project, progress)
    terminal.show_done(values, progress.result)


def show_event(event: dict) -> None:
    print(json.dumps(event, ensure_ascii=False), flush=True)


def build_for_studio(project: Path) -> None:
    """Prints events, one JSON object per line, instead of text for people."""
    loaded, problems = load(project)
    if problems:
        raise BuildError(" ".join(problems))
    for note in loaded.notes + check_project(loaded.values, project):
        show_event({"type": "note", "text": note})
    run_build(loaded.values, project, show_event)


def kernel(project: Path, as_json: bool) -> None:
    """Only needs the settings of the kernel, so it also works without a password and so on."""
    loaded = settings.load(project / "config.env")
    needed = ["ARCH", *(name for name in settings.SETTINGS if name.startswith("KERNEL"))]
    values = loaded.values | {"KERNEL": "custom"}
    if problems := loaded.errors + terminal.sentences({name: problem for name in needed if (problem := settings.problem_with(name, values[name]))}):
        raise BuildError(" ".join(problems))
    notes = check_files(project)
    if as_json:
        for note in notes:
            show_event({"type": "note", "text": note})
        build_kernel(values, project, show_event)
        return
    for note in notes:
        print(f"{yellow('Note:')} {note}")
    with terminal.Progress(verbose=os.environ.get("VERBOSE") == "1") as progress:
        build_kernel(values, project, progress)
    terminal.show_kernel(progress.result)


def checked(project: Path) -> settings.Values:
    """The settings, after showing them. Stops if something is wrong."""
    loaded, problems = load(project)
    for note in loaded.notes:
        print(f"{yellow('Note:')} {note}")
    if problems:
        terminal.show_problems(problems)
        raise SystemExit(1)
    for note in check_project(loaded.values, project):
        print(f"{yellow('Note:')} {note}")
    terminal.show_summary(loaded.values, project)
    for note in settings.advice(loaded.values).values():
        print(f"{yellow('Note:')} {note}\n")
    return loaded.values


def check(project: Path) -> None:
    if is_new(project):
        raise BuildError(f"There is no config.env yet. Create it by running: {RUN}")
    checked(project)
    print(green("Your settings look good."))


def preview(project: Path) -> None:
    values = settings.load(project / "config.env").values
    if message := next((f"{settings.SETTINGS[name].label} {problem}. ({name})" for name in values if name.startswith("SPLASH")
                        and (problem := settings.problem_with(name, values[name]))), None):
        raise BuildError(message)
    if not (splash := make_splash(values, project)):
        print("You chose to start without an animation, so there is nothing to show.")
        return
    print("Drawing the boot screen...")
    output = project / "output"
    output.mkdir(exist_ok=True)
    (output / "boot-preview.webp").write_bytes(splash.preview(960, 540))
    give_to_user(project, output, output / "boot-preview.webp")
    print(f"{green('Saved as output/boot-preview.webp.')} Open it in your browser to see it move.")


def show_setups(project: Path) -> None:
    current = setups.in_use(project)
    for name in setups.all_names(project):
        print(f"  {green('●')} {name}  (in use)" if name == current else f"    {name}")
    print(f"\nSwitch to another one, or start a new one: {RUN} use <name>")


def use(project: Path, name: str) -> None:
    if not name:
        show_setups(project)
        raise SystemExit(1)
    current, names = setups.in_use(project), setups.all_names(project)
    found = setups.find(name, names)
    if found == current:
        print(f"You're already using “{current}”.")
        return
    if not found:
        if problem := setups.problem_with(name):
            raise setups.SetupError(problem)
        print(f"There is no setup called “{name}” yet. You have: {', '.join(names)}.")
        if not sys.stdin.isatty():
            raise setups.SetupError("Making a new setup asks a question, so it needs a terminal.")
        if not terminal.yes_no(f"Create it as a copy of “{current}”?", True):
            return
    with setups.alone(project):
        setups.switch(project, found or name, new=not found)
    print(green(f"You're now using “{found or name}”.") + f" “{current}” is saved.")
    if not found and (project / "config.env").exists():
        print("Give this Pi its own name too, so your Pis don't get mixed up: change TARGET_HOSTNAME in config.env, or use Studio.")


def main() -> None:
    arguments = [argument for argument in sys.argv[1:] if argument != "--json"]
    as_json = len(arguments) < len(sys.argv) - 1
    command = arguments[0] if arguments else "build"
    project = Path(os.environ.get("PROJECT_DIR", "/project"))

    def fail(message: str, log: list[str] | None = None) -> int:
        if as_json:
            print(json.dumps({"type": "failed", "message": message, "log": log or []}, ensure_ascii=False), flush=True)
        else:
            if log:
                print("\n" + "\n".join(log), file=sys.stderr)
            print(f"\n{red(message)}" + ("\nThe last lines are above. Everything is in output/build.log." if log else ""), file=sys.stderr)
        return 1

    if command in ("help", "-h", "--help"):
        print(HELP, end="")
        return
    if command not in ("build", "setup", "check", "kernel", "preview", "setups", "use", "studio"):
        print(HELP, end="", file=sys.stderr)
        raise SystemExit(1)

    status = 0
    if command != "studio":
        for sign in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sign, on_stop)
    try:
        if not project.is_dir():
            raise BuildError(f"The project folder is missing. Start the build with: {RUN}")
        setups.recover(project)
        if command == "studio":
            from . import studio
            studio.serve(project)
        elif command == "setup":
            if not sys.stdin.isatty():
                raise BuildError(f'"setup" asks questions, so it needs a terminal. Run: {RUN} setup')
            ask_and_build(project)
        elif command == "use":
            use(project, setups.tidy(" ".join(arguments[1:])))
        elif command == "kernel":
            kernel(project, as_json)
        elif command == "build" and as_json:
            build_for_studio(project)
        else:
            {"build": build, "check": check, "preview": preview, "setups": show_setups}[command](project)
    except BuildError as error:
        status = fail(str(error), error.log)
    except (ProjectError, SplashError, setups.SetupError) as error:
        status = fail(str(error))
    except (Stopped, EOFError):
        fail("Stopped.")
        status = 130
    except OSError as error:
        status = fail("The disk is full. Make room on your computer, or give Docker more disk space in its settings."
                      if error.errno == errno.ENOSPC else f"Something went wrong with a file: {error}")
    except Exception as error:
        traceback.print_exc()
        status = fail(f"Something unexpected went wrong: {error}")
    raise SystemExit(status)
