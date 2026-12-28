// The app: a start screen that gets Docker and Studio going, and then Studio itself in the same window.

import { app, BrowserWindow, dialog, ipcMain, Menu, nativeTheme, Notification, powerSaveBlocker, protocol, screen as displays, session, shell, Tray, WebContentsView } from "electron";
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { homedir, userInfo } from "node:os";
import path from "node:path";
import { allowDocker, diagnose, environment, findDocker, installWsl, isProgram, run, startDocker } from "./docker.js";
import { defaultFolder, prepareFolder, projectIn } from "./folder.js";
import { DOWNLOAD, findImager, openImager } from "./imager.js";
import { contextMenu, setMenu } from "./menu.js";
import { distroFrom, dockerPage, screen } from "./messages.js";
import { answers, FIRST_PORT, freePort, listen, madeBy, Progress, reason, Studio, versionOf } from "./studio.js";
import { lookForUpdate } from "./updates.js";

const HERE = path.join(import.meta.dirname, "..");
const FILES = app.isPackaged ? path.join(process.resourcesPath, "project") : process.env.PI_STUDIO_PROJECT ?? path.join(HERE, "..");
const CHANGES = path.join(app.isPackaged ? process.resourcesPath : HERE, "compose.desktop.yaml");
const START = "app://start/";
const PAGES = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml" };
const WEBSITE = "https://github.com/orbitalteapot/Pi-Image-Studio";
const ORIGIN = `http://127.0.0.1:${FIRST_PORT}`; // Of Studio's page, whichever port it really has (see connectPage)
const HOUR = 3_600_000;

const saved = path.join(app.getPath("userData"), "state.json");
let memory = {}; // The folder, the place of the window and what to say about new versions
let win, view, tray, studio, follower;
let kept = null; // Studio's page while Docker is gone: {page, folder}. It may have settings that aren't saved
let folder; // Of the Studio that is open now
let now = { name: "looking" }; // The start screen. Not shown while there is a view
let port = 0, building = ""; // Or "image" or "kernel"
let made = null; // What is ready: {file, kernel}
let update = null, asked = 0; // A newer version of this app: {version, news}
let attempt = new AbortController(), starting = null; // The command that starts the container
let startedDocker = 0, startFailed = false, refused = ""; // The account that couldn't be added to the docker group
let used = false; // There may be a container to stop
let quitting = false, asking = false, startAgain = false;
let blocker = null, notification;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const message = (options) => dialog.showMessageBox(...(win.isVisible() ? [win] : []), { type: "info", title: "Pi Image Studio", ...options });

// ---- What the window shows ----

function render() {
  if (win.isDestroyed()) return;
  const system = { platform: process.platform, arch: app.runningUnderARM64Translation ? "arm64" : process.arch, distro: distro(), folder };
  win.webContents.send("show", {
    screen: view ? null : { ...screen(now.name, { ...system, ...now }), folder: folder.replace(homedir(), "~"), progress: now.progress },
    made: view && made ? { ...made, imager: Boolean(findImager()) } : null,
    update: showsUpdate() ? update : null,
  });
  const menu = Menu.getApplicationMenu();
  menu.getMenuItemById("free-space").enabled = mayClean() && !building;
  menu.getMenuItemById("show-made").enabled = Boolean(view && made);
  menu.getMenuItemById("open-imager").enabled = Boolean(view && made && !made.kernel);
  if (!view) win.setTitle("Pi Image Studio");
}

/** One thing at a time: never during a build, and what it made comes first. A newer version can also be the way out when nothing works. */
const showsUpdate = () => update && memory.tellUpdates !== false && memory.hiddenUpdate !== update.version && !building && (view ? !made : now.name === "failed");

/** When the disk is full, Studio can't open. That is just when someone needs this. */
const mayClean = () => Boolean(view) || now.name === "diskFull";

function show(name, more = {}) {
  now = { name, ...more };
  render();
}

function distro() {
  try { return process.platform === "linux" ? distroFrom(readFileSync("/etc/os-release", "utf8")) : ""; } catch { return ""; }
}

let lines = [];
function log(line) {
  if (!lines.length) setTimeout(() => { if (!win.isDestroyed()) win.webContents.send("log", lines); lines = []; }, 100);
  lines.push(line);
}

/** Studio gets the window, except for the bar at the top. */
let barHeight = 0;
function place() {
  const { width, height } = win.getContentBounds();
  view?.setBounds({ x: 0, y: barHeight, width, height: height - barHeight });
}

