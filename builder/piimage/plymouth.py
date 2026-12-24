"""Writes the boot animation as a Plymouth theme.

Plymouth is the program that draws on the screen while Linux starts. It runs a
small script that shows our pictures one after the other. The script uses the
same layout numbers as Splash.screen(), so the preview and the Pi look the same.
"""

import shutil
from pathlib import Path

from PIL import Image, ImageChops

from . import splash as layout
from .splash import Splash
from .themes import BLACK, WHITE, mix

# How large and how many? The pictures are read from the SD card before Linux
# has really started, and Plymouth keeps every frame in memory, 4 bytes per dot.
# A Pi Zero 2 W has to do this with 512 MB and a slow processor.
#
# So the frames are drawn at the size they have on a 1080p screen (497 dots) and
# nothing has to be resized there. Small touchscreens get their own smaller set,
# because Plymouth makes ugly edges when it shrinks a picture a lot. The themes
# have 30 to 90 frames, which is 8 to 80 MB of memory until the desktop or login
# appears. On larger screens the script stops enlarging at MEMORY. Only a Pi 4 or
# newer can show 4K, and those have at least 1 GB.
ART_SCREENS = (600, 1080)
MEMORY = 140_000_000
MEMORY_4K = 300_000_000
# Text and bar are tiny files, so they are drawn sharp for all common screens
LINE_SCREENS = (480, 600, 720, 1080, 1440, 2160)
# Full colour looks best in soft light. Themes that would get larger than this
# (fine lines and photos) get 256 colours, where it can't be seen.
LARGEST = 6_500_000

FOLDER = "/usr/share/plymouth/themes/pi-image"
THEME = f"""[Plymouth Theme]
Name=pi-image
Description=Boot animation
ModuleName=script

[script]
ImageDir={FOLDER}
ScriptFile={FOLDER}/pi-image.script
"""

