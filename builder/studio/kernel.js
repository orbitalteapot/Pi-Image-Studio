// The page with all options of your own kernel: what "make menuconfig" shows in a terminal.
// Studio opens the menu in the background. What you change there is saved right away.

import { inWords, showRows, showWrong } from "./kernel-rows.js";
import { $, api, debounce, download, h, icon, markCurrent, toast } from "./tools.js";

// The titles are Linux's own, because instructions on the internet mention them. This is what's inside
const ABOUT = {
  "General setup": "Names, logs, and how programs and containers are kept apart",
  "Platform selection": "The kinds of ARM computers it works on",
  "System Type": "The kinds of ARM computers it works on",
  "Kernel Features": "Memory pages, processors, and how often the clock ticks",
  "Boot options": "What the kernel does first when it starts",
  "Power management options": "Sleeping, and turning off what isn't used",
  "CPU Power Management": "Processor speed and idle states",
  "General architecture-dependent options": "Settings that every kind of processor has",
  "Executable file formats": "Which kinds of programs can run",
  "Memory Management options": "Swap, compressed memory and large pages",
  "Device Drivers": "Everything you connect: USB, Wi-Fi, sound, screens, sensors",
  "File systems": "The ways to store files on a card, a disk or the network",
  "Security options": "Who may do what, and protection against attacks",
  "Library routines": "Small helpers for the rest of the kernel",
  "Kernel hacking": "Tools for finding problems in the kernel itself",
};
const FAILED = "The options couldn't be opened";

const page = $("kernel");
let app; // What app.js can do: values(), use(), problems(error)
let state = { state: "closed", steps: [], patches: [], chosen: 0 };
let shownAs = "", target = null, before = null; // What is on the page, an option to go to, and the page where you came from
let kernel = ""; // The key of the model that this page is about
let timer, asking = new AbortController(), queue = Promise.resolve();
const listeners = [], places = new Map(), helped = new Map();
let list, title, trail, lead, search, status, changes, bar, categories;

export const kernelState = () => state;
export const onKernel = (action) => listeners.push(action);
const isShown = () => !page.hidden;
const isOpen = () => state.state === "open";
const labelOf = (key) => state.info.models.find((model) => model.key === key)?.label ?? key;

// ---- What Studio knows ----

function learn(answer) {
  const was = state;
  state = answer;
  for (const action of listeners) action();
  clearTimeout(timer);
  if (state.state === "opening") timer = setTimeout(look, 700);
  if (state.info || state.state === "opening") kernel = state.info?.model ?? state.model;
  if (was.number !== state.number) { // Other options, and their menus have other numbers
    helped.clear();
    places.clear();
    before = null;
  }
  if (isShown()) render();
  else if (was.state === "opening" && isOpen()) toast("The options of your kernel are ready.", "Show", () => { location.hash = "#kernel"; });
  else if (was.state === "opening" && state.state === "failed") toast(`${FAILED}.`, "Show", () => { location.hash = "#kernel"; });
}

/** Asks how it's going. */
export async function look() {
  try {
    learn(await api("api/kernel/state"));
  } catch (error) {
    if (isShown() && !isOpen()) $("kernel-line").textContent = error.message;
    if (state.state === "opening") timer = setTimeout(look, 2000);
  }
}

async function openMenu(model = "") {
  kernel = model;
  try {
    learn(await api("api/kernel/open", { values: app.values(), model }));
  } catch (error) {
    if (error.problems) return app.problems(error);
    waiting(error.building ? "Your kernel is being built" : FAILED, error.message, error.building ? h("a", { class: "button primary", href: "#build" }, "Show the build") : again("Try again"));
    if (error.elsewhere) app.elsewhere(error);
  }
}

async function ask(what, query = {}, options) {
  const { number } = state;
  try {
    return await api(`api/kernel/${what}?${new URLSearchParams({ menu: number, ...query })}`, undefined, options);
  } catch (error) {
    if (number !== state.number) error.name = "AbortError"; // This page opened another menu meanwhile, so nobody waits for the answer
    throw error;
  }
}

