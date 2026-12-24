"""Turns a theme into something to look at: frames, a full-screen preview, a wallpaper."""

import io
import math
from dataclasses import dataclass, field, replace
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps, ImageSequence, UnidentifiedImageError

from .themes import BLACK, TAU, THEMES, WHITE, Scene, lettering, mix, parse_colour, writable

LOGO_TYPES = (".png", ".jpg", ".jpeg", ".webp")
ANIMATION_TYPES = (".gif", ".apng", ".webp", ".png")
LARGEST_PICTURE = 50_000_000  # Dots. More would take too much memory on this computer
TOO_LARGE = "it is too large. Around 1000 x 1000 dots is plenty"
LONGEST_ANIMATION = 90  # Frames. More would take too much memory while the Pi starts

# The layout, as parts of the screen's height. The Plymouth script gets the same numbers.
# In a tall, narrow window the *_WIDEST ones decide: parts of the screen's width.
ART_HEIGHT, ART_WIDEST = 0.46, 0.6
ART_CENTRE = 0.44
TEXT_HEIGHT, TEXT_WIDEST = 0.034, 0.9
TEXT_CENTRE = 0.755
BAR_WIDTH, BAR_WIDEST = 0.36, 0.6
BAR_HEIGHT = 0.007
BAR_CENTRE = 0.84

# The moment of the loop that looks best as a still picture
BEST_MOMENT = 0.75


class SplashError(Exception):
    """Something is wrong with the user's logo or animation. Shown as it is."""


def find_file(folder: Path, stem: str, types: tuple[str, ...] = ()) -> Path | None:
    """The first file with this name and one of these endings, or any ending."""
    if folder.is_dir():
        for path in sorted(folder.iterdir()):
            if path.stem.lower() == stem and (not types or path.suffix.lower() in types) and path.is_file():
                return path
    return None


def open_picture(path: Path) -> Image.Image:
    try:
        picture = Image.open(path, formats=("PNG", "JPEG", "GIF", "WEBP"))
    except UnidentifiedImageError as error:
        raise SplashError("it isn't a PNG, JPG, GIF or WebP picture. Open it in a photo program and save it as PNG or GIF") from error
    except Image.DecompressionBombError as error:
        raise SplashError(TOO_LARGE) from error
    if picture.width * picture.height > LARGEST_PICTURE:
        picture.close()
        raise SplashError(TOO_LARGE)
    return picture


def to_rgba(picture: Image.Image) -> Image.Image:
    # Pillow can't go from print colours (CMYK) to RGBA in one step
    return picture.convert("RGBA" if picture.mode in ("P", "PA", "LA", "RGBA") or "transparency" in picture.info else "RGB").convert("RGBA")


def read_logo(path: Path) -> Image.Image:
    with open_picture(path) as source:
        picture = to_rgba(ImageOps.exif_transpose(source))
    box = picture.getchannel("A").getbbox()
    if box is None:
        raise SplashError("it is completely transparent, so there is nothing to see")
    # Without the empty edges, so that every logo gets the same size on the screen
    picture = picture.crop(box)
    picture.thumbnail((1000, 1000), Image.Resampling.LANCZOS)
    return picture


def read_animation(path: Path) -> tuple[list[Image.Image], float]:
    """Frames and length in seconds of a GIF, WebP or APNG file. Frames can last
    different times in the file, but not in the result, so this takes a picture
    at regular times. Only the start of a very long animation is used."""
    with open_picture(path) as source:
        ends, now = [], 0.0
        for frame in ImageSequence.Iterator(source):
            frame.load()  # WebP only knows the time after this
            # Browsers also show frames without a sensible time for a tenth of a second
            time = frame.info.get("duration") or 0
            now += time / 1000 if time > 10 else 0.1
            ends.append(now)
        step = max(0.04, min(b - a for a, b in zip([0.0, *ends], ends)))
        step = max(step, min(0.1, now / LONGEST_ANIMATION))
        count = min(LONGEST_ANIMATION, max(1, round(now / step)))

        frames, number = [], 0
        for i in range(count):
            while ends[number] <= (i + 0.5) * step and number < len(ends) - 1:
                number += 1
            source.seek(number)
            picture = to_rgba(source)
            picture.thumbnail((600, 600))
            frames.append(picture)
    return frames, count * step


