// The build page: progress, the log, and what to do when the image is ready.

import { modelsOf } from "./kernel-settings.js";
import { $, api, GONE, h, icon, inApp, markCurrent, toast } from "./tools.js";

const PINS = 40;
const page = $("build");
let state = "idle", steps = [], current = null, notes = [], built = {}, result = null;
let opened = 0, lost = false; // When this page got its first answer, and if Studio has gone
let started = 0, ended = 0, clock = 0; // Seconds on Studio's clock, which can differ from the browser's
let onlyKernel = false; // No image, for a Pi that already runs
let hasWifiFile = false; // The image has pi-wifi.txt
let source, apps = [], tryAgain, onState = () => {};
let log, bar, percent, left, list, title, noteList, stopButton, tellMe;

/** Without a desktop, Kodi takes the whole screen, so nobody can log in there. */
export const kodiStarts = (values) => values.IMAGE_TYPE === "lite" && values.APPS.split(/[ ,]+/).includes("kodi");
export const isRunning = () => state === "running";
export const isOnlyKernel = () => onlyKernel;
/** The image was deleted, so there is nothing to show any more. */
export function forget(file) {
  if (state === "done" && result.image === file) onState(state = "idle");
}
export const progressText = () => `${Math.floor(progress().done * 100)}%`;

/** startAgain(only) saves the settings and starts the build. */
export function setUp(allApps, startAgain, changed) {
  apps = allApps;
  tryAgain = startAgain;
  onState = changed;
  setInterval(() => { if (state === "running") showProgress(); }, 1000);
}

/** Follows the build. The server first repeats everything that has already happened. */
export function follow() {
  if (source) return;
  source = new EventSource("api/build/events");
  source.onerror = () => { lost = true; };
  let waiting = [];
  source.onmessage = ({ data }) => {
    lost = false;
    if (!waiting.length) setTimeout(() => { const events = waiting; waiting = []; receive(events); }, 60);
    waiting.push(JSON.parse(data));
  };
}

function receive(events) {
  const before = state;
  const lines = [];
  for (const event of events) {
    if (event.type === "hello") {
      clock = event.now - Date.now() / 1000;
      opened ||= event.now;
      // Studio was restarted while this page was open
      if (event.state === "idle" && state === "running") { state = "failed"; result = { message: "Studio was closed during the build.", log: [] }; }
    } else if (event.type === "started") {
      state = "running";
      [steps, current, notes, result, built, started, onlyKernel, hasWifiFile] = [[], null, [], null, event.values, event.at, event.only === "kernel", event.wifi_file];
      lines.length = 0;
      buildPage();
    } else if (event.type === "plan") {
      steps = event.steps.map((step) => ({ ...step }));
      if (event.reused) notes.push("The system from your last build is used again, so this is quicker.");
    } else if (event.type === "step") {
      if (current) current.took = event.at - current.at;
      current = steps.find((step) => step.key === event.key && !step.at) ?? null;
      if (current) current.at = event.at;
    } else if (event.type === "note") notes.push(event.text);
    else if (event.type === "log") lines.push(event.line);
    else if (event.type === "stopping") stopButton.disabled = true, stopButton.textContent = "Stopping...";
    else if (["done", "failed", "stopped"].includes(event.type)) [state, result, ended] = [event.type, event, event.at];
  }
  if (lines.length) addLines(lines);
  if (state === "running") showProgress();
  else if (state !== before || events.some((event) => event.type === "started")) finish(ended > opened);
  if (state !== before) onState(state);
}

// ---- Progress ----

const now = () => Date.now() / 1000 + clock;

/** How much of a step is probably done. It never quite reaches the end by itself. */
const part = (x) => (x < 0.8 ? x : 1 - 0.2 * Math.exp(-(x - 0.8) / 0.2));

function progress() {
  const total = steps.reduce((sum, step) => sum + step.seconds, 0);
  if (!total) return { done: 0, seconds: null };
  let finished = 0, expected = 0, took = 0;
  for (const step of steps) {
    if (step.took != null) [finished, expected, took] = [finished + step.seconds, expected + step.seconds, took + step.took];
    else if (step === current) break;
    else if (steps.indexOf(step) < steps.indexOf(current)) finished += step.seconds; // Skipped
  }
  // This computer may be faster or slower than the estimate. A short step, such as a download, doesn't say much about the long ones
  const doubt = total / 10;
  const pace = Math.min(5, Math.max(0.2, (took + doubt) / (expected + doubt)));
  if (current) finished += current.seconds * part((now() - current.at) / Math.max(1, current.seconds * pace));
  return { done: Math.min(0.99, finished / total), seconds: (total - finished) * pace };
}