/** Someone else closed this menu or opened another one. Not opened again by itself, or two tabs would fight over it.
 *  lost: what you did just now didn't arrive. */
function trouble(error, lost = false) {
  if (error.name === "AbortError") return;
  const saved = lost ? " Your last change isn't saved. Everything before it is." : " What you changed is saved.";
  if (error.closed || error.elsewhere) { // Another setup has other options
    state = { ...state, state: "closed" };
    waiting("These options aren't open any more", error.message + saved, again());
    if (error.elsewhere) app.elsewhere(error);
  } else if (isOpen()) {
    list.hidden = true;
    status.textContent = "";
    lead.replaceChildren(error.message, lost ? saved : "", " ", h("button", { type: "button", class: "back", onclick: startAgain }, "Open the options again"));
    lead.hidden = false;
  } else toast(error.message);
}

const again = (label = "Open them again") => h("button", { type: "button", class: "primary", onclick: () => openMenu(kernel) }, label);

async function startAgain() {
  await api("api/kernel/close", {}).catch(() => {});
  openMenu(kernel);
}

// ---- Before it is open ----

function waiting(heading, text, ...buttons) {
  shownAs = "waiting";
  page.className = "layout build";
  document.title = `${heading} · Pi Image Studio`;
  page.replaceChildren(h("div", { class: "building" }, title = h("h1", { tabindex: "-1" }, heading), h("p", { class: "lead" }, text),
    h("div", { class: "buttons" }, ...buttons.filter(Boolean), h("a", { class: `button ${buttons.some(Boolean) ? "secondary" : "primary"}`, href: "#settings" }, "Back to the settings"))));
}

function showOpening() {
  if (shownAs !== "opening") {
    waiting("Opening the options", "The first time, Studio downloads the source code of Linux. That takes a few minutes. Go on with your other settings meanwhile, and you get a message when it's ready.");
    shownAs = "opening";
    page.querySelector(".lead").after(h("ol", { class: "steps", id: "kernel-steps" }), h("p", { class: "last-line", id: "kernel-line" }));
    page.querySelector(".buttons").append(h("button", { type: "button", class: "quiet", onclick: async () => {
      location.hash = "#settings";
      await api("api/kernel/close", {}).then(learn).catch((error) => toast(error.message));
    } }, "Stop"));
    title.focus({ preventScroll: true });
  }
  $("kernel-steps").replaceChildren(...state.steps.map((step, i) => {
    const last = i === state.steps.length - 1, item = h("li", { class: last ? "current" : "done" }, step);
    markCurrent(item, last, "step");
    return item;
  }));
  $("kernel-line").textContent = state.line;
}

// ---- The options ----

const actions = {
  goTo,
  help: async (name) => {
    if (!helped.has(name)) helped.set(name, await ask("help", { name }));
    return helped.get(name);
  },
  /** choice is the row, when option is one of its radio buttons. */
  set: (option, value, choice) => change("set", { name: option.name, value }, choice ?? option),
  reset: (item) => change("reset", { name: item.kind === "choice" ? (item.options.find((option) => option.chosen) ?? { name: item.value }).name : item.name }, item),
};

/** One after the other, also when you are quick. */
function inTurn(action) {
  queue = queue.then(() => {
    noUndo();
    return action();
  });
  return queue;
}

/** Undo brings back everything from before a change, so not when there is a newer one. */
export const noUndo = () => $("toast").classList.remove("shown");

function change(what, body, item) {
  return inTurn(async () => {
    try {
      const { changed = [], before: undo } = await api(`api/kernel/${what}`, { menu: state.number, ...body });
      await refresh();
      const own = new Set([item?.name, ...(item?.options ?? []).map((option) => option.name)]), others = changed.filter((name) => !own.has(name));
      if (item && others.length) {
        const names = others.length > 3 ? `${others.slice(0, 2).join(", ")} and ${others.length - 2} more` : others.join(", ");
        toast(`${what === "reset" ? "Back to normal. Also changed" : "Also changed, because they belong together"}: ${names}.`, "Undo", () => restore(undo));
      }
    } catch (error) {
      if (error.status !== 422 || !item || !showWrong(list, item, error.message, actions)) trouble(error, true);
    }
  });
}

