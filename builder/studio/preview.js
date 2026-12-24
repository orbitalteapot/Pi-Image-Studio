// The monitor and the small moving pictures. Studio draws them from the same frames that go on the Pi.

import { $, debounce, remember, remembered } from "./tools.js";

const calm = matchMedia("(prefers-reduced-motion: reduce)");
let choice = remembered("moving"); // "yes", "no", or null: do what the computer is set to
let motionChanged = () => {};
export const isMoving = () => (choice ? choice === "yes" : !calm.matches);
export function setMoving(moving) {
  remember("moving", choice = moving ? "yes" : "no");
  motionChanged();
}
export function onMotionChange(action) {
  motionChanged = action;
  calm.addEventListener("change", action);
}

const SPLASH = ["SPLASH", "SPLASH_COLOR", "SPLASH_BACKGROUND", "SPLASH_TEXT", "SPLASH_PROGRESS"];
let version = 0;

/** Call this when the logo, animation or wallpaper has changed. */
export const picturesChanged = () => { version += 1; };

export function splashUrl(values, more) {
  const query = new URLSearchParams({ ...Object.fromEntries(SPLASH.map((name) => [name, values[name]])), v: version, ...more });
  if (!isMoving()) query.set("still", "1");
  return `api/preview.webp?${query}`;
}

/** Loads a picture completely before it replaces the old one, so nothing flickers. */
async function load(image, url, signal) {
  const response = await fetch(url, { signal });
  if (!response.ok) throw Object.assign(new Error((await response.json()).error), { status: response.status });
  const source = URL.createObjectURL(await response.blob());
  const ready = new Image();
  ready.src = source;
  await ready.decode();
  if (signal?.aborted) return URL.revokeObjectURL(source);
  const old = image.src;
  image.src = source;
  if (old.startsWith("blob:")) URL.revokeObjectURL(old);
}

// ---- The monitor ----

const BOOT_MESSAGES = `[    0.000000] Booting Linux on physical CPU 0x0
[    0.000000] Machine model: Raspberry Pi 5 Model B
[    0.482113] usbcore: registered new interface driver usb
[    1.027390] mmc0: new high speed SDXC card
[    1.311846] EXT4-fs (mmcblk0p2): mounted filesystem
[    1.902574] systemd[1]: Detected architecture arm64.
[    1.948120] systemd[1]: Hostname set to <{host}>.
[  OK  ] Started systemd-journald.service.
[  OK  ] Mounted boot-firmware.mount.
[  OK  ] Started NetworkManager.service.
[  OK  ] Started ssh.service.
[  OK  ] Reached target multi-user.target.

{host} login: _`;

let shown = "", request = new AbortController();
let wanted = "", standing = null;

/** A still picture is there almost at once. One at a time, so dragging a colour doesn't pile up work. */
function stand(url) {
  wanted = url;
  standing ??= (async () => {
    await null; // Otherwise "standing = null" can run before standing gets its value
    let done;
    while (done !== wanted) {
      done = wanted;
      if (done) await load($("picture"), done).then(() => problem("")).catch(report);
      else problem("");
    }
    standing = null;
  })();
}

/** The moving picture follows when the settings stop changing. */
const move = debounce(async (url, signal) => {
  await standing;
  if (!signal.aborted) await load($("picture"), url, signal).catch(report);
  if (!signal.aborted) $("screen").classList.remove("busy");
}, 250);

function report(error) {
  // Without a status there was no answer at all. The page says that itself
  if (error.status && error.status !== 503) problem(error.message);
}

function problem(message) {
  $("screen-problem").textContent = message;
  $("screen-problem").hidden = !message;
}

export function showMonitor(values, view) {
  const desktop = view === "desktop", animated = !["default", "text"].includes(values.SPLASH);
  $("desktop").hidden = !desktop;
  $("messages").classList.toggle("moving", isMoving());
  $("messages").hidden = desktop || values.SPLASH !== "text";
  $("standard").hidden = desktop ? values.WALLPAPER !== "default" : values.SPLASH !== "default";
  $("standard").textContent = desktop ? "The Raspberry Pi background" : "The standard Raspberry Pi start screen";
  $("messages").textContent = BOOT_MESSAGES.replaceAll("{host}", values.TARGET_HOSTNAME);
  $("picture").alt = desktop ? "Preview of the desktop" : animated ? "Preview of the boot animation" : "";
  if (desktop) showDesktop(values);
  else $("screen").style.backgroundColor = values.SPLASH === "text" ? "#000" : values.SPLASH_BACKGROUND;

  let url = "", first = "";
  if (!desktop && animated) {
    url = splashUrl(values, { width: 640 });
    first = splashUrl(values, { width: 640, still: 1 });
  } else if (desktop && ["match", "custom"].includes(values.WALLPAPER)) {
    first = `api/wallpaper.jpg?${new URLSearchParams({ SPLASH_COLOR: values.SPLASH_COLOR, SPLASH_BACKGROUND: values.SPLASH_BACKGROUND, own: values.WALLPAPER === "custom" ? 1 : 0, v: version })}`;
  }
  $("picture").hidden = !first;
  if (`${url} ${first}` === shown) return;
  shown = `${url} ${first}`;
  request.abort();
  request = new AbortController();
  stand(first);
  const moving = Boolean(url) && isMoving();
  $("screen").classList.toggle("busy", moving);
  if (moving) move(url, request.signal);
}

function showDesktop(values) {
  const desktop = $("desktop");
  desktop.dataset.style = values.DESKTOP_STYLE;
  desktop.classList.toggle("dark", values.DARK_MODE === "1");
  desktop.style.setProperty("--accent", values.DESKTOP_ACCENT === "1" ? values.SPLASH_COLOR : "");
  $("screen").style.backgroundColor = values.WALLPAPER === "plain" ? values.SPLASH_BACKGROUND : "#3d4a55";
}

// ---- Small pictures ----

// Drawn one at a time, only when they are on the screen and something changed
const small = new Set();
const watcher = new IntersectionObserver((entries) => {
  for (const entry of entries) entry.target.small.visible = entry.isIntersecting;
  draw();
}, { rootMargin: "120px" });

/** url(still) returns the address of the picture that should be shown now, or "" for none. */
export function smallPicture(url) {
  const image = document.createElement("img");
  image.alt = "";
  image.small = { image, url, visible: false, still: "", shown: "" };
  small.add(image.small);
  watcher.observe(image);
  return image;
}

let drawing = false;
export async function draw() {
  if (drawing) return;
  drawing = true;
  const missing = (kind) => {
    const next = [...small].find((item) => item.visible && item.url(kind === "still") !== item[kind]);
    return next && { next, kind, url: next.url(kind === "still") };
  };
  // First a still picture for all of them, which is quick, then the moving ones
  let found;
  while ((found = missing("still") ?? missing("shown"))) {
    const { next, kind, url } = found;
    try {
      if (url && url !== next.shown) await load(next.image, url);
      next[kind] = next.shown = url;
    } catch (error) {
      if (error.status) next[kind] = next.shown = url; // This one can't be drawn
      if (error.status === 503 || !error.status) await new Promise((resolve) => setTimeout(resolve, 1500));
    }
  }
  drawing = false;
}
