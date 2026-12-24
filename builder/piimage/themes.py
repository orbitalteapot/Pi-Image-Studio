"""The boot animations.

A theme is a function that draws one moment of a loop. It gets a Scene and a
time t from 0 to 1, where 1 looks the same as 0, and returns a square image.
Everything else (preview, Plymouth, README pictures) is built from these frames,
so what you see in the preview is what the Pi shows.
"""

import math
import random
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter, ImageFont

TAU = math.tau
FONTS = Path("/usr/share/fonts")
WHITE, BLACK = (255, 255, 255), (0, 0, 0)
Colour = tuple[int, int, int]


# ---- Colours and text ----


def parse_colour(value: str) -> Colour:
    return ImageColor.getrgb(value)[:3]


def mix(a: Colour, b: Colour, amount: float) -> Colour:
    amount = min(1.0, max(0.0, amount))
    return tuple(round(x + (y - x) * amount) for x, y in zip(a, b))


def is_dark(colour: Colour) -> bool:
    # Green looks much brighter than red, and blue much darker
    red, green, blue = colour
    return 0.299 * red + 0.587 * green + 0.114 * blue < 128


@lru_cache(maxsize=256)
def font(name: str, size: int) -> ImageFont.FreeTypeFont | None:
    """Finds a font such as "Inter-Bold" wherever the system keeps it."""
    file = next((path for path in sorted(FONTS.rglob(f"{name}.*")) if path.suffix in (".ttf", ".otf", ".ttc")), None)
    return ImageFont.truetype(str(file), size) if file else None


# For letters that the wanted font doesn't have: emoji, then Arabic and symbols, then Chinese and Japanese, then Korean
EMOJI = "NotoColorEmoji"
FALLBACKS = (EMOJI, "DejaVuSans-Bold", "DejaVuSans", "DroidSansFallbackFull", "NanumGothicBold")
SKIN_TONES = range(0x1F3FB, 0x1F400)


@lru_cache(maxsize=1024)
def has_letter(name: str, letter: str) -> bool:
    # A missing letter is drawn as the same empty box as this code, which no font has
    size = 109 if name == EMOJI else 24
    face = font(name, size)
    if face is None:
        return False

    def drawn(text: str) -> bytes:
        image = Image.new("L", (size * 2, size * 2))
        ImageDraw.Draw(image).text((0, 0), text, font=face, fill=255)
        return image.tobytes()

    return letter.isspace() or drawn(letter) != drawn("\U0010fffe")


def belongs_to_last(letter: str) -> bool:
    """Accents, skin tones and such change the letter before them, so they have to be drawn together."""
    return letter == "\u200d" or ord(letter) in SKIN_TONES or unicodedata.category(letter).startswith("M")


def writable(text: str) -> str:
    """The text without letters that no font here has. Those would show as empty boxes."""
    kept, last = "", False
    for letter in unicodedata.normalize("NFC", text):
        last = last if belongs_to_last(letter) else any(has_letter(name, letter) for name in ("Inter-Bold", *FALLBACKS))
        kept += letter if last else ""
    return " ".join(kept.split())


def missing_letters(text: str) -> bool:
    """Whether some of the text can't be drawn. Without our fonts nobody knows, so then the answer is no."""
    return font("Inter-Bold", 24) is not None and writable(text) != " ".join(unicodedata.normalize("NFC", text).split())


@lru_cache(maxsize=128)
def lettering(text: str, name: str, size: int, ink: Colour) -> Image.Image:
    """One line of text on a transparent image, cut to its width."""
    pieces: list[list[str]] = []
    for letter in text:
        if belongs_to_last(letter) and pieces:
            pieces[-1][1] += letter
        elif face := next((face for face in (name, *FALLBACKS) if has_letter(face, letter)), None):
            if pieces and (pieces[-1][0] == face or letter.isspace() and pieces[-1][0] != EMOJI):
                pieces[-1][1] += letter
            else:
                pieces.append([face, letter])

    parts = []
    for face, piece in pieces:
        # The emoji font only has one size, 109
        drawn = 109 if face == EMOJI else size
        chosen = font(face, drawn)
        left, _, right, _ = chosen.getbbox(piece, anchor="ls")
        margin = drawn // 4
        part = Image.new("RGBA", (max(1, math.ceil(max(right, chosen.getlength(piece)) - min(0, left))), drawn * 2), (*ink, 0))
        ImageDraw.Draw(part).text((-min(0, left), drawn + margin), piece, font=chosen, fill=ink, anchor="ls", embedded_color=True)
        if face == EMOJI:
            part = part.resize((max(1, round(part.width * size / 109)), size * 2), Image.Resampling.LANCZOS)
        parts.append(part)

    line = Image.new("RGBA", (max(1, sum(part.width for part in parts)), size * 2), (*ink, 0))
    x = 0
    for part in parts:
        line.paste(part, (x, 0))
        x += part.width
    box = line.getchannel("A").getbbox()
    return line.crop((box[0], 0, box[2], line.height)) if box else line.crop((0, 0, 1, 1))


# ---- What the themes draw with ----