const restore = (text) => change("undo", { text });

/** For a change of many options. describe(answer) says what happened. */
const changeMany = (what, body, describe) => inTurn(async () => {
  try {
    const answer = await api(`api/kernel/${what}`, { menu: state.number, ...body });
    await refresh();
    toast(describe(answer), "Undo", () => restore(answer.before));
  } catch (error) {
    if (error.status === 422) toast(error.message);
    else trouble(error, true);
  }
});

const resetAll = () => changeMany("reset", {}, () => "All options are back to normal.");

/** After a change. Also asks for the list of changes and how many there are. */
async function refresh() {
  await Promise.all([showView(), showChanges()]);
  for (const action of listeners) action();
}

/** Shows an option on its own page, or as a search result when it can't be reached now. */
async function goTo(name, item) {
  try {
    item ??= (await ask("search", { text: name })).items.find((found) => found.name === name);
    if (!item) return toast(`${name} can't be chosen by hand in this kernel.`);
    target = item.name ?? name;
    leaving();
    const hash = item.locked ? `#kernel/search/${name}` : `#kernel/${item.path.at(-1)?.id ?? 0}`;
    if (location.hash === hash) await showView();
    else location.hash = hash;
  } catch (error) { trouble(error); }
}

/** The part of the address after #kernel: nothing, the number of a menu, search/<text> or changed */
function view() {
  const [, , name = "", text = ""] = /^#(kernel)(?:\/([^/]*))?(?:\/(.*))?$/.exec(location.hash) ?? [];
  let words = text;
  try { words = decodeURIComponent(text); } catch { /* Typed by hand */ }
  return { search: name === "search" ? words : "", changed: name === "changed", id: Number(name) || 0 };
}

function buildShell() {
  shownAs = `open ${state.number}`;
  const { info } = state;
  page.className = "layout kernel";
  list = h("div", { class: "rows", id: "options" });
  title = h("h1", { tabindex: "-1" });
  trail = h("nav", { class: "trail", "aria-label": "Where you are" });
  lead = h("div", { class: "lead" });
  status = h("p", { class: "hidden", role: "status" });
  changes = h("aside", { class: "changes", "aria-labelledby": "changes-title" });
  bar = h("footer", { class: "dock" });
  categories = h("nav", { class: "index", "aria-label": "Kernel options" });
  search = h("input", { type: "text", id: "kernel-search", role: "searchbox", "aria-label": "Search in all options", "aria-keyshortcuts": "/", placeholder: "Search in all options", autocomplete: "off", autocapitalize: "none", spellcheck: "false",
    oninput: find,
    onkeydown: (event) => {
      if (event.key === "Escape" && search.value) { search.value = ""; leaveSearch(); } else if (event.key === "Enter") find.now();
      else return;
      event.preventDefault();
    } });
  const file = h("input", { type: "file", hidden: true, onchange: () => { if (file.files[0]) load(file.files[0]); file.value = ""; } });
  const model = info.models.length > 1 && h("select", { "aria-label": "Show the options for", onchange: () => { noUndo(); openMenu(model.value); } }, ...info.models.map(({ key, label }) => h("option", { value: key, selected: key === info.model }, label)));
  const fileButton = h("button", { type: "button", class: "secondary", popovertarget: "kernel-menu" }, "File");
  const more = h("div", { class: "menu", id: "kernel-menu", popover: "", onbeforetoggle: () => {
    const { bottom, right } = fileButton.getBoundingClientRect();
    more.style.top = `${bottom + 6}px`;
    more.style.right = `${Math.max(12, document.documentElement.clientWidth - right)}px`;
  } },
    h("button", { type: "button", onclick: () => { more.hidePopover(); save(); } }, "Save all options to a file"),
    h("button", { type: "button", onclick: () => { more.hidePopover(); file.click(); } }, "Load options from a file"),
    h("p", {}, "The file is a normal .config, as other tools for building kernels use it."));
  page.replaceChildren(categories,
    h("main", {},
      h("div", { class: "tools" }, h("div", { class: "find" }, icon("search"), search, h("kbd", { "aria-hidden": "true" }, "/")), h("div", { class: "which" }, model, fileButton, more, file)),
      trail, title, lead, status, list),
    changes, bar);
}

