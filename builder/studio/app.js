// Puts the page together: the settings, what depends on them, saving and starting a build.

import * as build from "./build.js";
import * as field from "./fields.js";
import { draw, isMoving, onMotionChange, picturesChanged, setMoving, showMonitor, smallPicture, splashUrl } from "./preview.js";
import * as images from "./images.js";
import * as kernel from "./kernel.js";
import { kernelModelsField, kernelPanel, kernelVersionField, osVersionField } from "./kernel-settings.js";
import * as setups from "./setups.js";
import { $, api, debounce, download, h, markCurrent, remember, remembered, toast } from "./tools.js";

const SECTION_NOTES = { boot: "What the Pi shows while it starts. The preview shows what you get" };
// Instead of what is usually there, when the image is for other people
const SHARED_NOTES = {
  login: "Whoever uses the image chooses the password, in the file pi-setup.txt on the SD card",
  network: "Whoever uses the image fills in their own Wi-Fi, in the file pi-setup.txt on the SD card",
};
// On the page there is a list to choose from, which needs less explanation than config.env
const PAGE_HELP = {
  OS_VERSION: "The newest is best for almost everyone. An older one is for programs that don't work on it yet",
  KERNEL_VERSION: "Recommended is what Raspberry Pi uses now, also when there is a new one",
  KERNEL_MODELS: "Every model takes its own time to build",
  PUBKEY_SSH_FIRST_USER: "Optional. The whole line from a file like ~/.ssh/id_ed25519.pub. Do you have several? Put each one on its own line",
  EXTRA_PACKAGES: "Programs from Debian and Raspberry Pi. You can search on packages.debian.org. Studio looks if they exist before it builds",
  EXTRA_CONFIG: "Many HATs, cameras and screens need one. Their manual says which. One on each line",
};
const MORE_EXTRAS = {
  "customize/files": "is copied to the same place on the Pi",
  "customize/setup.sh": "has commands that run while the image is built",
  "customize/first-boot.sh": "has commands that run once on the Pi, the first time it has internet",
};
const lastBuild = () => ({ done: `Show your finished ${build.isOnlyKernel() ? "kernel" : "image"}`, failed: "Show why the build failed" })[data.build.state] ?? "";
const CARDS = [8, 16, 32, 64, 128];
// These mean nothing until the other one is filled in
const FOLLOWS = {
  WPA_HIDDEN: "WPA_ESSID", STATIC_GATEWAY: "STATIC_IP", STATIC_DNS: "STATIC_IP", STATIC_DEVICE: "STATIC_IP", HOTSPOT_PASSWORD: "HOTSPOT_NAME",
  KIOSK_ZOOM: "KIOSK_URL", KIOSK_CURSOR: "KIOSK_URL", KIOSK_DARK: "KIOSK_URL",
};
const isColour = (value) => /^#[0-9a-f]{6}$/i.test(value);
// What the server can draw
const DRAWABLE = { SPLASH_COLOR: isColour, SPLASH_BACKGROUND: isColour, SPLASH_TEXT: (value) => [...value].length <= 40 };

let data; // The answer of /api/start
let values = {}; // Name -> value. A saved password is null: the browser doesn't know it
let saved = ""; // The values as they are in config.env
let problems = {};
let present = {}; // Which pictures of your own there are
let lastPreset = null;
const drawn = {}; // The last colours and text that can be drawn, for while you are typing
const settings = new Map(); // Name -> {setting, group, row, control}
const touched = new Set(); // Problems are only shown for fields you have used
const refreshers = []; // Run after every change

// ---- Changing settings ----

function change(name, value) {
  const before = values[name];
  touched.add(name);
  apply({ [name]: value });
  if (name === "WPA_COUNTRY") matchRegion(before, value);
}

function applyWithUndo(changes, message, undo = () => {}) {
  const before = Object.fromEntries(Object.keys(changes).map((name) => [name, values[name]]));
  apply(changes);
  toast(message, "Undo", () => { undo(); apply(before); });
}

