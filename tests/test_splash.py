import io
import math
import re
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat
from support import ROOT, ProjectTest, values

from piimage import splash as layout
from piimage.banner import banner
from piimage.plymouth import LARGEST, LINE_SCREENS, MEMORY, write_theme
from piimage.splash import LONGEST_ANIMATION, Splash, SplashError, kiosk_still, wallpaper
from piimage.themes import FALLBACKS, THEMES, font, missing_letters, writable

DRAWN = [name for name in THEMES if name != "custom"]
NOWHERE = Path("/nowhere")


def make(theme: str = "orbit", folder: Path = NOWHERE, **changed: str) -> Splash:
    return Splash.from_settings(values(SPLASH=theme, SPLASH_TEXT=changed.pop("text", "My Pi"), **changed), folder)


def difference(a: Image.Image, b: Image.Image) -> float:
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean)


def picture(mode: str = "RGB", size: tuple[int, int] = (120, 80)) -> Image.Image:
    image = Image.new("RGBA", size)
    ImageDraw.Draw(image).ellipse((size[0] // 4, 0, size[0] - 1, size[1] - 1), fill="#e0245e")
    return image.convert(mode)


class Themes(unittest.TestCase):
    def test_the_loop_closes(self):
        for name in DRAWN:
            with self.subTest(name):
                splash = make(name)
                frames = [splash.frame(number, 120) for number in range(splash.frame_count)]
                steps = [difference(a, b) for a, b in zip(frames, [*frames[1:], frames[0]])]
                self.assertGreater(max(steps), 0.05, "Nothing moves")
                self.assertLessEqual(steps[-1], max(steps[:-1]) * 1.05 + 0.01)

    def test_colours_logos_and_text(self):
        logo = picture("RGBA")
        for name in DRAWN:
            for background in ("#000000", "#0a0c14", "#ffffff", "#7a7a7a"):
                for text in ("", "Kjøkken 🎉", "日本語"):
                    with self.subTest(name, background=background, text=text):
                        splash = make(name, text=text, SPLASH_BACKGROUND=background, SPLASH_COLOR="#e0245e")
                        splash.scene.logo = logo if text else None
                        frame = splash.frame(splash.frame_count // 2, 90)
                        self.assertEqual((frame.mode, frame.size), ("RGB", (90, 90)))
                        self.assertGreater(difference(frame, Image.new("RGB", frame.size, background)), 1, "Nothing to see")

    def test_nothing_is_cut_off(self):
        """Light that reaches the side of the picture would end in a straight line."""
        for name in set(DRAWN) - {"glitch"}:  # Which cuts and moves pieces on purpose
            for logo in (None, picture("RGBA", (300, 100))):
                with self.subTest(name, logo=bool(logo)):
                    splash = make(name)
                    splash.scene.logo = logo
                    for number in range(0, splash.frame_count, 4):
                        around = splash.frame(number, 120)
                        around.paste(splash.scene.background, (1, 1, 119, 119))
                        strongest = max(high for _, high in ImageChops.difference(around, Image.new("RGB", around.size, splash.scene.background)).getextrema())
                        self.assertLess(strongest, 16)

    def test_text_can_be_read_on_every_background(self):
        for background, dark in (("#00ff00", False), ("#ffff00", False), ("#0000ff", True), ("#c00000", True), ("#ffffff", False), ("#000000", True)):
            self.assertEqual(make(SPLASH_BACKGROUND=background).scene.dark, dark, background)

    def test_letters_without_a_font_are_left_out(self):
        self.assertEqual(writable("  Pi \U0010fffd\u0301 e\u0301 "), "Pi é")
        self.assertIsNone(make(text="\U0010fffd").text_image(1080))

    @unittest.skipUnless(all(font(name, 109) for name in ("Inter-Bold", *FALLBACKS)), "Our fonts aren't installed")
    def test_missing_letters_are_noticed(self):
        for text in ("", "  My   Pi ", "a\u030a", "Kjøkken 🎉 👍🏽", "Привет", "日本語", "내 파이", "مرحبا"):
            self.assertFalse(missing_letters(text), text)
        for text in ("ห้องครัว", "रसोई घर", "Pi \U0010fffd"):
            self.assertTrue(missing_letters(text), text)

    def test_a_wide_logo_is_large_enough_to_read(self):
        for name in ("orbit", "pulse", "warp", "ring"):
            with self.subTest(name):
                splash = make(name)
                splash.scene.logo = Image.new("RGBA", (800, 100), "#ff0000")
                red = splash.frame(0, 400).convert("RGB").split()[0].crop((0, 199, 400, 200)).point(lambda value: 255 * (value > 250))
                self.assertGreater(red.histogram()[255], 190)

    def test_a_logo_in_the_background_colour_gets_an_edge(self):
        def hidden(background: str, logo: Image.Image) -> bool:
            splash = make(SPLASH_BACKGROUND=background)
            splash.scene.logo = logo
            return splash.scene.logo_is_hidden

        def with_letters(colour: str, letters: str) -> Image.Image:
            """An icon with letters beside it, as many logos are."""
            image = Image.new("RGBA", (200, 60))
            ImageDraw.Draw(image).ellipse((0, 0, 59, 59), fill=colour)
            ImageDraw.Draw(image).rectangle((80, 10, 199, 49), fill=letters)
            return image

        self.assertTrue(hidden("#0a0c14", with_letters("red", "black")))
        self.assertTrue(hidden("#0a0c14", with_letters("#1a237e", "#1a237e")))
        self.assertTrue(hidden("#ffffff", with_letters("red", "white")))
        self.assertFalse(hidden("#0a0c14", with_letters("red", "white")))
        self.assertFalse(hidden("#0a0c14", Image.new("RGBA", (80, 50), "black")), "A picture without see-through parts needs no edge")


class Screens(unittest.TestCase):
    def test_fits_every_screen(self):
        splash = make(text="W" * 40)
        for size in ((1920, 1080), (800, 480), (1080, 1920), (320, 240), (3840, 2160)):
            with self.subTest(size=size):
                screen = splash.screen(5, *size, done=0.5)
                self.assertEqual(screen.size, size)
                box = ImageChops.difference(screen, Image.new("RGB", size, splash.scene.background)).getbbox()
                self.assertGreater(box[0], 0)
                self.assertLess(box[2], size[0])

    def test_preview(self):
        for kind in ("WEBP", "GIF"):
            with Image.open(io.BytesIO(make("pulse").preview(320, 180, kind))) as preview:
                self.assertEqual((preview.format, preview.size), (kind, (320, 180)))
                self.assertGreater(preview.n_frames, 20)

    def test_still_and_wallpaper(self):
        self.assertEqual(kiosk_still(make("berry")).size, (1920, 1080))
        self.assertEqual(wallpaper("#00e5a0", "#ffffff").size, (2560, 1440))

    def test_progress_bar_can_be_off(self):
        on, off = (make("berry", SPLASH_PROGRESS=choice).screen(0, 640, 360, done=0.5) for choice in "10")
        self.assertIsNotNone(ImageChops.difference(on, off).getbbox())


class OwnPictures(ProjectTest):
    def splash(self, name: str, content: bytes, theme: str = "custom") -> Splash:
        self.put(f"splash/{name}", content)
        return make(theme, self.project / "customize/splash")

    def encode(self, image: Image.Image, kind: str, **options) -> bytes:
        out = io.BytesIO()
        image.save(out, kind, **options)
        return out.getvalue()

    def animation(self, count: int, kind: str = "GIF", duration=40) -> bytes:
        frames = []
        for i in range(count):
            image = Image.new("RGB", (60, 40), "white")
            ImageDraw.Draw(image).rectangle((i % 50, 5, i % 50 + 9, 14 + i // 50), fill="#0a84ff")
            frames.append(image)
        return self.encode(frames[0], kind, save_all=True, append_images=frames[1:], duration=duration, loop=0)

    def test_logos(self):
        palette = picture("RGBA").convert("RGB").quantize(8)
        for name, content in {
            "huge.png": self.encode(picture(size=(6000, 4000)), "PNG"),
            "dot.png": self.encode(Image.new("RGB", (1, 1), "red"), "PNG"),
            "line.png": self.encode(Image.new("RGB", (900, 2), "red"), "PNG"),
            "palette.png": self.encode(palette, "PNG", transparency=0),
            "grey.png": self.encode(picture("LA"), "PNG"),
            "deep.png": self.encode(Image.new("I;16", (50, 50), 40000), "PNG"),
            "print.jpg": self.encode(picture("RGB").convert("CMYK"), "JPEG"),
            "web.webp": self.encode(picture("RGBA"), "WEBP"),
        }.items():
            with self.subTest(name):
                path = self.put(f"splash/logo{Path(name).suffix}", content)
                for theme in ("custom", "orbit"):
                    splash = make(theme, path.parent, text="")
                    self.assertGreater(difference(splash.frame(3, 100), Image.new("RGB", (100, 100), splash.scene.background)), 0)
                path.unlink()

    def test_animations(self):
        for name, content, count, seconds in (
            ("animation.gif", self.animation(20), 20, 0.8),
            ("animation.webp", self.animation(20, "WEBP"), 20, 0.8),
            ("animation.png", self.animation(20, "PNG"), 20, 0.8),
            ("animation.gif", self.animation(3, duration=[100, 300, 200]), 6, 0.6),
            ("animation.gif", self.animation(4, duration=0), 4, 0.4),
        ):
            with self.subTest(name, count=count):
                splash = self.splash(name, content)
                self.assertEqual(splash.frame_count, count)
                self.assertAlmostEqual(splash.seconds, seconds, 2)
                (self.project / "customize/splash" / name).unlink()

    def test_very_long_animation(self):
        start = time.monotonic()
        splash = self.splash("animation.gif", self.animation(1000))
        self.assertLessEqual(splash.frame_count, LONGEST_ANIMATION)
        self.assertLess(time.monotonic() - start, 30)

    def test_one_frame_is_a_logo(self):
        splash = self.splash("animation.gif", self.animation(1))
        self.assertIsNotNone(splash.scene.logo)
        self.assertGreater(splash.frame_count, 1)

    def test_broken_files(self):
        whole = self.encode(picture(size=(400, 400)), "PNG")
        for name, content in (("logo.png", b"not a picture"), ("logo.png", b""), ("logo.svg", b"<svg/>"), ("logo.png", b"%!PS-Adobe-3.0 EPSF-3.0\n"),
                              ("logo.png", self.encode(Image.new("1", (9000, 9000)), "PNG")), ("logo.png", self.encode(Image.new("1", (20000, 20000)), "PNG")), ("logo.png", whole[: len(whole) // 2]), ("animation.gif", b"GIF89a"),
                              ("logo.png", self.encode(Image.new("RGBA", (9, 9)), "PNG"))):
            with self.subTest(name, content=content[:20]), self.assertRaisesRegex(SplashError, f"customize/splash/{name}"):
                self.splash(name, content)
            (self.project / "customize/splash" / name).unlink()

    def test_a_wide_logo_still_moves(self):
        self.put("splash/logo.png", self.encode(picture(size=(900, 200)), "PNG"))
        splash = make("custom", self.project / "customize/splash", text="")
        self.assertGreater(difference(splash.frame(15, 200), splash.frame(45, 200)), 0.5)

    def test_custom_needs_a_picture(self):
        with self.assertRaisesRegex(SplashError, "customize/splash/logo.png"):
            make("custom")


class Plymouth(ProjectTest):
    def write(self, splash: Splash, upside_down: bool = False) -> tuple[Path, str]:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "pi-image"
        write_theme(splash, path, upside_down)
        return path, (path / "pi-image.script").read_text()

    def test_files(self):
        splash = make("horizon")
        folder, script = self.write(splash)
        self.assertLess(sum(path.stat().st_size for path in folder.iterdir()), LARGEST * 1.1)
        for number in range(splash.frame_count):
            self.assertTrue((folder / f"frame-1080-{number}.png").is_file())
        for height in LINE_SCREENS:
            for name in ("text", "track", "bar", "tip"):
                self.assertTrue((folder / f"{name}-{height}.png").is_file())
        with Image.open(folder / "frame-1080-0.png") as frame:
            self.assertLess(frame.width * frame.height * 4 * splash.frame_count, MEMORY)
        self.assertEqual(script.count("{"), script.count("}"))
        self.assertIn(f"count = {splash.frame_count};", script)
        self.assertIn(f"art_centre = {layout.ART_CENTRE};", script)

    def test_same_picture_as_the_preview(self):
        """Puts the files together like the script does. Real Plymouth, tried by hand, gives the same picture."""
        splash = make("ring", SPLASH_BACKGROUND="#f4f6fa")
        folder, script = self.write(splash)
        numbers = {name: float(value) for name, value in re.findall(r"^([\w.\[\]]+) = ([\d.]+);$", script, re.M)}
        size = round(1080 * layout.ART_HEIGHT)
        self.assertEqual(numbers["art[1].size"], size)
        screen = Image.new("RGB", (1920, 1080), splash.scene.background)
        left, top = math.floor((1920 - size) / 2 + 0.5), math.floor(1080 * layout.ART_CENTRE - size / 2 + 0.5)
        frame = Image.open(folder / "frame-1080-7.png").convert("RGBA")
        screen.paste(frame, (left + int(numbers["art[1].x"]), top + int(numbers["art[1].y"])), frame)
        text = Image.open(folder / "text-1080.png").convert("RGBA")
        screen.paste(text, (math.floor((1920 - text.width) / 2 + 0.5), math.floor(1080 * layout.TEXT_CENTRE - text.height / 2 + 0.5)), text)
        furthest = max(high for _, high in ImageChops.difference(screen, splash.screen(7, 1920, 1080, None)).getextrema())
        self.assertLessEqual(furthest, 2)

    def test_upside_down(self):
        """Real Plymouth, tried by hand, shows exactly the normal screen turned by half a turn."""
        for theme in ("pulse", "warp"):  # Full colour, and 256 colours
            splash = make(theme)
            normal, normal_script = self.write(splash)
            turned, turned_script = self.write(splash, upside_down=True)
            self.assertEqual(turned_script, normal_script.replace("upside_down = 0;", "upside_down = 1;"))
            for path in normal.glob("*.png"):
                with Image.open(path) as a, Image.open(turned / path.name) as b:
                    self.assertEqual(a.convert("RGBA").rotate(180).tobytes(), b.convert("RGBA").tobytes(), path.name)

    def test_who_turns_the_screen(self):
        """At 180 the kernel would turn everything, and then the kiosk and the desktop turn it back."""
        for rotation, console, side in (("0", None, None), ("90", 1, "right_side_up"), ("180", 2, None), ("270", 3, "left_side_up")):
            with self.subTest(rotation):
                boot = self.temporary / rotation / "boot/firmware"
                boot.mkdir(parents=True)
                (boot / "cmdline.txt").write_text("root=/dev/sda2 quiet\n")
                (boot / "config.txt").touch()
                (self.temporary / "settings").write_text(f"SCREEN_ROTATION={rotation}\n")
                subprocess.run(["bash", "-e", "01-run.sh"], cwd=ROOT / "builder/stage-custom/00-system", check=True,
                               env={"PATH": "/usr/bin:/bin", "ROOTFS_DIR": str(self.temporary / rotation), "PREPARED_DIR": str(self.temporary)})
                words = (boot / "cmdline.txt").read_text().split()
                self.assertEqual([word for word in words if word.startswith("fbcon")], [f"fbcon=rotate:{console}"] if console else [])
                self.assertEqual([word.split("=")[-1] for word in words if word.startswith("video")], [side] * 4 if side else [])

    def test_without_text_and_bar(self):
        folder, _ = self.write(make("pulse", text="", SPLASH_PROGRESS="0"))
        self.assertEqual([path.name for path in folder.iterdir() if not path.name.startswith(("frame-", "pi-image."))], [])


class Banner(unittest.TestCase):
    def test_width(self):
        for text in ("pi", "raspberrypi", "raspberrypi-livingroom-1", "ÅRSMØTE på hytta", "W" * 24, "日本 Pi", "🎉"):
            for columns in (78, 40):
                with self.subTest(text, columns=columns):
                    lines = re.sub(r"\033\[[\d;]*m", "", banner(text, "#00e5a0", columns)).splitlines()
                    self.assertTrue(any(line.strip() for line in lines))
                    self.assertLessEqual(max(map(len, lines)), columns)

    def test_ends_without_colour(self):
        self.assertTrue(banner("raspberrypi", "#00e5a0").endswith("\033[0m\n"))

    def test_long_names_take_two_lines(self):
        for text in ("raspberrypi-livingroom-1", "Welcome to the workshop!"):
            self.assertLessEqual(banner(text, "#00e5a0").count("\n"), 14)

    def test_other_alphabets_stay_text(self):
        for text in ("\U0010fffd", "日本 Pi", "مرحبا"):
            self.assertIn(text, banner(text, "#00e5a0"))

    def test_accents_from_a_mac(self):
        self.assertEqual(banner("a\u030a", "#00e5a0"), banner("å", "#00e5a0"))


if __name__ == "__main__":
    unittest.main()