const about = (item) => ABOUT[item.label];

function introduction() {
  const { info } = state;
  return [
    h("p", {}, "Everything you can change in Linux for the ", info.models.length > 1 ? labelOf(info.model) : "Pi", ". It starts with Raspberry Pi's own choices, so change only what you need. ",
      "Nothing happens until you build, and you can always go back."),
    h("dl", { class: "legend" }, ...[["Built in", "is always loaded."], ["Module", "waits on the SD card until it's needed. The usual choice for drivers."], ["Off", "leaves it out."]]
      .flatMap(([word, text]) => [h("dt", {}, word), h("dd", {}, text)])),
    h("p", { class: "facts" }, `Linux ${info.version} · ${info.name} · ${info.visible.toLocaleString("en")} options`),
  ];
}

/** Another kernel has other numbers for its menus, but the same titles. Finds the last menu of a path that is there. */
async function findMenu(titles, options) {
  let id = 0;
  for (const name of titles) {
    const next = (await ask("page", { id }, options)).items.find((item) => item.page && item.label === name);
    if (!next) break;
    ({ id } = next);
  }
  return id;
}

/** What the address asks for: a page, a search or what you changed. */
async function showView({ arrived = false } = {}) {
  asking.abort();
  asking = new AbortController();
  const { signal } = asking, { search: text, changed, id } = view(), was = history.state, { hash } = location;
  const left = () => signal.aborted || !isShown() || location.hash !== hash; // You can be on another page before the answer is here
  if (document.activeElement !== search) search.value = text;
  page.classList.toggle("only-changes", changed);
  try {
    if (id && was?.titles && was.number !== state.number) {
      const now = await findMenu(was.titles, { signal });
      if (left()) return;
      history.replaceState(null, "", now ? `#kernel/${now}` : "#kernel");
      return showView({ arrived });
    }
    const answer = text ? await ask("search", { text }, { signal }) : await ask("page", { id }, { signal });
    if (left()) return;
    if (id && !text) history.replaceState({ number: state.number, titles: [...answer.path.filter((menu) => menu.id && menu.id !== id).map((menu) => menu.title), answer.title] }, "", hash);
    const heading = text ? "Search" : id ? answer.title : "Kernel options";
    title.textContent = heading;
    title.hidden = Boolean(text);
    lead.replaceChildren(...(!text && !id ? introduction() : []));
    lead.hidden = Boolean(text || id);
    const count = answer.more ? "The first 100 options with these words. Type more to find less" : `${answer.items.length || "No"} ${answer.items.length === 1 ? "option" : "options"} found${answer.items.length ? "" : ". Try a shorter word"}`;
    trail.replaceChildren(...(text ? [h("span", {}, count)] : crumbs(id ? answer.path : null)));
    if (arrived || text) status.textContent = text ? count : "";
    list.hidden = !answer.items.length && Boolean(text);
    showRows(list, answer.items.length || text ? answer.items : [{ id: -1, kind: "text", label: "There is nothing to choose here now" }], actions, about);
    showCategories(id ? answer.path.find((menu) => menu.id)?.id ?? id : 0, answer, Boolean(text));
    document.title = `${text || heading} · ${id ? "Kernel options · " : ""}Pi Image Studio`;
    if (arrived) arrive(hash, answer, text);
    if (target) point();
  } catch (error) {
    if (left()) return;
    if (error.status !== 422 || !id || text) return trouble(error);
    history.replaceState(null, "", "#kernel"); // An old address: the menus of another version have other numbers
    toast(error.message);
    await showView({ arrived });
  }
}

