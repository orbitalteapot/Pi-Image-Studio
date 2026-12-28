// The section Kernel in the settings, and the lists that come from the internet: versions and models.

import { kernelState, look, noUndo, onKernel } from "./kernel.js";
import { api, h, toast } from "./tools.js";

const id = (setting) => `field-${setting.name}`;
const described = (setting) => ({ "aria-labelledby": `label-${setting.name}`, "aria-describedby": `help-${setting.name} problem-${setting.name}` });
const split = (text) => text.split(/[ ,]+/).filter(Boolean);

const PAUSE = 5000;

/** Another version of Raspberry Pi OS can have kernels for other models. */
export const modelsOf = (values) => ({ arch: values.ARCH, version: values.OS_VERSION, pigen: values.PIGEN_VERSION });

/** Asks Studio again when the question changes. use(answer) also gets {error} when there is no answer. Without
 *  internet it asks once more later: when you are back on this page, or change a setting. */
function live(path, use) {
  let asked = null, last, failed = false;
  function ask(query) {
    const question = `${path}?${new URLSearchParams(query)}`;
    if (question === asked) return;
    [asked, last, failed] = [question, query, false];
    api(question).catch(({ message }) => ({ error: message })).then((answer) => {
      if (asked !== question) return;
      use(answer);
      failed = Boolean(answer.error) || answer.fresh === false;
      if (failed) setTimeout(() => { if (failed && asked === question) asked = null; }, PAUSE); // Not for every letter that you type
    });
  }
  for (const event of ["online", "focus"]) {
    addEventListener(event, () => {
      if (!failed) return;
      asked = null;
      ask(last);
    });
  }
  return ask;
}

// ---- The version of Raspberry Pi OS ----

export function osVersionField(setting, change) {
  const node = h("div", { id: id(setting), class: "segments", role: "radiogroup", ...described(setting) });
  let known = {}, value = "", drawn = "";
  function draw() {
    const choices = [["newest", known.newest ? `Newest (${known.newest})` : "Newest"], ...(known.older ?? []).map((name) => [name, name])];
    if (value && !choices.some(([name]) => name === value)) choices.push([value, value]);
    if (drawn !== (drawn = JSON.stringify(choices))) {
      node.replaceChildren(...choices.map(([name, label]) => h("label", {}, h("input", { type: "radio", name: setting.name, value: name, onchange: () => change(setting.name, name) }), h("span", {}, label))));
    }
    for (const input of node.querySelectorAll("input")) input.checked = input.value === value;
  }
  const ask = live("api/os-versions", (answer) => { known = answer; draw(); });
  return { node, show: (now, values) => { value = now; draw(); ask({ arch: values.ARCH }); } };
}

// ---- The version of the kernel ----

const OTHER = "/other"; // No branch starts with a slash
const numberOf = (branch) => /^rpi-(\d+(?:\.\d+)*)\.y$/.exec(branch)?.[1] ?? branch;

function dayOf(tag) {
  const [, year, month, day] = /(\d{4})(\d\d)(\d\d)$/.exec(tag) ?? [];
  const date = new Date(`${year}-${month}-${day}T12:00:00Z`);
  return isNaN(date) ? tag : `${date.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" })} (${tag})`;
}