// ---- From nothing to Studio ----

/** Looks for Docker until it works, and then opens Studio. Starting over ends the attempt before. */
async function begin(more = {}) {
  attempt.abort();
  attempt = new AbortController();
  const { signal } = attempt;
  folder = memory.folder;
  made = null;
  show("looking");
  win.webContents.send("log", null);
  for (;;) {
    const docker = findDocker(), state = await diagnose(docker);
    if (signal.aborted) return;
    if (state === "ready") {
      startedDocker = 0;
      return open(docker, signal).catch((error) => { if (!signal.aborted) fail(String(error?.message ?? error)); });
    }
    if (state === "denied" && await switchGroup()) return;
    if (startedDocker && ["stopped", "noWsl", "noVirtualisation"].includes(state)) show("starting", { slow: Date.now() - startedDocker > 180_000 });
    else show(state, { startFailed, refused, ...more });
    await sleep(2000);
    if (signal.aborted) return;
  }
}

async function open(docker, signal) {
  await starting; // Of the attempt before
  if (signal.aborted) return;
  studio = new Studio(docker, FILES, CHANGES);
  const before = await studio.running();
  if (signal.aborted) return;
  if (before?.building) { // The app was closed or crashed, and the build went on
    ({ folder } = before);
    used = true;
    return enter(before.port, signal);
  }

  const version = await versionOf(FILES);
  if (!await studio.hasImage(version)) {
    const progress = new Progress(), update = existsSync(path.join(memory.folder, "config.env"));
    const tell = () => show("building", { update, progress: progress.state });
    tell();
    const timer = setInterval(tell, 500);
    const built = await studio.build(version, { signal, onLine: (line) => { log(line); progress.add(line); } }).finally(() => clearInterval(timer));
    if (signal.aborted) return;
    if (built.code !== 0) return fail(built.out + built.err);
    progress.finish();
    tell();
  } else show("opening");

  folder = memory.folder; // Someone may have chosen another one in the meantime
  try { await prepareFolder(folder, FILES); } catch (error) { return show(error.code === "ENOSPC" ? "diskFull" : "noFolder"); }
  if (signal.aborted) return;

  const taken = [];
  for (let result; result?.code !== 0;) {
    port = (!taken.length && before?.port) || await freePort(taken);
    if (signal.aborted) return;
    used = true;
    starting = studio.start({ folder, port, onLine: log }); // Never stopped halfway, because that can leave two containers that both don't run
    result = await starting;
    if (signal.aborted) return;
    if (result.code === 0) break;
    if (reason(result.out + result.err) !== "port" || taken.length === 3) return fail(result.out + result.err);
    taken.push(port);
  }
  port ||= (await studio.running())?.port;
  if (!await answers(port, { signal })) return signal.aborted || fail((await studio.compose(["logs", "studio"], { onLine: log })).out);
  if (!await studio.seesFolder({ folder, port })) return signal.aborted || fail("mounts denied");
  return enter(port, signal);
}

/** Docker may have stopped halfway. Then its own screen is better than any other message. */
async function fail(output) {
  const { signal } = attempt;
  const state = await diagnose(findDocker());
  if (signal.aborted) return;
  if (state !== "ready") return begin();
  show(reason(output));
}

/**
 * The page always has the same address, and this sends what it asks to the port that Studio has now. So the page
 * and what it remembers stay when that is another one. Without a port it reaches nothing, because by then the
 * port can belong to another program.
 */
const connectPage = (to = 1) => session.fromPartition("persist:studio").setProxy(to === FIRST_PORT ? { mode: "direct" }
  : { mode: "fixed_servers", proxyRules: `http=127.0.0.1:${to}`, proxyBypassRules: "<-loopback>" });

