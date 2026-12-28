"""Studio's server: the JSON it speaks, who may talk to it, pictures and builds."""

import http.client
import io
import json
import os
import socket
import stat
import sys
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock
from urllib.parse import quote

from PIL import Image
from support import ProjectTest, settings, values

from piimage import build as builder
from piimage import setups, studio

FAKE_BUILD = """
import json, os, signal, sys, time
def emit(**event): print(json.dumps(event), flush=True)
def stop(*_):
    emit(type="failed", message="Stopped.", log=[])
    sys.exit(130)
signal.signal(signal.SIGTERM, stop)
emit(type="plan", steps=[{"key": "stage0", "label": "Downloading", "seconds": 600}], reused=False)
emit(type="step", key="stage0", time="13:20:52")
print("not JSON")
if "kernel" in sys.argv:
    emit(type="done", kernel=["linux-image-6.18.70-studio-rpi-v8_1_arm64.deb"], version="6.18.70-studio-rpi-v8", minutes=74)
    sys.exit()
emit(type="log", line="Fetched a file for " + os.environ["PROJECT_DIR"])
emit(type="log", line="Password: " + os.environ.get("FIRST_USER_PASS", "not in the environment"))
%s
"""
DONE = 'emit(type="done", image="pi.img.xz", megabytes=612, minutes=35)'
WAIT = "time.sleep(60)"
CRASH = "raise SystemExit(3)"


def picture(kind: str = "PNG", size: tuple[int, int] = (40, 30), frames: int = 1) -> bytes:
    out = io.BytesIO()
    images = [Image.new("RGB", size, (number * 40, 0, 0)) for number in range(frames)]
    images[0].save(out, kind, **({"save_all": True, "append_images": images[1:]} if frames > 1 else {}))
    return out.getvalue()


class StudioTest(ProjectTest):
    build = DONE

    def setUp(self) -> None:
        super().setUp()
        self.server = studio.make_server(self.project, port=0, command=[sys.executable, "-c", FAKE_BUILD % self.build])
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.studio.build.close)
        self.host = f"localhost:{self.server.server_port}"
        self.config = self.project / "config.env"

    def ask(self, method: str, path: str, body: object = None, **headers: str | None) -> tuple[int, bytes]:
        data = body if isinstance(body, bytes) else None if body is None else json.dumps(body).encode()
        sent = {"Host": self.host, "X-Pi-Image": "1", **{name.replace("_", "-"): value for name, value in headers.items()}}
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=30)
        self.addCleanup(connection.close)
        connection.request(method, path, data, {name: value for name, value in sent.items() if value is not None})
        self.answer = connection.getresponse()
        return self.answer.status, self.answer.read()

    def json(self, method: str, path: str, body: object = None, status: int = 200) -> dict:
        found, answer = self.ask(method, path, body)
        self.assertEqual(found, status, answer[:500])
        return json.loads(answer)


class SecurityTest(StudioTest):
    def test_only_local_names(self):
        for host in ("localhost:8080", "127.0.0.1", "[::1]:8080"):
            self.assertEqual(self.ask("GET", "/", Host=host)[0], 200, host)
        for host in ("evil.example", "localhost.evil.example:8080", "192.168.1.5:8080", "localhost@evil.example", ""):
            self.assertEqual(self.ask("GET", "/api/start", Host=host)[0], 403, host)

    def test_other_websites_cant_change_anything(self):
        for headers in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": "http://localhost:3000"}, {"X_Pi_Image": None}, {"Sec_Fetch_Site": "same-site"}):
            for method, path in (("POST", "/api/save"), ("POST", "/api/build"), ("POST", "/api/upload/logo"), ("DELETE", "/api/upload/logo")):
                self.assertEqual(self.ask(method, path, {}, **headers)[0], 403, (headers, path))
        self.assertEqual(self.ask("GET", "/api/preview.webp?still=1", Sec_Fetch_Site="cross-site")[0], 403)
        self.assertEqual(self.ask("POST", "/api/check", {"values": {}}, Origin=f"http://{self.host}")[0], 200)

    def test_only_known_files(self):
        for path in ("/../piimage/studio.py", "/%2e%2e/piimage/studio.py", "/config.env", "/api/upload/logo", "//etc/passwd"):
            self.assertEqual(self.ask("GET", path)[0], 404, path)
        for path in ("/api/upload/../../config", "/api/upload/", "/logo"):
            self.assertEqual(self.ask("POST", path, picture())[0], 404, path)

    def test_headers(self):
        for path in ("/", "/app.js", "/style.css", "/nothing"):
            self.ask("GET", path)
            policy = self.answer.getheader("Content-Security-Policy")
            self.assertIn("default-src 'none'", policy)
            self.assertNotIn("unsafe", policy)
        page = (studio.PAGES / "index.html").read_text()
        self.assertNotRegex(page, r"<script(?![^>]*src=)|\son\w+=|\sstyle=|https?://")

    def test_size_limits(self):
        self.assertEqual(self.ask("POST", "/api/upload/logo", b"x", Content_Length=str(26 * 1024 * 1024))[0], 413)
        self.assertEqual(self.ask("POST", "/api/check", b"x" * (studio.MAX_JSON + 1))[0], 413)
        self.assertEqual(self.ask("POST", "/api/check", b"x", Content_Length="-1")[0], 411)

    def test_answer_to_a_large_file_arrives(self):
        """Also when the browser is still sending it."""
        for _ in range(20):
            connection = socket.create_connection(("127.0.0.1", self.server.server_port), timeout=30)
            with connection, connection.makefile("rb") as answer:
                connection.sendall(f"POST /api/check HTTP/1.1\r\nHost: {self.host}\r\nX-Pi-Image: 1\r\nContent-Length: {studio.MAX_JSON * 8}\r\n\r\n".encode())
                self.assertIn(b" 413 ", answer.readline())
                for _ in range(8):
                    connection.sendall(b"x" * studio.MAX_JSON)
                self.assertIn(b"too large", answer.read())

    def test_strange_requests(self):
        for body in (b"{", b"[]", b'"x"', b'{"values": []}', b'{"values": {"PATH": "x"}}', b'{"values": {"ARCH": 1}}', b'{"values": {"ARCH": null}}',
                     b'{"values": {"FIRST_USER_PASS": "\\ud800"}}'):
            self.assertEqual(self.ask("POST", "/api/check", body)[0], 400, body)