export function kernelVersionField(setting, change) {
  const list = h("select", { id: id(setting), "aria-describedby": `help-${setting.name} problem-${setting.name}`, onchange: () => {
    if (list.value !== OTHER) return void (typing = false, change(setting.name, list.value));
    typing = true;
    own.hidden = false;
    own.focus();
    change(setting.name, value === "recommended" ? known.recommended ?? value : value); // To start from
    own.select();
  } });
  const own = h("input", { type: "text", "aria-label": "Name of the branch, tag or commit", spellcheck: "false", autocomplete: "off", autocapitalize: "none", oninput: () => change(setting.name, own.value.trim()) });
  const note = h("p", { class: "help", role: "status" });
  let known = {}, value = "", typing = false;

  function draw() {
    const { recommended, branches = [], tags = [] } = known, choice = (name, label = name) => h("option", { value: name }, label);
    const group = (label, choices) => choices.length && h("optgroup", { label }, ...choices);
    const kind = (name) => branches.filter((branch) => branch.kind === name).map((branch) => choice(branch.name, numberOf(branch.name)));
    list.replaceChildren(...[
      choice("recommended", recommended ? `${numberOf(recommended)}, recommended` : "Recommended"),
      group("Newer, less tested", kind("newer")),
      group("Always this one, also when Raspberry Pi goes on to a new one", [...kind("recommended"), ...kind("older")]),
      group("As it was on one day", tags.map((tag) => choice(tag, dayOf(tag)))),
      choice(OTHER, "Another branch, tag or commit"),
    ].filter(Boolean));
    select();
  }
  function select() {
    typing ||= Boolean(known.branches || known.error) && ![...list.options].some((option) => option.value === value);
    if (!typing && ![...list.options].some((option) => option.value === value)) list.prepend(h("option", { value }, value)); // The list is still on its way
    list.value = typing ? OTHER : value;
    own.hidden = !typing;
    if (own.value.trim() !== value) own.value = value;
    note.textContent = known.error ?? (known.fresh === false ? "GitHub doesn't answer now. This list is from last time." : "");
  }
  const ask = live("api/kernel/versions", (answer) => {
    known = answer;
    if (document.activeElement !== own) typing = false; // Without the list, every version had to be typed
    draw();
  });
  draw();
  return {
    node: h("div", { class: "version" }, list, own, note),
    show: (now, values) => {
      if (now !== value && (now === "recommended" || document.activeElement !== own)) typing = false;
      value = now;
      select();
      if (values.KERNEL === "custom" && /^https:\/\/[^/]+\/.+/.test(values.KERNEL_SOURCE)) ask({ source: values.KERNEL_SOURCE });
    },
  };
}

// ---- The models ----

let models = [];

/** Every model is the same as no choice, so that a new one is built for too. */
export function kernelModelsField(setting, change) {
  const node = h("div", { id: id(setting), class: "checks", role: "group", tabindex: "-1", ...described(setting) });
  let value = "";
  const chosen = () => { const some = models.filter(({ key }) => split(value).includes(key)); return some.length ? some : models; };
  function draw() {
    for (const input of node.querySelectorAll("input")) input.checked = chosen().some(({ key }) => key === input.value);
  }
  const ask = live("api/kernel/models", (answer) => {
    models = answer.models ?? [];
    node.replaceChildren(...models.map(({ key, label }) => h("label", {}, h("input", { type: "checkbox", value: key, onchange: ({ target }) => {
      const keys = models.map((model) => model.key).filter((other) => (other === key ? target.checked : chosen().some((model) => model.key === other)));
      if (!keys.length) { target.checked = true; toast("Your kernel has to be for at least one model."); } else change(setting.name, keys.length === models.length ? "" : keys.join(" "));
    } }), h("span", {}, label))), answer.error ? h("p", { class: "help" }, answer.error) : "");
    // Another kind of image can have other models
    if (models.length && split(value).some((name) => !models.some(({ key }) => key === name))) change(setting.name, split(value).filter((name) => models.some(({ key }) => key === name)).join(" "));
    draw();
  });
  return { node, show: (now, values) => { value = now; draw(); if (values.KERNEL === "custom") ask(modelsOf(values)); } };
}

// ---- The rest of the section ----