function duration(seconds) {
  const minutes = Math.round(seconds / 60);
  if (minutes >= 90) return `${Math.floor(minutes / 60)} h ${Math.round((minutes % 60) / 10) * 10} min`.replace(" 0 min", "").replace("60 min", "50 min");
  return `${minutes > 20 ? Math.round(minutes / 5) * 5 : Math.max(1, minutes)} ${minutes <= 1 ? "minute" : "minutes"}`;
}

function showProgress() {
  const { done, seconds } = progress();
  const number = Math.floor(done * 100);
  percent.replaceChildren(String(number), h("small", {}, "%"));
  left.textContent = lost ? GONE : stopButton.disabled ? "Stopping and cleaning up" : seconds === null ? "Getting ready" : seconds < 45 ? "Almost there" : `About ${duration(seconds)} left`;
  setPins(done);
  document.title = `${number}% · Pi Image Studio`;
  noteList.replaceChildren(...notes.map((note) => h("p", {}, note)));
  const position = steps.indexOf(current);
  if (list.children.length !== steps.length) list.replaceChildren(...steps.map((step) => h("li", {}, h("span", {}, step.label), h("time"))));
  steps.forEach((step, i) => {
    const item = list.children[i], finished = i < position, active = step === current;
    item.className = finished ? "done" : active ? "current" : "";
    markCurrent(item, active, "step");
    const seconds = finished ? step.took : active ? now() - step.at : null;
    item.lastChild.textContent = seconds == null ? "" : seconds < 60 ? `${Math.max(0, Math.floor(seconds))} s` : `${Math.floor(seconds / 60)} min`;
  });
  onState(state);
}

/** The progress bar is the row of 40 pins on every Pi. */
function pins() {
  return h("div", { class: "pins", role: "progressbar", "aria-label": "Build progress", "aria-valuemin": "0", "aria-valuemax": "100" },
    ...Array.from({ length: PINS }, () => h("i")));
}

function setPins(done) {
  bar.setAttribute("aria-valuenow", Math.floor(done * 100));
  const lit = Math.floor(done * PINS);
  [...bar.children].forEach((pin, i) => { pin.className = i < lit ? "lit" : i === lit && state === "running" ? "next" : ""; });
}

function addLines(lines) {
  if (!log) return;
  const atEnd = log.scrollTop + log.clientHeight > log.scrollHeight - 30;
  log.append(lines.map((line) => `${line.replace(/\x1b\[[0-9;?]*[A-Za-z]/g, "")}\n`).join(""));
  while (log.childNodes.length > 400) log.firstChild.remove();
  if (atEnd) log.scrollTop = log.scrollHeight;
}

// ---- The page ----

function logDetails(open = false) {
  const details = h("details", { class: "log", open }, h("summary", {}, "Everything the build says"), log);
  details.addEventListener("toggle", () => { log.scrollTop = log.scrollHeight; });
  return details;
}

function buildPage() {
  log = h("pre", { tabindex: "0", "aria-label": "Log" });
  bar = pins();
  percent = h("p", { class: "percent", "aria-hidden": "true" });
  left = h("p", { class: "left" });
  list = h("ol", { class: "steps" });
  noteList = h("div", { class: "notes" });
  title = h("h1", { tabindex: "-1" }, onlyKernel ? "Building your kernel" : "Building your image");
  stopButton = h("button", { type: "button", class: "secondary", onclick: askToStop }, "Stop the build");
  tellMe = h("button", { type: "button", class: "secondary", hidden: !("Notification" in window) || Notification.permission !== "default", onclick: async () => {
    if (await Notification.requestPermission() === "granted") toast(`You get a message when the ${onlyKernel ? "kernel" : "image"} is ready.`);
    tellMe.hidden = true;
  } }, "Tell me when it's done");
  page.replaceChildren(
    h("div", { class: "building" },
      title, h("p", { class: "lead" }, inApp ? "You can do something else meanwhile. Leave the computer on." : "You can close this page. Leave the terminal window open and the computer awake."),
      h("div", { class: "meter" }, percent, left), bar, noteList, list,
      h("div", { class: "buttons" }, stopButton, tellMe, h("a", { class: "button quiet", href: "#settings" }, "Back to the settings")),
      logDetails()));
}