class SettingsTest(StudioTest):
    def test_everything_the_page_needs(self):
        start = self.json("GET", "/api/start")
        self.assertEqual([s["name"] for group in start["groups"] for s in group["settings"]], list(settings.SETTINGS))
        self.assertTrue(start["new"])
        self.assertEqual(start["saved_secrets"], [])
        self.assertEqual(start["custom"], {"logo": False, "animation": False, "wallpaper": False})
        self.assertEqual(start["build"]["state"], "idle")
        for name in ("apps", "presets", "countries", "time_zones", "locales", "keyboards"):
            self.assertTrue(start[name], name)

    def test_passwords_are_kept_but_never_sent(self):
        password = 'p$HOME `id` "x" \\ é'
        saved = self.json("POST", "/api/save", {"values": values(FIRST_USER_PASS=password, WPA_ESSID="Home", WPA_PASSWORD="wifi-secret")})
        self.assertEqual(saved["saved_secrets"], ["FIRST_USER_PASS", "WPA_PASSWORD"])
        self.assertEqual(stat.S_IMODE(self.config.stat().st_mode), 0o600)
        for path in ("/api/start", "/api/region?country=NO"):
            answer = self.ask("GET", path)[1].decode()
            self.assertNotIn("$HOME", answer)
            self.assertNotIn("wifi-secret", answer)
        self.assertNotIn("FIRST_USER_PASS", self.json("GET", "/api/start")["values"])

        self.json("POST", "/api/save", {"values": {"FIRST_USER_PASS": None, "TARGET_HOSTNAME": "workshop"}})
        loaded = settings.load(self.config, {}).values
        self.assertEqual((loaded["FIRST_USER_PASS"], loaded["WPA_PASSWORD"], loaded["TARGET_HOSTNAME"]), (password, "wifi-secret", "workshop"))
        self.json("POST", "/api/save", {"values": {"WPA_PASSWORD": ""}})
        self.assertEqual(settings.load(self.config, {}).values["WPA_PASSWORD"], "")

    def test_check_explains_problems_and_saves_nothing(self):
        answer = self.json("POST", "/api/check", {"values": {"APPS": "vscode"}})
        self.assertEqual(set(answer["problems"]), {"FIRST_USER_NAME", "FIRST_USER_PASS", "APPS"})
        self.assertGreater(answer["megabytes"], 3000)
        self.assertIn({"label": "Apps", "value": "Visual Studio Code"}, answer["summary"])
        refused = self.json("POST", "/api/save", {"values": {}}, status=422)
        self.assertIn("FIRST_USER_NAME", refused["problems"])
        self.assertFalse(self.config.exists())

    def test_problems_are_in_the_order_of_the_page(self):
        posted = {"values": values(FIRST_USER_NAME="", SPLASH="custom", KIOSK_URL="https://example.com")}
        self.assertEqual(list(self.json("POST", "/api/check", posted)["problems"]), ["FIRST_USER_NAME", "SPLASH", "KIOSK_URL"])

    def test_apps_in_docker_need_room_on_the_card(self):
        megabytes = [self.json("POST", "/api/check", {"values": {"APPS": apps}})["megabytes"] for apps in ("docker", "docker homeassistant", "docker nextcloud")]
        self.assertGreater(megabytes[1], megabytes[0] + 1000)
        self.assertGreater(megabytes[2], megabytes[1] + 1000)

    def test_summary_tells_when_the_wifi_has_no_password(self):
        for password, network in (("wifi-secret", "Wi-Fi “Home”"), ("", "Wi-Fi “Home”, without a password")):
            answer = self.json("POST", "/api/check", {"values": values(WPA_ESSID="Home", WPA_PASSWORD=password)})
            self.assertIn({"label": "Network", "value": network}, answer["summary"])

    def test_summary_of_your_extras(self):
        answer = self.json("POST", "/api/check", {"values": values(EXTRA_PACKAGES="git,vim", EXTRA_CONFIG="# Camera; dtoverlay=imx219")})
        self.assertEqual(answer["summary"][-2:], [{"label": "Extra packages", "value": "git vim"}, {"label": "config.txt", "value": "1 line of your own"}])

    def test_summary_of_an_image_for_other_people(self):
        answer = self.json("POST", "/api/check", {"values": values(SHARE_IMAGE="1", FIRST_USER_PASS="", WPA_ESSID="Home")})
        self.assertEqual(answer["problems"], {})
        self.assertIn({"label": "Network", "value": "Chosen in pi-setup.txt"}, answer["summary"])

    def test_a_file_that_cant_be_written_is_explained(self):
        (self.project / "config.env.tmp").mkdir()
        self.assertIn("config.env.tmp", self.json("POST", "/api/save", {"values": values()}, status=500)["error"])

    def test_nonsense_values_never_break_the_check(self):
        for name in settings.SETTINGS:
            for value in ("x\ny", "§" * 300, "", "-1", "None"):
                self.json("POST", "/api/check", {"values": values(**{name: value})})

    def test_own_picture_is_needed(self):
        posted = {"values": values(IMAGE_TYPE="desktop", SPLASH="custom", WALLPAPER="custom")}
        self.assertEqual(set(self.json("POST", "/api/check", posted)["problems"]), {"SPLASH", "WALLPAPER"})
        self.json("POST", "/api/upload/logo", picture())
        self.json("POST", "/api/upload/wallpaper", picture("JPEG"))
        self.assertEqual(self.json("POST", "/api/check", posted)["problems"], {})

    def test_region(self):
        self.assertEqual(self.json("GET", "/api/region?country=NO")["KEYBOARD_KEYMAP"], "no")
        guess = self.json("GET", "/api/region?time_zone=America/Chicago&country=GB")
        self.assertEqual((guess["WPA_COUNTRY"], guess["TIMEZONE_DEFAULT"]), ("US", "America/Chicago"))
        # What Chrome says in India, whatever language it speaks
        guess = self.json("GET", "/api/region?time_zone=Asia/Calcutta&country=US")
        self.assertEqual((guess["WPA_COUNTRY"], guess["TIMEZONE_DEFAULT"]), ("IN", "Asia/Kolkata"))
        self.assertEqual(self.json("GET", "/api/start")["country_of_zone"]["America/Chicago"], "US")
        self.assertEqual(self.ask("GET", "/api/region?country=XX")[0], 404)

    def test_damaged_config_is_explained(self):
        self.config.write_text('hello\nFIRST_USER_NAME="kari"\n')
        start = self.json("GET", "/api/start")
        self.assertIn("Line 1", start["notes"][0])
        self.assertEqual(start["values"]["FIRST_USER_NAME"], "kari")


