// Starts the real app with a pretended docker, in a home folder of its own.

import { execFileSync } from "node:child_process";
import { appendFileSync, existsSync } from "node:fs";
import { chmod, mkdir, mkdtemp, readFile, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { _electron } from "playwright-core";

const DESKTOP = path.join(import.meta.dirname, "../..");

export async function until(check, what = check, seconds = 15) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await sleep(50)) {
    const found = await check();
    if (found) return found;
  }
  throw new Error(`This didn't happen: ${what}`);
}

/** mode is what the pretended docker does. Without a mode there is no docker. */
export async function open(t, { mode, home, dark = false, env = {} } = {}) {
  const again = home;
  home ??= await mkdtemp(path.join(tmpdir(), "studio é "));
  const fake = path.join(home, ".fake"), docker = path.join(home, "bin with space", "docker");
  const file = (name) => path.join(fake, name);
  if (!again) {
    await mkdir(path.join(home, ".config"), { recursive: true });
    await mkdir(path.dirname(docker));
    await mkdir(fake);
    await writeFile(path.join(home, ".config/user-dirs.dirs"), 'XDG_DOCUMENTS_DIR="$HOME/Dokumente"\n');
  }
  const self = {
    home, file, folder: path.join(home, "Dokumente", "Pi Image Studio"),
    mode: (name) => writeFile(file("mode"), name),
    install: async () => { await chmod(path.join(DESKTOP, "test/fake/docker.js"), 0o755); await symlink(path.join(DESKTOP, "test/fake/docker.js"), docker); },
    calls: async () => (await readFile(file("calls"), "utf8").catch(() => "")).split("\n").filter(Boolean),
    says: (event) => appendFileSync(file("events"), `${JSON.stringify({ at: Date.now() / 1000, ...event })}\n`),
    running: () => existsSync(file("container")),
  };
  if (mode && !again) await self.install();
  if (mode) await self.mode(mode);

  const { NODE_OPTIONS, ...outside } = process.env;
  self.app = await _electron.launch({
    colorScheme: dark ? "dark" : "light",
    args: [DESKTOP, ...(process.getuid?.() === 0 ? ["--no-sandbox"] : [])],
    env: { ...outside, HOME: home, XDG_CONFIG_HOME: path.join(home, ".config"), FAKE: fake, PI_STUDIO_DOCKER: docker, PI_STUDIO_PORT: "8180", PI_STUDIO_RELEASES: "http://127.0.0.1:1/",
      PATH: `${path.dirname(docker)}:${outside.PATH}`, PI_STUDIO_GROUP: "1", ...env }, // On GitHub, the account is in the docker group
  });
  self.start = await self.app.firstWindow();
  self.title = (text) => self.start.locator("#title", { hasText: text }).waitFor({ timeout: 20_000 });
  /** Studio's own page, which is a second page in the same window. */
  self.studio = async () => {
    await self.start.locator("#start").waitFor({ state: "hidden", timeout: 20_000 });
    return until(() => self.app.windows().find((page) => page.url().startsWith("http://127.0.0.1")), "Studio opens");
  };
  /** Presses buttons in the system's own messages, and opens links in no browser at all. */
  self.answer = (...buttons) => self.app.evaluate(({ dialog, shell }, buttons) => {
    globalThis.asked = [];
    globalThis.links = [];
    const next = (options) => { globalThis.asked.push(options.message); return buttons.shift() ?? options.cancelId ?? 0; };
    dialog.showMessageBox = async (...all) => ({ response: next(all.at(-1)) });
    dialog.showMessageBoxSync = (...all) => next(all.at(-1));
    shell.openExternal = async (url) => { globalThis.links.push(url); };
    shell.openPath = async (place) => { globalThis.links.push(place); };
    shell.showItemInFolder = (place) => { globalThis.links.push(place); };
  }, buttons);
  /** The titles of the system's notifications. */
  self.told = () => self.app.evaluate(({ Notification }) => {
    if (!globalThis.told) {
      globalThis.told = [];
      Notification.prototype.show = function () { globalThis.told.push(this.title); };
    }
    return globalThis.told;
  });
  self.close = () => self.app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());
  self.menu = (id) => self.app.evaluate(({ Menu }, id) => Menu.getApplicationMenu().getMenuItemById(id).enabled, id);
  self.asked = () => self.app.evaluate(() => globalThis.asked);
  self.links = () => self.app.evaluate(() => globalThis.links);
  self.act = (name) => self.start.evaluate((name) => window.app.act(name), name);
  self.window = (question) => self.app.evaluate(({ BrowserWindow }, question) => BrowserWindow.getAllWindows()[0][question](), question);
  self.picture = async (name) => {
    if (!process.env.PICTURES) return;
    await mkdir(process.env.PICTURES, { recursive: true });
    await sleep(500);
    // The whole X screen, because the window has two pages
    execFileSync("import", ["-window", "root", path.join(process.env.PICTURES, `${name}.png`)]);
  };
  const app = self.app.process(), left = new Promise((resolve) => app.on("exit", resolve));
  self.crash = () => app.kill("SIGKILL");
  self.stopStudio = async () => { try { process.kill(JSON.parse(await readFile(file("container"), "utf8")).pid); } catch { /* It isn't running */ } };
  self.closed = () => Promise.race([left, sleep(15_000).then(() => { throw new Error("The app didn't close"); })]);
  t.after(async () => {
    self.crash();
    await self.stopStudio();
    await sleep(500); // Its helpers still write for a moment
    await rm(home, { recursive: true, force: true, maxRetries: 5 }); // Also stops a Studio that started just now
  });
  return self;
}