@dataclass
class Scene:
    """The canvas and the user's choices. Positions and sizes are fractions of the image, 0 to 1."""

    size: int = 400
    colour: Colour = (0, 229, 160)
    background: Colour = (10, 12, 20)
    text: str = ""
    logo: Image.Image | None = None
    animation: list[Image.Image] = field(default_factory=list)

    @cached_property
    def px(self) -> int:
        """Everything is drawn larger and then shrunk, for smooth edges."""
        return self.size * (2 if self.size > 300 else 3)

    @cached_property
    def dark(self) -> bool:
        return is_dark(self.background)

    @cached_property
    def light(self) -> Colour:
        """A bright partner for the main colour, away from the background."""
        return mix(self.colour, WHITE, 0.6) if self.dark else mix(self.colour, BLACK, 0.45)

    @cached_property
    def second(self) -> Colour:
        """The main colour turned a little around the colour wheel."""
        hue, saturation, value = Image.new("RGB", (1, 1), self.colour).convert("HSV").getpixel((0, 0))
        turned = Image.new("HSV", (1, 1), ((hue + 32) % 256, saturation, value)).convert("RGB")
        # Blue looks darker than other colours, so it gets some help on a dark background
        brightness = turned.convert("L").getpixel((0, 0))
        return mix(turned.getpixel((0, 0)), WHITE, (110 - brightness) / 255 if self.dark else 0)

    def shade(self, colour: Colour, strength: float) -> Colour:
        return mix(self.background, colour, strength)

    def canvas(self) -> Image.Image:
        return Image.new("RGB", (self.px, self.px), self.background)

    def at(self, *points: tuple[float, float]) -> list[tuple[float, float]]:
        return [(x * self.px, y * self.px) for x, y in points]

    def dot(self, draw: ImageDraw.ImageDraw, x: float, y: float, r: float, fill) -> None:
        draw.ellipse(self.at((x - r, y - r), (x + r, y + r)), fill=fill)

    # Light is drawn on a black layer and then added to the image. On a light background it
    # works like ink instead: the layer holds the opposite colours and is subtracted.

    def layer(self) -> Image.Image:
        return Image.new("RGB", (self.px, self.px))

    def beam(self, colour: Colour, strength: float = 1.0) -> Colour:
        return mix(BLACK, colour if self.dark else tuple(255 - part for part in colour), strength)

    def add(self, image: Image.Image, layer: Image.Image) -> Image.Image:
        return (ImageChops.screen if self.dark else ImageChops.subtract)(image, layer)

    def glow(self, image: Image.Image, layer: Image.Image, radius: float) -> Image.Image:
        """Adds a soft halo around what is drawn on the layer."""
        # Blurring a small copy looks the same and is many times faster
        small = layer.reduce(4).filter(ImageFilter.GaussianBlur(radius * self.px / 4))
        return self.add(image, small.resize(image.size, Image.Resampling.BICUBIC))

    @cached_property
    def edges(self) -> Image.Image:
        """White in the middle and black at the sides, so a scene has no hard border."""
        steps = [round(255 * ease(min(i, 63 - i) / 12)) for i in range(64)]
        across = Image.new("L", (64, 1))
        across.putdata(steps)
        across = across.resize((64, 64))
        return ImageChops.multiply(across, across.rotate(90)).resize((self.px, self.px), Image.Resampling.BICUBIC)

    @cached_property
    def sized_logos(self) -> dict[int, Image.Image]:
        return {}

    @cached_property
    def logo_is_hidden(self) -> bool:
        """Whether a good part of a see-through logo looks nearly the same as the background."""
        if self.logo.getchannel("A").getextrema()[0] == 255:
            return False
        seen = [(count, colour[:3]) for count, colour in self.logo.resize((64, 64)).getcolors(64 * 64) if colour[3] > 127]

        def difference(colour: Colour) -> float:
            # Like in is_dark: a little blue on black is hard to see
            return math.sqrt(sum(part * (a - b) ** 2 for part, a, b in zip((0.299, 0.587, 0.114), colour, self.background)))

        return sum(count for count, colour in seen if difference(colour) < 45) > 0.2 * sum(count for count, _ in seen)

    def place_logo(self, image: Image.Image, width: float, zoom: float = 1.0, y: float = 0.5) -> bool:
        """Draws the user's logo, if there is one. A wide logo may be wider, or nobody could read it."""
        if self.logo is None:
            return False
        box = max(1, round(self.px * width * zoom))
        if box not in self.sized_logos:
            ratio = min(box * min(max(1.35, 0.55 / width), 0.9 / width) / self.logo.width, box / self.logo.height)
            size = max(1, round(self.logo.width * ratio)), max(1, round(self.logo.height * ratio))
            self.sized_logos[box] = self.logo.resize(size, Image.Resampling.LANCZOS)
        logo = self.sized_logos[box]
        place = (self.px - logo.width) // 2, round(self.px * y - logo.height / 2)
        if image.mode == "RGB" and self.logo_is_hidden:  # Glitch draws its own edges, on a transparent image
            edge = Image.new("L", image.size)
            edge.paste(logo.getchannel("A"), place)
            edge = edge.filter(ImageFilter.GaussianBlur(self.px * 0.006)).point([min(255, value * 2) for value in range(256)])
            image.paste(self.light, (0, 0), edge)
        image.paste(logo, place, logo)
        return True

    def clear_middle(self, image: Image.Image, radius: float) -> None:
        """Makes room for the logo where a theme draws in the middle too."""
        if self.logo is not None:
            shade = Image.new("L", image.size)
            self.dot(ImageDraw.Draw(shade), 0.5, 0.5, radius, 235)
            image.paste(self.background, (0, 0), shade.filter(ImageFilter.GaussianBlur(self.px * 0.04)))

    def finish(self, image: Image.Image) -> Image.Image:
        return image.resize((self.size, self.size), Image.Resampling.LANCZOS)


def ease(t: float) -> float:
    return 0.5 - math.cos(math.pi * min(1.0, max(0.0, t))) / 2


def bump(x: float, centre: float, width: float) -> float:
    return math.exp(-(((x - centre) / width) ** 2))


# ---- The themes ----