class PictureTest(StudioTest):
    def test_a_new_logo_replaces_the_old_one(self):
        self.put("splash/logo.webp", picture("WEBP"))
        self.assertTrue(self.json("POST", "/api/upload/logo", picture())["custom"]["logo"])
        self.assertEqual([file.name for file in (self.project / "customize/splash").iterdir()], ["logo.png"])
        self.assertFalse(self.json("DELETE", "/api/upload/logo")["custom"]["logo"])
        self.assertEqual(list((self.project / "customize/splash").iterdir()), [])

    def test_only_real_pictures(self):
        damaged = picture(size=(300, 300))[:200]
        Image.new("RGBA", (40, 40)).save(transparent := io.BytesIO(), "PNG")
        for kind, data in (("logo", b"hello"), ("logo", b""), ("logo", damaged), ("logo", picture("GIF")), ("wallpaper", picture("GIF")), ("logo", transparent.getvalue()),
                           ("animation", picture("GIF")), ("logo", picture(size=(9000, 9000)))):
            self.assertIn("error", self.json("POST", f"/api/upload/{kind}", data, status=422))
        self.assertFalse((self.project / "customize/splash").exists())
        self.assertTrue(self.json("POST", "/api/upload/animation", picture("GIF", frames=3))["custom"]["animation"])

    def test_preview(self):
        for query, moving in (("SPLASH=ring&width=160", True), ("SPLASH=ring&width=160&still=1", False)):
            status, data = self.ask("GET", f"/api/preview.webp?{query}")
            self.assertEqual((status, self.answer.getheader("Content-Type")), (200, "image/webp"))
            with Image.open(io.BytesIO(data)) as image:
                self.assertEqual(image.size, (160, 90))
                self.assertEqual(getattr(image, "is_animated", False), moving)
        drawn = len(self.server.studio.previews.pictures)
        self.ask("GET", "/api/preview.webp?SPLASH=ring&width=160")
        self.assertEqual(len(self.server.studio.previews.pictures), drawn)

    def test_preview_refuses_nonsense(self):
        for query in ("SPLASH=text", "SPLASH=nope", "SPLASH_COLOR=red", "width=x", "SPLASH_TEXT=" + "x" * 41, "SPLASH_PROGRESS=2"):
            self.assertEqual(self.ask("GET", f"/api/preview.webp?{query}")[0], 400, query)
        self.assertIn("Add a logo", self.json("GET", "/api/preview.webp?SPLASH=custom", status=422)["error"])

    def test_a_new_logo_gives_a_new_preview(self):
        path = "/api/preview.webp?SPLASH=orbit&width=160&still=1"
        before = self.ask("GET", path)[1]
        self.json("POST", "/api/upload/logo", picture(size=(200, 200)))
        self.assertNotEqual(self.ask("GET", path)[1], before)

    def test_wallpaper(self):
        for query in ("SPLASH_COLOR=%23ff0000&width=320", "own=1&width=320"):
            if "own" in query:
                self.assertEqual(self.ask("GET", f"/api/wallpaper.jpg?{query}")[0], 404)
                self.json("POST", "/api/upload/wallpaper", picture("JPEG", (640, 360)))
            status, data = self.ask("GET", f"/api/wallpaper.jpg?{query}")
            self.assertEqual(status, 200)
            with Image.open(io.BytesIO(data)) as image:
                self.assertEqual(image.size, (320, 180))

    def test_wallpaper_from_a_phone_is_upright(self):
        photo = Image.new("RGB", (400, 200))
        photo.getexif()[0x0112] = 6  # Turned a quarter
        photo.save(out := io.BytesIO(), "WEBP", exif=photo.getexif())
        self.json("POST", "/api/upload/wallpaper", out.getvalue())
        with Image.open(io.BytesIO(self.ask("GET", "/api/wallpaper.jpg?own=1&width=320")[1])) as image:
            self.assertEqual(image.size, (160, 320))

    def test_unwanted_pictures_are_not_drawn(self):
        previews = studio.Previews()
        self.assertIsNone(previews.get(("a",), lambda: self.fail("was drawn"), lambda: False))
        for number in range(previews.REMEMBER + 5):
            previews.get((number,), lambda: b"x", lambda: True)
        self.assertEqual(len(previews.pictures), previews.REMEMBER)