/** path is null on the first page. */
function crumbs(path) {
  const menus = (path ?? []).filter(({ id }) => id && id !== view().id).map(({ id, title: name }) => [`#kernel/${id}`, name]);
  return [h("ol", {}, ...[["#settings", "Settings"], ...(path ? [["#kernel", "Kernel options"]] : []), ...menus].map(([href, name]) => h("li", {}, h("a", { href }, name))))];
}

let top = null; // The first page, for the list on the left
async function showCategories(current, answer, searching) {
  if (!view().id && !searching) top = { number: state.number, items: answer.items };
  if (top?.number !== state.number) top = { number: state.number, items: (await ask("page", { id: 0 }).catch(() => ({ items: [] }))).items };
  const links = top.items.filter((item) => item.page || item.kind === "menu");
  if (categories.childNodes.length !== links.length) categories.replaceChildren(...links.map((item) => h("a", { href: `#kernel/${item.id}` }, item.label.replace(/\s*\(.*\)/, ""))));
  links.forEach((item, i) => markCurrent(categories.children[i], !searching && item.id === current));
}

/** Back to a menu puts you where you left it. A new one starts at the top. */
function arrive(hash, { path = [] }, searching) {
  const came = before;
  before = { hash, path: path.map(({ id }) => (id ? `#kernel/${id}` : "#kernel")) };
  if (searching || target) return;
  const up = came && (came.hash === hash || came.path.includes(hash) || (hash === "#kernel" && came.hash !== hash));
  scrollTo({ top: up ? places.get(hash) ?? 0 : 0, behavior: "instant" });
  if (came?.hash !== hash) (up && [...list.querySelectorAll("a")].find((link) => link.hash === came.hash || came.path.includes(link.hash)) || title).focus({ preventScroll: true });
}

function point() {
  const found = [...list.querySelectorAll("[data-focus]")].find(({ dataset }) => dataset.focus === target || dataset.focus.startsWith(`${target}-`));
  target = null;
  const row = found?.closest(".row");
  if (!row) return;
  row.scrollIntoView({ block: "center", behavior: "instant" });
  row.classList.add("found");
  setTimeout(() => row.classList.remove("found"), 2500);
  (row.querySelector(".ask") ?? found).focus({ preventScroll: true });
}

const find = debounce(() => {
  const text = search.value.trim();
  if (!isOpen() || text === view().search) return;
  if (!text) return leaveSearch();
  const hash = `#kernel/search/${encodeURIComponent(text)}`;
  if (view().search) history.replaceState(null, "", hash); // One step back leaves the search
  else { leaving(); history.pushState(null, "", hash); }
  showView();
}, 180);
find.now = () => find();

/** Before another page comes. */
function leaving() {
  if (isOpen() && !view().search) places.set(location.hash, scrollY);
}

function leaveSearch() {
  if (view().search) location.hash = before?.hash?.startsWith("#kernel/search") ? "#kernel" : before?.hash ?? "#kernel";
}

// ---- What you changed ----

let changedItems = [], missing = []; // missing are names that this version doesn't have