function askToStop() {
  const dialog = h("dialog", { "aria-labelledby": "stop-title", onclose: () => dialog.remove() },
    h("h2", { id: "stop-title" }, "Stop the build?"),
    h("p", {}, `You don't get ${onlyKernel ? "a kernel" : "an image"}. What was finished is used again next time. Your settings stay as they are, and you can start again whenever you like.`),
    h("form", { method: "dialog", class: "buttons" },
      h("button", { type: "button", class: "primary", onclick: async () => {
        dialog.close();
        await api("api/stop", {}).catch((error) => toast(error.message));
      } }, "Stop the build"),
      h("button", { type: "button", class: "secondary", onclick: () => dialog.close() }, "Keep building")));
  document.body.append(dialog);
  dialog.showModal();
}

function finish(justNow) {
  const headings = { done: onlyKernel ? "Your kernel is ready" : "Your image is ready", failed: "The build didn't work", stopped: "The build was stopped" };
  if (!headings[state]) return;
  if (justNow && document.hidden && "Notification" in window && Notification.permission === "granted") {
    new Notification(headings[state], { body: state === "done" ? (onlyKernel ? "The packages are in output/kernel" : `output/${result.image}`) : "Open Studio to see what happened.", icon: "favicon.svg" });
  }
  log ??= h("pre", { tabindex: "0", "aria-label": "Log" });
  bar ??= pins();
  title = h("h1", { tabindex: "-1" }, headings[state]);
  if (justNow || !page.hidden) document.title = `${headings[state]} · Pi Image Studio`;
  setPins(state === "done" ? 1 : 0);
  page.replaceChildren(h("div", { class: "building" }, title, ...(state !== "done" ? problemPage() : onlyKernel ? kernelDonePage() : donePage())));
  if (justNow && page.hidden) toast(`${headings[state]}.`, "Show", () => { location.hash = "#build"; });
  else if (justNow) title.focus();
}

function problemPage() {
  const again = h("button", { type: "button", class: "primary", onclick: () => tryAgain(onlyKernel ? "kernel" : undefined) }, state === "stopped" ? "Start again" : "Try again");
  const back = h("a", { class: "button secondary", href: "#settings" }, "Back to the settings");
  if (state === "stopped") return [h("p", { class: "lead" }, `No ${onlyKernel ? "kernel" : "image"} was made. Your settings are saved, and the parts that were finished are used again next time.`), h("div", { class: "buttons" }, again, back)];
  const yours = /customize\/|disk|APT_PROXY/.test(result.message); // Only you can do something about these
  const last = (result.log ?? []).join("\n").trim(); // Empty when the build never really started
  return [
    h("p", { class: "what-failed" }, result.message),
    last && h("pre", { class: "last-lines", tabindex: "0", "aria-label": "The last lines of the log" }, last),
    last && h("p", { class: "lead" }, !yours && "Trying again often helps, because downloads sometimes fail. ", "The complete log is in ", h("code", {}, "output/build.log"), "."),
    h("div", { class: "buttons" }, again, back),
    reportLink(),
    log.childNodes.length > 0 && logDetails(),
  ].filter(Boolean);
}

/** Only Studio's server knows your passwords, so it makes the text without them. */
function reportLink() {
  const line = h("p", { class: "lead", hidden: true });
  api(`api/build/report?app=${inApp ? 1 : 0}`).then(({ url }) => {
    line.append("Is this a mistake in Pi Image Studio? ", h("a", { href: url, target: "_blank", rel: "noreferrer" }, "Report this"),
      ". That opens GitHub with the details filled in. Your passwords, names and addresses are left out, and you can read everything before you send it.");
    line.hidden = false;
  }, () => {});
  return line;
}

function copyable(text) {
  return h("span", { class: "copy" }, h("code", {}, text), h("button", { type: "button", "aria-label": `Copy: ${text}`, onclick: async () => {
    await navigator.clipboard.writeText(text).then(() => toast("Copied."), () => toast("Your browser doesn't allow copying. Select the text instead."));
  } }, icon("copy")));
}

/** Commands start with a small letter, sentences don't. */
const isCommand = (usage) => /^[a-z]/.test(usage);

const flavourOf = (file) => /-rpi-([a-z0-9-]+)_/.exec(file)?.[1] ?? "";

/** A label for every file, which gets the names of the models when Studio has told them. */
function modelNames(files) {
  const labels = files.map((file) => h("strong", {}, flavourOf(file) || "Package"));
  api(`api/kernel/models?${new URLSearchParams(modelsOf(built))}`).then(({ models }) => files.forEach((file, i) => {
    labels[i].textContent = models.find(({ key }) => key === flavourOf(file))?.label ?? labels[i].textContent;
  }), () => {});
  return labels;
}

