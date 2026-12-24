"""Turns a theme into something to look at: frames, a full-screen preview, a wallpaper."""

import io
import math
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from .themes import TAU, THEMES, Scene, font, mix, parse_colour, read_animation

LOGO_TYPES = (".png", ".jpg", ".jpeg", ".webp")
ANIMATION_TYPES = (".gif", ".apng", ".webp", ".png")

# Shared by the preview and the Plymouth script, as fractions of the screen height
ART_HEIGHT = 0.46
ART_CENTRE = 0.44
TEXT_CENTRE = 0.755
BAR_CENTRE = 0.84
BAR_WIDTH = 0.36
BAR_HEIGHT = 0.007


class SplashError(Exception):
    """Something is wrong with the user's logo or animation. Shown as it is."""


def find_file(folder: Path, stem: str, types: tuple[str, ...]) -> Path | None:
    if folder.is_dir():
        for path in sorted(folder.iterdir()):
            if path.stem.lower() == stem and path.suffix.lower() in types:
                return path
    return None


@dataclass
class Splash:
    theme: str
    scene: Scene
    progress: bool = True
    fps: int = 25
    seconds: float = 2.4

    @classmethod
    def from_settings(cls, values: dict[str, str], folder: Path, size: int = 400, fps: int = 25) -> "Splash":
        """folder is customize/splash, with an optional logo.png and animation.gif."""
        theme = values["SPLASH"]
        scene = Scene(size=size, colour=parse_colour(values["SPLASH_COLOR"]), background=parse_colour(values["SPLASH_BACKGROUND"]),
                      text=values.get("SPLASH_TEXT", ""))
        seconds = THEMES[theme].seconds
        logo, animation = find_file(folder, "logo", LOGO_TYPES), find_file(folder, "animation", ANIMATION_TYPES)
        try:
            if logo:
                with Image.open(logo) as picture:
                    picture.thumbnail((1200, 1200))
                    scene.logo = picture.convert("RGBA")
            if theme == "custom" and animation:
                scene.animation, seconds = read_animation(animation)
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            raise SplashError(f"Couldn't read a picture in customize/splash: {error}") from error
        if theme == "custom" and not scene.logo and not scene.animation:
            raise SplashError("The splash \"custom\" needs your own picture: customize/splash/logo.png or customize/splash/animation.gif.")
        return cls(theme, scene, values.get("SPLASH_PROGRESS", "1") == "1", fps, seconds)

    @property
    def frame_count(self) -> int:
        if self.theme == "custom" and self.scene.animation:
            return min(len(self.scene.animation), max(2, round(self.seconds * self.fps)))
        return max(2, round(self.seconds * self.fps))

    def frame(self, number: int) -> Image.Image:
        return THEMES[self.theme].draw(self.scene, (number % self.frame_count) / self.frame_count)

    def text_image(self, height: int) -> Image.Image | None:
        """The line under the animation. height is the screen height."""
        # These two already show the text themselves
        if not self.scene.text.strip() or self.theme == "terminal" or (self.theme == "glitch" and self.scene.logo is None):
            return None
        face = font("Inter-Medium", height * 0.034)
        left, top, right, bottom = face.getbbox(self.scene.text)
        image = Image.new("RGB", (right - left + 4, bottom - top + 4), self.scene.background)
        dark = sum(self.scene.background) < 384
        ink = mix(self.scene.background, (255, 255, 255) if dark else (0, 0, 0), 0.82)
        ImageDraw.Draw(image).text((2 - left, 2 - top), self.scene.text, font=face, fill=ink)
        return image

    def bar_colours(self):
        return mix(self.scene.background, self.scene.colour, 0.18), self.scene.colour

    def screen(self, number: int, width: int, height: int, done: float = 0.0) -> Image.Image:
        """A picture of the whole screen, laid out like the Plymouth script does it."""
        screen = Image.new("RGB", (width, height), self.scene.background)
        art = round(min(height * ART_HEIGHT, width * 0.8))
        frame = self.frame(number)
        if frame.width != art:
            frame = frame.resize((art, art), Image.Resampling.LANCZOS)
        screen.paste(frame, ((width - art) // 2, round(height * ART_CENTRE - art / 2)))
        text = self.text_image(height)
        if text:
            if text.width > width * 0.9:
                text = text.resize((round(width * 0.9), max(1, round(text.height * width * 0.9 / text.width))), Image.Resampling.LANCZOS)
            screen.paste(text, ((width - text.width) // 2, round(height * TEXT_CENTRE - text.height / 2)))
        if self.progress:
            track, fill = self.bar_colours()
            bar, thick = round(min(height * BAR_WIDTH, width * 0.6)), max(2, round(height * BAR_HEIGHT))
            x, y = (width - bar) // 2, round(height * BAR_CENTRE - thick / 2)
            draw = ImageDraw.Draw(screen)
            draw.rectangle((x, y, x + bar - 1, y + thick - 1), fill=track)
            if done > 0:
                draw.rectangle((x, y, x + max(1, round(bar * min(1, done))) - 1, y + thick - 1), fill=fill)
        return screen

    def preview(self, width: int = 640, height: int = 360, fps: int = 20, kind: str = "WEBP") -> bytes:
        """An animated picture of the boot screen. Loops often enough to show the bar filling."""
        art = round(height * ART_HEIGHT)
        small = Splash(self.theme, Scene(size=art, colour=self.scene.colour, background=self.scene.background, text=self.scene.text,
                                         logo=self.scene.logo, animation=self.scene.animation), self.progress, fps, self.seconds)
        loops = max(1, round(4 / self.seconds)) if self.progress else 1
        total = small.frame_count * loops
        frames = [small.screen(i, width, height, 1 - (1 - i / total) ** 2) for i in range(total)]
        out = io.BytesIO()
        options = {"quality": 80, "method": 0} if kind == "WEBP" else {"optimize": False}
        frames[0].save(out, kind, save_all=True, append_images=frames[1:], duration=round(1000 * self.seconds / small.frame_count), loop=0, **options)
        return out.getvalue()


def wallpaper(colour: str, background: str, width: int = 2560, height: int = 1440) -> Image.Image:
    """A calm desktop background in the same colours as the boot animation."""
    scene = Scene(size=8, colour=parse_colour(colour), background=parse_colour(background))
    w, h = width // 4, height // 4
    image = Image.new("RGB", (w, h), scene.background)
    for n, (tint, strength) in enumerate(((scene.second, 0.35), (scene.colour, 0.5), (scene.light, 0.22), (scene.colour, 0.3))):
        layer = Image.new("L", (w, h))
        points = [(x, h * (0.60 + 0.09 * n) + h * 0.13 * math.sin(TAU * x / w * (0.7 + 0.22 * n) + n * 1.9)) for x in range(0, w + 8, 8)]
        ImageDraw.Draw(layer).polygon([*points, (w, h), (0, h)], fill=round(255 * strength))
        fade = Image.linear_gradient("L").rotate(180).resize((w, h))
        layer = Image.composite(layer, Image.new("L", (w, h)), fade.point(lambda v: min(255, v + 60)))
        image.paste(tint, (0, 0), layer.filter(ImageFilter.GaussianBlur(6 + n * 5)))
    image = image.resize((width, height), Image.Resampling.BICUBIC)
    # A little noise hides the bands that smooth gradients get
    noise = Image.effect_noise((width, height), 6).convert("L")
    return Image.blend(image, Image.merge("RGB", (noise, noise, noise)), 0.025)
