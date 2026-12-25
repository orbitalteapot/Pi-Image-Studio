"""Studio's server: the JSON it speaks, who may talk to it, pictures and builds."""

import http.client
import io
import json
import os
import stat
import sys
import threading
import time
import unittest

from PIL import Image
from support import ProjectTest, settings, values

from piimage import studio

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
        self.assertEqual(events[1]["values"]["TARGET_HOSTNAME"], "workshop")
        self.assertNotIn("FIRST_USER_PASS", events[1]["values"])
        self.assertEqual([event["line"] for event in events[4:7]], ["not JSON", f"Fetched a file for {self.project}", "Password: not in the environment"])
        again = self.events(("done",), after=str(events[-2]["id"]))
        self.assertEqual([event["type"] for event in again], ["hello", "done"])
        self.assertEqual(self.json("GET", "/api/start")["build"], {"state": "done"})
        self.json("POST", "/api/build", {})  # A new one can start right away


class StoppedBuildTest(BuildTest):
    build = WAIT
    test_events_from_the_start = test_needs_good_settings = None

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
    test_events_from_the_start = test_needs_good_settings = None

    def test_crash_is_a_failure(self):
        self.start()
        last = self.events(("failed", "done"))[-1]
        self.assertEqual(last["type"], "failed")
        self.assertIn("code 3", last["message"])
        self.assertIn("not JSON", last["log"])


if __name__ == "__main__":
    unittest.main()