function apply(changes) {
  Object.assign(values, changes);
  if (values.IMAGE_TYPE === "lite") chooseView("boot");
  else if (["WALLPAPER", "DARK_MODE", "DESKTOP_ACCENT", "DESKTOP_STYLE"].some((name) => name in changes) && !("SPLASH" in changes)) chooseView("desktop");
  else if (["SPLASH", "SPLASH_TEXT", "SPLASH_PROGRESS"].some((name) => name in changes)) chooseView("boot");
  refresh();
}

const REGION = { TIMEZONE_DEFAULT: "time zone", LOCALE_DEFAULT: "language", KEYBOARD_KEYMAP: "keyboard" };
const listed = (names) => names.map((name) => REGION[name]).join(", ").replace(/, ([^,]*)$/, " and $1");
let matching = null; // The country before, until the rest matches the new one

/** Changes what belongs to the country before, but nothing that you chose yourself. */
async function matchRegion(before, country) {
  matching ??= before;
  try {
    const [old, now] = await Promise.all([api(`api/region?country=${matching}`).catch(() => ({})), api(`api/region?country=${country}`)]);
    if (values.WPA_COUNTRY !== country) return;
    const zoneOf = data.country_of_zone[values.TIMEZONE_DEFAULT]; // A country can have more than one zone
    const different = Object.keys(REGION).filter((name) => values[name] !== now[name] && (name !== "TIMEZONE_DEFAULT" || zoneOf !== country));
    const free = different.filter((name) => values[name] === old[name] || (name === "TIMEZONE_DEFAULT" && zoneOf === matching)), yours = different.filter((name) => !free.includes(name));
    const kept = yours.length ? `You chose the ${listed(yours)} yourself, so ${yours.length > 1 ? "they stay" : "it stays"}.` : "";
    if (free.length) applyWithUndo(Object.fromEntries(free.map((name) => [name, now[name]])), `The ${listed(free)} now ${free.length > 1 ? "match" : "matches"} the country. ${kept}`);
    else if (kept) toast(kept);
  } catch { /* The rest stays as it is */ }
  if (values.WPA_COUNTRY === country) matching = null;
}

// Without an animation or a desktop nothing has this background. A half-typed colour stays visible, because it's a problem
const hasBackground = () => values.IMAGE_TYPE !== "lite" || !isColour(values.SPLASH_BACKGROUND) || !["default", "text"].includes(values.SPLASH);
const isShared = () => values.SHARE_IMAGE === "1";
const isUsed = ({ name, needs, personal }) => !(personal && isShared()) && (!needs || needs[1].includes(values[needs[0]])) && (name !== "SPLASH_BACKGROUND" || hasBackground());
// A value that you did fill in stays visible, because it can have a problem
const isShown = (setting) => isUsed(setting) && (!(setting.name in FOLLOWS) || values[FOLLOWS[setting.name]] !== "" || values[setting.name] !== setting.default);
const isDirty = () => JSON.stringify(values) !== saved;
const canSave = () => isDirty() || data.new || data.notes.length > 0; // Saving also repairs a damaged file

function refresh() {
  for (const { setting, row, control } of settings.values()) {
    row.hidden = !isShown(setting);
    control.show(values[setting.name], values);
  }
  for (const name in DRAWABLE) if (DRAWABLE[name](values[name])) drawn[name] = values[name];
  for (const action of refreshers) action();
  showPreview();
  showDock();
  drawSoon();
  check();
}

const drawSoon = debounce(draw, 700);

let checking = new AbortController();
const check = debounce(async () => {
  checking.abort();
  checking = new AbortController();
  try {
    const answer = await api("api/check", { values }, { signal: checking.signal });
    problems = answer.problems;
    for (const [name, { row }] of settings) row.querySelector(".advice").textContent = answer.advice[name] ?? "";
    $("summary").replaceChildren(...answer.summary.flatMap(({ label, value }) => [h("dt", {}, label), h("dd", {}, value)]));
    const card = CARDS.find((gigabytes) => answer.megabytes + 4000 < gigabytes * 930); // Room for updates and files
    $("size").textContent = `About ${(answer.megabytes / 1000).toFixed(1)} GB. Use a card of ${card} GB or more`;
    showProblems();
    trouble("");
  } catch (error) {
    if (error.elsewhere) setups.problem(error);
    else if (error.name !== "AbortError") trouble(error.message);
  }
}, 200);

