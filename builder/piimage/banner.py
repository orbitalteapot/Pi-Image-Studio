"""Writes a name in big coloured letters for the terminal."""

import re
import unicodedata
from functools import lru_cache

from PIL import Image, ImageDraw

from .themes import Scene, font, has_letter, mix, parse_colour

# Tried in this order: letter size, and how many lines the text may take in that size
SIZES = ((16, 1), (14, 1), (13, 1), (12, 1), (12, 2), (11, 2), (10, 9))
BLOCKS = {(1, 1): "█", (1, 0): "▀", (0, 1): "▄", (0, 0): " "}
RESET = "\033[0m"


def banner(text: str, colour: str, columns: int = 78) -> str:
    """Letters made of half blocks: every character on the screen holds two dots,
    one above the other. As large as fits on one line, otherwise on two lines or more."""
    scene = Scene(colour=parse_colour(colour))
    text = unicodedata.normalize("NFC", text)
    unknown = [letter for letter in text if not can_draw(letter)]
    # Emoji are left out, but text in Arabic or Japanese stays small: those letters need more dots
    if any(letter.isalpha() for letter in unknown) or not text.strip("".join(unknown) + " "):
        return "\033[1;38;2;{};{};{}m{}{}\n".format(*scene.colour, text, RESET)
    size = next((size for size, most in SIZES if len(split_lines(text, size, columns)) <= most), SIZES[-1][0])
    pictures = [join(line, size) for line in split_lines(text, size, columns)]
    widest = max((picture.width for picture in pictures), default=1)
    rows = []
    for picture in pictures:
        # Without empty edges, and with an even number of dots from top to bottom
        box = picture.getbbox()
        if box is None:
            continue
        picture = picture.crop((box[0], box[1], box[2], box[3] + (box[3] - box[1]) % 2))
        dots = [picture.crop((0, y, picture.width, y + 1)).tobytes() for y in range(picture.height)]
        for pair in range(0, len(dots), 2):
            row, last = "", None
            for x, blocks in enumerate(zip(dots[pair], dots[pair + 1])):
                block = BLOCKS[tuple(int(dot > 0) for dot in blocks)]
                paint = mix(scene.colour, scene.second, x / widest)
                if block != " " and paint != last:
                    row, last = row + "\033[38;2;{};{};{}m".format(*paint), paint
                row += block
            rows.append(row.rstrip() + RESET)
        rows.append("")
    return "\n".join(rows[:-1]) + "\n"


def join(letters: str, size: int) -> Image.Image:
    """Letters side by side, with the same small space between all of them."""
    drawn = [picture for letter in letters if (picture := draw(letter, size))]
    gap = 2 if size > 14 else 1
    line = Image.new("L", (max(1, sum(picture.width + gap for picture in drawn) - gap), size * 2))
    x = 0
    for picture in drawn:
        line.paste(picture, (x, 0))
        x += picture.width + gap
    return line


def can_draw(letter: str) -> bool:
    return has_letter("Inter-Bold", letter)


@lru_cache(maxsize=512)
def draw(letter: str, size: int) -> Image.Image | None:
    if letter.isspace():
        return Image.new("L", (size // 3, size * 2))
    if not can_draw(letter):
        return None
    image = Image.new("L", (size * 3, size * 2))
    pen = ImageDraw.Draw(image)
    pen.fontmode = "1"  # No soft edges
    # Bold letters lose their holes when they are small
    face = font("Inter-Bold" if size > 11 else "Inter-Medium", size)
    pen.text((size, size + size // 2), letter, font=face, fill=255, anchor="ls")
    box = image.getbbox()
    return image.crop((box[0], 0, box[2], image.height)) if box else None


def split_lines(text: str, size: int, columns: int) -> list[str]:
    """Fills lines from left to right. Prefers to break after a space, dash, dot or underscore."""
    lines = [""]
    for part in re.findall(r"[^ ._-]*[ ._-]*", text):
        if join((lines[-1] + part).strip(), size).width <= columns:
            lines[-1] += part
            continue
        if lines[-1]:
            lines.append("")
        for letter in part:
            if join((lines[-1] + letter).strip(), size).width > columns:
                lines.append("")
            lines[-1] += letter
    return [line.strip() for line in lines]
