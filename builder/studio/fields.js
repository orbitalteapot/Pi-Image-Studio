// The controls. Every function returns {node, show}: show(value) makes it display a value.
// Controls report changes with change(name, value) and never keep a value of their own.

import { h, icon } from "./tools.js";

const COLOURS = {
  SPLASH_COLOR: { "#00e5a0": "Mint", "#4ade80": "Green", "#18bcf2": "Sky", "#3ba7ff": "Blue", "#8b7bff": "Violet", "#ff2e88": "Pink", "#e0245e": "Raspberry", "#ff8a3d": "Orange", "#ffcd00": "Yellow", "#ffffff": "White" },
  SPLASH_BACKGROUND: { "#0a0c14": "Night", "#000000": "Black", "#1b1f24": "Graphite", "#0b1f3a": "Navy", "#0d2a1f": "Forest", "#2a0f1c": "Wine", "#f4f1ea": "Paper", "#ffffff": "White" },
};
const ENDINGS = { TARGET_HOSTNAME: ".local", BLANK_MINUTES: "minutes" };
const NUMBERS = new Set(["BLANK_MINUTES", "FAN_PIN", "COMPRESSION_LEVEL"]);

const id = (setting) => `field-${setting.name}`;
const described = (setting) => `help-${setting.name} problem-${setting.name} advice-${setting.name}`;

export function textField(setting, change) {
  const input = h("input", {
    id: id(setting), type: "text", placeholder: setting.placeholder, "aria-describedby": described(setting),
    autocomplete: "off", autocapitalize: "none", spellcheck: "false", inputmode: NUMBERS.has(setting.name) ? "numeric" : null,
    oninput: () => change(setting.name, input.value),
  });
  const ending = ENDINGS[setting.name];
  return {
    node: ending ? h("div", { class: "with-ending" }, input, h("span", {}, ending)) : input,
    show: (value) => { if (input.value !== value) input.value = value; },
  };
}

/** Public keys, each on its own line here. In config.env there is a comma between them. */
export function keysField(setting, change) {
  const area = h("textarea", {
    id: id(setting), class: "keys", rows: "3", placeholder: setting.placeholder, "aria-describedby": described(setting), autocomplete: "off", autocapitalize: "none", spellcheck: "false",
    oninput: () => change(setting.name, joined()),
  });
  const joined = () => area.value.split("\n").map((line) => line.trim()).filter(Boolean).join(", ");
  return {
    node: area,
    show: (value) => { if (joined() !== value) area.value = value.replace(/[\s,;]+(?=(?:ssh|ecdsa|sk)-[a-z0-9@.-]+\s+(?:AAAA|[A-Za-z0-9+/]{16}))/g, "\n"); },
  };
}

/** A box for more than one word or line. config.env has it on one line: with spaces, or with ; between the lines. */
export function boxField(setting, change) {
  const lines = setting.kind === "lines";
  const separate = (value) => value.split(lines ? /\s*[\n;]\s*/ : /[\s,]+/).filter(Boolean);
  const read = () => separate(input.value.trim()).join(lines ? "; " : " ");
  const input = h("textarea", {
    id: id(setting), class: lines ? "code" : null, rows: lines ? 4 : 2, placeholder: separate(setting.placeholder).join(lines ? "\n" : " "),
    "aria-describedby": described(setting), autocomplete: "off", autocapitalize: "none", spellcheck: "false", oninput: () => change(setting.name, read()),
  });
  // Not while you type an empty line, which means nothing yet
  return { node: input, show: (value) => { if (read() !== value) input.value = lines ? separate(value).join("\n") : value; } };
}

/** null means: keep the saved password, which the browser never gets to see. */
export function secretField(setting, change, isSaved, canRemove) {
  const input = h("input", {
    id: id(setting), type: "password", "aria-describedby": described(setting), autocomplete: "new-password", spellcheck: "false",
    oninput: () => change(setting.name, input.value || (isSaved() ? null : "")),
  });
  const reveal = h("button", { type: "button", "aria-pressed": "false", "aria-label": `Show ${setting.label}`, onclick: () => {
    const shown = input.type === "password";
    input.type = shown ? "text" : "password";
    reveal.textContent = shown ? "Hide" : "Show";
    reveal.setAttribute("aria-pressed", shown);
  } }, "Show");
  const remove = h("button", { type: "button", "aria-label": `Remove the saved ${setting.label}`, onclick: () => { change(setting.name, ""); input.focus(); } }, "Remove");
  return {
    node: h("div", { class: "with-buttons" }, input, reveal, remove),
    show: (value) => {
      if (input.value !== (value ?? "")) input.value = value ?? "";
      input.placeholder = value === null ? "Saved. Type to change it" : setting.placeholder;
      reveal.hidden = !value;
      remove.hidden = value !== null || !canRemove;
    },
  };
}