class BuildTest(StudioTest):
    def start(self) -> None:
        settings.save(self.config, values(TARGET_HOSTNAME="workshop"))
        self.json("POST", "/api/build", {})

    def events(self, until: tuple[str, ...], after: str | None = None) -> list[dict]:
        """Reads the stream like a browser does, and hangs up after the last one."""
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=20)
        self.addCleanup(connection.close)
        connection.request("GET", "/api/build/events", headers={"Host": self.host, **({"Last-Event-ID": after} if after else {})})
        found = []
        with connection.getresponse() as stream:
            self.assertEqual(stream.getheader("Content-Type"), "text/event-stream")
            while not found or found[-1]["type"] not in until:
                line = stream.readline().decode()
                if line.startswith("data: "):
                    found.append(json.loads(line.removeprefix("data: ")))
        return found

    def test_needs_good_settings(self):
        self.assertIn("FIRST_USER_NAME", self.json("POST", "/api/build", {}, status=422)["problems"])

    def test_events_from_the_start(self):
        os.environ["FIRST_USER_PASS"] = "from-the-environment"
        self.addCleanup(os.environ.pop, "FIRST_USER_PASS")
        self.start()
        events = self.events(("done",))
        self.assertEqual([event["type"] for event in events], ["hello", "started", "plan", "step", "log", "log", "log", "done"])
        self.assertTrue(events[1]["wifi_file"])
        self.assertEqual(events[1]["values"]["TARGET_HOSTNAME"], "workshop")
        self.assertNotIn("FIRST_USER_PASS", events[1]["values"])
        self.assertEqual([event["line"] for event in events[4:7]], ["not JSON", f"Fetched a file for {self.project}", "Password: not in the environment"])
        again = self.events(("done",), after=str(events[-2]["id"]))
        self.assertEqual([event["type"] for event in again], ["hello", "done"])
        self.assertEqual(self.json("GET", "/api/start")["build"], {"state": "done"})
        self.json("POST", "/api/build", {})  # A new one can start right away


    def test_the_result_stays_with_its_setup(self):
        def state() -> str:
            return self.json("GET", "/api/start")["build"]["state"]

        self.start()
        self.events(("done",))
        self.json("POST", "/api/setups/open", {"name": "Shed", "new": True})
        self.json("POST", "/api/setups/rename", {"name": "my pi", "to": "Kitchen"})
        self.assertEqual(state(), "idle")
        self.json("POST", "/api/setups/open", {"name": "My Pi", "new": True})
        self.assertEqual(state(), "idle")
        self.json("POST", "/api/setups/open", {"name": "Kitchen"})
        self.assertEqual(state(), "done")
        self.json("POST", "/api/setups/open", {"name": "Shed"})
        self.json("POST", "/api/setups/delete", {"name": "Kitchen"})
        self.json("POST", "/api/setups/open", {"name": "Kitchen", "new": True})
        self.assertEqual(state(), "idle")

    def test_only_the_kernel(self):
        """For a Pi that already runs, so nobody has to choose a password for it."""
        self.json("POST", "/api/save", {"values": {"KERNEL": "custom"}}, status=422)
        self.json("POST", "/api/save", {"values": {"KERNEL": "custom"}, "only": "kernel"})
        self.json("POST", "/api/build", {}, status=422)
        self.json("POST", "/api/build", {"only": "image"}, status=400)
        self.json("POST", "/api/build", {"only": "kernel"})
        events = self.events(("done", "failed"))
        self.assertEqual((events[1]["only"], events[-1]["kernel"]), ("kernel", ["linux-image-6.18.70-studio-rpi-v8_1_arm64.deb"]))

    def test_only_the_kernel_needs_its_settings(self):
        for changed in ({}, {"KERNEL": "custom", "KERNEL_VERSION": "../x"}, {"KERNEL": "custom", "KIOSK_URL": "x\ny"}):
            problems = self.json("POST", "/api/save", {"values": changed, "only": "kernel"}, status=422)["problems"]
            self.assertEqual(list(problems), [list(changed)[-1] if changed else "KERNEL"])
        self.assertFalse(self.config.exists())


