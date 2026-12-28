// One row for every option of the kernel: its name in words, the right control, and help that opens under it.

import { h, icon } from "./tools.js";

const WORDS = { n: "Off", m: "Module", y: "Built in" };
const MEANING = { n: "Not in your kernel", m: "Ready on the SD card, and loaded when it's needed", y: "Always loaded" };
const TRUTH = ["bool", "tristate"];

/** A value as people say it. */
export function inWords(item, value) {
  if (item.kind === "choice") return item.options?.find((option) => option.name === value)?.label ?? value ?? "Nothing";
  if (item.type === "bool") return value === "y" ? "On" : "Off";
  return WORDS[item.type === "tristate" ? value : ""] ?? (value || "Empty");
}

/** Text with names of options in it. The names become buttons that go there. */
export function withLinks(text, goTo) {
  return text.split(/\b([A-Z][A-Z0-9]*_[A-Z0-9_]+|[A-Z][A-Z0-9]{2,})\b/).map((part, i) => (i % 2 ? h("button", { type: "button", class: "name-link", onclick: () => goTo(part) }, part) : part));
}

/** The help was written for a terminal of 80 letters wide. Lists and examples keep their lines. */
function paragraphs(text) {
  return text.trim().split(/\n\s*\n/).map((part) => {
    const lines = part.split("\n"), loose = lines.every((line) => !/^(\s|[-*•]|\d+[.)] )/.test(line));
    const pieces = (loose ? lines.join(" ") : part).split(/(https?:\/\/[^\s<>")]+[^\s<>").,;:])/);
    return h("p", { class: loose ? null : "as-is" }, ...pieces.map((piece, i) => (i % 2 ? h("a", { href: piece, target: "_blank", rel: "noreferrer" }, piece) : piece)));
  });
}

let numbers = 0;

