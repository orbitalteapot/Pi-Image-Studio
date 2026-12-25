"""Several setups in one project: names, switching, what happens when it stops halfway, and Studio."""

import fcntl
import io
import os
import shutil
import time
import unittest
from contextlib import redirect_stdout
from itertools import count
from unittest import mock
from urllib.parse import quote

import test_studio
from support import ProjectTest, settings, values

from piimage import build, cli, setups


class Stop(Exception):
    pass


class SetupsTest(ProjectTest):
    def setUp(self) -> None:
        super().setUp()
        self.config = self.project / "config.env"
        patch = mock.patch.object(build, "WORK", self.temporary / "work")
        patch.start()
        self.addCleanup(patch.stop)

    def switch(self, name: str, new: bool = False) -> None:
        with setups.alone(self.project):
            setups.switch(self.project, name, new)

    def two(self) -> None:
        """living-room with a logo and a wallpaper is in use. workshop has another logo and an animation."""
        settings.save(self.config, values(TARGET_HOSTNAME="workshop", WPA_ESSID="Shed", WPA_PASSWORD="shed-secret"))
        self.put("splash/logo.jpg", "logo of workshop")
        self.put("splash/animation.gif", "animation of workshop")
        with setups.alone(self.project):
            setups.rename(self.project, "My Pi", "workshop")
        self.switch("living-room", new=True)
        settings.save(self.config, values(TARGET_HOSTNAME="living-room", FIRST_USER_PASS="living-secret"))
        (self.project / "customize/splash/logo.jpg").unlink()
        (self.project / "customize/splash/animation.gif").unlink()
        self.put("splash/logo.png", "logo of living-room")
        self.put("wallpaper.jpg", "wallpaper of living-room")

    def live(self) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in [self.config, *setups.own_pictures(self.project)]}

    def waiting(self, name: str) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in (self.project / "setups" / name).iterdir()}


class Names(unittest.TestCase):
    def test_good_and_bad(self):
        for name in ("living-room", "Stue på hytta", "Pi_4 garage", "2", "x" * 40, "Κουζίνα", "console", "रसोई"):
            self.assertIsNone(setups.problem_with(name), name)
        for name in ("", "x" * 41, "a/b", "..", "a.b", ".hidden", "-e", "_x", "a\\b", "a:b", "CON", "nul", "Com1", "lpt9", "a\0", "a\nb", "a\u200bb", "🍓"):
            self.assertIsNotNone(setups.problem_with(name), name)
        self.assertEqual(setups.tidy("  living   room\t"), "living room")

    def test_upper_and_lower_case_are_the_same(self):
        self.assertEqual(setups.find("WORKSHOP", ["a", "Workshop"]), "Workshop")
        self.assertEqual(setups.find("a\u030a", ["Å"]), "Å")
        self.assertEqual(setups.free_name("My Pi", ["my pi", "My Pi 2"]), "My Pi 3")
        self.assertEqual(len(setups.free_name("x" * 40, ["x" * 40])), 40)