async function enter(at, signal) {
  if (signal.aborted) return;
  port = at;
  await connectPage(port);
  if (signal.aborted) return;
  if (kept?.folder === folder && !kept.page.broken) return showStudio(kept.page);
  removeView();
  const page = new WebContentsView({ webPreferences: { partition: "persist:studio", spellcheck: false, sandbox: true, contextIsolation: true, nodeIntegration: false } });
  const { webContents } = page;
  page.setBackgroundColor(background());
  onlyHere(webContents, (url) => url.startsWith(`${ORIGIN}/`));
  webContents.on("context-menu", (_event, options) => contextMenu(options)?.popup());
  webContents.on("page-title-updated", (_event, title) => {
    win.setTitle(title);
    const percent = /^(\d+)%/.exec(title)?.[1]; // Studio puts the progress of a build in its title
    win.setProgressBar(percent && building ? percent / 100 : -1);
  });
  webContents.on("will-prevent-unload", (event) => {
    if (!win.isVisible()) showWindow();
    const leave = dialog.showMessageBoxSync(win, {
      type: "question", title: "Pi Image Studio", message: "Close without saving?", detail: "You changed settings and didn't save them.",
      buttons: ["Close without saving", "Go back"], defaultId: 1, cancelId: 1, noLink: true });
    if (leave === 0) event.preventDefault();
    else stay?.();
  });
  webContents.on("render-process-gone", () => { if (view === page) webContents.reload(); else page.broken = true; });
  webContents.on("did-fail-load", (_event, code, _text, _url, isPage) => { if (isPage && code !== -3) page.broken = true; }); // -3: something else was opened instead
  webContents.once("did-finish-load", () => {
    if (signal.aborted || quitting) return webContents.close();
    showStudio(page);
  });
  webContents.loadURL(`${ORIGIN}/`).catch(() => { if (!signal.aborted) fail(""); });
}

function showStudio(page) {
  view = page;
  kept = null;
  win.contentView.addChildView(view);
  place();
  view.webContents.focus();
  win.setTitle(view.webContents.getTitle());
  render();
  follow();
}

/** False if someone wants to go back to settings that aren't saved yet. */
let stay;
async function closePage() {
  const page = view ?? kept?.page;
  if (!page) return true;
  const closed = await new Promise((resolve) => {
    stay = () => resolve(false);
    page.webContents.once("destroyed", () => resolve(true));
    page.webContents.close({ waitForBeforeUnload: true });
  });
  if (closed) removeView();
  return closed;
}

function removeView() {
  hideView();
  const page = kept?.page;
  kept = null;
  if (page?.webContents && !page.webContents.isDestroyed()) page.webContents.close();
}

/** The page stays as it is, for when Studio is back. */
function hideView() {
  follower?.();
  if (!view) return;
  kept = { page: view, folder };
  view = null;
  connectPage();
  win.contentView.removeChildView(kept.page);
  win.setProgressBar(-1);
}

/** Pages stay where they are. Links to other places open in the browser. */
function onlyHere(webContents, isHere) {
  const guard = (event) => {
    if (isHere(event.url)) return;
    event.preventDefault();
    openLink(event.url);
  };
  webContents.on("will-navigate", guard).on("will-redirect", guard);
  webContents.setWindowOpenHandler(({ url }) => { openLink(url); return { action: "deny" }; });
}