/** The title of an option is a button that opens its help. node goes at the end of the row. */
function helpFor(item, actions, label) {
  const place = h("div", { class: "explained", id: `explained-${++numbers}`, hidden: true });
  const title = h("button", { type: "button", class: "ask", "aria-expanded": "false", "aria-controls": place.id, onclick: async () => {
    const open = place.hidden;
    place.hidden = !open;
    title.setAttribute("aria-expanded", open);
    if (!open || place.childNodes.length) return;
    try {
      const help = await actions.help(item.name);
      place.replaceChildren(...[...(help.text.trim() ? paragraphs(help.text) : [h("p", {}, "Linux has no explanation for this one. Leave it as it is unless you know what it does.")]),
        /\b(say|choose|select|answer) ['"]?[YMN]\b/i.test(help.text) && h("p", { class: "help" }, item.type === "tristate" ? "Y means built in, M means module, N means off." : "Y means on, N means off."),
        help.needs && h("p", { class: "needs-all" }, h("strong", {}, "Needs "), ...withLinks(help.needs, actions.goTo))].filter(Boolean));
    } catch (error) { place.replaceChildren(h("p", {}, error.message)); }
  } }, label, icon("down"));
  return { title, place };
}

// ---- Controls. Each calls actions.set(name, value) ----

function truthControl(item, actions, labelled) {
  const { name, value } = item;
  if (item.type === "bool") {
    return h("input", { type: "checkbox", role: "switch", "data-focus": name, ...labelled, checked: value === "y", disabled: item.locked, onchange: ({ target }) => actions.set(item, target.checked ? "y" : "n") });
  }
  const group = `option-${++numbers}`;
  return h("div", { class: "segments", role: "radiogroup", ...labelled }, ...["n", "m", "y"].map((choice) => h("label", { title: MEANING[choice] },
    h("input", { type: "radio", name: group, value: choice, "data-focus": `${name}-${choice}`, checked: value === choice, disabled: value !== choice && (item.locked || !item.allowed.includes(choice)),
      onchange: () => actions.set(item, choice) }), h("span", {}, WORDS[choice]))));
}

function typedControl(item, actions, labelled) {
  const { value } = item;
  const input = h("input", { type: "text", "data-focus": item.name, ...labelled, value, disabled: item.locked, spellcheck: "false", autocomplete: "off", autocapitalize: "none", inputmode: item.type === "int" ? "numeric" : null,
    onchange: () => {
      if (input.value.trim() !== value) return actions.set(item, input.value.trim());
      input.closest(".row").classList.remove("wrong"); // Back to what it was
      input.closest(".row").querySelector(":scope > .problem").textContent = "";
    },
    onkeydown: ({ key }) => { if (key === "Escape") input.value = value; } });
  return h("div", { class: `typed ${item.type}` }, input, item.range && h("small", {}, `${item.range[0]} to ${item.range[1]}`));
}

function radioList(item, actions, labelled) {
  const group = `choice-${++numbers}`;
  return h("div", { class: "radios", role: "radiogroup", ...labelled }, ...item.options.map((option) => {
    const { title, place } = helpFor(option, actions, "Explain");
    title.setAttribute("aria-label", `Explain ${option.label}`);
    return h("div", {},
      h("label", {}, h("input", { type: "radio", name: group, "data-focus": option.name, checked: option.name === item.value, disabled: item.locked || !option.allowed.includes("y"), onchange: () => actions.set(option, "y", item) }),
        h("span", {}, option.label, " ", h("code", {}, option.name))), title, place);
  }));
}

// ---- Rows ----

function menuRow(item, about) {
  return h("a", { class: "row way", href: `#kernel/${item.id}` }, h("span", {}, h("strong", { class: "label" }, item.label), about && h("small", { class: "help" }, about)), icon("next"));
}

/** What is different from usual, and the way back. */
function difference(item, actions) {
  if (item.value === item.default || (item.kind !== "choice" && item.default == null)) return null;
  const usual = inWords(item, item.default), normally = `Normally ${TRUTH.includes(item.type) ? usual.toLowerCase() : usual}`;
  if (!item.chosen) return h("span", { class: "along" }, `${normally}. Changed because of something else`);
  return h("span", { class: "yours" }, h("strong", {}, "Changed by you. "), `${normally} `,
    h("button", { type: "button", class: "back", "aria-label": `Undo your change of ${item.label}`, onclick: () => actions.reset(item) }, "Undo"));
}

function optionRow(item, actions) {
  const id = `option-${item.id}-${++numbers}`, isChoice = item.kind === "choice";
  const { title, place } = isChoice ? { title: h("strong", { class: "label" }, item.label), place: null } : helpFor(item, actions, item.label);
  title.id = id;
  const labelled = { "aria-labelledby": id, "aria-describedby": `${id}-wrong` };
  const control = isChoice ? radioList(item, actions, labelled) : (TRUTH.includes(item.type) ? truthControl : typedControl)(item, actions, labelled);
  const inside = item.page && item.value !== "n" && h("a", { class: "inside", href: `#kernel/${item.id}` }, "Its options", icon("next"));
  const where = item.path && h("p", { class: "where" }, h("button", { type: "button", onclick: () => actions.goTo(item.name ?? item.value, item) }, item.path.slice(1).map((menu) => menu.title).join(" › ") || "All options"));
  return h("div", { class: `row option ${isChoice ? "several" : ""} ${item.chosen ? "chosen" : ""} ${item.locked ? "locked" : ""}` },
    h("div", { class: "about" }, where, title,
      h("p", { class: "facts" }, item.name && h("code", {}, `CONFIG_${item.name}`), difference(item, actions), inside),
      item.locked && h("p", { class: "needs" }, ...(item.needs ? [icon("lock"), "Needs ", ...withLinks(item.needs, actions.goTo)] : [icon("lock"), ...(item.by ? ["Stays on, because it's needed by ", ...withLinks(item.by, actions.goTo)] : ["Can't be changed in this kernel"])]))),
    h("div", { class: "control" }, control),
    h("p", { class: "problem", id: `${id}-wrong`, role: "alert" }), place);
}

function makeRow(item, actions, about) {
  let node;
  if (item.kind === "menu") node = menuRow(item, about);
  else if (item.kind === "text") node = h("p", { class: "row remark" }, item.label.replace(/^\*+\s*|\s*\*+$/g, ""));
  else node = optionRow(item, actions);
  node.style.setProperty("--depth", Math.min(item.depth ?? 0, 4));
  return node;
}

/** Shows items in list. Rows that stay the same aren't touched, so what you do there isn't disturbed. */
export function showRows(list, items, actions, about = () => "") {
  const old = list.rows ?? new Map(), rows = new Map();
  const focused = list.contains(document.activeElement) ? document.activeElement.dataset.focus : null;
  const wanted = new Set(items.map((item) => item.id));
  for (const [id, { node }] of old) if (!wanted.has(id)) node.remove(); // First, because a row that is moved loses the focus
  items.forEach((item, position) => {
    const text = JSON.stringify(item), before = old.get(item.id);
    let node = before?.node;
    if (before?.text !== text) {
      const open = node?.querySelector(":scope > .about .ask[aria-expanded=true]");
      node = makeRow(item, actions, about(item));
      if (open) node.querySelector(".ask").click();
      before?.node.replaceWith(node);
    }
    if (list.children[position] !== node) list.insertBefore(node, list.children[position] ?? null);
    rows.set(item.id, { node, text });
  });
  list.rows = rows;
  if (focused && !list.contains(document.activeElement)) list.querySelector(`[data-focus="${focused}"]`)?.focus({ preventScroll: true });
}

/** The row of an item, to explain what is wrong there. The control goes back to what the kernel really has. */
export function showWrong(list, item, message, actions) {
  const row = list.rows?.get(item.id);
  if (!row) return false;
  row.text = "";
  const input = row.node.querySelector(".typed input");
  row.node.classList.add("wrong");
  row.node.querySelector(":scope > .problem").textContent = message;
  if (input) input.setAttribute("aria-invalid", "true");
  else {
    const node = makeRow(item, actions);
    row.node.querySelector(".control").replaceWith(node.querySelector(".control"));
  }
  return true;
}
