// Shows what the app says: a start screen, or a bar above Studio. All decisions are made in src/main.js.

const $ = (id) => document.getElementById(id);
const actions = {}; // What the two buttons do now
let shown = "";

for (const [id, count] of [["pins", 40], ["busy", 10]]) {
  $(id).append(...Array.from({ length: count }, (_, i) => {
    const pin = document.createElement("i");
    if (id === "busy") pin.style.animationDelay = `${i * 0.2 - 2}s`;
    return pin;
  }));
}

for (const id of ["button", "second"]) $(id).addEventListener("click", () => app.act(actions[id]));
for (const [id, action] of [["change", "choose-folder"], ["show", "show-made"], ["imager", "open-imager"], ["hide-made", "hide-made"], ["get-update", "get-update"], ["hide-update", "hide-update"]]) $(id).addEventListener("click", () => app.act(action));

// Only what is different changes. Otherwise a screen reader says it again and again, and selected text doesn't stay selected
function put(id, text) {
  if ($(id).textContent !== (text ?? "")) $(id).textContent = text ?? "";
  $(id).hidden = !text;
}

function list(id, items) {
  const old = [...$(id).children];
  if (old.length === items.length && items.every(([text, state], i) => old[i].textContent === text && old[i].className === state)) return;
  $(id).replaceChildren(...items.map(([textContent, className]) => Object.assign(document.createElement("li"), { textContent, className })));
}

function showScreen({ name, title, text, button, second, steps, note, busy, progress, log, open, folder }) {
  put("title", title);
  put("text", text);
  put("note", note);
  put("button", button?.label);
  put("second", second?.label);
  [actions.button, actions.second] = [button?.action, second?.action];
  $("buttons").hidden = !button && !second;
  $("busy").hidden = !busy;
  $("steps").hidden = !steps;
  list("steps", (steps ?? []).map((step) => [step, ""]));
  $("details").hidden = !log;
  if (name !== shown) $("details").open = Boolean(open);
  put("folder", folder);
  $("progress").hidden = !progress;
  if (progress) showProgress(progress);
  // Someone who uses the keyboard can press Enter right away
  if (name !== shown && button) $("button").focus({ focusVisible: false });
  shown = name;
}

function showProgress({ done, steps }) {
  const percent = Math.floor(done * 100), pins = [...$("pins").children], lit = Math.floor(done * pins.length);
  $("percent").replaceChildren(String(percent), Object.assign(document.createElement("small"), { textContent: "%" }));
  $("pins").setAttribute("aria-valuenow", percent);
  pins.forEach((pin, i) => { pin.className = i < lit ? "lit" : i === lit ? "next" : ""; });
  list("parts", steps.map(({ label, state }) => [label, state]));
}

app.onShow(({ screen, made, update }) => {
  $("start").hidden = !screen;
  $("made").hidden = !made;
  $("update").hidden = !update;
  if (screen) showScreen(screen);
  if (made) {
    put("made-title", made.kernel ? "Your kernel is ready." : "Your image is ready.");
    put("made-file", made.file);
    put("imager", made.kernel ? "" : made.imager ? "Open Raspberry Pi Imager" : "Get Raspberry Pi Imager");
  }
  if (update) {
    put("update-title", `Pi Image Studio ${update.version} is here.`);
    put("update-news", update.news.join(" · "));
  }
});

app.onLog((lines) => {
  const log = $("log"), atEnd = log.scrollTop + log.clientHeight > log.scrollHeight - 30;
  if (!lines) return log.replaceChildren();
  log.append(`${lines.join("\n")}\n`);
  while (log.childNodes.length > 300) log.firstChild.remove();
  if (atEnd) log.scrollTop = log.scrollHeight;
});
$("details").addEventListener("toggle", () => { $("log").scrollTop = $("log").scrollHeight; });

new ResizeObserver(() => app.height($("bars").offsetHeight)).observe($("bars"));
app.act("ready");