class StoppedBuildTest(BuildTest):
    build = WAIT
    test_events_from_the_start = test_needs_good_settings = test_the_result_stays_with_its_setup = None

    def test_stop(self):
        self.start()
        self.assertEqual(self.ask("POST", "/api/build", {})[0], 409)
        self.assertEqual(self.json("GET", "/api/start")["build"]["state"], "running")
        self.events(("log",))
        self.json("POST", "/api/stop", {})
        self.assertEqual([event["type"] for event in self.events(("stopped",))][-2:], ["stopping", "stopped"])
        self.json("POST", "/api/stop", {})  # Nothing to stop, nothing happens

    def test_closing_studio_stops_the_build(self):
        self.start()
        self.events(("log",))
        started = time.monotonic()
        self.server.studio.build.close()
        self.assertLess(time.monotonic() - started, 10)
        self.assertIsNotNone(self.server.studio.build.process.poll())


class CrashedBuildTest(BuildTest):
    build = CRASH
    test_events_from_the_start = test_needs_good_settings = test_the_result_stays_with_its_setup = None

    def test_crash_is_a_failure(self):
        self.start()
        last = self.events(("failed", "done"))[-1]
        self.assertEqual(last["type"], "failed")
        self.assertIn("code 3", last["message"])
        self.assertIn("not JSON", last["log"])


class FakeMenu:
    """Four options. Speaks like Menu in kernel.py."""

    def __init__(self, engine: "FakeKernel", project, model: str) -> None:
        self.engine, self.project, self.model, self.closed = engine, project, model, False
        self.options, self.ended = engine.read_options(project), False

    def info(self) -> dict:
        return {"version": "6.18.70", "model": self.model, "models": self.engine.models("arm64"), "visible": 4}

    def page(self, id: int = 0) -> dict:
        if id == 13:
            raise builder.BuildError("There is no such menu.")
        return {"id": id, "title": "Main", "path": [], "items": [{"name": name, "value": value} for name, value in self.options.items()]}

    def search(self, text: str) -> dict:
        return {"items": [{"name": name} for name in self.options if text.upper() in name], "more": False}

    def chosen(self) -> dict:
        return {"items": [{"name": name} for name in self.options]}

    def help(self, name: str) -> dict:
        return {"name": name, "text": "Explained"}

    def export(self) -> str:
        return "CONFIG_A=y\n"

    def keep(self, options: dict) -> dict:
        changed = [name for name in {*self.options, *options} if self.options.get(name) != options.get(name)]
        self.options = options
        self.engine.write_options(self.project, options)
        return {"changed": changed, "options": options}

    replace = keep

    def set(self, name: str, value: str) -> dict:
        self.quick()  # Fails when it has ended
        if value == "wrong":
            raise builder.BuildError("That isn't possible.")
        return self.keep({**self.options, name: value})

    def reset(self, name: str | None = None) -> dict:
        return self.keep({other: value for other, value in self.options.items() if name and other != name})

    def load(self, text: str) -> dict:
        """Like the real one, this leaves out what the kernel doesn't have."""
        options = {name: value for name, value in self.engine.parse_options(text).items() if name not in ("LATER", "ARM64_4K_PAGES")}
        return {"chosen": 1, "unknown": [], **self.keep(options)}

    def quick(self) -> list[dict]:
        if self.ended:
            raise builder.BuildError(self.engine.CLOSED)
        return [{"key": "timer", "label": "Faster timer", "help": "", "on": self.options.get("HZ_1000") == "y"}]

    def set_quick(self, key: str, on: bool) -> dict:
        return self.set("HZ_1000", "y") if on else self.reset("HZ_1000")

    def close(self) -> None:
        self.closed = True