function kernelDonePage() {
  const files = result.kernel, several = files.length > 1, host = `${built.TARGET_HOSTNAME}.local`, user = built.FIRST_USER_NAME || "username";
  const minutes = result.minutes ?? Math.round((ended - started) / 60);
  const each = (command) => { // One line, or one for every kind of Pi
    const names = modelNames(files);
    return several ? h("div", { class: "per-model" }, ...files.flatMap((file, i) => [names[i], copyable(command(file))])) : copyable(command(files[0]));
  };
  return [
    bar,
    h("p", { class: "lead" }, `Linux ${result.version.replace(/-rpi-.*/, "")}, made in ${minutes} ${minutes === 1 ? "minute" : "minutes"}. ${several ? "The packages are" : "The package is"} in the folder `, h("strong", {}, "output/kernel"), " of the project."),
    h("div", { class: "notes" }, ...notes.map((note) => h("p", {}, note))),
    h("h2", {}, "Put it on a Pi that already runs"),
    h("ol", { class: "todo" },
      h("li", {}, "Copy important files from the Pi first. If your kernel can't start it, you have to write the SD card again."),
      h("li", {}, "Open Terminal (PowerShell on Windows) in the folder of the project. ", several ? "Copy the package for your model to the Pi:" : "Copy the package to the Pi: ", each((file) => `scp output/kernel/${file} ${user}@${host}:`)),
      h("li", {}, "Log in on the Pi: ", copyable(`ssh ${user}@${host}`)),
      h("li", {}, several ? "Install that package there:" : "Install the package there: ", each((file) => `sudo apt install ./${file}`)),
      h("li", {}, "Restart the Pi: ", copyable("sudo reboot")),
      h("li", {}, "Log in again and look which kernel runs: ", copyable("uname -r"), " You should see ", h("span", { class: "name" }, result.version), several && " or the one for your model",
        ". Is it another one? Then that one has a higher version, and the Pi always starts the highest.")),
    h("p", { class: "lead" }, `Is your Pi called something else than ${host}, or do you log in with another name than ${user}? Change that in the commands.`),
    h("p", { class: "lead" }, "The Pi's normal updates don't include your own kernel. For security fixes, build it again now and then and do these steps again."),
    h("div", { class: "buttons" }, h("a", { class: "button secondary", href: "#settings" }, "Back to the settings")),
  ];
}