SCRIPT = """
# Names have to exist here before a function can fill them for everyone
mode = Plymouth.GetMode();
screen.w = 0;

Window.SetBackgroundTopColor(back.r, back.g, back.b);
Window.SetBackgroundBottomColor(back.r, back.g, back.b);
Plymouth.SetRefreshRate(fps);

fun round(value) { return Math.Int(value + 0.5); }

fun resize(image, width) {
  if (width == image.GetWidth()) return image;
  return image.Scale(width, Math.Max(1, round(image.GetHeight() * width / image.GetWidth())));
}

# For a screen that hangs upside down, the pictures are upside down already.
# Here their places move to the opposite side.
fun place(sprite, image, x, y, z) {
  if (upside_down) {
    x = 2 * screen.x + screen.w - x - image.GetWidth();
    y = 2 * screen.y + screen.h - y - image.GetHeight();
  }
  sprite.SetImage(image);
  sprite.SetPosition(x, y, z);
}

fun centre(sprite, image, x, y, z) {
  place(sprite, image, round(screen.x + x - image.GetWidth() / 2), round(screen.y + y - image.GetHeight() / 2), z);
}

# Reads a picture that exists for several screens, and makes it fit this one
fun line_image(name, widest) {
  local.i = 0;
  while (lines[i + 1] && lines[i] < screen.h) i++;
  local.image = Image(name + "-" + lines[i] + ".png");
  if (!image) return NULL;
  return resize(image, round(Math.Min(image.GetWidth() * screen.h / lines[i], screen.w * widest)));
}

# ---- Animation ----
animation.sprite = Sprite();
animation.next = 0;

fun choose_size() {
  animation.wanted = Math.Min(screen.h * art_height, screen.w * art_widest);
  local.i = 0;
  while (art[i + 1] && animation.wanted > art[i].size * 1.05) i++;
  animation.art = art[i];
  animation.scale = animation.wanted / animation.art.size;
  local.limit = memory;
  if (screen.w * screen.h > 4000000) limit = memory_4k;
  animation.largest = Math.Max(1, Math.Sqrt(limit / (count * 4 * animation.art.w * animation.art.h)));
  if (animation.scale > animation.largest) animation.scale = animation.largest;
  # So close that nobody sees the difference, and it stays sharp
  if (Math.Abs(animation.scale - 1) < 0.02) animation.scale = 1;
  animation.x = round(screen.x + (screen.w - animation.art.size * animation.scale) / 2) + round(animation.art.x * animation.scale);
  animation.y = round(screen.y + screen.h * art_centre - animation.art.size * animation.scale / 2) + round(animation.art.y * animation.scale);
  animation.frames = [];
}

# Frames are read when they are first needed, so the first one appears at once
fun refresh() {
  if (screen.w < 1) return;
  local.i = animation.next;
  if (!animation.frames[i]) {
    local.image = Image("frame-" + animation.art.screen + "-" + i + ".png");
    animation.frames[i] = resize(image, round(image.GetWidth() * animation.scale));
  }
  place(animation.sprite, animation.frames[i], animation.x, animation.y, 1);
  animation.next = (i + 1) % count;
}
Plymouth.SetRefreshFunction(refresh);

# ---- Text under the animation ----
text.sprite = Sprite();

# ---- Progress bar, only when starting ----
bar.track = Sprite();
bar.fill = Sprite();
bar.tip = Sprite();
bar.value = 0;
bar.shown = -1;

fun draw_bar() {
  if (!bar.full) return;
  local.w = round(bar.w * bar.value);
  if (w == bar.shown || w < 1) return;
  bar.shown = w;
  local.start = 0;
  if (upside_down) start = bar.w - w;
  place(bar.fill, bar.full.Crop(start, 0, w, bar.h), bar.x, bar.y, 3);
  place(bar.tip, bar.tip_image, round(bar.x + w - bar.tip_size / 2), round(bar.y + (bar.h - bar.tip_size) / 2), 4);
}

# Plymouth's own estimate expects 60 seconds until it has seen a start, so the
# bar follows the clock and slows down towards the end.
fun progress(seconds, estimate) {
  bar.value = Math.Max(bar.value, Math.Min(0.97, Math.Max(estimate, seconds / (seconds + 7))));
  draw_bar();
}
Plymouth.SetBootProgressFunction(progress);

fun finish() {
  bar.value = 1;
  draw_bar();
}
Plymouth.SetQuitFunction(finish);

fun show_bar(opacity) {
  bar.track.SetOpacity(opacity);
  bar.fill.SetOpacity(opacity);
  bar.tip.SetOpacity(opacity);
}

# ---- Messages and questions, such as the password of an encrypted disk ----
message = Sprite();
question = Sprite();
answer = Sprite();

fun write(sprite, words, y) {
  local.image = Image.Text(words, ink.r, ink.g, ink.b, 1, "Sans " + Math.Max(9, round(screen.h * letters * 0.65)), "center");
  if (!image) return;
  if (image.GetWidth() > screen.w * 0.95) image = resize(image, round(screen.w * 0.95));
  if (upside_down) image = image.Rotate(Math.Pi);
  centre(sprite, image, screen.w / 2, screen.h * y, 5);
  sprite.SetOpacity(1);
}

fun show_message(words) { write(message, words, 0.955); }
fun hide_message(words) { message.SetOpacity(0); }
Plymouth.SetDisplayMessageFunction(show_message);
Plymouth.SetHideMessageFunction(hide_message);

fun ask(words, typed) {
  if (!words) words = "Password";
  show_bar(0);
  write(question, words, bar_centre - 0.015);
  write(answer, typed + "_", bar_centre + 0.035);
}
fun ask_password(words, length) {
  local.dots = "";
  for (local.i = 0; i < length; i++) dots = dots + "•";
  ask(words, dots);
}
fun back_to_normal() {
  question.SetOpacity(0);
  answer.SetOpacity(0);
  show_bar(1);
}
Plymouth.SetDisplayQuestionFunction(ask);
Plymouth.SetDisplayPasswordFunction(ask_password);
Plymouth.SetDisplayNormalFunction(back_to_normal);

# ---- Screen size. Runs again when a screen is connected later ----
fun arrange() {
  screen.x = Window.GetX();
  screen.y = Window.GetY();
  screen.w = Window.GetWidth();
  screen.h = Window.GetHeight();
  if (screen.w < 1) return;
  choose_size();
  local.image = line_image("text", text_widest);
  if (image) centre(text.sprite, image, screen.w / 2, screen.h * text_centre, 2);
  if (mode != "boot") return;
  bar.full = line_image("bar", bar_widest);
  if (!bar.full) return;
  bar.w = bar.full.GetWidth();
  bar.h = bar.full.GetHeight();
  bar.x = round(screen.x + (screen.w - bar.w) / 2);
  bar.y = round(screen.y + screen.h * bar_centre - bar.h / 2);
  place(bar.track, line_image("track", bar_widest), bar.x, bar.y, 2);
  bar.tip_image = line_image("tip", 1);
  bar.tip_size = bar.tip_image.GetWidth();
  bar.shown = -1;
  draw_bar();
}
arrange();
Plymouth.SetDisplayHotplugFunction(arrange);
"""