async function showChanges() {
  try {
    ({ items: changedItems, missing = [] } = await ask("chosen"));
  } catch (error) { return trouble(error); }
  const total = state.chosen = changedItems.length + missing.length;
  changes.replaceChildren(h("h2", { id: "changes-title" }, "Changed by you"),
    total ? h("ul", {}, ...changedItems.map((item) => h("li", {},
      h("button", { type: "button", class: "name", onclick: () => goTo(item.name ?? item.value, item) }, h("strong", {}, item.label),
        h("small", {}, item.locked ? `Not used now${item.needs ? `: needs ${item.needs}` : ""}` : `${inWords(item, item.default)} → ${inWords(item, item.value)}`)),
      h("button", { type: "button", class: "back", "aria-label": `Undo your change of ${item.label}`, onclick: () => actions.reset(item) }, "Undo"))),
      ...missing.map((name) => h("li", {}, h("span", { class: "name" }, h("code", {}, name), h("small", {}, "Not in this version. Other versions still get it")),
        h("button", { type: "button", class: "back", "aria-label": `Forget ${name}`, onclick: () => change("reset", { name }) }, "Forget"))))
      : h("p", { class: "help" }, "Nothing yet. What you change is listed here, and you can undo it one by one."));
  const { changed } = view();
  bar.replaceChildren(h("div", { class: "status" }, h("strong", {}, total ? `${total} ${total === 1 ? "option" : "options"} changed` : "Nothing changed yet"),
    total > 0 && h("a", { class: "show-changes", href: changed ? "#kernel" : "#kernel/changed" }, changed ? "Show all options" : "Show them"), h("span", { class: "aside" }, "Saved as you go")),
  h("button", { type: "button", class: "secondary", disabled: !total, onclick: resetAll }, "Reset all"),
  h("a", { class: "button primary", href: "#settings" }, "Done"));
}

async function save() {
  try {
    download(`linux-${state.info.version}-${state.info.model}.config`, (await ask("export")).text, "text/plain");
  } catch (error) { trouble(error); }
}

async function load(file) {
  if (file.size > 2 * 1024 * 1024) return toast("This file is too large to be a kernel's .config.");
  const text = await file.text();
  if (!/^(# )?CONFIG_\w+/m.test(text)) return toast("This isn't a kernel's .config: it has no lines that start with CONFIG_.");
  const about = (names, words) => (names.length ? ` ${names.length} ${words}${names.length < 4 ? `: ${names.join(", ")}` : ""}.` : "");
  changeMany("load", { text }, ({ chosen, unknown = [], left_out = [] }) =>
    `Loaded. ${chosen || "No"} ${chosen === 1 ? "option differs" : "options differ"} from normal.${about(unknown, "in the file don't exist in this kernel")}${about(left_out, "can't be used here")}`);
}

// ---- The page ----

function render() {
  if (isOpen()) {
    if (shownAs === `open ${state.number}`) return;
    top = null;
    buildShell();
    showView({ arrived: true });
    showChanges();
  } else if (state.state === "opening") showOpening();
  else if (state.state === "failed") waiting(FAILED, state.message, again("Try again"));
  else if (shownAs === "opening") waiting("The options were closed", "That happens when Studio starts again, and when you start a build or open another setup in another tab.", again());
  else if (!shownAs) waiting("Opening the options", "One moment please.");
}

/** Called when the address changes to something with #kernel. entered: from another page. */
export async function show(entered) {
  if (entered) {
    [before, shownAs] = [null, ""];
    if (!isOpen()) render();
    await openMenu(); // Does nothing when it's still the right one
  } else if (isOpen() && shownAs.startsWith("open")) {
    const { changed } = view();
    showView({ arrived: true });
    const link = bar.querySelector(".show-changes");
    if (link) [link.textContent, link.href] = changed ? ["Show all options", "#kernel"] : ["Show them", "#kernel/changed"];
  }
}

export function setUp(functions) {
  app = functions;
  page.addEventListener("click", ({ target: element }) => { if (element.closest("a[href^='#kernel']")) leaving(); }, true);
  addEventListener("keydown", (event) => {
    if (!isShown() || !isOpen() || event.ctrlKey || event.metaKey || event.altKey) return;
    const { target: element, key } = event;
    if (key === "/" && !element.matches("input[type=text], textarea")) search.focus(), search.select();
    else if (["ArrowDown", "ArrowUp"].includes(key) && element.matches(".ask, .way, #kernel-search")) {
      const stops = [search, ...list.querySelectorAll(":scope > .way, :scope > .option > .about > .ask, .radios .ask")];
      stops[stops.indexOf(element) + (key === "ArrowDown" ? 1 : -1)]?.focus();
    } else return;
    event.preventDefault();
  });
  // Another tab may have changed something
  addEventListener("visibilitychange", () => { if (!document.hidden && isShown() && isOpen()) queue = queue.then(refresh); });
}
