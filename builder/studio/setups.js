// The menu with your setups: switch, start a new one, rename and delete.

import { $, api, h, icon, inApp, markCurrent, toast } from "./tools.js";

let data, page;

/** page has what app.js knows: unsaved() gives the values to keep first, settled() says that they are, isBusy() is true during a build,
 *  and save() and nameThisPi() do what they say. */
export function setUp(start, functions) {
  [data, page] = [start, functions];
  $("setup-menu").addEventListener("beforetoggle", ({ newState }) => { if (newState === "open") showMenu(); });
  showName();
  const { came, isNew } = history.state ?? {};
  if (came !== data.setup) return;
  history.replaceState(null, "");
  $("setup-button").focus();
  if (isNew) toast(`“${came}” starts as a copy. Give this Pi its own name too.`, "Name it", page.nameThisPi);
  else toast(`You're now using “${came}”.`);
}

function showName() {
  api.setup = data.setup; // Goes with every request, so the server knows what this page shows
  $("setup-name").textContent = $("setup-button").title = data.setup;
  $("setup-button").hidden = false;
}

function showMenu() {
  const busy = page.isBusy();
  $("setup-menu").replaceChildren(
    h("ul", { "aria-label": "Your setups" }, ...data.setups.map((name) => {
      const current = name === data.setup;
      const open = h("button", { type: "button", class: "setup", disabled: busy && !current, onclick: () => { close(); if (!current) switchTo(name).catch(problem); } }, icon("check"), h("span", {}, name));
      markCurrent(open, current);
      return h("li", {}, open,
        h("button", { type: "button", title: "Rename", "aria-label": `Rename ${name}`, disabled: busy, onclick: () => askName("Rename this setup", "", "Rename", name, (to) => update("rename", { name, to })) }, icon("edit")),
        current ? null : h("button", { type: "button", title: "Delete", "aria-label": `Delete ${name}`, disabled: busy, onclick: () => askToDelete(name) }, icon("bin")));
    })),
    h("button", { type: "button", class: "new", disabled: busy, onclick: () => askName("New setup", "It starts as a copy of what you have now. Then change what is different.", "Create", "", (name) => switchTo(name, true)) }, icon("add"), "New setup"),
    h("p", {}, busy ? "An image is being built. You can change your setups when it's ready." : "Do you have more than one Pi? Keep a setup for each, with its own settings, passwords and pictures."));
  const { left } = $("setup-button").getBoundingClientRect();
  $("setup-menu").style.left = `${Math.max(12, Math.min(left, innerWidth - 372))}px`;
}

const close = () => $("setup-menu").hidePopover();

/** Loads the page again, because everything on it belongs to a setup. */
function reload(state) {
  page.settled();
  history.replaceState(state, "", "#settings");
  location.reload();
}

async function switchTo(name, isNew = false) {
  const { setup } = await api("api/setups/open", { name, new: isNew, values: page.unsaved(), version: data.version });
  reload({ came: setup, isNew });
}

async function update(action, body) {
  Object.assign(data, await api(`api/setups/${action}`, body));
  showName();
}

/** Another tab or the terminal may have been here first. */
export function problem(error) {
  if (document.querySelector("dialog[open]")) return; // It already asks
  const mine = data.setup, other = error.elsewhere;
  if (other) {
    ask(`“${other}” is open now`, `You switched ${inApp ? "in your browser" : "in another tab or in the terminal"}. This page still shows “${mine}”${page.unsaved() ? ", and your changes here aren't saved" : ""}.`,
      [`Show “${other}”`, () => reload()],
      [`Go back to “${mine}”`, async () => {
        api.setup = other;
        await api("api/setups/open", { name: mine }).finally(() => { api.setup = mine; });
        toast(`You're using “${mine}” again.`);
      }]);
  } else if ("version" in error) {
    ask("Your settings were changed somewhere else", `${inApp ? "In your browser" : "In another tab, in the terminal"} or in config.env. If you save this page, those changes are lost.`,
      ["Show the changed settings", () => reload()],
      ["Save what is on this page", () => { data.version = error.version; return page.save(); }]);
  } else toast(error.message);
}

// ---- Questions ----

function show(title, buttons, ...content) {
  close();
  const dialog = h("dialog", { "aria-labelledby": "setup-title", onclose: () => dialog.remove() }, h("h2", { id: "setup-title" }, title), ...content, h("div", { class: "buttons" }, ...buttons));
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}

function ask(title, text, ...choices) {
  const dialog = show(title, choices.map(([label, action], i) => h("button", { type: "button", class: i ? "secondary" : "primary", onclick: async () => {
    dialog.close();
    try { await action(); } catch (error) { problem(error); }
  } }, label)), h("p", {}, text));
}

function askToDelete(name) {
  ask(`Delete “${name}”?`, "Its settings, passwords and pictures are deleted. The images you made with it stay in the output folder.",
    ["Delete it", async () => { await update("delete", { name }); toast(`“${name}” is deleted.`); }], ["Keep it", () => {}]);
}

function askName(title, text, button, current, action) {
  const input = h("input", { id: "new-name", type: "text", value: current, maxlength: "40", placeholder: "living-room", autocomplete: "off", spellcheck: "false", "aria-describedby": "name-problem" });
  const wrong = h("p", { class: "problem", id: "name-problem", role: "alert" });
  const go = h("button", { type: "submit", class: "primary", form: "name-form" }, button);
  const form = h("form", { id: "name-form", onsubmit: async (event) => {
    event.preventDefault();
    if (go.disabled) return;
    go.disabled = true;
    try {
      if (!current || input.value !== current) await action(input.value);
      dialog.close();
    } catch (error) {
      if (error.elsewhere || "version" in error) {
        dialog.close();
        return problem(error);
      }
      wrong.textContent = error.message;
      input.setAttribute("aria-invalid", "true");
      input.select();
    }
    go.disabled = false;
  } }, h("label", { class: "label", for: "new-name" }, "Name"), input, wrong);
  const dialog = show(title, [go, h("button", { type: "button", class: "secondary", onclick: () => dialog.close() }, "Cancel")], text && h("p", {}, text), form);
  input.select();
}