class FakeKernel:
    """The parts of kernel.py that Studio uses. go makes a menu that is opening wait."""

    QUICK = (SimpleNamespace(key="timer", label="Faster timer", help="", options={"HZ_1000": "y"}, models=None),
             SimpleNamespace(key="pages", label="Small pages", help="", options={"ARM64_4K_PAGES": "y"}, models=("2712",)),
             SimpleNamespace(key="never", label="Not in this kernel", help="", options={"NOWHERE": "y"}, models=None))

    CLOSED = "The kernel options were closed."

    def __init__(self) -> None:
        self.go, self.menus, self.problem = threading.Event(), [], None
        self.go.set()
        self.Menu = SimpleNamespace(open=self.open)

    def open(self, values, project, emit, model="", stop=None) -> FakeMenu:
        emit({"type": "step", "label": "Downloading"})
        emit({"type": "log", "line": "50%"})
        while not self.go.wait(0.01):
            emit({"type": "log", "line": "60%"})
        if self.problem:
            raise self.problem
        self.menus.append(FakeMenu(self, project, model or "v8"))
        return self.menus[-1]

    def versions(self, source: str) -> dict:
        if "gone" in source:
            raise builder.BuildError("There is nothing at this address.")
        return {"recommended": "rpi-6.18.y", "branches": [], "tags": [], "fresh": True}

    def models(self, _arch: str, version: str = "newest", pigen: str = "newest") -> list[dict]:
        return [{"key": "v8", "label": "Pi 4"}, {"key": "2712", "label": "Pi 5"}, *([{"key": "2812", "label": "Pi 6"}] if (version, pigen) == ("newest", "newest") else [])]

    def parse_options(self, text: str) -> dict[str, str]:
        return dict(line.removeprefix("CONFIG_").split("=", 1) for line in text.splitlines() if line.startswith("CONFIG_"))

    def read_options(self, project) -> dict[str, str]:
        file = project / "customize/kernel/kernel.config"
        return self.parse_options(file.read_text()) if file.exists() else {}

    def write_options(self, project, options: dict[str, str]) -> None:
        file = project / "customize/kernel/kernel.config"
        file.parent.mkdir(exist_ok=True)
        file.write_text("".join(f"CONFIG_{name}={value}\n" for name, value in options.items()))