class Switching(SetupsTest):
    def test_a_project_without_setups_stays_as_it_is(self):
        settings.save(self.config, values())
        self.assertEqual((setups.in_use(self.project), setups.all_names(self.project)), ("My Pi", ["My Pi"]))
        setups.recover(self.project)
        self.assertFalse((self.project / "setups").exists())

    def test_there_and_back(self):
        self.two()
        living = self.live()
        self.assertEqual(setups.all_names(self.project), ["living-room", "workshop"])
        self.switch("Workshop")
        self.assertEqual(setups.in_use(self.project), "workshop")
        self.assertEqual(self.waiting("living-room"), living)
        self.assertEqual(set(self.live()), {"config.env", "logo.jpg", "animation.gif"})
        self.assertEqual(settings.load(self.config, {}).values["WPA_PASSWORD"], "shed-secret")
        self.assertEqual({path.name for path in (self.project / "setups").iterdir()}, {"in-use.txt", "living-room"})
        self.switch("living-room")
        self.assertEqual(self.live(), living)
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)

    def test_other_files_are_shared(self):
        self.two()
        self.put("packages.txt", "vim")
        self.put("splash/README.md", "about logo")
        self.switch("workshop")
        self.assertTrue((self.project / "customize/packages.txt").exists())
        self.assertTrue((self.project / "customize/splash/README.md").exists())

    def test_files_belong_to_the_owner_of_the_project(self):
        with mock.patch.object(setups, "give_to_user") as given:
            self.two()
            self.switch("workshop")
        given_paths = {str(path.relative_to(self.project)) for call in given.call_args_list for path in call.args[1:]}
        self.assertLessEqual({"setups", "setups/.left", "setups/.new"}, given_paths)

    def test_names_that_are_taken_or_unknown(self):
        self.two()
        for action in (lambda: self.switch("WORKSHOP", new=True), lambda: self.switch("Living-Room", new=True), lambda: self.switch("garage"), lambda: self.switch("con", new=True)):
            with self.assertRaises(setups.SetupError):
                action()
        self.assertEqual(setups.all_names(self.project), ["living-room", "workshop"])

    def test_rename(self):
        self.two()
        waiting, live = self.waiting("workshop"), self.live()
        setups.rename(self.project, "workshop", "Workshop")
        self.assertEqual(self.waiting("Workshop"), waiting)
        setups.rename(self.project, "living-room", "Stue")
        self.assertEqual((setups.in_use(self.project), setups.all_names(self.project), self.live()), ("Stue", ["Stue", "Workshop"], live))
        for name, to in (("Stue", "workshop"), ("Workshop", "stue"), ("nothing", "x"), ("Workshop", "../x")):
            with self.assertRaises(setups.SetupError):
                setups.rename(self.project, name, to)

    def test_delete(self):
        self.two()
        with self.assertRaisesRegex(setups.SetupError, "using"):
            setups.delete(self.project, "Living-room")
        setups.delete(self.project, "workshop")
        self.assertEqual(setups.all_names(self.project), ["living-room"])
        self.assertEqual([path.name for path in (self.project / "setups").iterdir()], ["in-use.txt"])

    def test_changes_by_hand_never_lose_a_setup(self):
        self.two()
        living, workshop = self.live(), self.waiting("workshop")
        # Someone thinks that this file is how you switch
        (self.project / "setups/in-use.txt").write_bytes(b"\xef\xbb\xbfworkshop\r\nliving-room\r\n")
        self.assertEqual(self.live(), living)
        self.switch("garage", new=True)
        self.assertEqual(setups.all_names(self.project), ["garage", "workshop", "workshop 2"])
        self.assertEqual((self.waiting("workshop"), self.waiting("workshop 2")), (living, workshop))
        # Or removes it
        (self.project / "setups/in-use.txt").unlink()
        shutil.copytree(self.project / "setups/workshop", self.project / "setups/my pi")
        self.assertEqual(setups.in_use(self.project), "My Pi 2")

    def test_nothing_is_lost_when_it_stops_halfway(self):
        """Stops at every single step on the disk, and looks at what is there afterwards."""
        for new in (False, True):
            for steps in count():
                self.setUp()
                self.two()
                living, workshop = self.live(), self.waiting("workshop")
                left = iter(range(steps))

                def step(action):
                    def limited(*arguments, **more):
                        if next(left, None) is None:
                            raise Stop
                        return action(*arguments, **more)
                    return limited

                names = ((setups.Path, "replace"), (setups.Path, "rename"), (setups.Path, "unlink"), (setups.Path, "mkdir"), (setups.shutil, "copyfile"), (os, "rmdir"), (os, "unlink"))
                patches = [mock.patch.object(place, name, step(getattr(place, name))) for place, name in names]
                for patch in patches:
                    patch.start()
                try:
                    self.switch("garage" if new else "workshop", new)
                    stopped = False
                except Stop:
                    stopped = True
                finally:
                    for patch in patches:
                        patch.stop()
                with self.subTest(new=new, steps=steps):
                    setups.recover(self.project)
                    current = setups.in_use(self.project)
                    self.assertEqual(setups.all_names(self.project), ["garage"] * (current == "garage") + ["living-room", "workshop"])
                    self.assertEqual(self.live(), workshop if current == "workshop" else living)
                    for name, expected in (("living-room", living), ("workshop", workshop)):
                        if name != current:
                            self.assertEqual(self.waiting(name), expected)
                    self.switch("workshop")  # Everything still works
                    self.assertEqual(self.live(), workshop)
                    self.assertLessEqual({path.name for path in (self.project / "setups").iterdir()}, {"in-use.txt", "living-room", "garage", ".new"})
                if not stopped:
                    break
            self.assertGreater(steps, 15)

    def test_not_while_an_image_is_built(self):
        self.two()
        build.WORK.mkdir()
        with open(build.WORK / "lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaisesRegex(build.BuildError, "being built"):
                self.switch("workshop")
        self.assertEqual(setups.in_use(self.project), "living-room")
        self.switch("workshop")


class InTheTerminal(SetupsTest):
    def run_it(self, *arguments: str, answer: str = "", tty: bool = True) -> tuple[int, str]:
        out = io.StringIO()
        with (mock.patch("sys.argv", ["pi-image", *arguments]), mock.patch.dict(os.environ, {"PROJECT_DIR": str(self.project)}), mock.patch("builtins.input", lambda _: answer),
              mock.patch("sys.stdin", mock.Mock(isatty=lambda: tty)), mock.patch("sys.stderr", out), mock.patch("signal.signal"), redirect_stdout(out), self.assertRaises(SystemExit) as end):
            cli.main()
        return end.exception.code, out.getvalue()

    def test_list_and_switch(self):
        self.two()
        self.assertIn("living-room  (in use)", self.run_it("setups")[1])
        code, said = self.run_it("use", "workshop")
        self.assertEqual((code, setups.in_use(self.project)), (0, "workshop"), said)
        self.assertIn("already", self.run_it("use", "Workshop")[1])
        for picture in setups.own_pictures(self.project):
            picture.unlink()
        self.assertRegex(self.run_it("check")[1], r"Setup +workshop")

    def test_a_new_one_is_asked_first(self):
        settings.save(self.config, values())
        self.run_it("use", "Living", "room", answer="n")
        self.assertEqual(setups.all_names(self.project), ["My Pi"])
        self.assertEqual(self.run_it("use", "Living", "room", tty=False)[0], 1)
        self.assertEqual(self.run_it("use", "Living", "room", answer="y")[0], 0)
        self.assertEqual(setups.all_names(self.project), ["Living room", "My Pi"])
        self.assertEqual(self.run_it("use")[0], 1)
        self.assertIn("letters", self.run_it("use", "a/b")[1])


class InStudio(test_studio.StudioTest):
    build = test_studio.WAIT

    def setUp(self) -> None:
        super().setUp()
        patch = mock.patch.object(build, "WORK", self.temporary / "work")
        patch.start()
        self.addCleanup(patch.stop)
        self.json("POST", "/api/save", {"values": values(WPA_ESSID="Home", WPA_PASSWORD="wifi-secret")})

    def test_a_page_that_isnt_ready_is_kept_too(self):
        start = self.json("GET", "/api/start")
        self.assertEqual((start["setup"], start["setups"]), ("My Pi", ["My Pi"]))
        page = {"FIRST_USER_NAME": "", "FIRST_USER_PASS": None, "TARGET_HOSTNAME": "half"}
        answer = self.json("POST", "/api/setups/open", {"name": " living-room ", "new": True, "values": page, "version": start["version"]})
        self.assertEqual(answer, {"setup": "living-room", "setups": ["living-room", "My Pi"]})
        self.json("POST", "/api/save", {"values": values(TARGET_HOSTNAME="living", WPA_PASSWORD="")})
        self.json("POST", "/api/upload/logo", test_studio.picture())
        self.json("POST", "/api/setups/open", {"name": "My Pi"})
        start = self.json("GET", "/api/start")
        self.assertEqual((start["values"]["TARGET_HOSTNAME"], start["values"]["FIRST_USER_NAME"], start["custom"]["logo"]), ("half", "", False))
        self.assertEqual(start["saved_secrets"], ["FIRST_USER_PASS", "WPA_PASSWORD"])
        self.json("POST", "/api/setups/open", {"name": "living-room"})
        self.assertTrue(self.json("GET", "/api/start")["custom"]["logo"])

    def test_rename_and_delete(self):
        self.json("POST", "/api/setups/open", {"name": "workshop", "new": True})
        self.assertEqual(self.json("POST", "/api/setups/rename", {"name": "My Pi", "to": "Stue"})["setups"], ["Stue", "workshop"])
        self.json("POST", "/api/setups/delete", {"name": "workshop"}, status=409)
        self.assertEqual(self.json("POST", "/api/setups/delete", {"name": "Stue"})["setups"], ["workshop"])
        self.json("POST", "/api/setups/delete", {}, status=400)
        self.json("POST", "/api/setups/open", {"name": "../x", "new": True}, status=409)
        self.json("POST", "/api/setups/open", {"name": "gone"}, status=409)

    def test_line_breaks_cant_damage_the_file(self):
        before = self.config.read_bytes()
        self.json("POST", "/api/setups/open", {"name": "x", "new": True, "values": {"KIOSK_URL": 'x\nFIRST_USER_PASS="y"'}}, status=422)
        self.assertEqual((self.config.read_bytes(), setups.in_use(self.project)), (before, "My Pi"))

    def test_an_old_tab_cant_change_another_setup(self):
        self.json("POST", "/api/setups/open", {"name": "Kjøkken", "new": True})
        before = self.config.read_bytes()
        for method, path, body in (("POST", "/api/save", {"values": {"ARCH": "armhf"}}), ("POST", "/api/build", {}), ("POST", "/api/upload/logo", test_studio.picture()), ("DELETE", "/api/upload/logo", None),
                                   ("POST", "/api/setups/open", {"name": "z", "new": True})):
            self.assertEqual(self.ask(method, path, body, X_Pi_Setup=quote("My Pi"))[0], 412, path)
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(self.ask("POST", "/api/save", {"values": {}}, X_Pi_Setup=quote("Kjøkken"))[0], 200)

    def test_changes_somewhere_else_are_noticed(self):
        version = self.json("GET", "/api/start")["version"]
        saved = self.json("POST", "/api/save", {"values": {"TARGET_HOSTNAME": "other-tab"}, "version": version})
        refused = self.json("POST", "/api/save", {"values": {"TARGET_HOSTNAME": "old-tab"}, "version": version}, status=412)
        self.assertEqual(refused["version"], saved["version"])
        self.json("POST", "/api/setups/open", {"name": "x", "new": True, "values": {}, "version": version}, status=412)
        saved = self.json("POST", "/api/save", {"values": {"TARGET_HOSTNAME": "old-tab"}, "version": saved["version"]})
        # A page never has an old password, so another one is no reason to ask
        self.assertEqual(self.json("POST", "/api/save", {"values": {"FIRST_USER_PASS": "another-one"}, "version": saved["version"]})["version"], saved["version"])

    def test_only_shows_the_image_of_this_setup(self):
        self.json("POST", "/api/build", {})
        self.json("POST", "/api/stop", {})
        for _ in range(100):
            if (state := self.json("GET", "/api/start")["build"]["state"]) == "stopped":
                break
            time.sleep(0.1)
        self.assertEqual(state, "stopped")
        self.json("POST", "/api/setups/open", {"name": "workshop", "new": True})
        self.assertEqual(self.json("GET", "/api/start")["build"]["state"], "idle")
        self.json("POST", "/api/setups/open", {"name": "My Pi"})
        self.json("POST", "/api/setups/rename", {"name": "My Pi", "to": "Stue"})
        self.assertEqual(self.json("GET", "/api/start")["build"]["state"], "stopped")

    def test_not_while_an_image_is_built(self):
        self.json("POST", "/api/setups/open", {"name": "workshop", "new": True})
        self.json("POST", "/api/build", {})
        self.assertIn("being built", self.json("POST", "/api/setups/open", {"name": "My Pi", "values": {"TARGET_HOSTNAME": "changed"}}, status=409)["error"])
        self.assertNotIn("changed", self.config.read_text())
        self.assertEqual(self.ask("POST", "/api/stop", {}, X_Pi_Setup="My%20Pi")[0], 200)


if __name__ == "__main__":
    unittest.main()