function openLink(url) {
  if (url.startsWith(`${ORIGIN}/`)) url = url.replace(ORIGIN, `http://127.0.0.1:${port}`); // Your browser doesn't know ORIGIN
  if (/^https?:\/\//i.test(url)) shell.openExternal(url).catch(() => {});
}

// ---- Builds ----

/** Listens to Studio, to know if something is being made. */
function follow() {
  let last = 0, opened = null, failures = 0, what = "image", close = () => {}, timer;
  const connect = () => {
    close = listen(port, (event) => {
      if (failures) connectPage(port);
      failures = 0;
      last = event.id ?? last;
      if (event.type === "hello") {
        opened ??= event.now;
        setBuilding(event.state === "running" ? what : "");
      } else if (event.type === "started") {
        made = null;
        setBuilding(what = event.only === "kernel" ? "kernel" : "image");
      } else if (["done", "failed", "stopped"].includes(event.type)) {
        if (event.type === "done") made = madeBy(event);
        setBuilding("");
        if (event.at > opened && event.type !== "stopped") tell(event.type, made?.kernel ? "kernel" : what);
      }
    }, () => {
      if (!failures) connectPage(); // Until it's clear that this is still Studio
      if (++failures > 5) lost();
      else timer = setTimeout(connect, 1000);
    }, last);
  };
  follower = () => { close(); clearTimeout(timer); setBuilding(""); };
  connect();
}

function setBuilding(what) {
  const yes = Boolean(what);
  if (yes && blocker === null) blocker = powerSaveBlocker.start("prevent-app-suspension");
  if (!yes && blocker !== null) { powerSaveBlocker.stop(blocker); blocker = null; }
  if (!yes) win.setProgressBar(-1);
  building = what;
  render();
  updateTray();
}

/** what is "image" or "kernel". */
function tell(type, what) {
  if (win.isFocused()) return;
  notification = new Notification({
    done: { title: `Your ${what} is ready`, body: what === "image" ? made?.file : "Open Pi Image Studio to put it on your Pi." },
    failed: { title: "The build didn't work", body: "Open Pi Image Studio to see what happened." },
    lost: { title: `Your ${what} wasn't finished`, body: "Docker stopped. Open Pi Image Studio to build it again." },
  }[type]);
  notification.on("click", showWindow);
  notification.show();
}

/** Studio doesn't answer any more: Docker or the container has stopped. */
async function lost() {
  const wasBuilding = building;
  hideView();
  if (wasBuilding) tell("lost", wasBuilding);
  const state = await diagnose(findDocker());
  if (view || quitting) return;
  if (state === "ready") show("closed", { wasBuilding });
  else begin({ wasBuilding });
}

// ---- Closing ----

async function leave() {
  if (asking || quitting) return;
  asking = true;
  const go = await mayLeave().finally(() => { asking = false; });
  if (go) quit();
}

async function mayLeave() {
  if (!building) return closePage();
  const { response } = await message({
    type: "question", message: `Your ${building} is still being built`, detail: "It can go on while this window is closed. You get a message when it's ready.",
    buttons: ["Keep building", "Stop the build", "Cancel"], defaultId: 0, cancelId: 2, noLink: true });
  if (response === 0) {
    win.hide();
    updateTray();
  }
  return response === 1 && closePage();
}

/** The container gets time to clean up. Meanwhile there is nothing left to look at. */
async function quit() {
  quitting = true;
  attempt.abort();
  removeView();
  win.hide();
  tray?.destroy();
  await Promise.race([starting, sleep(60_000)]);
  if (used) await studio.stop();
  if (startAgain) restart();
  app.quit();
}

function restart() {
  if (process.env.APPIMAGE) startProgram(process.env.APPIMAGE, process.argv.slice(1)); // What app.relaunch() starts is inside the AppImage, which is closed by then
  else app.relaunch();
}

/** Starts this app again. Not with app.relaunch(), because what that starts can't get new permissions. */
function startProgram(file, args, more = {}) {
  app.releaseSingleInstanceLock();
  spawn(file, args, { env: { ...environment(), ...more }, detached: true, stdio: "ignore" }).on("error", () => {}).unref();
}

/** A Mac has the Dock. On other systems this is the way back to a window that was closed during a build. */
function updateTray() {
  if (process.platform === "darwin" || quitting) return;
  if (win.isVisible()) { tray?.destroy(); tray = null; return; }
  if (!tray) {
    tray = new Tray(path.join(HERE, "page", "tray.png"));
    tray.on("click", showWindow);
    tray.setContextMenu(Menu.buildFromTemplate([{ label: "Open Pi Image Studio", click: showWindow }, { label: "Quit", click: leave }]));
  }
  tray.setToolTip(building ? `Your ${building} is being built` : made ? `Your ${made.kernel ? "kernel" : "image"} is ready` : "Pi Image Studio");
}

function showWindow() {
  if (quitting) { startAgain = true; return; }
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
  updateTray();
}

// ---- Buttons and menu items ----

const actions = {
  ready: render,
  again: () => begin(),
  "get-docker": () => openLink(dockerPage({ platform: process.platform, arch: app.runningUnderARM64Translation ? "arm64" : process.arch, distro: distro() }).url),
  "show-virtualisation": () => openLink("https://support.microsoft.com/windows/enable-virtualization-on-windows-c5578302-6e43-4b4c-a449-8ced115f58e1"),
  help: () => openLink(`${WEBSITE}#the-app-no-terminal-needed`),
  report: () => openLink(`${WEBSITE}/issues/new/choose`),

  async "start-docker"() {
    [startedDocker, startFailed] = [Date.now(), false];
    show("starting");
    if (await startDocker(findDocker())) return;
    [startedDocker, startFailed] = [0, true];
  },
  async "allow-docker"() {
    const { username } = userInfo();
    refused = await allowDocker(username) ? "" : username;
  },
  async "install-wsl"() {
    if (await installWsl()) await message({ message: "Now restart your computer", detail: "Then open Pi Image Studio again." });
  },

  async "open-folder"() {
    await prepareFolder(folder, FILES).catch(() => {});
    shell.openPath(folder);
  },

  async "choose-folder"() {
    if (building) return message({ message: `Wait until your ${building} is ready`, detail: "You can choose another folder after that." });
    const { filePaths: [chosen] } = await dialog.showOpenDialog(win, { title: "Choose a project folder", defaultPath: existsSync(folder) ? folder : homedir(), buttonLabel: "Use this folder", properties: ["openDirectory", "createDirectory"] });
    if (!chosen || building) return;
    const early = !used && ["building", "looking"].includes(now.name); // The folder isn't used yet
    if (!await closePage()) return;
    remember({ folder: await projectIn(chosen) });
    if (early) {
      ({ folder } = memory);
      render();
    } else begin();
  },

  async "free-space"() {
    const { response } = await message({
      type: "question", message: "Remove the saved base system?", detail: "This gives Docker several gigabytes back, and even more if you built your own kernel. Your settings and images are kept. The next build takes as long as the first one again.",
      buttons: ["Remove it", "Cancel"], defaultId: 0, cancelId: 1, noLink: true });
    if (response !== 0 || building || !mayClean()) return;
    hideView();
    show("cleaning");
    const { code, err } = await studio.removeSaved();
    if (code !== 0) await message({ type: "error", message: "The saved base system couldn't be removed", detail: err.trim().split("\n").at(-1) });
    begin();
  },

  "show-made": () => { if (isThere()) shell.showItemInFolder(path.join(folder, "output", made.file)); },
  async "open-imager"() {
    const imager = findImager();
    if (!imager) return openLink(DOWNLOAD);
    if (!isThere()) return;
    const { file } = made;
    if (await openImager(imager, path.join(folder, "output", file), path.join(app.getPath("userData"), "your-image.rpi-imager-manifest"))) return;
    message({ message: "Raspberry Pi Imager didn't open", detail: `Open it yourself, choose “Use custom” and pick ${file}.` });
  },
  "hide-made": () => { made = null; render(); },

  "get-update": () => openLink(updatePage()),
  "hide-update": () => { remember({ hiddenUpdate: update?.version }); render(); },
  "tell-updates": () => {
    remember({ tellUpdates: memory.tellUpdates === false, hiddenUpdate: undefined });
    asked = 0;
    checkForUpdate();
    render();
  },
  async "look-for-update"() {
    if (!await checkForUpdate(true)) return message({ message: "GitHub didn't answer", detail: "Check your internet connection and try again." });
    if (!update) return message({ message: "You have the newest version", detail: `This is Pi Image Studio ${app.getVersion()}.` });
    const { response } = await message({ message: `Pi Image Studio ${update.version} is here`, detail: update.news.map((point) => `• ${point}`).join("\n"), buttons: ["Go to the download page", "Not now"], defaultId: 0, cancelId: 1, noLink: true });
    if (response === 0) openLink(updatePage());
  },
};

// ---- New versions of this app ----

/** Not the address in the answer, because that could be any. */
const updatePage = () => (update ? `${WEBSITE}/releases/tag/app-${update.version}` : `${WEBSITE}/releases`);

/** At the start and then once a day. Without internet it tries again an hour later. True if there was an answer. */
async function checkForUpdate(anyway = false) {
  if (!anyway && (memory.tellUpdates === false || Date.now() - asked < 24 * HOUR)) return false;
  try {
    update = await lookForUpdate((...request) => session.fromPartition("updates").fetch(...request), app.getVersion());
    asked = Date.now();
    if (win && !quitting) render();
    return true;
  } catch { return false; }
}

function isThere() {
  if (made && existsSync(path.join(folder, "output", made.file))) return true;
  message({ message: `The ${made?.kernel ? "kernel" : "image"} isn't there any more`, detail: `It was in ${path.join(folder, "output", made?.kernel ? "kernel" : "")}.` });
  return false;
}

/** Someone who was just added to the docker group normally has to log in again. "sg" does it for one program. */
async function switchGroup() {
  if (process.platform !== "linux" || process.env.PI_STUDIO_GROUP || !isProgram("/usr/bin/sg")) return false;
  const groups = (await run("id", ["--name", "--groups", userInfo().username])).out.trim().split(/\s+/);
  if (!groups.includes("docker")) return false;
  const command = [process.env.APPIMAGE ?? process.execPath, ...process.argv.slice(1)].map((part) => `'${part.replaceAll("'", "'\\''")}'`).join(" ");
  startProgram("/usr/bin/sg", ["docker", "-c", command], { PI_STUDIO_GROUP: "1" }); // Only once
  app.exit();
  return true;
}

// ---- The window ----

const background = () => (nativeTheme.shouldUseDarkColors ? "#14171a" : "#e9ebed"); // --housing in style.css

function remember(more) {
  memory = { ...memory, ...more };
  try {
    mkdirSync(path.dirname(saved), { recursive: true });
    writeFileSync(`${saved}.new`, JSON.stringify(memory, null, 2)); // When the computer stops halfway, the old one is still complete
    renameSync(`${saved}.new`, saved);
  } catch { /* Then the defaults are used next time */ }
}

function createWindow() {
  const { bounds, maximized } = memory;
  // The screen it was on may be gone
  const visible = bounds && displays.getAllDisplays().some(({ workArea: area }) => bounds.x + bounds.width > area.x + 80 && bounds.x < area.x + area.width - 80
    && bounds.y >= area.y - 10 && bounds.y < area.y + area.height - 80);
  win = new BrowserWindow({
    ...(visible ? bounds : { width: 1360, height: 880 }), minWidth: 720, minHeight: 560, show: false, title: "Pi Image Studio", backgroundColor: background(),
    icon: process.platform === "linux" ? path.join(HERE, "page", "icon.png") : undefined,
    webPreferences: { preload: path.join(HERE, "page", "preload.cjs"), spellcheck: false, sandbox: true, contextIsolation: true, nodeIntegration: false },
  });
  if (maximized) win.maximize();
  onlyHere(win.webContents, () => false);
  win.once("ready-to-show", () => win.show());
  win.on("resize", place);
  win.on("focus", () => { if (made) render(); }); // Imager may have been installed in the meantime
  win.on("close", (event) => {
    remember({ bounds: win.getNormalBounds(), maximized: win.isMaximized() });
    if (quitting) return;
    event.preventDefault();
    leave();
  });
  win.loadURL(START);
}

const fromStart = (event) => event.senderFrame?.url === START && event.sender === win.webContents;
ipcMain.on("act", (event, name) => { if (fromStart(event) && Object.hasOwn(actions, name)) actions[name](); });
ipcMain.on("height", (event, pixels) => {
  if (!fromStart(event) || !Number.isFinite(pixels)) return;
  barHeight = Math.min(200, Math.max(0, Math.round(pixels * win.webContents.getZoomFactor())));
  place();
});

protocol.registerSchemesAsPrivileged([{ scheme: "app", privileges: { standard: true, secure: true } }]);

/** The start page, which uses Studio's own style and logo. */
async function servePage({ url }) {
  const [, inStudio, name = "index.html"] = /^\/(studio\/)?([\w-]+\.\w+)?$/.exec(new URL(url).pathname) ?? [];
  const type = PAGES[path.extname(name)];
  try {
    const data = await readFile(inStudio ? path.join(FILES, "builder", "studio", name) : path.join(HERE, "page", name));
    return new Response(data, { headers: { "Content-Type": type, "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:" } });
  } catch { return new Response("", { status: 404 }); }
}

function ready() {
  try { memory = { ...JSON.parse(readFileSync(saved, "utf8")) }; } catch { /* The first start */ }
  memory.folder ??= defaultFolder({ platform: process.platform, env: process.env, home: homedir(), documents: app.getPath("documents") });
  ({ folder } = memory);
  protocol.handle("app", servePage);
  // Studio may put text on the clipboard. Its own notifications stay off, because the app has them
  const studioSession = session.fromPartition("persist:studio"), allowed = (permission) => permission === "clipboard-sanitized-write";
  studioSession.setPermissionCheckHandler((_contents, permission) => allowed(permission));
  studioSession.setPermissionRequestHandler((_contents, permission, answer) => answer(allowed(permission)));
  app.setAboutPanelOptions({ applicationName: "Pi Image Studio", applicationVersion: app.getVersion(), copyright: "MIT licence", credits: "A community project. Not made or endorsed by Raspberry Pi Ltd.", website: WEBSITE });
  setMenu((action) => actions[action](), { tellUpdates: memory.tellUpdates !== false });
  createWindow();
  begin();
  checkForUpdate();
  setInterval(() => checkForUpdate(), HOUR);
}

if (!app.requestSingleInstanceLock()) app.exit();
else {
  app.setAppUserModelId("io.github.orbitalteapot.pi-image-studio"); // Windows needs it for notifications
  app.on("session-created", (created) => { created.setSpellCheckerLanguages([]); created.setSpellCheckerEnabled(false); }); // It would download dictionaries
  app.on("second-instance", showWindow);
  app.on("activate", () => { if (win) showWindow(); });
  app.on("before-quit", (event) => { if (!quitting && win) { event.preventDefault(); leave(); } });
  app.on("window-all-closed", () => app.quit());
  app.whenReady().then(ready);
}