function trouble(message) {
  $("trouble").textContent = message;
  $("trouble").hidden = !message;
}

// ---- Problems ----

function showProblems() {
  for (const [name, { row }] of settings) {
    const message = touched.has(name) && problems[name] ? `${settings.get(name).setting.label} ${problems[name]}` : "";
    const line = row.querySelector(".problem");
    if (line.textContent !== message) line.textContent = message;
    row.classList.toggle("wrong", Boolean(message));
    row.querySelector("input, textarea")?.setAttribute("aria-invalid", Boolean(message));
  }
  const names = Object.keys(problems);
  $("problems").replaceChildren(...names.map((name) => h("button", { type: "button", onclick: () => jumpTo(name) },
    h("strong", {}, settings.get(name).setting.label), ` ${problems[name]}`)));
  if (!names.length) $("problems").hidePopover();
  for (const link of $("index").children) {
    const some = names.some((name) => settings.get(name).group.key === link.dataset.group);
    link.classList.toggle("unfinished", some);
    link.title = some ? "Something is left to do here" : "";
  }
  showDock();
}

function jumpTo(name) {
  touched.add(name);
  if (/^#(build|kernel|images)/.test(location.hash)) history.replaceState(null, "", "#settings");
  $("problems").hidePopover();
  showPage();
  showProblems();
  const { row } = settings.get(name);
  const folded = row.closest("details");
  if (folded) folded.open = true;
  // Pictures and apps can be taller than the window. Then go to the app that can't stay, or to the message
  const wrong = row.querySelector(".unavailable input:checked");
  (wrong ?? (row.offsetHeight > innerHeight / 2 ? row.querySelector(".problem") : row)).scrollIntoView({ block: "center" });
  const input = wrong ?? row.querySelector("input:checked:enabled") ?? row.querySelector("input:not([type=file]):enabled, textarea") ?? row;
  input.focus({ preventScroll: true });
  if (input.type === "text") input.select();
}

function showDock() {
  const total = Object.keys(problems).length, running = build.isRunning();
  $("problems-button").hidden = !total;
  $("problems-button").textContent = total === 1 ? "1 thing left to do" : `${total} things left to do`;
  $("ready").hidden = Boolean(total);
  $("ready").textContent = running ? "Building" : "Ready to build";
  $("last-build").textContent = lastBuild();
  $("last-build").hidden = running || !lastBuild();
  $("save").disabled = !canSave();
  $("save").textContent = canSave() ? "Save" : "Saved";
  const label = running ? `Show the build, ${build.progressText()}` : "Build image";
  if ($("go").textContent !== label) $("go").textContent = label;
}

/** only is "kernel" when the rest doesn't have to be ready. */
async function save(only) {
  try {
    const answer = await api("api/save", { values, version: data.version, only });
    data.new = false;
    data.version = answer.version;
    data.notes = [];
    $("notes").hidden = true;
    problems = {};
    for (const [name, { setting }] of settings) if (setting.kind === "secret") values[name] = answer.saved_secrets.includes(name) ? null : "";
    saved = JSON.stringify(values);
    refresh();
    return true;
  } catch (error) {
    if (!error.problems) return void setups.problem(error);
    showRefused(error);
  }
}

function showRefused(error) {
  problems = error.problems;
  for (const name in problems) touched.add(name);
  jumpTo(Object.keys(problems)[0]);
}

async function saveNow() {
  if (await save()) toast("Saved in config.env.");
}

async function buildImage(only) {
  if (build.isRunning()) return void (location.hash = "#build");
  if ($("go").disabled) return; // "Try again" also comes here, and can be pressed twice
  $("toast").classList.remove("shown"); // Undo is too late now
  $("go").disabled = true;
  try {
    if (await save(only)) {
      await build.start(only);
      openBuild();
    }
  } catch (error) {
    toast(error.message);
    if (error.status === 409) openBuild(); // Started in another tab
  }
  $("go").disabled = false;
}

function openBuild() {
  data.build.state = "running";
  build.follow();
  location.hash = "#build";
  showPage();
}

// ---- Presets ----

// A kiosk with your own web page is still a kiosk
const matches = (preset) => Object.entries(preset.values).every(([name, value]) => values[name] === value || (name === "KIOSK_URL" && value && values[name]));

function choosePreset(preset) {
  const changes = { ...preset.values };
  if (changes.KIOSK_URL && values.KIOSK_URL) delete changes.KIOSK_URL;
  // What the previous preset turned on goes back, unless you changed it yourself
  for (const [name, value] of Object.entries(lastPreset?.values ?? {})) {
    if (!(name in changes) && values[name] === value) changes[name] = settings.get(name).setting.default;
  }
  const previous = lastPreset;
  lastPreset = preset;
  applyWithUndo(changes, `You chose “${preset.label}”.${changes.KIOSK_URL ? " Now fill in your web page under Kiosk." : ""}`, () => { lastPreset = previous; });
}

function renderPresets() {
  for (const preset of data.presets) {
    const colours = { SPLASH_BACKGROUND: "#0a0c14", SPLASH_COLOR: "#00e5a0", SPLASH_TEXT: "", SPLASH_PROGRESS: "0", ...preset.values };
    // Only moves when you point at it, to keep the page calm
    const picture = smallPicture((still) => splashUrl(colours, still || !card.matches(":hover, :focus-visible") ? { width: 320, still: 1 } : { width: 320 }));
    const card = h("button", { type: "button", class: "preset", onclick: () => choosePreset(preset), onmouseenter: draw, onmouseleave: draw, onfocus: draw, onblur: draw },
      h("span", { class: "still" }, picture), h("strong", {}, preset.label), h("small", {}, preset.description));
    refreshers.push(() => card.setAttribute("aria-pressed", matches(preset)));
    $("presets").append(card);
  }
}

// ---- Sections ----

function splashField(setting, changed) {
  const inputs = [];
  const cards = setting.options.map(({ value, label, help }) => {
    const input = h("input", { type: "radio", name: setting.name, value, onchange: () => changed(setting.name, value) });
    inputs.push(input);
    let picture;
    if (value === "text") picture = h("pre", { "aria-hidden": "true" }, "[  OK  ] Started\n[  OK  ] Mounted\n[  OK  ] Reached\nlogin: _");
    else if (value === "default") picture = h("span", { class: "words standard", "aria-hidden": "true" }, "Standard");
    else picture = smallPicture((still) => (value === "custom" && !present.logo && !present.animation ? "" : splashUrl({ ...values, ...drawn, SPLASH: value, SPLASH_PROGRESS: "0" }, still ? { width: 320, still: 1 } : { width: 320 })));
    const frame = h("span", { class: "still" }, picture);
    if (value === "custom") {
      const words = h("span", { class: "words", "aria-hidden": "true" }, "Add a picture below");
      frame.append(words);
      refreshers.push(() => { words.hidden = present.logo || present.animation; picture.hidden = !words.hidden; });
    }
    return h("label", { class: "theme", title: help }, input, frame, h("span", {}, label));
  });
  const drops = [
    ownPicture("logo", "Your logo", "PNG, JPG, WebP or SVG. A see-through background looks best. Not shown in Berry, Teapot and Terminal", ".png,.jpg,.jpeg,.webp,.svg", () => chooseView("boot")),
    ownPicture("animation", "Your own animation", "GIF, WebP or animated PNG. Square ones look largest. Only the first 9 seconds are used", ".gif,.webp,.png,.apng", () => apply({ SPLASH: "custom" })),
  ];
  const zones = h("div", { class: "drops" }, ...drops);
  return {
    node: h("div", {}, h("div", { id: `field-${setting.name}`, class: "themes", role: "radiogroup", "aria-labelledby": `label-${setting.name}`, "aria-describedby": `help-${setting.name} problem-${setting.name}` }, ...cards), zones),
    show: (value) => {
      for (const input of inputs) input.checked = input.value === value;
      zones.hidden = ["default", "text"].includes(value);
    },
  };
}

/** SVG drawings become a PNG here, because the Pi needs pixels. */
async function toPng(file) {
  const image = new Image();
  image.src = URL.createObjectURL(new Blob([file], { type: "image/svg+xml" })); // Not every computer knows the type of an SVG file
  await image.decode().catch(() => { throw new Error("This drawing can't be read."); });
  const scale = 1000 / Math.max(image.naturalWidth || 1, image.naturalHeight || 1);
  const canvas = h("canvas", { width: Math.round((image.naturalWidth || 1) * scale), height: Math.round((image.naturalHeight || 1) * scale) });
  canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
}

function ownPicture(kind, label, help, accept, added = () => {}) {
  const update = (answer) => {
    present = answer.custom;
    picturesChanged();
  };
  const zone = field.dropZone({
    label, help, accept,
    upload: async (file) => {
      if (file.size > 25 * 1024 * 1024) throw new Error("This file is too large. The limit is 25 MB.");
      update(await api(`api/upload/${kind}`, /\.svg$/i.test(file.name) ? await toPng(file) : file));
      added();
      refresh();
    },
    remove: async () => {
      update(await api(`api/upload/${kind}`, undefined, { method: "DELETE" }));
      refresh();
    },
  });
  let before;
  refreshers.push(() => { if (before !== present[kind]) zone.show(before = present[kind]); else if (present[kind]) zone.show(true); });
  return zone.node;
}

function wallpaperField(setting, changed) {
  const options = setting.options.map((option) => (option.value === "custom" ? { ...option, help: "A photo or drawing that you add below" } : option));
  const choice = field.choiceField({ ...setting, options }, changed);
  const drop = ownPicture("wallpaper", "Your background", "JPG, PNG or WebP", ".jpg,.jpeg,.png,.webp", () => apply({ WALLPAPER: "custom" }));
  return { node: h("div", {}, choice.node, h("div", { class: "drops" }, drop)), show: choice.show };
}

/** The name of a country or language code, in a language. The browser knows them all. */
function nameOf(code, type, language = "en") {
  try {
    return new Intl.DisplayNames([language], { type, languageDisplay: "standard" }).of(code);
  } catch {
    return "";
  }
}

const NICKNAMES = { GB: "UK England Scotland Wales", US: "USA America", NL: "Holland" };

/** You can also search for Deutschland, or United Kingdom. */
function countryChoice({ code, name }) {
  const language = new Intl.Locale(`und-${code}`).maximize().language;
  return { value: code, label: name, words: `${nameOf(code, "region")} ${nameOf(code, "region", language)} ${NICKNAMES[code] ?? ""}` };
}

function languageChoice(locale) {
  const [name, variant] = locale.replace(".UTF-8", "").split("@"), code = name.replace("_", "-");
  return { value: locale, label: (nameOf(code, "language") || locale) + (variant ? `, ${variant}` : ""), words: nameOf(code, "language", code) };
}

const byLabel = (a, b) => a.label.localeCompare(b.label);

function makeControl(setting) {
  const byName = {
    SPLASH: () => splashField(setting, change),
    WALLPAPER: () => wallpaperField(setting, change),
    APPS: () => field.appsField(setting, change, data.apps),
    OS_VERSION: () => osVersionField(setting, change),
    PUBKEY_SSH_FIRST_USER: () => field.keysField(setting, change),
    KERNEL_VERSION: () => kernelVersionField(setting, change),
    KERNEL_MODELS: () => kernelModelsField(setting, change),
    WPA_COUNTRY: () => field.searchField(setting, change, data.countries.map(countryChoice).sort(byLabel)),
    TIMEZONE_DEFAULT: () => field.searchField(setting, change, data.time_zones.map((zone) => ({ value: zone, label: zone.replaceAll("_", " ") }))),
    LOCALE_DEFAULT: () => field.searchField(setting, change, data.locales.map(languageChoice).sort(byLabel)),
    KEYBOARD_KEYMAP: () => field.searchField(setting, change, data.keyboards.map(({ code, name }) => ({ value: code, label: name })).sort(byLabel)),
  };
  const byKind = {
    bool: () => field.switchField(setting, change),
    choice: () => field.choiceField(setting, change),
    colour: () => field.colourField(setting, change),
    words: () => field.boxField(setting, change),
    lines: () => field.boxField(setting, change),
    secret: () => field.secretField(setting, change, () => data.saved_secrets.includes(setting.name), setting.name !== "FIRST_USER_PASS"),
  };
  return (byName[setting.name] ?? byKind[setting.kind] ?? (() => field.textField(setting, change)))();
}

function renderSetting(setting, group) {
  const control = makeControl(setting);
  const searched = control.node.className === "search"; // Then "Two-letter code" and the like don't help
  const wide = setting.kind === "list" || ["cards", "themes"].includes(control.node.className) || ["SPLASH", "WALLPAPER", "PUBKEY_SSH_FIRST_USER"].includes(setting.name);
  const long = setting.kind === "choice" && setting.options.map((option) => option.label).join("").length > 26;
  const single = ["text", "words", "lines", "secret", "bool", "colour"].includes(setting.kind) && !control.node.hasAttribute("role");
  const row = h("div", { class: `row ${wide || long ? "wide" : ""} ${setting.kind === "bool" ? "on-off" : ""}`, id: `row-${setting.name}` },
    h("div", { class: "about" },
      setting.kind === "list" ? null : h(single ? "label" : "span", { class: "label", id: `label-${setting.name}`, for: single ? `field-${setting.name}` : null }, setting.label),
      h("p", { class: "help", id: `help-${setting.name}` }, searched || setting.kind === "list" ? "" : PAGE_HELP[setting.name] ?? setting.help)),
    h("div", { class: "control" }, control.node),
    h("p", { class: "problem", id: `problem-${setting.name}` }), h("p", { class: "advice", id: `advice-${setting.name}` }));
  if (setting.help.includes("<")) {
    refreshers.push(() => {
      row.querySelector(".help").textContent = setting.help.replace("<name>", values.TARGET_HOSTNAME || "<name>").replace("<username>", values.FIRST_USER_NAME || "<username>");
    });
  }
  settings.set(setting.name, { setting, group, row, control });
  return row;
}

let ownKernel; // The part of its section that isn't a setting

let current;
/** Marks where you are, and shows what belongs there in the preview. */
function showCurrent(group) {
  if (group === current) return;
  current = group;
  for (const link of $("index").children) {
    markCurrent(link, link.dataset.group === group);
    if (link.dataset.group === group) $("index").scrollTo({ left: link.offsetLeft - 60 });
  }
  if (group === "boot" || group === "look") {
    chooseView(group === "look" && values.IMAGE_TYPE !== "lite" ? "desktop" : "boot");
    showPreview();
  }
}

function renderSections() {
  const seen = new IntersectionObserver((entries) => {
    for (const { target, isIntersecting } of entries) target.seen = isIntersecting;
    showCurrent([...$("sections").children].find((section) => section.seen)?.dataset.group);
  }, { rootMargin: "-15% 0px -55% 0px" });

  for (const group of data.groups) {
    const usual = group.settings.filter((setting) => !setting.advanced), advanced = group.settings.filter((setting) => setting.advanced);
    const folded = h("details", { class: "more" }, h("summary", {}, usual.length ? "More options" : "Show these options", h("em")), h("div", { class: "rows" }, ...advanced.map((setting) => renderSetting(setting, group))));
    const rows = usual.length ? h("div", { class: group.key === "apps" ? "" : "rows" }, ...usual.map((setting) => renderSetting(setting, group))) : null;
    const section = h("section", { id: `section-${group.key}`, "data-group": group.key, tabindex: "-1", "aria-labelledby": `title-${group.key}` },
      h("h2", { id: `title-${group.key}` }, group.label), h("p", { class: "lead", id: `lead-${group.key}` }, SECTION_NOTES[group.key] ?? group.help),
      rows,
      group.key === "kernel" && (ownKernel = kernelPanel({ values: () => values, build: () => buildImage("kernel"), isBusy: build.isRunning })).node,
      group.key === "extras" && h("div", { class: "good-to-know" }, "Your own files and commands go in the project folder. All your setups use them:",
        h("ul", {}, ...Object.entries(MORE_EXTRAS).map(([name, text]) => h("li", {}, h("code", {}, name), ` ${text}`)))),
      advanced.length ? folded : null);
    if (group.key === "kernel") refreshers.push(ownKernel.show);
    if (group.key in SHARED_NOTES) refreshers.push(() => {
      $(`lead-${group.key}`).textContent = isShared() ? SHARED_NOTES[group.key] : group.help;
      rows.hidden = !usual.some(isShown);
    });
    refreshers.push(() => {
      folded.hidden = !advanced.some(isShown);
      const changed = advanced.filter((setting) => isShown(setting) && values[setting.name] !== setting.default).length;
      folded.querySelector("em").textContent = changed ? `${changed} in use` : "";
    });
    $("sections").append(section);
    $("index").append(h("a", { href: `#section-${group.key}`, "data-group": group.key, onclick: (event) => {
      event.preventDefault();
      section.scrollIntoView();
      section.focus({ preventScroll: true });
    } }, group.label));
    seen.observe(section);
  }
}

// ---- The preview ----

const view = () => document.querySelector("[name=view]:checked").value;

function chooseView(name) {
  $("views").hidden = values.IMAGE_TYPE === "lite";
  document.querySelector(`[name=view][value=${name}]`).checked = true;
}

function showPreview() {
  showMonitor({ ...values, ...drawn }, view());
  const inside = values.IMAGE_TYPE !== "lite";
  let text = values.AUTOLOGIN === "1" ? `Then ${values.FIRST_USER_NAME || "you"} is logged in automatically` : "Then you log in";
  if (build.kodiStarts(values)) text = "Then Kodi opens";
  if (inside && values.AUTOLOGIN === "1") text = "Then the desktop opens";
  if (values.KIOSK_URL) text = `Then ${values.KIOSK_URL.replace(/^https?:\/\//, "")} fills the screen`;
  $("next").textContent = view() === "desktop" ? "A sketch of the desktop with your choices" : text;
}

/** On a narrow screen the monitor stands above the boot screen settings, and the summary at the end. */
function placeBench(narrow) {
  if (narrow) $("section-boot").querySelector(".lead").after($("bench"));
  else $("settings").append($("bench"));
  (narrow ? $("sections") : $("next")).after($("summary"));
}

// ---- Settings in a file ----

function exportSettings() {
  const secret = (name) => settings.get(name).setting.kind === "secret";
  const content = Object.fromEntries(Object.entries(values).filter(([name]) => !secret(name)));
  download(`${values.TARGET_HOSTNAME || "pi"}-settings.json`, `${JSON.stringify(content, null, 2)}\n`, "application/json");
}

async function importSettings(file) {
  let content;
  try {
    content = JSON.parse(await file.text());
  } catch { /* Explained below */ }
  const known = Object.entries(content ?? {}).filter(([name, value]) => settings.has(name) && settings.get(name).setting.kind !== "secret" && typeof value === "string");
  if (!known.length) return toast("This isn't a settings file from Studio.");
  for (const [name] of known) touched.add(name);
  applyWithUndo(Object.fromEntries(known), "Settings loaded. Check your passwords, because they are never in the file.");
}

function showAppearance(name) {
  if (name === "auto") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.dataset.theme = name;
}

// ---- Pages ----

let onPage = null;
function showPage() {
  const before = onPage;
  onPage = /^#(build|kernel|images)(?=$|\/)/.exec(location.hash)?.[1] ?? "settings";
  if ((onPage === "build" && data.build.state === "idle") || (onPage === "kernel" && values.KERNEL !== "custom")) {
    history.replaceState(null, "", "#settings");
    onPage = "settings";
  }
  $("dock").hidden = onPage !== "settings";
  for (const name of ["settings", "build", "kernel", "images"]) $(name).hidden = name !== onPage;
  if (onPage === before) {
    if (onPage === "kernel") kernel.show(false);
    return;
  }
  if (before !== null || onPage !== "settings") scrollTo({ top: 0, behavior: "instant" });
  if (onPage === "build") build.shown();
  else if (onPage === "kernel") kernel.show(true);
  else if (onPage === "images") images.show();
  else if (!build.isRunning()) document.title = "Pi Image Studio";
  if (before === "kernel" && onPage === "settings") {
    $("section-kernel").scrollIntoView({ behavior: "instant" });
    $("section-kernel").focus({ preventScroll: true });
    ownKernel.again();
  }
}

async function open() {
  data = await api("api/start");
  values = { ...data.values };
  for (const { name, kind } of data.groups.flatMap((group) => group.settings)) if (kind === "secret") values[name] = data.saved_secrets.includes(name) ? null : "";
  saved = JSON.stringify(values);
  present = data.custom;

  renderPresets();
  renderSections();
  lastPreset = data.presets.find(matches);
  $("notes").textContent = `About your config.env: ${data.notes.join(" ")} Saving here writes a clean file.`;
  $("notes").hidden = !data.notes.length;

  if (data.new) {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    const guess = await api(`api/region?${new URLSearchParams({ time_zone: zone, country: new Intl.Locale(navigator.language).region ?? "" })}`).catch(() => null);
    if (guess) {
      Object.assign(values, guess);
      saved = JSON.stringify(values);
      const country = data.countries.find(({ code }) => code === guess.WPA_COUNTRY).name;
      $("lead-region").textContent = `Set for ${country}, because that's where your computer seems to be`;
    }
  }

  const narrow = matchMedia("(max-width: 1080px)");
  placeBench(narrow.matches);
  narrow.addEventListener("change", () => placeBench(narrow.matches));
  $("settings").hidden = $("dock").hidden = false;
  chooseView("boot");
  refresh();

  kernel.setUp({ values: () => values, problems: showRefused, elsewhere: setups.problem });
  setups.setUp(data, {
    unsaved: () => (isDirty() || data.new ? values : undefined),
    settled: () => { saved = JSON.stringify(values); },
    isBusy: build.isRunning,
    save: saveNow,
    nameThisPi: () => jumpTo("TARGET_HOSTNAME"),
  });
  images.setUp(data.groups, build.forget);
  build.setUp(data.apps, buildImage, (state) => { data.build.state = state; showDock(); ownKernel.show(); });
  // You may have closed the page during the build, and come back for the result
  if (["running", "done", "failed"].includes(data.build.state) && !location.hash) history.replaceState(null, "", "#build");
  if (data.build.state !== "idle") build.follow();
  showPage();
}

const appearance = remembered("appearance") ?? "auto";
showAppearance(appearance);
for (const input of document.querySelectorAll("[name=appearance]")) {
  input.checked = input.value === appearance;
  input.addEventListener("change", () => { remember("appearance", input.value); showAppearance(input.value); });
}
for (const input of document.querySelectorAll("[name=view]")) input.addEventListener("change", showPreview);
$("save").addEventListener("click", saveNow);
$("go").addEventListener("click", () => buildImage());
$("export").addEventListener("click", () => { $("menu").hidePopover(); exportSettings(); });
$("import").addEventListener("click", () => { $("menu").hidePopover(); $("import-file").click(); });
$("import-file").addEventListener("change", ({ target }) => { if (target.files[0]) importSettings(target.files[0]); target.value = ""; });
addEventListener("hashchange", () => { if (data) showPage(); });
addEventListener("beforeunload", (event) => { if (data && isDirty()) event.preventDefault(); });
// A file that misses the drop zone shouldn't replace the page
for (const type of ["dragover", "drop"]) addEventListener(type, (event) => event.preventDefault());
$("moving").checked = isMoving();
$("moving").addEventListener("change", ({ target }) => setMoving(target.checked));
onMotionChange(() => { $("moving").checked = isMoving(); if (data) refresh(); });

open().catch((error) => trouble(error.message));