function donePage() {
  const host = `${built.TARGET_HOSTNAME}.local`, user = built.FIRST_USER_NAME;
  const fill = (text) => text.replaceAll("{host}", host).replaceAll("{user}", user);
  const minutes = result.minutes ?? Math.round((ended - started) / 60);
  const keys = built.APPS.split(/[ ,]+/), container = apps.some((app) => app.container && keys.includes(app.key));
  const chosen = apps.filter((app) => keys.includes(app.key) || (app.key === "docker" && container));
  const desktop = built.IMAGE_TYPE !== "lite" && !built.KIOSK_URL, share = built.SHARE_IMAGE === "1", canLogIn = built.ENABLE_SSH === "1" || !kodiStarts(built);
  let network = "Connect a network cable and turn it on.";
  if (built.WPA_ESSID) network = `Turn it on. It connects to your Wi-Fi “${built.WPA_ESSID}” by itself.`;
  if (built.HOTSPOT_NAME) network = `Turn it on, and connect your computer to its Wi-Fi network “${built.HOTSPOT_NAME}”.`;
  if (share) network = "Put the card in the Pi and turn it on. If something in pi-setup.txt isn't right, the screen says what.";
  const about = [chosen.some((app) => app.container) && "The Pi downloads some of them the first time it starts. That needs internet, and can take ten minutes or more.",
    chosen.some((app) => isCommand(app.usage)) && "Type the commands on the Pi, after you have logged in."].filter(Boolean).join(" ");
  const size = result.megabytes >= 1000 ? `${(result.megabytes / 1000).toFixed(1)} GB` : `${result.megabytes} MB`;
  return [
    bar,
    h("p", { class: "file" }, copyable(`output/${result.image}`), h("span", {}, `${size}, made in ${minutes} ${minutes === 1 ? "minute" : "minutes"}`)),
    h("p", { class: "lead" }, "It's in the ", h("strong", {}, "output"), " folder of the project, together with ", h("span", { class: "name" }, "START-HERE.html"), ", which has the steps below. ",
      share ? "Your passwords aren't in the image, so you can share it. Send START-HERE.html along, because it has the steps for whoever uses it. Everything in your customize folder is in the image too." : "The image contains your passwords, so don't share it."),
    built.KERNEL === "custom" && h("p", { class: "lead" }, "Your own kernel is in the image. The Pi's normal updates don't include it, so build it again now and then for security fixes. You can install the packages in ",
      h("strong", {}, "output/kernel"), " on this Pi, so you don't have to write the card again."),
    h("h2", {}, "Put it on your Pi"),
    h("ol", { class: "todo" },
      h("li", {}, "Open ", h("a", { href: "https://www.raspberrypi.com/software/", target: "_blank", rel: "noreferrer" }, "Raspberry Pi Imager"), " and choose your Pi."),
      h("li", {}, "Choose ", h("strong", {}, "Use custom"), " and pick the file. Skip the customisation step, because your settings are already in the image."),
      h("li", {}, `Write it to the SD card${share ? "" : " and put the card in the Pi"}. Everything on the card is erased.`),
      share && h("li", {}, "Take the card out and put it back in your computer. Open the drive called ", h("strong", {}, "bootfs"), ", and in it the file ", h("strong", {}, "pi-setup.txt"),
        ". Fill in a password, and your Wi-Fi if you use that. Then save the file. If Windows asks to format a drive, choose Cancel."),
      h("li", {}, network, " The first start takes a few minutes.", built.KIOSK_URL ? " Then the screen shows your web page." : kodiStarts(built) && " Then Kodi opens on the screen."),
      desktop && h("li", {}, "Connect a screen, a keyboard and a mouse. ", ...(built.AUTOLOGIN === "1" ? ["The desktop opens by itself."]
        : ["When the desktop asks, log in as ", h("strong", {}, user), " with the password you chose."])),
      built.ENABLE_SSH === "1" ? h("li", {}, `${desktop ? "Or to" : "To"} log in from another computer, open Terminal there (PowerShell on Windows) and type `, copyable(`ssh ${user}@${host}`))
        : desktop ? null
        : kodiStarts(built) ? h("li", {}, "You can't log in on this Pi, because SSH is off. If you want to, turn SSH on and build again.")
        : h("li", {}, built.KIOSK_URL ? "To log in, connect a keyboard, press Ctrl+Alt+F2 and use " : "Connect a screen and a keyboard, and log in as ",
          h("strong", {}, user), " with the password you chose. SSH is off."),
      hasWifiFile && h("li", {}, built.WPA_ESSID ? "Is the Wi-Fi wrong, or do you have a new router?" : "Do you want to use Wi-Fi?", " Fill in the file ", h("strong", {}, "pi-wifi.txt"), " on the card."),
      canLogIn && h("li", {}, "Do you have an older Pi? Put its SD card in a USB card reader, connect that to the new Pi, and type ", copyable("pi-restore"), " there to copy your files and apps."),
      canLogIn && h("li", {}, "Type ", copyable("pi-update"), " on the Pi now and then, to update the system and your apps.")),
    (built.ENABLE_SSH === "1" || chosen.some((app) => app.link)) && h("p", { class: "lead" }, `If ${host} doesn't work, `, h("span", { class: "name" }, "START-HERE.html"), " explains how to find your Pi's address."),
    chosen.length ? h("h2", {}, "Your apps") : null,
    about && h("p", { class: "lead" }, about),
    chosen.length ? h("ul", { class: "links" }, ...chosen.map((app) => h("li", {},
      h("strong", {}, app.label),
      app.link && h("a", { href: fill(app.link), target: "_blank", rel: "noreferrer" }, fill(app.link)),
      !app.link && !app.usage && h("span", {}, app.desktop ? "In the menu of the desktop" : app.description),
      app.usage && (isCommand(app.usage) ? h("span", {}, copyable(fill(app.usage))) : h("span", {}, fill(app.usage)))))) : null,
    h("div", { class: "buttons" }, h("a", { class: "button secondary", href: "#settings" }, "Back to the settings"), h("a", { class: "button quiet", href: "#images" }, "Your images")),
  ].filter(Boolean);
}

export async function start(only) {
  await api("api/build", { only });
  follow();
}

/** The build page comes into view. */
export function shown() {
  if (!title) return; // Not known yet what happened
  title.focus({ preventScroll: true });
  if (state !== "running") document.title = `${title.textContent} · Pi Image Studio`;
}