def orbit(s: Scene, t: float) -> Image.Image:
    layer = s.layer()
    light = ImageDraw.Draw(layer)
    paths = [(0.40, 0.145, -0.45, 1, s.colour), (0.38, 0.135, 0.6, -1, s.second), (0.39, 0.125, 1.62, 2, s.light)]

    def point(a, b, tilt, angle):
        x, y = a * math.cos(angle), b * math.sin(angle)
        return 0.5 + x * math.cos(tilt) - y * math.sin(tilt), 0.5 + x * math.sin(tilt) + y * math.cos(tilt)

    breath = 0.078 + 0.006 * math.sin(TAU * t)
    if s.logo is None:
        s.dot(light, 0.5, 0.5, breath * 1.4, s.beam(s.colour, 0.7))
    for n, (a, b, tilt, turns, colour) in enumerate(paths):
        s.dot(light, *point(a, b, tilt, TAU * (t * turns + n / 3)), 0.035, s.beam(colour, 0.6))
    image = s.glow(s.canvas(), layer, 0.035)
    draw = ImageDraw.Draw(image)
    for a, b, tilt, _, colour in paths:
        line = s.at(*(point(a, b, tilt, i / 120 * TAU) for i in range(121)))
        draw.line(line, fill=s.shade(colour, 0.28), width=max(2, s.px // 330), joint="curve")

    def comets(front: bool):
        for i in range(80, -1, -1):
            for n, (a, b, tilt, turns, colour) in enumerate(paths):
                angle = TAU * (t * turns + n / 3) - math.copysign(i * 0.0125, turns)
                if (math.sin(angle) > 0) == front:
                    x, y = point(a, b, tilt, angle)
                    fade = (1 - i / 81) ** 2
                    s.dot(draw, x, y, 0.005 + 0.017 * fade, s.shade(colour, 0.15 + 0.85 * fade))
                    if i == 0:
                        s.dot(draw, x, y, 0.012, mix(colour, WHITE, 0.75))

    comets(front=False)
    if not s.place_logo(image, 0.24):
        for i in range(24):
            s.dot(draw, 0.5 - i * 0.0011, 0.5 - i * 0.0013, breath * (1 - i / 24), mix(s.colour, WHITE, (i / 24) ** 2 * 0.85))
    comets(front=True)
    return s.finish(image)


def ring(s: Scene, t: float) -> Image.Image:
    layer = s.layer()
    light = ImageDraw.Draw(layer)
    radius, steps = 0.38, 400
    head = TAU * (t + 0.12 * math.sin(TAU * t))
    length = TAU * (0.5 + 0.28 * math.sin(TAU * t - 1))
    arc = [(k, 0.5 + radius * math.cos(head - length * (1 - k)), 0.5 + radius * math.sin(head - length * (1 - k))) for k in (i / steps for i in range(steps + 1))]
    for k, x, y in arc[steps // 2::4]:
        s.dot(light, x, y, 0.017, s.beam(s.colour, (k - 0.5) * 1.8))
    image = s.glow(s.canvas(), layer, 0.03)
    draw = ImageDraw.Draw(image)
    draw.ellipse(s.at((0.5 - radius - 0.009,) * 2, (0.5 + radius + 0.009,) * 2), outline=s.shade(s.colour, 0.13), width=round(0.018 * s.px))
    for k, x, y in arc:
        s.dot(draw, x, y, 0.009 + 0.006 * k, mix(s.shade(s.second, 0.13 + k), s.colour, k))
    s.dot(draw, *arc[-1][1:], 0.019, s.light)
    if not s.place_logo(image, 0.42, 1 + 0.02 * math.sin(TAU * t)):
        letter = lettering(s.text[:1].upper() or "π", "Inter-Bold", round(s.px * 0.28), s.light)
        box = letter.getbbox() or (0, 0, 1, 1)
        image.paste(letter, (round((s.px - box[0] - box[2]) / 2), round((s.px - box[1] - box[3]) / 2)), letter)
    return s.finish(image)


def pulse(s: Scene, t: float) -> Image.Image:
    layer = s.layer()
    light = ImageDraw.Draw(layer)
    beat = 1 + 0.07 * math.exp(-7 * t) * (1 - math.exp(-40 * t))
    # How much life is left in each wave, and how far it has come
    waves = [(1 - k, 0.08 + 0.41 * (1 - (1 - k) ** 1.8)) for k in ((t + i) / 5 for i in range(4, -1, -1))]
    if s.logo is None:
        s.dot(light, 0.5, 0.5, 0.12 * beat, s.beam(s.colour, 0.75))
    for life, radius in waves:
        light.ellipse(s.at((0.5 - radius,) * 2, (0.5 + radius,) * 2), outline=s.beam(s.colour, 0.75 * life**2), width=round(0.022 * s.px))
    image = s.canvas()
    draw = ImageDraw.Draw(image)
    for life, radius in waves:
        s.dot(draw, 0.5, 0.5, radius, s.shade(s.colour, 0.09 * life))
    image = s.glow(image, layer, 0.03)
    draw = ImageDraw.Draw(image)
    for life, radius in waves:
        draw.ellipse(s.at((0.5 - radius,) * 2, (0.5 + radius,) * 2), outline=s.shade(mix(s.second, s.colour, life), 0.05 + 0.95 * life**1.6), width=max(2, round(0.012 * s.px * life)))
    if not s.place_logo(image, 0.26, beat):
        for i in range(24):
            s.dot(draw, 0.5, 0.5, 0.085 * beat * (1 - i / 24), mix(s.colour, WHITE, (i / 24) ** 1.6 * 0.8))
    return s.finish(image)


def berry(s: Scene, t: float) -> Image.Image:
    layer, beads = s.layer(), []
    light = ImageDraw.Draw(layer)
    for row, count in enumerate((4, 5, 6, 5, 4, 3)):
        for i in range(count):
            # The outer ones sit closer together, a little higher and look smaller, which makes the berry round
            across = i - (count - 1) / 2
            x, y = 0.5 + 0.34 * math.sin(across * 0.28), 0.40 + row * 0.083 - 0.006 * across**2
            shine = max(0.0, math.cos(TAU * (t - (x * 0.5 + y * 0.8)))) ** 3
            beads.append((x, y, 0.057 * (1 - 0.012 * across**2), shine))
            s.dot(light, x, y, 0.06, s.beam(s.colour, 0.7 * shine))
    image = s.glow(s.canvas(), layer, 0.035)
    draw = ImageDraw.Draw(image)
    for x, y, r, shine in beads:
        s.dot(draw, x, y, r, mix(s.colour, BLACK, 0.45))
        for i in range(24):
            k = i / 23
            s.dot(draw, x - 0.012 * k, y - 0.004 - 0.014 * k, r * (0.9 - 0.6 * k), mix(mix(s.colour, BLACK, 0.2 * (1 - k)), WHITE, k * (0.14 + 0.36 * shine)))
        s.dot(draw, x - 0.019, y - 0.023, r * 0.17, mix(s.colour, WHITE, 0.55 + 0.45 * shine))

    green = mix(s.second, (52, 178, 84), 0.85)
    stem = s.at(*((0.5 + 0.035 * k * k, 0.33 - 0.13 * k) for k in (i / 12 for i in range(13))))
    draw.line(stem, fill=mix(green, BLACK, 0.25), width=round(0.02 * s.px), joint="curve")
    for angle, length, droop in ((-2.75, 0.20, -0.35), (-0.39, 0.20, 0.35), (2.75, 0.15, -0.35), (0.39, 0.15, 0.35), (-2.1, 0.17, -0.35), (-1.04, 0.17, 0.35), (1.57, 0.12, 0)):
        angle += 0.05 * math.sin(TAU * t + angle)
        middle, sides = [], ([], [])
        for i in range(15):
            k = i / 14
            bend, wide = angle + droop * k, 0.036 * math.sin(math.pi * k**0.8)
            x, y = 0.5 + length * k * math.cos(bend), 0.335 + length * k * math.sin(bend)
            middle.append((x, y))
            for side, direction in zip(sides, (wide, -wide)):
                side.append((x + direction * math.sin(bend), y - direction * math.cos(bend)))
        for side, shine in zip(sides, (WHITE, BLACK)):
            draw.polygon(s.at(*side, *middle[::-1]), fill=mix(green, shine, 0.12))
    return s.finish(image)


def _teapot() -> list[tuple[list[tuple[float, float, float]], bool]]:
    """A wire teapot: a turned body with a lid, a spout and a handle."""
    profile = [(0.0, 0.92), (0.10, 0.90), (0.13, 0.82), (0.05, 0.73), (0.26, 0.64), (0.50, 0.57), (0.58, 0.52), (0.62, 0.52), (0.80, 0.30),
               (0.92, 0.04), (0.95, -0.18), (0.86, -0.40), (0.68, -0.55), (0.62, -0.62)]
    lines = []
    for radius, height in profile[1:]:
        lines.append(([(radius * math.cos(a / 36 * TAU), height, radius * math.sin(a / 36 * TAU)) for a in range(37)], False))
    for a in range(18):
        angle = a / 18 * TAU
        lines.append(([(r * math.cos(angle), h, r * math.sin(angle)) for r, h in profile], False))

    def tube(path, radii, sides):
        rings = []
        for i, (x, y) in enumerate(path):
            before, after = path[max(0, i - 1)], path[min(len(path) - 1, i + 1)]
            length = math.hypot(after[0] - before[0], after[1] - before[1])
            nx, ny = -(after[1] - before[1]) / length, (after[0] - before[0]) / length
            rings.append([(x + nx * radii[i] * math.cos(a / sides * TAU), y + ny * radii[i] * math.cos(a / sides * TAU),
                           radii[i] * math.sin(a / sides * TAU)) for a in range(sides + 1)])
        lines.extend((points, True) for points in rings)
        lines.extend(([points[a] for points in rings], True) for a in range(sides))

    tube([(0.84, -0.25), (1.02, -0.18), (1.16, 0.02), (1.27, 0.26), (1.38, 0.42), (1.52, 0.50)], [0.24, 0.20, 0.145, 0.11, 0.095, 0.09], 10)
    tube([(-0.72, 0.38), (-0.98, 0.43), (-1.22, 0.38), (-1.36, 0.22), (-1.34, 0.0), (-1.2, -0.18), (-0.9, -0.32)], [0.06] * 7, 6)
    return lines


TEAPOT = _teapot()


def teapot(s: Scene, t: float) -> Image.Image:
    image, layer = s.canvas(), s.layer()
    draw, light = ImageDraw.Draw(image), ImageDraw.Draw(layer)
    turn, tilt = TAU * (t + 0.16), 0.40 + 0.08 * math.sin(TAU * t)
    segments = []
    for points, accent in TEAPOT:
        flat = []
        for x, y, z in points:
            x, z = x * math.cos(turn) - z * math.sin(turn), x * math.sin(turn) + z * math.cos(turn)
            y, z = y * math.cos(tilt) + z * math.sin(tilt), z * math.cos(tilt) - y * math.sin(tilt)
            zoom = 0.27 * 5 / (5 + z)
            flat.append(((0.5 + x * zoom) * s.px, (0.53 - y * zoom) * s.px, z))
        segments.extend((a[2] + b[2], a[:2] + b[:2], accent) for a, b in zip(flat, flat[1:]))
    for depth, line, accent in sorted(segments, reverse=True):
        near = min(1.0, max(0.0, 0.5 - depth / 4.4))
        colour = s.second if accent else s.colour
        draw.line(line, fill=s.shade(colour, 0.10 + 0.90 * near**1.6), width=max(1, round(s.px / 300 * (0.5 + near))))
        if near > 0.55:
            light.line(line, fill=s.beam(colour, near * 0.8), width=max(1, s.px // 160))
    return s.finish(s.glow(image, layer, 0.012))


def wave(s: Scene, t: float) -> Image.Image:
    """Three ribbons, each made of many threads that lie close together."""
    layer = s.layer()
    draw = ImageDraw.Draw(layer)
    centre, high, threads = *((0.5, 1) if s.logo is None else (0.74, 0.55)), 22
    for n, (colour, turns, bend, tall) in enumerate(((s.second, 1, 0.9, 0.24), (s.colour, -1, 1.3, 0.21), (s.light, 1, 1.7, 0.15))):
        ribbon = s.layer()
        draw = ImageDraw.Draw(ribbon)
        for i in range(threads):
            k = i / (threads - 1)
            line = []
            for step in range(97):
                x = step / 96
                swell = math.sin(TAU * (x * bend + t * turns) + n * 2 + k * 0.9) + 0.35 * math.sin(TAU * (x * bend * 2 - t * turns) + n + k * 2.2)
                line.append((x, centre + tall * high * (0.05 + math.sin(math.pi * x) ** 1.6) * swell))
            draw.line(s.at(*line), fill=s.beam(colour, 0.10 + 0.55 * k**2), width=max(2, s.px // 300 + round(s.px / 160 * k**6)), joint="curve")
        layer = ImageChops.screen(layer, ribbon)
    image = Image.composite(s.glow(s.add(s.canvas(), layer), layer, 0.02), s.canvas(), s.edges)
    s.place_logo(image, 0.42, y=0.3)
    return s.finish(image)


def aurora(s: Scene, t: float) -> Image.Image:
    """Northern lights: thin upright rays side by side, blurred together."""
    small = s.px // 4
    layer = Image.new("RGB", (small, small))
    fade = Image.new("L", (1, 32))
    fade.putdata([round(255 * (y / 27) ** 2.2 if y < 28 else 255 * (32 - y) / 5) for y in range(32)])
    for n, (low, colour, high) in enumerate(((0.50, s.second, s.light), (0.60, s.colour, s.second), (0.72, s.light, s.colour))):
        curtain = Image.new("RGB", (small, small))
        for x in range(0, small, 2):
            k = x / small
            foot = low + 0.07 * math.sin(TAU * (k * 0.9 + t) + n * 2) + 0.03 * math.sin(TAU * (k * 2.1 - t) + n)
            rays = 0.6 + 0.25 * math.sin(TAU * (k * 9 + t) + n) + 0.15 * math.sin(TAU * (k * 21 - 2 * t))
            bright = (0.45 + 0.4 * math.sin(TAU * (k * 1.3 - t) + n * 3)) * rays * math.sin(math.pi * k) ** 0.4
            tall = max(2, round(small * (0.26 + 0.16 * rays)))
            tint = Image.new("RGB", (1, 2), s.beam(colour, bright))
            tint.putpixel((0, 0), s.beam(high, bright))
            curtain.paste(tint.resize((2, tall), Image.Resampling.BILINEAR), (x, round(foot * small) - tall), fade.resize((2, tall)))
        layer = ImageChops.screen(layer, curtain)
    layer = ImageChops.screen(layer, layer.filter(ImageFilter.GaussianBlur(small * 0.03))).filter(ImageFilter.GaussianBlur(small * 0.006))

    image, rng = s.canvas(), random.Random(5)
    draw = ImageDraw.Draw(image)
    for _ in range(60):
        x, y, start = rng.random(), rng.random() ** 1.4 * 0.75, rng.random()
        s.dot(draw, x, y, rng.uniform(0.0012, 0.0032), s.shade(s.light, 0.35 + 0.35 * math.sin(TAU * (t + start))))
    image = s.add(image, layer.resize(image.size, Image.Resampling.BICUBIC))
    draw = ImageDraw.Draw(image)
    for base, start, colour in ((0.80, 0.0, s.shade(s.colour, 0.09)), (0.88, 2.4, s.shade(s.colour, 0.025))):
        hills = [(k, base - 0.045 * math.sin(k * 7 + start) - 0.02 * math.sin(k * 17 + start * 2) - 0.006 * math.sin(k * 61)) for k in (i / 80 for i in range(81))]
        draw.polygon(s.at(*hills, (1, 1), (0, 1)), fill=colour)
    image = Image.composite(image, s.canvas(), s.edges)
    s.place_logo(image, 0.4, y=0.45)
    return s.finish(image)


def horizon(s: Scene, t: float) -> Image.Image:
    """A striped sun over an endless grid."""
    ground, radius, middle = 0.62, 0.27, 0.42
    layer, rng = s.layer(), random.Random(11)
    if s.logo is None:
        s.dot(ImageDraw.Draw(layer), 0.5, middle, radius, s.beam(s.colour, 0.5))
    image = s.glow(s.canvas(), layer, 0.05)
    draw = ImageDraw.Draw(image)
    for _ in range(60):
        x, y, start = rng.random(), rng.uniform(0.04, ground - 0.05), rng.random()
        if math.dist((x, y), (0.5, middle)) > radius:
            s.dot(draw, x, y, rng.uniform(0.0012, 0.003), s.shade(s.light, 0.35 + 0.3 * math.sin(TAU * (t + start))))
    if not s.place_logo(image, 0.44, y=0.34):
        disc = Image.new("L", image.size)
        cut = ImageDraw.Draw(disc)
        s.dot(cut, 0.5, middle, radius, 255)
        for i in range(7):
            k = (i + t) / 7
            y = middle - 0.06 + 0.33 * k
            cut.rectangle(s.at((0, y), (1, y + 0.026 * k)), fill=0)
        top, bottom = round((middle - radius) * s.px), round(ground * s.px)
        sun = Image.new("RGB", (1, 3), s.colour)
        sun.putpixel((0, 0), s.light)
        sun.putpixel((0, 2), s.second)
        sun = sun.resize((s.px, bottom - top), Image.Resampling.BICUBIC, (0, 0.4, 1, 2.6))
        image.paste(sun, (0, top), disc.crop((0, top, s.px, bottom)))

    layer = s.layer()
    draw, light = ImageDraw.Draw(image), ImageDraw.Draw(layer)
    draw.rectangle(s.at((0, ground), (1, 1)), fill=s.shade(s.second, 0.07))
    for i in range(-14, 15):
        light.line(s.at((0.5 + i * 0.022, ground), (0.5 + i * 0.16, 1)), fill=s.beam(s.second, 0.75), width=max(2, s.px // 260))
    for i in range(12):
        y = ground + 0.055 / max(0.05, (i + 1 - t) * 0.16)
        light.line(s.at((0, y), (1, y)), fill=s.beam(s.second, 0.75), width=max(2, round(s.px * 0.012 * (y - ground) + s.px / 500)))
    # Lines far away get too close together to see, so they fade into the glow of the horizon
    far = Image.linear_gradient("L").resize((s.px, round(s.px * (1 - ground)))).point([min(255, 40 + value * 2) for value in range(256)])
    mask = Image.new("L", image.size)
    mask.paste(far, (0, round(ground * s.px)))
    layer = Image.composite(layer, s.layer(), mask)
    ImageDraw.Draw(layer).line(s.at((0, ground), (1, ground)), fill=s.beam(s.light), width=max(2, s.px // 160))
    image = s.glow(s.add(image, layer), layer, 0.012)
    return s.finish(Image.composite(image, s.canvas(), s.edges))


def constellation(s: Scene, t: float) -> Image.Image:
    image, layer = s.canvas(), s.layer()
    draw, light = ImageDraw.Draw(image), ImageDraw.Draw(layer)
    rng, homes = random.Random(8), []
    hole = 0.0 if s.logo is None else 0.24
    while len(homes) < 46:
        # Try some places and keep the one farthest from the others, for an even spread
        tries = [(math.sqrt(rng.uniform(hole**2, 0.42**2)), rng.random() * TAU) for _ in range(12)]
        places = [(0.5 + r * math.cos(a), 0.5 + r * math.sin(a)) for r, a in tries]
        homes.append(max(places, key=lambda p: min((math.dist(p, other) for other in homes), default=1)))
    stars = []
    for x, y in homes:
        drift, start, turns = rng.uniform(0.015, 0.045), rng.random(), rng.choice((-1, 1))
        angle = TAU * (t * turns + start)
        stars.append((x + drift * math.cos(angle), y + drift * math.sin(angle), rng.choice((s.colour, s.colour, s.second, s.light)), rng.uniform(0.005, 0.0115), start))
    # A wave of light runs outwards through the net
    lit = [bump(((math.dist((x, y), (0.5, 0.5)) - t * 0.75 + 0.1) % 0.75) / 0.75, 0.5, 0.17) for x, y, *_ in stars]
    for i, a in enumerate(stars):
        for j, b in enumerate(stars[:i]):
            if (near := 1 - math.dist(a[:2], b[:2]) / 0.19) > 0:
                strength = min(1.0, near * 1.6) * (0.36 + 0.6 * (lit[i] + lit[j]) / 2)
                draw.line(s.at(a[:2], b[:2]), fill=s.shade(mix(a[2], b[2], 0.5), strength), width=max(2, s.px // 280))
    for (x, y, colour, size, _), shine in zip(stars, lit):
        s.dot(draw, x, y, size * (1 + 0.35 * shine), s.shade(colour, 0.6 + 0.4 * shine))
        s.dot(draw, x, y, size * 0.5, s.shade(mix(colour, WHITE if s.dark else BLACK, 0.7), 0.5 + 0.5 * shine))
        s.dot(light, x, y, size * 2.2, s.beam(colour, 0.25 + 0.75 * shine))
    s.place_logo(image, 0.34)
    return s.finish(s.glow(image, layer, 0.018))


def heartbeat(s: Scene, t: float) -> Image.Image:
    image, layer = s.canvas(), s.layer()
    draw, light = ImageDraw.Draw(image), ImageDraw.Draw(layer)
    centre, tall = (0.60, 0.36) if s.logo is None else (0.78, 0.2)
    for i in range(1, 14):
        for line in (((i / 14, 0), (i / 14, 1)), ((0, i / 14), (1, i / 14))):
            draw.line(s.at(*line), fill=s.shade(s.colour, 0.10), width=max(1, s.px // 400))
    image = Image.composite(image, s.canvas(), s.edges)
    draw = ImageDraw.Draw(image)

    def height(x: float) -> float:
        x = x * 2 % 1
        return 0.13 * bump(x, 0.24, 0.045) - 0.16 * bump(x, 0.385, 0.018) + bump(x, 0.43, 0.022) - 0.38 * bump(x, 0.475, 0.02) + 0.22 * bump(x, 0.70, 0.07)

    steps = 420
    points = [(0.08 + 0.84 * i / steps, centre - tall * height(i / steps)) for i in range(steps + 1)]
    for i in range(steps):
        # Bright where the light just was, then slowly darker until it comes back
        age = (t - i / steps) % 1
        strength = (1 - age) ** 1.7 * min(1.0, 30 * (1 - age)) + 0.10
        width = max(2, round(s.px * (0.006 + 0.006 * (1 - age) ** 3)))
        draw.line(s.at(points[i], points[i + 1]), fill=s.shade(mix(s.second, s.colour, 1.3 * (1 - age)), strength), width=width)
        s.dot(draw, *points[i + 1], width / s.px / 2.2, s.shade(mix(s.second, s.colour, 1.3 * (1 - age)), strength))
        if age < 0.4:
            light.line(s.at(points[i], points[i + 1]), fill=s.beam(s.colour, (0.4 - age) * 2.2), width=round(s.px * 0.016))
    x, y = points[math.floor(t * steps) + 1]
    s.dot(draw, x, y, 0.014, mix(s.light, WHITE if s.dark else BLACK, 0.5))
    s.dot(light, x, y, 0.03, s.beam(s.light))
    beat = max(bump(t * 2 % 1, 0.45, 0.07), 0.5 * bump(t * 2 % 1, 0.65, 0.07))
    s.place_logo(image, 0.42, 1 + 0.05 * beat, y=0.34)
    return s.finish(s.glow(image, layer, 0.022))


def equaliser(s: Scene, t: float) -> Image.Image:
    base, tall = (0.68, 0.46) if s.logo is None else (0.86, 0.26)
    layer, bars, wide = s.layer(), [], 0.02
    light = ImageDraw.Draw(layer)
    for i in range(13):
        k = i / 12
        dance = (math.sin(TAU * (t * 2 + k * 1.3)) + math.sin(TAU * (t * 3 - k * 2.1) + 1) + math.sin(TAU * (t + k * 0.7) + 2)) / 6 + 0.5
        bars.append((0.12 + 0.76 * k, 0.04 + tall * dance * (0.35 + 0.65 * math.sin(math.pi * (0.08 + 0.84 * k))), mix(s.colour, s.second, k)))
    for x, height, colour in bars:
        light.rectangle(s.at((x - wide, base - height), (x + wide, base)), fill=s.beam(colour, 0.6))
    image = s.glow(s.canvas(), layer, 0.035)
    draw = ImageDraw.Draw(image)
    for x, height, colour in bars:
        draw.rounded_rectangle(s.at((x - wide, base - height), (x + wide, base)), radius=wide * s.px, fill=colour)
        s.dot(draw, x, base - height + wide, wide * 0.62, mix(colour, WHITE, 0.45))
        draw.rounded_rectangle(s.at((x - wide, base + 0.016), (x + wide, base + 0.016 + height * 0.3)), radius=wide * s.px, fill=s.shade(colour, 0.16))
    s.place_logo(image, 0.4, y=0.32)
    return s.finish(image)


def warp(s: Scene, t: float) -> Image.Image:
    image, layer = s.canvas(), s.layer()
    draw, light, rng = ImageDraw.Draw(image), ImageDraw.Draw(layer), random.Random(3)
    for _ in range(230):
        angle, start, reach = rng.random() * TAU, rng.random(), rng.uniform(0.32, 0.47)
        k = (t + start) % 1
        near, far = (0.02 + reach * max(0.0, k - lag) ** 2.4 for lag in (0.0, 0.13))
        colour, strength = rng.choice((s.light, s.colour, s.second)), math.sin(math.pi * k**1.3) ** 0.7
        line = [(0.5 + r * math.cos(angle), 0.5 + r * math.sin(angle)) for r in (far, near)]
        draw.line(s.at(*line), fill=s.shade(colour, strength), width=max(1, round(0.011 * s.px * k)))
        s.dot(draw, *line[1], 0.0055 * k, s.shade(colour, strength))
        if k > 0.35:
            light.line(s.at(*line), fill=s.beam(colour, 0.7 * strength), width=round(0.02 * s.px * k))
    image = s.glow(image, layer, 0.02)
    s.clear_middle(image, 0.24)
    s.place_logo(image, 0.3, 1 + 0.03 * math.sin(TAU * t))
    return s.finish(image)


@lru_cache(maxsize=256)
def glyph(letter: str, size: int, cell: int) -> Image.Image:
    image = Image.new("L", (cell, cell))
    ImageDraw.Draw(image).text((cell / 2, cell / 2), letter, font=font("JetBrainsMono-Bold", size) or ImageFont.load_default(size), fill=255, anchor="mm")
    return image


def matrix(s: Scene, t: float) -> Image.Image:
    image, layer, rng, cells = s.canvas(), s.layer(), random.Random(7), 20
    cell, letters = s.px / cells, "01<>[]{}/\\|=+*#$%&@ABCDEFHKLMNPRSTXYZ23456789:;"
    size, faces = math.ceil(cell), []
    for column in range(cells):
        # How bright each place in the column is: the brightest of the drops that pass it
        lit = [0.0] * cells
        for _ in range(2):
            speed, start, tail = rng.choice((1, 1, 2)), rng.random(), rng.randint(8, 15)
            head = math.floor(((t * speed + start) % 1) * (cells + tail))
            for i in range(tail):
                if 0 <= head - i < cells:
                    lit[head - i] = max(lit[head - i], 2.0 if i == 0 else (1 - i / tail) ** 1.4)
        faces.append((rng.randrange(1000), lit))
    for column, (seed, lit) in enumerate(faces):
        for row, strength in enumerate(lit):
            if not strength:
                continue
            flip = math.floor(t * 8) if (row * 7 + column) % 5 == 0 else 0
            mask = glyph(letters[(seed * 31 + row * 17 + flip * 7) % len(letters)], round(cell * 0.86), size)
            edge = min(1.0, 4 * min(column + 0.5, cells - column - 0.5, row + 0.5, cells - row - 0.5) / cells)
            place = round(column * cell), round(row * cell)
            colour = s.light if strength > 1 else s.colour
            image.paste(s.shade(colour, min(1.0, strength) * edge), place, mask)
            if strength > 0.55:
                layer.paste(s.beam(colour, edge * 0.8 * min(1.0, strength)), place, mask)
    image = s.glow(image, layer, 0.012)
    s.clear_middle(image, 0.27)
    s.place_logo(image, 0.36)
    return s.finish(image)


def terminal(s: Scene, t: float) -> Image.Image:
    image, layer, p = s.canvas(), s.layer(), s.px
    draw = ImageDraw.Draw(image)
    inside, window = s.shade(s.colour, 0.06), s.at((0.03, 0.17), (0.97, 0.83))
    draw.rounded_rectangle(window, radius=0.03 * p, fill=inside, outline=s.shade(s.colour, 0.45), width=max(2, p // 200))
    draw.line(s.at((0.03, 0.245), (0.97, 0.245)), fill=s.shade(s.colour, 0.22), width=max(2, p // 330))
    for i, colour in enumerate((s.colour, s.second, s.light)):
        s.dot(draw, 0.075 + i * 0.038, 0.208, 0.011, s.shade(colour, 0.8))

    # Plays several times while the Pi starts, so nothing here may look like the beginning or the end
    lines = [("$ " + (s.text[:20] or "raspberrypi"), s.light), ("[ ok ] kernel", s.colour), ("[ ok ] storage", s.colour), ("[ ok ] network", s.colour),
             ("[ .. ] services", s.light)]
    typed, fade = math.floor(min(1.0, t / 0.72) * sum(len(line) for line, _ in lines)), 1 - ease((t - 0.92) / 0.08)
    x, y, height = 0.075, 0.315, 0.062
    for line, colour in lines:
        part = line[:max(0, typed)]
        if part:
            text = lettering(part, "JetBrainsMono-Bold", round(height * p), colour)
            place, faded = (round(0.075 * p), round((y - height * 0.9) * p)), text.getchannel("A").point([round(value * fade) for value in range(256)])
            image.paste(text, place, faded)
            layer.paste(s.beam(colour, 0.5), place, faded)
            x = 0.075 + text.width / p + 0.012
        if typed <= len(line):
            break
        typed, y = typed - len(line), y + 0.107
    else:
        typed = 0
    if typed <= 0 and fade == 1 and math.floor(t * 16) % 2 == 0 or 0 < typed:
        draw.rectangle(s.at((x if t else 0.075, y - 0.028), (x + 0.032, y + 0.032)), fill=s.shade(s.colour, fade))
    return s.finish(s.glow(image, layer, 0.012))


def glitch(s: Scene, t: float) -> Image.Image:
    p = s.px
    # First a layer with the logo or the text in the middle
    art = Image.new("RGBA", (p, p), (*s.light, 0))
    if not s.place_logo(art, 0.62):
        words = s.text.split() or ["raspberrypi"]
        # A long text reads better on two lines
        middle = min(range(1, len(words)), key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))), default=1) if len(s.text) > 11 else len(words)
        lines = [" ".join(part) for part in (words[:middle], words[middle:]) if part]
        size = round(0.27 * p)
        size = min(size, *(round(size * 0.8 * p / lettering(line, "Inter-Black", size, s.light).width) for line in lines))
        for i, line in enumerate(lines):
            text = lettering(line, "Inter-Black", max(1, size), s.light)
            art.paste(text, ((p - text.width) // 2, round(p / 2 + (i - (len(lines) - 1) / 2) * size * 1.12 - size * 0.9)), text)
    shape = art.getchannel("A")

    step = math.floor(t * 30)
    rng, burst = random.Random(step), step in (4, 5, 6, 15, 16, 24, 25, 26)
    top, bottom = (shape.getbbox() or (0, 0, p, p))[1::2]
    if burst:
        for _ in range(3):
            y, h, dx = rng.randint(top, bottom), rng.randint(p // 50, p // 18), rng.choice((-1, 1)) * rng.randint(p // 50, p // 14)
            art.paste(art.crop((-dx, y, p - dx, y + h)), (0, y))
        shape = art.getchannel("A")
    shift = round(p * (rng.uniform(0.012, 0.026) if burst else 0.006))
    image, layer = s.canvas(), s.layer()
    for colour, dx in ((s.second, -shift), (s.colour, shift)):
        ghost = ImageChops.offset(shape, dx, rng.randint(-p // 200, p // 200) if burst else 0)
        image.paste(s.shade(colour, 0.9), (0, 0), ghost)
        layer.paste(s.beam(colour, 0.45), (0, 0), ghost)
    image = s.glow(image, layer, 0.03)
    image.paste(art, (0, 0), art)
    if burst:
        draw = ImageDraw.Draw(image)
        for _ in range(3):
            x, y = rng.uniform(0.05, 0.6), rng.uniform(top / p - 0.08, bottom / p + 0.08)
            draw.rectangle(s.at((x, y), (x + rng.uniform(0.05, 0.3), y + 0.007)), fill=rng.choice((s.colour, s.second)))
    return s.finish(image)


def custom(s: Scene, t: float) -> Image.Image:
    """The user's own animation or logo."""
    if s.animation:
        picture = s.animation[math.floor(t * len(s.animation) + 0.001) % len(s.animation)]
        image = Image.new("RGB", (s.size, s.size), s.background)
        ratio = min(s.size / picture.width, s.size / picture.height)
        picture = picture.resize((max(1, round(picture.width * ratio)), max(1, round(picture.height * ratio))), Image.Resampling.LANCZOS)
        image.paste(picture, ((s.size - picture.width) // 2, (s.size - picture.height) // 2), picture)
        return image
    image = s.canvas()
    s.place_logo(image, 0.74, 1 + 0.03 * math.sin(TAU * t))
    return s.finish(image)


@dataclass(frozen=True)
class Theme:
    label: str
    description: str
    draw: Callable[[Scene, float], Image.Image]
    seconds: float = 2.4
    fps: int = 25  # Fewer where it looks the same: every frame costs memory while the Pi starts


THEMES: dict[str, Theme] = {
    "orbit": Theme("Orbit", "Comets around a glowing core, or your logo", orbit, 3.2),
    "horizon": Theme("Horizon", "A retro sun over an endless grid", horizon, 1.6),
    "aurora": Theme("Aurora", "Northern lights over quiet hills", aurora, 4.8, 14),
    "constellation": Theme("Constellation", "Stars that drift and connect", constellation, 4.0, 20),
    "ring": Theme("Ring", "A smooth ring around your logo or initial", ring),
    "pulse": Theme("Pulse", "Soft waves from the centre", pulse, 1.2),
    "wave": Theme("Wave", "Flowing ribbons of silk", wave, 3.6, 20),
    "berry": Theme("Berry", "A raspberry with light running over it", berry),
    "teapot": Theme("Teapot", "The spinning teapot of computer graphics", teapot, 4.8, 18),
    "heartbeat": Theme("Heartbeat", "A steady pulse, sign of life", heartbeat),
    "equaliser": Theme("Equaliser", "Bars dancing to a silent beat", equaliser),
    "warp": Theme("Warp", "Flying through the stars", warp),
    "matrix": Theme("Code rain", "Falling letters and numbers", matrix, 4.0, 15),
    "terminal": Theme("Terminal", "A small terminal typing", terminal, 4.0, 16),
    "glitch": Theme("Glitch", "Your text with a digital glitch", glitch, 3.0, 10),
    "custom": Theme("Your own", "Your logo or animation from customize/splash", custom),
}