def write_theme(splash: Splash, folder: Path, upside_down: bool = False) -> None:
    """Fills folder, which becomes /usr/share/plymouth/themes/pi-image in the image.
    upside_down is for a screen that hangs upside down. Plymouth can only turn the picture itself when the
    kernel is told about it (00-system), and at 180 degrees that turns the text, kiosk and desktop twice."""
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    # Plymouth makes colours a tiny bit darker when it resizes a picture. The background
    # is transparent in the files, so that no faint box shows around them.
    background = splash.scene.background
    boxes = write_frames(splash, folder, upside_down)

    for height in LINE_SCREENS:
        if text := splash.text_image(height):
            save(text, folder / f"text-{height}.png", upside_down, transparency=background)
        if splash.progress:
            for name, image in zip(("track", "bar", "tip"), splash.bar_images(height)):
                save(image, folder / f"{name}-{height}.png", upside_down, **({} if name == "tip" else {"transparency": background}))

    scene = splash.scene
    numbers = {
        "fps": round(splash.fps, 2),
        "count": splash.frame_count,
        "memory": MEMORY,
        "memory_4k": MEMORY_4K,
        "upside_down": int(upside_down),
        "art_height": layout.ART_HEIGHT,
        "art_widest": layout.ART_WIDEST,
        "art_centre": layout.ART_CENTRE,
        "text_widest": layout.TEXT_WIDEST,
        "text_centre": layout.TEXT_CENTRE,
        "letters": layout.TEXT_HEIGHT,
        "bar_widest": layout.BAR_WIDEST,
        "bar_centre": layout.BAR_CENTRE,
    }
    for i, height in enumerate(LINE_SCREENS):
        numbers[f"lines[{i}]"] = height
    for i, (height, box) in enumerate(zip(ART_SCREENS, boxes)):
        left, top, right, bottom = box
        for name, value in {"screen": height, "size": art_size(height), "x": left, "y": top, "w": right - left, "h": bottom - top}.items():
            numbers[f"art[{i}].{name}"] = value
    # Plymouth rounds colours down, so aim for the middle of a step
    for name, colour in {"back": background, "ink": mix(background, WHITE if scene.dark else BLACK, 0.82)}.items():
        for part, value in zip("rgb", colour):
            numbers[f"{name}.{part}"] = round(min(1.0, (value + 0.5) / 255), 5)

    settings = "\n".join(f"{name} = {value};" for name, value in numbers.items())
    (folder / "pi-image.script").write_text(f"# Shows the boot animation. Made by the Pi image generator.\n\n{settings}\n{SCRIPT}", encoding="utf-8")
    (folder / "pi-image.plymouth").write_text(THEME)


def art_size(height: int) -> int:
    return round(height * layout.ART_HEIGHT)


def save(image: Image.Image, path: Path, upside_down: bool, **options) -> None:
    (image.transpose(Image.Transpose.ROTATE_180) if upside_down else image).save(path, **options)


def write_frames(splash: Splash, folder: Path, upside_down: bool) -> list[tuple[int, int, int, int]]:
    """Saves all frames, and returns which part of the picture they show."""
    background = splash.scene.background
    # Steps of 3 instead of 1 in every colour can't be seen, but make the files a third
    # smaller. The background must stay exact, or the edges of the picture would show.
    steps = [min(255, max(0, base + 3 * round((value - base) / 3))) for base in background for value in range(256)]
    sets, boxes = {}, []
    for height in ART_SCREENS:
        frames = [splash.frame(number, art_size(height)).point(steps) for number in range(splash.frame_count)]
        # Only the part that is ever used, which saves memory on the Pi
        empty = Image.new("RGB", frames[0].size, background)
        used = [box for frame in frames if (box := ImageChops.difference(frame, empty).getbbox())] or [(0, 0, 8, 8)]
        box = min(b[0] for b in used), min(b[1] for b in used), max(b[2] for b in used), max(b[3] for b in used)
        sets[height] = [frame.crop(box) for frame in frames]
        boxes.append(box)

    def save_all() -> int:
        paths = [folder / f"frame-{height}-{number}.png" for height, frames in sets.items() for number in range(len(frames))]
        for path, frame in zip(paths, (frame for frames in sets.values() for frame in frames)):
            save(frame, path, upside_down, transparency=0 if frame.mode == "P" else background)
        return sum(path.stat().st_size for path in paths)

    if save_all() > LARGEST:
        palette = shared_palette(sets[ART_SCREENS[-1]], background)
        for height, frames in sets.items():
            sets[height] = [frame.quantize(palette=palette, dither=Image.Dither.NONE) for frame in frames]
        save_all()
    return boxes


def shared_palette(frames: list[Image.Image], background: tuple[int, int, int]) -> Image.Image:
    """The best 256 colours for the whole animation. One palette for all frames, or colours would flicker."""
    width, height = frames[0].width // 2, frames[0].height // 2
    samples = Image.new("RGB", (width * 3, height * 3), background)
    for i in range(9):
        samples.paste(frames[i * len(frames) // 9].resize((width, height), Image.Resampling.NEAREST), (i % 3 * width, i // 3 * height))
    colours = samples.quantize(255, method=Image.Quantize.MAXCOVERAGE, kmeans=2).getpalette()[: 255 * 3]
    palette = Image.new("P", (1, 1))
    palette.putpalette([*background, *colours])
    return palette