export function switchField(setting, change) {
  const input = h("input", {
    id: id(setting), type: "checkbox", role: "switch", "aria-describedby": described(setting),
    onchange: () => change(setting.name, input.checked ? "1" : "0"),
  });
  return { node: input, show: (value) => { input.checked = value === "1"; } };
}

/** A few short choices next to each other, or cards when they have an explanation. */
export function choiceField(setting, change) {
  const cards = setting.options.some((option) => option.help);
  const inputs = setting.options.map((option) => h("input", { type: "radio", name: setting.name, value: option.value, onchange: () => change(setting.name, option.value) }));
  return {
    node: h("div", { id: id(setting), class: cards ? "cards" : "segments", role: "radiogroup", "aria-labelledby": `label-${setting.name}`, "aria-describedby": described(setting) },
      ...setting.options.map((option, i) => h("label", {}, inputs[i],
        cards ? h("span", {}, h("strong", {}, option.label), h("small", {}, option.help)) : h("span", {}, option.label)))),
    show: (value) => inputs.forEach((input) => { input.checked = input.value === value; }),
  };
}

export function colourField(setting, change) {
  const swatches = Object.entries(COLOURS[setting.name] ?? {}).map(([value, name]) => {
    const swatch = h("button", { type: "button", class: "swatch", title: name, "aria-label": name, onclick: () => change(setting.name, value) });
    swatch.style.setProperty("--swatch", value);
    swatch.value = value;
    return swatch;
  });
  const picker = h("input", { type: "color", "aria-label": `Pick any ${setting.label.toLowerCase()}`, oninput: () => change(setting.name, picker.value) });
  const code = h("input", {
    id: id(setting), type: "text", class: "code", maxlength: "7", spellcheck: "false", autocomplete: "off", "aria-describedby": described(setting),
    oninput: () => change(setting.name, code.value && !code.value.startsWith("#") ? `#${code.value}` : code.value),
  });
  return {
    node: h("div", { class: "colours" }, h("div", { class: "swatches", role: "group", "aria-labelledby": `label-${setting.name}` }, ...swatches), h("div", { class: "own-colour" }, picker, code)),
    show: (value) => {
      if (code.value !== value) code.value = value;
      if (/^#[0-9a-f]{6}$/i.test(value)) picker.value = value;
      for (const swatch of swatches) swatch.setAttribute("aria-pressed", swatch.value === value.toLowerCase());
    },
  };
}

const plain = (text) => text.toLowerCase().replaceAll("ø", "o").replaceAll("ł", "l").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replaceAll("_", " ");

/** A text field that searches in a long list. choices: [{value, label, words}]. words are other names for it. */
export function searchField(setting, change, choices) {
  const byValue = new Map(choices.map((choice) => [choice.value, choice]));
  const list = h("ul", { id: `list-${setting.name}`, role: "listbox", "aria-labelledby": `label-${setting.name}`, hidden: true });
  let chosen = "", found = [], active = -1;

  const input = h("input", {
    id: id(setting), type: "text", role: "combobox", autocomplete: "off", spellcheck: "false",
    "aria-expanded": "false", "aria-autocomplete": "list", "aria-controls": list.id, "aria-describedby": described(setting),
    onfocus: () => input.select(),
    onclick: () => open(""),
    oninput: () => open(input.value),
    onblur: close,
    onkeydown: (event) => {
      const steps = { ArrowDown: 1, ArrowUp: -1, PageDown: 8, PageUp: -8 };
      if (event.key in steps) {
        if (list.hidden) open("");
        else activate(Math.max(0, Math.min(found.length - 1, active + steps[event.key])));
      } else if (event.key === "Enter" && !list.hidden && found[active]) choose(found[active]);
      else if (event.key === "Escape" && !list.hidden) close();
      else return;
      event.preventDefault();
    },
  });

  function open(search) {
    const words = plain(search).split(/\s+/).filter(Boolean);
    found = choices.filter((choice) => words.every((word) => plain(`${choice.label} ${choice.value} ${choice.words ?? ""}`).includes(word)));
    // What you type is most likely the code or a whole word, or else the start of the name
    const rank = (choice) => (plain(`${choice.value} ${choice.words ?? ""}`).split(" ").includes(plain(search)) ? 0 : plain(choice.label).startsWith(plain(search)) ? 1 : 2);
    if (words.length) found.sort((a, b) => rank(a) - rank(b));
    list.replaceChildren(...found.map((choice, i) => h("li", {
      id: `${list.id}-${i}`, role: "option", "aria-selected": choice.value === chosen,
      onmousedown: (event) => { event.preventDefault(); choose(choice); },
    }, choice.label, choice.value !== choice.label && h("code", {}, choice.value))));
    if (!found.length) list.append(h("li", { class: "nothing" }, "Nothing found"));
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    activate(words.length ? 0 : Math.max(0, found.findIndex((choice) => choice.value === chosen)));
  }
  function activate(number) {
    list.children[active]?.classList.remove("active");
    active = number;
    const item = found.length ? list.children[active] : null;
    item?.classList.add("active");
    if (item) list.scrollTop = item.offsetTop - list.clientHeight / 2;
    input.setAttribute("aria-activedescendant", item?.id ?? "");
  }
  function choose(choice) {
    chosen = choice.value;
    close();
    change(setting.name, choice.value);
  }
  function close() {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.setAttribute("aria-activedescendant", "");
    input.value = byValue.get(chosen)?.label ?? chosen;
  }
  return { node: h("div", { class: "search" }, input, list), show: (value) => { if (value !== chosen) { chosen = value; close(); } } };
}

export function appsField(setting, change, apps) {
  let chosen = [];
  const cards = new Map(apps.map((app) => {
    const box = h("input", { type: "checkbox", onchange: () => change(setting.name, (box.checked ? [...chosen, app.key] : chosen.filter((key) => key !== app.key)).join(" ")) });
    const about = h("small");
    const size = app.container ? "Downloads later" : app.megabytes >= 1000 ? `${(app.megabytes / 1000).toFixed(1)} GB` : `${app.megabytes} MB`;
    return [app.key, { app, box, about, node: h("label", { class: "app" }, box, h("span", {}, h("strong", {}, app.label), about, h("em", {}, size))) }];
  }));
  const groups = Map.groupBy ? Map.groupBy(apps, (app) => app.group) : apps.reduce((all, app) => all.set(app.group, [...(all.get(app.group) ?? []), app]), new Map());
  return {
    node: h("div", { id: id(setting), tabindex: "-1" }, ...[...groups].map(([name, members]) =>
      h("fieldset", { class: "apps" }, h("legend", {}, name), ...members.map((app) => cards.get(app.key).node)))),
    show: (value, values) => {
      chosen = value.split(/[ ,]+/).filter(Boolean);
      const container = chosen.some((key) => cards.get(key)?.app.container);
      for (const { app, box, about, node } of cards.values()) {
        const missing = app.desktop && values.IMAGE_TYPE === "lite" ? "Needs the desktop system" : app.only_64bit && values.ARCH === "armhf" ? "Needs a 64-bit model" : "";
        const automatic = app.key === "docker" && container && !chosen.includes("docker");
        box.checked = chosen.includes(app.key) || automatic;
        box.disabled = automatic || (Boolean(missing) && !box.checked);
        about.textContent = missing || (automatic ? "Added because another app needs it" : app.description);
        node.classList.toggle("unavailable", Boolean(missing));
      }
    },
  };
}

/** Place to drop a file. upload(file) and remove() do the work. */
export function dropZone({ label, help, accept, upload, remove }) {
  const input = h("input", { type: "file", accept, onchange: () => { if (input.files[0]) send(input.files[0]); input.value = ""; } });
  const status = h("small", { role: "status" }, help);
  const bin = h("button", { type: "button", class: "quiet", "aria-label": `Remove: ${label}`, onclick: () => remove().catch(fail) }, "Remove");
  const zone = h("div", {
    class: "drop",
    ondragover: (event) => { event.preventDefault(); zone.classList.add("over"); },
    ondragleave: () => zone.classList.remove("over"),
    ondrop: (event) => { event.preventDefault(); zone.classList.remove("over"); if (event.dataTransfer.files[0]) send(event.dataTransfer.files[0]); },
  }, h("label", {}, input, icon("add"), h("span", {}, h("strong", {}, label), status)), bin);

  const fail = (error) => { status.textContent = error.message; zone.classList.add("failed"); };
  async function send(file) {
    zone.classList.remove("failed");
    status.textContent = "Adding...";
    await upload(file).catch(fail);
  }
  return {
    node: zone,
    show: (present) => {
      zone.classList.remove("failed");
      zone.classList.toggle("present", present);
      zone.querySelector("svg").replaceWith(icon(present ? "check" : "add"));
      status.textContent = present ? "Added. Choose another one to replace it" : help;
      bin.hidden = !present;
    },
  };
}