class KernelTest(StudioTest):
    build = WAIT
    CUSTOM = {"KERNEL": "custom"}

    def setUp(self) -> None:
        self.engine = FakeKernel()
        patch = mock.patch.object(studio, "engine", lambda: self.engine)
        patch.start()
        self.addCleanup(patch.stop)
        super().setUp()
        self.addCleanup(self.server.studio.kernel.close)
        self.addCleanup(self.engine.go.set)

    def state(self, wanted: str) -> dict:
        for _ in range(300):
            if (state := self.json("GET", "/api/kernel/state"))["state"] == wanted:
                return state
            time.sleep(0.01)
        self.fail(f"{state}, not {wanted}")

    def open(self, **more: str) -> int:
        self.json("POST", "/api/kernel/open", {"values": self.CUSTOM, **more})
        return self.state("open")["number"]

    def test_lists(self):
        self.assertEqual(self.json("GET", "/api/kernel/versions")["recommended"], "rpi-6.18.y")
        self.assertIn("nothing", self.json("GET", "/api/kernel/versions?source=https://example.com/gone", status=502)["error"])
        self.json("GET", "/api/kernel/versions?source=--upload-pack=x", status=400)
        self.assertEqual(self.json("GET", "/api/kernel/models?arch=armhf")["models"][0]["key"], "v8")
        for query, last in (("arch=arm64", "2812"), ("version=trixie", "2712"), ("pigen=tested", "2712")):  # Of the image that will be made
            self.assertEqual(self.json("GET", f"/api/kernel/models?{query}")["models"][-1]["key"], last)
        for query in ("arch=../x", "version=../x", "pigen=x"):
            self.json("GET", f"/api/kernel/models?{query}", status=400)
        with mock.patch.object(builder, "os_versions", lambda arch: {"newest": arch, "older": [], "fresh": True}, create=True):
            self.assertEqual(self.json("GET", "/api/os-versions?arch=arm64")["newest"], "arm64")

    def test_opening_shows_steps_and_can_be_stopped(self):
        self.engine.go.clear()
        self.json("POST", "/api/kernel/open", {"values": self.CUSTOM})
        for _ in range(100):
            if (state := self.json("GET", "/api/kernel/state"))["steps"]:
                break
            time.sleep(0.01)
        self.assertEqual((state["state"], state["step"], state["info"], state["model"]), ("opening", "Downloading", None, ""))
        self.assertEqual(self.json("POST", "/api/kernel/open", {"values": self.CUSTOM, "model": "2712"})["model"], "2712")
        self.assertEqual(self.json("POST", "/api/kernel/open", {"values": self.CUSTOM})["model"], "2712")  # You came back to the page
        self.assertEqual(self.json("POST", "/api/kernel/close", {})["state"], "closed")
        self.server.studio.kernel.opener.join(5)
        self.assertEqual((self.engine.menus, self.json("GET", "/api/kernel/state")["state"]), ([], "closed"))

    def test_use(self):
        number = self.open()
        self.assertEqual(self.json("GET", "/api/kernel/state")["info"]["model"], "v8")
        self.assertEqual(self.json("GET", f"/api/kernel/page?id=3&menu={number}")["id"], 3)
        self.json("GET", f"/api/kernel/page?id=x&menu={number}", status=400)
        self.assertEqual(self.json("GET", f"/api/kernel/page?id=13&menu={number}", status=422)["error"], "There is no such menu.")
        answer = self.json("POST", "/api/kernel/set", {"menu": number, "name": "BTRFS_FS", "value": "y"})
        self.assertEqual((answer["changed"], answer["before"]), (["BTRFS_FS"], ""))
        self.assertEqual(self.json("GET", "/api/kernel/state")["chosen"], 1)
        self.assertEqual(self.json("GET", f"/api/kernel/search?text=btrfs&menu={number}")["items"], [{"name": "BTRFS_FS"}])
        self.assertEqual(self.json("GET", f"/api/kernel/help?name=BTRFS_FS&menu={number}")["text"], "Explained")
        self.assertEqual(self.json("GET", f"/api/kernel/export?menu={number}")["text"], "CONFIG_A=y\n")
        self.json("POST", "/api/kernel/set", {"menu": number, "name": "X", "value": "wrong"}, status=422)
        self.json("POST", "/api/kernel/set", {"menu": number, "name": "X", "value": 1}, status=400)
        self.json("POST", "/api/kernel/set", {"menu": number, "name": "X"}, status=400)

    def test_every_change_can_be_undone(self):
        mine = {"A": "y", "LATER": "y", "ARM64_4K_PAGES": "y"}  # Also for a newer version and for another model
        self.engine.write_options(self.project, mine)
        number = self.open()
        for path, body in (("reset", {}), ("load", {"text": "CONFIG_B=m\n"}), ("reset", {"name": "A"}), ("set", {"name": "B", "value": "m"})):
            before = self.json("POST", f"/api/kernel/{path}", {"menu": number, **body})["before"]
            self.assertNotEqual(self.engine.read_options(self.project), mine)
            self.json("POST", "/api/kernel/undo", {"menu": number, "text": before})
            self.assertEqual(self.engine.read_options(self.project), mine)
        self.json("POST", "/api/kernel/undo", {"menu": number, "text": ""})
        self.assertEqual(self.engine.read_options(self.project), {})

    def test_a_complete_config_fits(self):
        text = "# CONFIG_LONG is not set\n" * 20000
        number = self.open()
        for path in ("load", "undo"):
            self.json("POST", f"/api/kernel/{path}", {"menu": number, "text": text})
            self.assertEqual(self.ask("POST", f"/api/kernel/{path}", Content_Length=str(studio.MAX_OPTIONS + 1))[0], 413)

    def test_two_tabs(self):
        number = self.open()
        self.assertEqual(self.open(), number)  # The same kernel, so the same menu
        self.assertNotEqual(self.open(model="2712"), number)
        self.assertTrue(self.engine.menus[0].closed)
        self.assertTrue(self.json("GET", f"/api/kernel/page?menu={number}", status=409)["closed"])
        self.assertTrue(self.json("POST", "/api/kernel/set", {"menu": number, "name": "A", "value": "y"}, status=409)["closed"])
        self.assertEqual(self.engine.read_options(self.project), {})

    def test_another_version_of_the_system_can_have_other_models(self):
        number = self.open()
        self.json("POST", "/api/kernel/open", {"values": {**self.CUSTOM, "OS_VERSION": "bookworm"}})
        self.assertNotEqual(self.state("open")["number"], number)

    def test_what_goes_wrong_is_explained(self):
        for problem, text in ((builder.BuildError("GitHub is away."), "GitHub is away."), (ValueError("odd"), "odd")):
            self.engine.problem = problem
            with mock.patch("sys.stderr"):
                self.json("POST", "/api/kernel/open", {"values": self.CUSTOM})
                self.assertIn(text, self.state("failed")["message"])
        self.engine.problem = None
        self.open()

    def test_opening_needs_good_settings(self):
        self.assertEqual(list(self.json("POST", "/api/kernel/open", {"values": {}}, status=422)["problems"]), ["KERNEL"])
        self.assertEqual(list(self.json("POST", "/api/kernel/open", {"values": {**self.CUSTOM, "KERNEL_VERSION": "--x"}}, status=422)["problems"]), ["KERNEL_VERSION"])

    def switches(self) -> dict[str, bool]:
        return {switch["key"]: switch["on"] for switch in self.json("GET", "/api/kernel/quick")["quick"]}

    def test_switches_without_a_menu(self):
        self.engine.write_options(self.project, {"A": "y", "HZ_300": "y"})  # Only one of the timers can be on
        self.assertEqual(self.switches(), {"timer": False, "pages": False, "never": False})
        self.assertEqual(self.json("POST", "/api/kernel/quick", {"key": "timer", "on": True})["chosen"], 2)
        self.assertEqual(self.engine.read_options(self.project), {"A": "y", "HZ_1000": "y"})
        self.json("POST", "/api/kernel/quick", {"key": "timer", "on": False})
        self.assertEqual(self.engine.read_options(self.project), {"A": "y"})
        self.json("POST", "/api/kernel/quick", {"key": "nope", "on": True}, status=400)

    def test_switches_with_a_menu(self):
        self.open()
        self.assertEqual(self.switches(), {"timer": False, "pages": False})  # pages is for another model, never isn't in this kernel
        self.json("POST", "/api/kernel/quick", {"key": "timer", "on": True})
        self.assertEqual(self.engine.menus[0].options, {"HZ_1000": "y"})
        self.json("POST", "/api/kernel/quick", {"key": "pages", "on": True})
        self.assertTrue(self.engine.menus[0].closed)
        self.assertEqual(self.switches(), {"timer": True, "pages": True, "never": False})

    def test_a_switch_while_it_opens(self):
        self.engine.go.clear()
        real = self.engine.Menu.open

        def slow(*args):
            self.engine.go.set()  # The menu has read the options, and then someone uses a switch
            menu = real(*args)
            self.json("POST", "/api/kernel/quick", {"key": "pages", "on": True})
            return menu

        self.engine.Menu.open = slow
        self.engine.write_options(self.project, {"A": "y", "LATER": "y"})
        self.open()
        for options in (self.engine.menus[0].options, self.engine.read_options(self.project)):
            self.assertEqual(options, {"A": "y", "LATER": "y", "ARM64_4K_PAGES": "y"})  # Also what is for another version or model
        self.assertTrue(self.switches()["pages"])

    def test_a_menu_that_ended_by_itself(self):
        self.open()
        self.json("POST", "/api/kernel/quick", {"key": "timer", "on": True})
        self.engine.menus[0].ended = True
        self.assertEqual(self.switches(), {"timer": True, "pages": False, "never": False})  # From the file
        self.assertEqual(self.json("GET", "/api/kernel/state")["state"], "closed")
        number = self.open()
        self.engine.menus[1].ended = True
        self.assertTrue(self.json("POST", "/api/kernel/set", {"menu": number, "name": "A", "value": "y"}, status=409)["closed"])
        self.open()
        self.engine.menus[2].ended = True
        self.json("POST", "/api/kernel/quick", {"key": "timer", "on": False})
        self.assertEqual(self.engine.read_options(self.project), {})

    def test_options_stay_with_their_setup(self):
        self.json("POST", "/api/save", {"values": values(**self.CUSTOM)})
        number = self.open()
        self.json("POST", "/api/kernel/set", {"menu": number, "name": "A", "value": "y"})
        self.json("POST", "/api/setups/open", {"name": "workshop", "new": True})
        self.assertTrue(self.engine.menus[0].closed)
        self.open()
        with setups.alone(self.project):  # In the terminal
            setups.switch(self.project, "My Pi")
        self.assertEqual(self.json("GET", "/api/kernel/state")["state"], "closed")
        self.assertEqual(self.ask("POST", "/api/kernel/open", {"values": self.CUSTOM}, X_Pi_Setup=quote("workshop"))[0], 412)

    def test_a_new_name_for_the_setup_changes_nothing(self):
        self.json("POST", "/api/save", {"values": values(**self.CUSTOM)})
        number = self.open()
        self.json("POST", "/api/setups/rename", {"name": "My Pi", "to": "Garage"})
        self.json("POST", "/api/kernel/set", {"menu": number, "name": "A", "value": "y"})
        self.assertEqual((self.open(), self.engine.menus[0].closed), (number, False))

    def test_a_build_gets_the_source(self):
        self.json("POST", "/api/save", {"values": values(**self.CUSTOM)})
        self.open()
        self.json("POST", "/api/build", {})
        self.assertTrue(self.engine.menus[0].closed)
        self.assertTrue(self.json("POST", "/api/kernel/open", {"values": self.CUSTOM}, status=409)["building"])

    def test_a_build_without_a_kernel_changes_nothing(self):
        self.json("POST", "/api/save", {"values": values()})
        self.open()
        self.json("POST", "/api/build", {})
        self.assertEqual(self.open(), self.json("GET", "/api/kernel/state")["number"])
        self.assertFalse(self.engine.menus[0].closed)

    def test_patches(self):
        self.put("kernel/20-b.patch", "x")
        self.put("kernel/10-a.patch", "x")
        self.assertEqual(self.json("GET", "/api/kernel/state")["patches"], ["10-a.patch", "20-b.patch"])

    def test_unexpected_problems_only_mention_a_terminal_that_is_there(self):
        self.engine.models = None
        with mock.patch("sys.stderr"):
            self.assertIn("terminal", self.ask("GET", "/api/kernel/models")[1].decode())
            self.assertNotIn("terminal", self.ask("GET", "/api/kernel/models", User_Agent="Chrome/140 Electron/38 Safari/537")[1].decode())

    def test_other_websites_cant_reach_it(self):
        for path in ("open", "close", "set", "reset", "load", "undo", "quick"):
            self.assertEqual(self.ask("POST", f"/api/kernel/{path}", {}, X_Pi_Image=None)[0], 403)
        self.assertEqual(self.ask("GET", "/api/kernel/state", Sec_Fetch_Site="cross-site")[0], 403)


if __name__ == "__main__":
    unittest.main()