/** page: values(), build() builds only the kernel, and isBusy() during a build. */
export function kernelPanel(page) {
  const switches = h("div", { class: "rows" }), open = h("a", { class: "button secondary", href: "#kernel" }), count = h("p", { class: "help" }), patches = h("p", { class: "help" });
  const only = h("button", { type: "button", class: "secondary", onclick: page.build }, "Build only the kernel");
  const node = h("div", { class: "own-kernel" },
    h("h3", {}, "Popular changes"), switches,
    h("h3", {}, "Everything else"),
    h("div", { class: "rows" },
      h("div", { class: "row on-off" }, h("div", {}, h("span", { class: "label" }, "All kernel options"), count), open),
      h("div", { class: "row wide" }, h("div", {}, h("span", { class: "label" }, "Your own patches"), patches)),
      h("div", { class: "row on-off" }, h("div", {}, h("span", { class: "label" }, "Only the kernel"), h("p", { class: "help" }, "For a Pi that already runs. You get packages to install on it, and no image")), only)),
    h("ul", { class: "good-to-know" },
      h("li", {}, h("strong", {}, "Time. "), "The first build of a kernel takes an hour or more for each kind of Pi. After that, a small change takes minutes."),
      h("li", {}, h("strong", {}, "Disk space. "), "Docker needs about 12 GB extra for it."),
      h("li", {}, h("strong", {}, "Updates. "), "The Pi's normal updates don't include your own kernel. For security fixes, build it again now and then and install the new package on the Pi.")));

  let quick = [], problem = "", wanted = false;
  function draw() {
    const { state, steps, patches: files, chosen } = kernelState(), values = page.values();
    const building = split(values.KERNEL_MODELS).length ? split(values.KERNEL_MODELS) : models.map(({ key }) => key);
    const shown = quick.filter((item) => !item.models || !building.length || item.models.some((key) => building.includes(key)));
    switches.hidden = !shown.length && !problem;
    if (problem) switches.replaceChildren(h("p", { class: "row help" }, problem));
    else {
      const old = new Map([...switches.children].map((row) => [row.dataset.key, row]));
      const rows = shown.map((item) => old.get(item.key) ?? quickRow(item));
      if (rows.length !== switches.children.length || rows.some((row, i) => switches.children[i] !== row)) switches.replaceChildren(...rows);
      shown.forEach((item, i) => { rows[i].querySelector("input").checked = item.on; });
    }
    count.textContent = state === "opening" ? `${steps.at(-1) ?? "Opening"}...` : `About 7,000, with a search and explanations. ${chosen ? `You changed ${chosen === 1 ? "1 option" : `${chosen} options`}` : "You haven't changed any"}`;
    open.textContent = state === "opening" ? "Show progress" : "Open";
    open.setAttribute("aria-label", state === "opening" ? "Show progress" : "Open all kernel options");
    patches.replaceChildren(...(files?.length ? [`Used in this order: ${files.join(", ")}`] : ["Do you have changes to the source code? Put the .patch files in the folder ", h("code", {}, "customize/kernel"), " of the project"]));
    only.disabled = page.isBusy();
  }
  function quickRow({ key, label, help }) {
    const input = h("input", { type: "checkbox", role: "switch", id: `quick-${key}`, "aria-describedby": `quick-help-${key}`, onchange: async () => {
      noUndo();
      try {
        ({ quick } = await api("api/kernel/quick", { key, on: input.checked }));
      } catch (error) {
        input.checked = !input.checked;
        return toast(error.message);
      }
      look();
    } });
    return h("div", { class: "row on-off", "data-key": key }, h("div", {}, h("label", { class: "label", for: input.id }, label), h("p", { class: "help", id: `quick-help-${key}` }, help.replace(/\.$/, ""))), input);
  }
  async function ask() {
    look();
    ({ quick = [], error: problem = "" } = await api("api/kernel/quick").catch(({ message }) => ({ error: message })));
    draw();
  }
  onKernel(draw);
  return {
    node,
    show: () => {
      const values = page.values(), now = values.KERNEL === "custom";
      node.hidden = !now;
      if (now && !wanted) ask();
      wanted = now;
      if (now) draw();
    },
    /** After the page with all options. */
    again: () => { if (wanted) ask(); },
  };
}