@dataclass
class Splash:
    theme: str
    scene: Scene
    progress: bool = True
    fps: float = 25
    seconds: float = 2.4
    # Drawn before: size -> scene, and size and number -> frame
    scenes: dict[int, Scene] = field(default_factory=dict, repr=False)
    frames: dict[tuple[int, int], Image.Image] = field(default_factory=dict, repr=False)

    @classmethod
    def from_settings(cls, values: dict[str, str], folder: Path) -> "Splash":
        """folder is customize/splash, with an optional logo.png and animation.gif."""
        theme = values["SPLASH"]
        scene = Scene(colour=parse_colour(values["SPLASH_COLOR"]), background=parse_colour(values["SPLASH_BACKGROUND"]), text=writable(values["SPLASH_TEXT"]))
        fps, seconds = THEMES[theme].fps, THEMES[theme].seconds
        path = None
        try:
            if path := find_file(folder, "logo", LOGO_TYPES) or find_file(folder, "logo"):
                scene.logo = read_logo(path)
            if theme == "custom" and (path := find_file(folder, "animation", ANIMATION_TYPES) or find_file(folder, "animation")):
                frames, length = read_animation(path)
                if len(frames) > 1:
                    scene.animation, fps, seconds = frames, len(frames) / length, length
                else:
                    scene.logo = frames[0]
        except Exception as error:  # Broken pictures can fail in any way
            reason = error if isinstance(error, SplashError) else "it is damaged. Save it again, or try another picture"
            raise SplashError(f"Can't use customize/splash/{path.name}: {reason}.") from error
        if theme == "custom" and not scene.logo and not scene.animation:
            raise SplashError('The splash "custom" needs your own picture: customize/splash/logo.png or customize/splash/animation.gif.')
        return cls(theme, scene, values.get("SPLASH_PROGRESS", "1") == "1", fps, seconds)

    @property
    def frame_count(self) -> int:
        return max(2, round(self.seconds * self.fps))

    def frame(self, number: int, size: int) -> Image.Image:
        """One picture of the animation, size pixels wide and high."""
        number %= self.frame_count
        if (size, number) not in self.frames:
            scene = self.scenes.setdefault(size, replace(self.scene, size=size))
            self.frames[size, number] = THEMES[self.theme].draw(scene, number / self.frame_count)
        return self.frames[size, number]

    def text_image(self, height: int) -> Image.Image | None:
        """The line under the animation, for a screen of this height."""
        # These two already show the text themselves
        if not self.scene.text or self.theme == "terminal" or (self.theme == "glitch" and self.scene.logo is None):
            return None
        ink = mix(self.scene.background, WHITE if self.scene.dark else BLACK, 0.82)
        text = lettering(self.scene.text, "Inter-Medium", round(height * TEXT_HEIGHT), ink)
        image = Image.new("RGB", text.size, self.scene.background)
        image.paste(text, (0, 0), text)
        return image

    def bar_images(self, height: int) -> tuple[Image.Image, Image.Image, Image.Image]:
        """The empty bar, the full bar and the bright tip, for a screen of this height."""
        scene, zoom = self.scene, 8
        thick = max(3, round(height * BAR_HEIGHT))
        width = round(height * BAR_WIDTH)
        shape = Image.new("L", (width * zoom, thick * zoom))
        ImageDraw.Draw(shape).rounded_rectangle((0, 0, width * zoom - 1, thick * zoom - 1), radius=thick * zoom / 2, fill=255)
        shape = shape.resize((width, thick), Image.Resampling.BOX)
        track, full = (Image.new("RGB", (width, thick), scene.background) for _ in range(2))
        track.paste(scene.shade(scene.colour, 0.18), (0, 0), shape)
        ends = Image.new("RGB", (2, 1), scene.second)
        ends.putpixel((1, 0), scene.colour)
        full.paste(ends.resize((width, thick), Image.Resampling.BICUBIC, (0.5, 0, 1.5, 1)), (0, 0), shape)

        size = thick * 6 + thick % 2
        glow = Image.new("L", (size, size))
        ImageDraw.Draw(glow).ellipse((size / 2 - thick, size / 2 - thick, size / 2 + thick - 1, size / 2 + thick - 1), fill=130)
        glow = glow.filter(ImageFilter.GaussianBlur(thick * 0.7))
        core = Image.new("L", (size * zoom, size * zoom))
        edge = (size - thick * 1.7) / 2 * zoom
        ImageDraw.Draw(core).ellipse((edge, edge, size * zoom - edge - 1, size * zoom - edge - 1), fill=255)
        core = core.resize((size, size), Image.Resampling.BOX)
        tip = Image.new("RGBA", (size, size), (*scene.colour, 0))
        tip.putalpha(glow)
        tip.alpha_composite(Image.merge("RGBA", (*Image.new("RGB", (size, size), scene.light).split(), core)))
        return track, full, tip

    def screen(self, number: int, width: int, height: int, done: float | None = 0.0) -> Image.Image:
        """A picture of the whole screen, laid out like the Plymouth script does it. done=None leaves out the bar."""
        screen = Image.new("RGB", (width, height), self.scene.background)
        art = nearest(min(height * ART_HEIGHT, width * ART_WIDEST))
        screen.paste(self.frame(number, art), (nearest((width - art) / 2), nearest(height * ART_CENTRE - art / 2)))
        if text := self.text_image(height):
            text = shrink(text, width * TEXT_WIDEST)
            screen.paste(text, (nearest((width - text.width) / 2), nearest(height * TEXT_CENTRE - text.height / 2)))
        if self.progress and done is not None:
            track, full, tip = self.bar_images(height)
            track, full = shrink(track, width * BAR_WIDEST), shrink(full, width * BAR_WIDEST)
            x, y = nearest((width - track.width) / 2), nearest(height * BAR_CENTRE - track.height / 2)
            filled = nearest(track.width * min(1.0, max(0.0, done)))
            screen.paste(track, (x, y))
            if filled:
                screen.paste(full.crop((0, 0, filled, full.height)), (x, y))
                screen.paste(tip, (nearest(x + filled - tip.width / 2), nearest(y + (track.height - tip.height) / 2)), tip)
        return screen

    def preview(self, width: int = 640, height: int = 360, kind: str = "WEBP") -> bytes:
        """An animated picture of the boot screen. Loops often enough to show the bar filling."""
        total = self.frame_count * (max(1, round(4 / self.seconds)) if self.progress else 1)
        screens = [self.screen(i, width, height, 1 - (1 - i / total) ** 2) for i in range(total)]
        out = io.BytesIO()
        options = {"quality": 82, "method": 0} if kind == "WEBP" else {"optimize": False}
        screens[0].save(out, kind, save_all=True, append_images=screens[1:], duration=round(1000 / self.fps), loop=0, **options)
        return out.getvalue()


def nearest(value: float) -> int:
    """Rounds like the Plymouth script does. Python's round() goes from 2.5 to 2."""
    return math.floor(value + 0.5)


def shrink(image: Image.Image, widest: float) -> Image.Image:
    if image.width <= widest:
        return image
    return image.resize((nearest(widest), max(1, nearest(image.height * widest / image.width))), Image.Resampling.LANCZOS)


def kiosk_still(splash: Splash, width: int = 1920, height: int = 1080) -> Image.Image:
    """What the kiosk shows between the boot animation and the web page."""
    return splash.screen(round(splash.frame_count * BEST_MOMENT), width, height, done=None)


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
