"""The boot animations.

A theme is a function that draws one moment of a loop. It gets a Scene and a
time t from 0 to 1, where 1 looks the same as 0, and returns a square image.
Everything else (preview, Plymouth, README pictures) is built from these frames,
so what you see in the preview is what the Pi shows.
"""

import math
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageSequence

TAU = math.tau
FONT_DIRS = (Path("/usr/share/fonts"),)
Colour = tuple[int, int, int]


@lru_cache(maxsize=64)
def font(name: str, size: float) -> ImageFont.FreeTypeFont:
    """Finds a font file such as "Inter-Bold" wherever the system keeps it."""
    for folder in FONT_DIRS:
        for path in sorted(folder.rglob(f"{name}.*")):
            if path.suffix in (".ttf", ".otf"):
                return ImageFont.truetype(str(path), max(1, round(size)))
    return ImageFont.load_default(max(1, round(size)))


def mix(a: Colour, b: Colour, amount: float) -> Colour:
    amount = min(1.0, max(0.0, amount))
    return tuple(round(x + (y - x) * amount) for x, y in zip(a, b))


def ease(t: float) -> float:
    return 0.5 - math.cos(math.pi * min(1.0, max(0.0, t))) / 2


@dataclass
class Scene:
    """What every theme draws with. Sizes are fractions of the image, 0 to 1."""

    size: int = 400
    colour: Colour = (0, 229, 160)
    background: Colour = (10, 12, 20)
    text: str = "raspberrypi"
    logo: Image.Image | None = None
    animation: list[Image.Image] = field(default_factory=list)
    scale: int = 2  # Drawn larger, then shrunk, for smooth edges

    @cached_property
    def px(self) -> int:
        return self.size * self.scale

    @cached_property
    def light(self) -> Colour:
        """A bright partner for the main colour, away from the background."""
        dark = sum(self.background) < 384
        return mix(self.colour, (255, 255, 255) if dark else (0, 0, 0), 0.6)

    @cached_property
    def second(self) -> Colour:
        """The main colour turned a little around the colour wheel."""
        pixel = Image.new("RGB", (1, 1), self.colour).convert("HSV").getpixel((0, 0))
        turned = Image.new("HSV", (1, 1), ((pixel[0] + 38) % 256, pixel[1], pixel[2]))
        return turned.convert("RGB").getpixel((0, 0))

    def canvas(self) -> Image.Image:
        return Image.new("RGB", (self.px, self.px), self.background)

    def glow(self, image: Image.Image, mask: Image.Image, colour: Colour, radius: float, strength=1.0) -> None:
        """Soft light around whatever is white in the mask."""
        # Blurring a small copy looks the same and is many times faster
        small = mask.resize((self.px // 4, self.px // 4), Image.Resampling.BILINEAR)
        small = small.filter(ImageFilter.GaussianBlur(radius * self.px / 4))
        halo = small.resize(mask.size, Image.Resampling.BICUBIC)
        image.paste(colour, (0, 0), ImageEnhance.Brightness(halo).enhance(strength))

    def dot(self, draw: ImageDraw.ImageDraw, x: float, y: float, r: float, fill) -> None:
        p = self.px
        draw.ellipse(((x - r) * p, (y - r) * p, (x + r) * p, (y + r) * p), fill=fill)

    def place_logo(self, image: Image.Image, width: float, zoom: float = 1.0, y: float = 0.5) -> bool:
        if self.logo is None:
            return False
        logo = self.logo.copy()
        box = max(1, round(self.px * width * zoom))
        ratio = min(box / logo.width, box / logo.height)
        logo = logo.resize((max(1, round(logo.width * ratio)), max(1, round(logo.height * ratio))), Image.Resampling.LANCZOS)
        image.paste(logo, ((self.px - logo.width) // 2, round(self.px * y - logo.height / 2)), logo)
        return True

    def finish(self, image: Image.Image) -> Image.Image:
        return image.resize((self.size, self.size), Image.Resampling.LANCZOS)


def orbit(s: Scene, t: float) -> Image.Image:
    image, mask = s.canvas(), Image.new("L", (s.px, s.px))
    draw, light = ImageDraw.Draw(image), ImageDraw.Draw(mask)
    paths = [(0.43, 0.15, -0.45, 1, s.colour), (0.40, 0.14, 0.6, -1, s.second), (0.44, 0.13, 1.62, 2, s.light)]

    def point(a, b, tilt, angle):
        x, y = a * math.cos(angle), b * math.sin(angle)
        return 0.5 + x * math.cos(tilt) - y * math.sin(tilt), 0.5 + x * math.sin(tilt) + y * math.cos(tilt)

    for a, b, tilt, _, colour in paths:
        line = [tuple(v * s.px for v in point(a, b, tilt, i / 120 * TAU)) for i in range(121)]
        draw.line(line, fill=mix(s.background, colour, 0.28), width=max(1, s.px // 260), joint="curve")

    def comets(front: bool):
        for n, (a, b, tilt, turns, colour) in enumerate(paths):
            for i in range(44, -1, -1):
                angle = TAU * (t * turns + n / 3) - math.copysign(i * 0.022, turns)
                if (math.sin(angle) > 0) != front:
                    continue
                x, y = point(a, b, tilt, angle)
                fade = (1 - i / 45) ** 2
                radius = 0.006 + 0.018 * fade
                s.dot(draw, x, y, radius, mix(s.background, colour, 0.15 + 0.85 * fade))
                if i == 0:
                    s.dot(light, x, y, 0.035, 200)
                    s.dot(draw, x, y, 0.012, mix(colour, (255, 255, 255), 0.7))

    comets(front=False)
    if not s.place_logo(image, 0.24):
        breath = 0.078 + 0.006 * math.sin(TAU * t)
        s.dot(light, 0.5, 0.5, breath * 1.5, 210)
        for i in range(24):
            s.dot(draw, 0.5 - i * 0.0011, 0.5 - i * 0.0013, breath * (1 - i / 24), mix(s.colour, (255, 255, 255), (i / 24) ** 2 * 0.85))
    comets(front=True)
    lit = image.copy()
    s.glow(lit, mask, s.colour, 0.035, 0.55)
    return s.finish(ImageChops.lighter(image, lit) if sum(s.background) < 384 else image)


def ring(s: Scene, t: float) -> Image.Image:
    image, mask = s.canvas(), Image.new("L", (s.px, s.px))
    draw, light = ImageDraw.Draw(image), ImageDraw.Draw(mask)
    radius, steps = 0.36, 150
    box = [(0.5 - radius) * s.px, (0.5 - radius) * s.px, (0.5 + radius) * s.px, (0.5 + radius) * s.px]
    draw.ellipse(box, outline=mix(s.background, s.colour, 0.13), width=round(0.018 * s.px))
    head = TAU * (t + 0.12 * math.sin(TAU * t))
    length = TAU * (0.5 + 0.28 * math.sin(TAU * t - 1))
    for i in range(steps):
        k = i / steps
        angle = head - length * (1 - k)
        x, y = 0.5 + (radius - 0.009) * math.cos(angle), 0.5 + (radius - 0.009) * math.sin(angle)
        s.dot(draw, x, y, 0.009 + 0.006 * k, mix(mix(s.background, s.second, 0.1 + k), s.colour, k))
        if k > 0.75:
            s.dot(light, x, y, 0.02, round(190 * k))
    s.dot(draw, 0.5 + (radius - 0.009) * math.cos(head), 0.5 + (radius - 0.009) * math.sin(head), 0.017, s.light)
    if not s.place_logo(image, 0.4, 1 + 0.025 * math.sin(TAU * t)):
        letter = (s.text.strip() or "π")[0].upper()
        draw.text((s.px / 2, s.px / 2), letter, font=font("Inter-Bold", s.px * 0.26), fill=mix(s.background, s.light, 0.95), anchor="mm")
    lit = image.copy()
    s.glow(lit, mask, s.colour, 0.03, 0.6)
    return s.finish(ImageChops.lighter(image, lit) if sum(s.background) < 384 else image)


def pulse(s: Scene, t: float) -> Image.Image:
    image, mask = s.canvas(), Image.new("L", (s.px, s.px))
    draw, light = ImageDraw.Draw(image), ImageDraw.Draw(mask)
    for i in range(4):
        k = (t + i) / 4
        radius = 0.11 + 0.37 * (1 - (1 - k) ** 2)
        s.dot(draw, 0.5, 0.5, radius, mix(s.background, s.colour, 0.10 * (1 - k)))
    for i in range(4):
        k = (t + i) / 4
        radius = (0.11 + 0.37 * (1 - (1 - k) ** 2)) * s.px
        centre = s.px / 2
        draw.ellipse((centre - radius, centre - radius, centre + radius, centre + radius),
                     outline=mix(mix(s.background, s.colour, 0.10 * (1 - k)), s.colour, (1 - k) ** 1.5), width=max(1, round(0.008 * s.px * (1 - k) + 1)))
    beat = 1 + 0.06 * math.exp(-8 * t)
    if not s.place_logo(image, 0.26, beat):
        s.dot(light, 0.5, 0.5, 0.12, 230)
        s.glow(image, mask, s.colour, 0.03, 0.6)
        draw = ImageDraw.Draw(image)
        s.dot(draw, 0.5, 0.5, 0.085 * beat, s.colour)
        s.dot(draw, 0.5, 0.5, 0.05 * beat, s.light)
    return s.finish(image)


def equaliser(s: Scene, t: float) -> Image.Image:
    image, mask = s.canvas(), Image.new("L", (s.px, s.px))
    draw, light = ImageDraw.Draw(image), ImageDraw.Draw(mask)
    bars, p = 13, s.px
    base = 0.66 if s.logo is None else 0.86
    s.place_logo(image, 0.4, y=0.32)
    tall = 0.42 if s.logo is None else 0.26
    for i in range(bars):
        k = i / (bars - 1)
        wave = (math.sin(TAU * (t * 2 + k * 1.3)) + math.sin(TAU * (t * 3 - k * 2.1) + 1) + math.sin(TAU * (t + k * 0.7) + 2)) / 6 + 0.5
        height = 0.03 + tall * wave * (0.45 + 0.55 * math.sin(math.pi * (0.1 + 0.8 * k)))
        x, w = 0.14 + 0.72 * k, 0.019
        colour = mix(s.colour, s.second, k)
        draw.rounded_rectangle(((x - w) * p, (base - height) * p, (x + w) * p, base * p), radius=w * p, fill=colour)
        draw.rounded_rectangle(((x - w) * p, (base + 0.015) * p, (x + w) * p, (base + 0.015 + height * 0.3) * p), radius=w * p, fill=mix(s.background, colour, 0.16))
        light.rounded_rectangle(((x - w) * p, (base - height) * p, (x + w) * p, base * p), radius=w * p, fill=150)
    lit = image.copy()
    s.glow(lit, mask, s.colour, 0.03, 0.5)
    return s.finish(ImageChops.lighter(image, lit) if sum(s.background) < 384 else image)


def matrix(s: Scene, t: float) -> Image.Image:
    image, draw = s.canvas(), None
    draw = ImageDraw.Draw(image)
    rng, cells = random.Random(7), 20
    cell = s.px / cells
    face = font("JetBrainsMono-Bold", cell * 0.86)
    glyphs = "01<>[]{}/\\|=+*#$%&@ABCDEFHKLMNPRSTXYZ23456789:;"
    for column in range(cells):
        for _ in range(2):
            speed, start, tail = rng.choice((1, 1, 2)), rng.random(), rng.randint(6, 13)
            seed = rng.randrange(1000)
            head = ((t * speed + start) % 1) * (cells + tail)
            for i in range(tail):
                row = math.floor(head) - i
                if not 0 <= row < cells:
                    continue
                flip = math.floor(t * 6) if (row * 7 + column) % 5 == 0 else 0
                glyph = glyphs[(seed * 31 + row * 17 + flip * 7) % len(glyphs)]
                colour = s.light if i == 0 else mix(s.background, s.colour, (1 - i / tail) ** 1.4)
                # Fade towards the edges so the square has no hard border
                edge = min(1.0, 5 * min(column + 0.5, cells - column - 0.5, row + 0.5, cells - row - 0.5) / cells)
                draw.text(((column + 0.5) * cell, (row + 0.5) * cell), glyph, font=face, fill=mix(s.background, colour, edge), anchor="mm")
    if s.logo is not None:
        shade = Image.new("L", image.size)
        ImageDraw.Draw(shade).ellipse([s.px * 0.24, s.px * 0.24, s.px * 0.76, s.px * 0.76], fill=235)
        image.paste(s.background, (0, 0), shade.filter(ImageFilter.GaussianBlur(s.px * 0.04)))
        s.place_logo(image, 0.36)
    return s.finish(image)


def warp(s: Scene, t: float) -> Image.Image:
    image = s.canvas()
    draw, rng = ImageDraw.Draw(image), random.Random(3)
    for _ in range(170):
        angle, start, reach = rng.random() * TAU, rng.random(), rng.uniform(0.25, 0.5)
        k = (t + start) % 1
        near, far = 0.03 + reach * k**2.6, 0.03 + reach * max(0.0, k - 0.09) ** 2.6
        colour = mix(s.background, rng.choice((s.light, s.colour, s.second)), math.sin(math.pi * k) ** 0.7)
        a = [(0.5 + r * math.cos(angle)) * s.px for r in (far, near)]
        b = [(0.5 + r * math.sin(angle)) * s.px for r in (far, near)]
        draw.line((a[0], b[0], a[1], b[1]), fill=colour, width=max(1, round(0.009 * s.px * k)))
        s.dot(draw, a[1] / s.px, b[1] / s.px, 0.0045 * k, colour)
    s.place_logo(image, 0.3, 1 + 0.03 * math.sin(TAU * t))
    return s.finish(image)


def terminal(s: Scene, t: float) -> Image.Image:
    image = s.canvas()
    draw, p = ImageDraw.Draw(image), s.px
    frame = (0.05 * p, 0.16 * p, 0.95 * p, 0.84 * p)
    draw.rounded_rectangle(frame, radius=0.03 * p, fill=mix(s.background, s.colour, 0.06), outline=mix(s.background, s.colour, 0.45), width=max(1, p // 200))
    for i in range(3):
        s.dot(draw, 0.095 + i * 0.04, 0.205, 0.011, mix(s.background, (s.colour, s.second, s.light)[i], 0.8))
    name = s.text.strip()[:14] or "pi"
    lines = [("$ boot " + name, s.light), ("[ ok ] kernel", s.colour), ("[ ok ] storage", s.colour), ("[ ok ] network", s.colour), ("ready_", s.light)]
    letters = sum(len(line) for line, _ in lines)
    typed = math.floor(min(1.0, t / 0.78) * letters)
    y, face, cursor = 0.29, font("JetBrainsMono-Bold", 0.056 * p), None
    for line, colour in lines:
        part, typed = line[:max(0, typed)], typed - len(line)
        if part:
            fade = 1 - ease((t - 0.93) / 0.07)
            draw.text((0.1 * p, y * p), part, font=face, fill=mix(mix(s.background, s.colour, 0.06), colour, fade), anchor="lm")
            cursor = (0.1 * p + draw.textlength(part, font=face), y)
        y += 0.105
    if cursor and (typed < 0 or math.floor(t * 12) % 2 == 0) and t < 0.93:
        x, y = cursor
        draw.rectangle((x + 0.006 * p, (y - 0.03) * p, x + 0.036 * p, (y + 0.03) * p), fill=s.colour)
    for y in range(round(frame[1]), round(frame[3]), max(3, p // 100)):
        draw.line((frame[0] + 4, y, frame[2] - 4, y), fill=mix(s.background, s.colour, 0.03))
    return s.finish(image)


def berry(s: Scene, t: float) -> Image.Image:
    image, mask = s.canvas(), Image.new("L", (s.px, s.px))
    draw, light = ImageDraw.Draw(image), ImageDraw.Draw(mask)
    rows = [(4, 0.40), (5, 0.485), (4, 0.57), (3, 0.655), (2, 0.735), (1, 0.805)]
    beads = [(0.5 + (i - (n - 1) / 2) * 0.104, y) for n, y in rows for i in range(n)]
    leaf = mix(s.second, (60, 190, 90), 0.75)
    for angle in (-2.55, -2.05, -1.57, -1.09, -0.59):
        sway = angle + 0.05 * math.sin(TAU * t + angle)
        tip = (0.5 + 0.2 * math.cos(sway), 0.35 + 0.17 * math.sin(sway))
        side = (0.045 * math.cos(sway + math.pi / 2), 0.045 * math.sin(sway + math.pi / 2))
        middle = ((0.5 + tip[0]) / 2, (0.35 + tip[1]) / 2)
        shape = [(0.5, 0.36), (middle[0] + side[0], middle[1] + side[1]), tip, (middle[0] - side[0], middle[1] - side[1])]
        draw.polygon([(x * s.px, y * s.px) for x, y in shape], fill=leaf)
    for n, (x, y) in enumerate(beads):
        shine = max(0.0, math.cos(TAU * (t - (x * 0.5 + y * 0.9)))) ** 3
        pop = 0.057 * (0.94 + 0.1 * shine)
        s.dot(light, x, y, pop, round(170 * shine))
        s.dot(draw, x, y, pop, mix(s.background, s.colour, 0.6))
        s.dot(draw, x - 0.003, y - 0.004, pop * 0.88, mix(mix(s.background, s.colour, 0.85), s.colour, shine))
        s.dot(draw, x - 0.016, y - 0.018, pop * 0.3, mix(s.colour, (255, 255, 255), 0.3 + 0.6 * shine))
    lit = image.copy()
    s.glow(lit, mask, s.colour, 0.035, 0.6)
    return s.finish(ImageChops.lighter(image, lit) if sum(s.background) < 384 else image)


def wave(s: Scene, t: float) -> Image.Image:
    image, p = s.canvas(), s.px
    centre = 0.5 if s.logo is None else 0.72
    s.place_logo(image, 0.42, y=0.32)
    for n, (colour, turns, bend) in enumerate(((s.second, 1, 1.0), (s.colour, -1, 1.5), (s.light, 2, 2.0))):
        layer = Image.new("L", image.size)
        draw = ImageDraw.Draw(layer)
        top, bottom = [], []
        for i in range(121):
            k = i / 120
            envelope = math.sin(math.pi * k) ** 2.2
            swell = 0.13 * envelope * math.sin(TAU * (k * bend + t * turns) + n * 2) * (1 + 0.25 * math.sin(TAU * t + n))
            thick = 0.004 + 0.03 * envelope * abs(math.sin(TAU * (k * bend * 0.5 + t) + n))
            top.append(((0.04 + 0.92 * k) * p, (centre + swell - thick) * p))
            bottom.append(((0.04 + 0.92 * k) * p, (centre + swell + thick) * p))
        draw.polygon(top + bottom[::-1], fill=190)
        s.glow(image, layer, colour, 0.02, 0.5)
        image.paste(colour, (0, 0), layer)
    return s.finish(image)


def _teapot() -> list[tuple[list[tuple[float, float, float]], bool]]:
    """A wire teapot: a turned body with a lid, a spout and a handle."""
    profile = [(0.0, 0.92), (0.10, 0.90), (0.12, 0.80), (0.05, 0.72), (0.28, 0.62), (0.52, 0.55), (0.60, 0.50), (0.78, 0.30),
               (0.90, 0.05), (0.92, -0.15), (0.84, -0.38), (0.66, -0.55), (0.60, -0.62)]
    lines = []
    for radius, height in profile[1:]:
        lines.append(([(radius * math.cos(a / 28 * TAU), height, radius * math.sin(a / 28 * TAU)) for a in range(29)], False))
    for a in range(14):
        angle = a / 14 * TAU
        lines.append(([(r * math.cos(angle), h, r * math.sin(angle)) for r, h in profile], False))

    def tube(path, radii, sides=8):
        rings = []
        for i, (x, y) in enumerate(path):
            before, after = path[max(0, i - 1)], path[min(len(path) - 1, i + 1)]
            length = math.hypot(after[0] - before[0], after[1] - before[1])
            nx, ny = -(after[1] - before[1]) / length, (after[0] - before[0]) / length
            rings.append([(x + nx * radii[i] * math.cos(a / sides * TAU), y + ny * radii[i] * math.cos(a / sides * TAU),
                           radii[i] * math.sin(a / sides * TAU)) for a in range(sides + 1)])
        lines.extend((points, True) for points in rings)
        lines.extend(([points[a] for points in rings], True) for a in range(sides))

    tube([(0.82, -0.25), (1.05, -0.15), (1.2, 0.08), (1.32, 0.32), (1.5, 0.48)], [0.24, 0.19, 0.13, 0.10, 0.09])
    tube([(-0.72, 0.36), (-1.0, 0.42), (-1.25, 0.36), (-1.36, 0.14), (-1.25, -0.1), (-1.05, -0.26), (-0.86, -0.32)], [0.06] * 7, 6)
    return lines


TEAPOT = _teapot()


def teapot(s: Scene, t: float) -> Image.Image:
    image, mask = s.canvas(), Image.new("L", (s.px, s.px))
    draw, light = ImageDraw.Draw(image), ImageDraw.Draw(mask)
    turn, tilt = TAU * t, 0.42 + 0.08 * math.sin(TAU * t)
    segments = []
    for points, accent in TEAPOT:
        flat = []
        for x, y, z in points:
            x, z = x * math.cos(turn) - z * math.sin(turn), x * math.sin(turn) + z * math.cos(turn)
            y, z = y * math.cos(tilt) - z * math.sin(tilt), y * math.sin(tilt) + z * math.cos(tilt)
            zoom = 0.30 * 4.6 / (4.6 + z)
            flat.append(((0.5 + x * zoom) * s.px, (0.53 - y * zoom) * s.px, z))
        segments.extend((a[2] + b[2], a, b, accent) for a, b in zip(flat, flat[1:]))
    for depth, a, b, accent in sorted(segments, reverse=True):
        near = min(1.0, max(0.0, 0.5 - depth / 5.2))
        colour = mix(s.background, s.second if accent else s.colour, 0.12 + 0.88 * near**1.3)
        draw.line((a[0], a[1], b[0], b[1]), fill=colour, width=max(1, round(s.px / 330 * (0.7 + near))))
        if near > 0.62:
            light.line((a[0], a[1], b[0], b[1]), fill=110, width=max(1, s.px // 200))
    lit = image.copy()
    s.glow(lit, mask, s.colour, 0.012, 0.7)
    return s.finish(ImageChops.lighter(image, lit) if sum(s.background) < 384 else image)


def glitch(s: Scene, t: float) -> Image.Image:
    p, word = s.px, (s.text.strip() or "raspberrypi")
    size = 0.2 * p
    face = font("Inter-Black", size)
    width = face.getlength(word)
    if width > 0.84 * p:
        face = font("Inter-Black", size * 0.84 * p / width)
    shape = Image.new("L", (p, p))
    if s.logo is not None:
        art = Image.new("RGB", (p, p))
        s.place_logo(art, 0.6)
        shape = art.convert("L").point(lambda v: min(255, v * 2))
    else:
        ImageDraw.Draw(shape).text((p / 2, p / 2), word, font=face, fill=255, anchor="mm")
    step = math.floor(t * 30)
    rng = random.Random(step)
    burst = step in (3, 4, 5, 6, 14, 15, 22, 23, 24)
    shift = round(p * (rng.uniform(0.008, 0.03) if burst else 0.004))
    image = s.canvas()
    for colour, dx in ((s.second, -shift), (s.colour, shift), (s.light, 0)):
        layer = ImageChops.offset(shape, dx, 0)
        if burst:
            for _ in range(5):
                y, h = rng.randint(round(p * 0.35), round(p * 0.62)), rng.randint(p // 60, p // 16)
                strip = layer.crop((0, y, p, y + h))
                layer.paste(ImageChops.offset(strip, rng.randint(-p // 14, p // 14), 0), (0, y))
        image.paste(colour, (0, 0), layer if dx == 0 else layer.point(lambda v: v * 4 // 5))
    if burst:
        draw = ImageDraw.Draw(image)
        for _ in range(3):
            y, x = rng.uniform(0.3, 0.7) * p, rng.uniform(0.05, 0.6) * p
            draw.rectangle((x, y, x + rng.uniform(0.05, 0.3) * p, y + p / 130), fill=rng.choice((s.colour, s.second)))
    return s.finish(image)


def custom(s: Scene, t: float) -> Image.Image:
    """The user's own animation or logo."""
    if s.animation:
        picture = s.animation[math.floor(t * len(s.animation)) % len(s.animation)]
        image = Image.new("RGB", (s.size, s.size), s.background)
        ratio = min(s.size / picture.width, s.size / picture.height)
        picture = picture.resize((max(1, round(picture.width * ratio)), max(1, round(picture.height * ratio))), Image.Resampling.LANCZOS)
        image.paste(picture, ((s.size - picture.width) // 2, (s.size - picture.height) // 2), picture)
        return image
    image = s.canvas()
    s.place_logo(image, 0.72, 1 + 0.035 * math.sin(TAU * t))
    return s.finish(image)


@dataclass(frozen=True)
class Theme:
    label: str
    description: str
    draw: Callable[[Scene, float], Image.Image]
    seconds: float = 2.4


THEMES: dict[str, Theme] = {
    "orbit": Theme("Orbit", "Comets circling a glowing core, or your logo", orbit, 3.2),
    "ring": Theme("Ring", "A smooth ring around your logo or initial", ring),
    "pulse": Theme("Pulse", "Soft waves spreading from the centre", pulse, 1.2),
    "berry": Theme("Berry", "A raspberry with light running over it", berry),
    "teapot": Theme("Teapot", "The spinning wireframe teapot of computer graphics", teapot, 4.8),
    "wave": Theme("Wave", "Flowing ribbons of colour", wave, 3.2),
    "equaliser": Theme("Equaliser", "Bars dancing to a silent beat", equaliser),
    "warp": Theme("Warp", "Flying through the stars", warp),
    "matrix": Theme("Matrix", "Falling code", matrix, 4.0),
    "terminal": Theme("Terminal", "A retro terminal typing", terminal, 4.0),
    "glitch": Theme("Glitch", "Your text with a digital glitch", glitch, 3.0),
    "custom": Theme("Your own", "Your logo or animation from customize/splash", custom),
}


def read_animation(path: Path, longest: int = 90) -> tuple[list[Image.Image], float]:
    """Frames and length in seconds of a GIF, WebP or APNG file."""
    with Image.open(path) as source:
        frames, length = [], 0.0
        for frame in ImageSequence.Iterator(source):
            length += frame.info.get("duration", 100) or 100
            frames.append(frame.convert("RGBA"))
    if len(frames) > longest:
        frames = [frames[i * len(frames) // longest] for i in range(longest)]
    return frames, min(12.0, max(0.5, length / 1000))


def parse_colour(value: str) -> Colour:
    return ImageColor.getrgb(value)[:3]
