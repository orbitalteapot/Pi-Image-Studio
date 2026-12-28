// Starts the app from an installer and looks at what it shows.
// node test/smoke.js path/to/the/program           on a computer "without" Docker: the first screen
// node test/smoke.js path/to/the/program docker    with the Docker of this computer: Studio, or on Windows what is wrong with Docker

import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { mkdtemp, writeFile } from "node:fs/promises";
import { homedir, tmpdir } from "node:os";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { chromium } from "playwright-core";

const PORT = 9333, WITH_DOCKER = process.argv[3] === "docker";
const home = await mkdtemp(path.join(tmpdir(), "studio-"));
const { NODE_OPTIONS, ...env } = process.env;
if (!WITH_DOCKER) env.PI_STUDIO_DOCKER = path.join(home, "there-is-no-docker");
const app = spawn(process.argv[2], [`--remote-debugging-port=${PORT}`, `--user-data-dir=${home}`, ...process.argv.slice(WITH_DOCKER ? 4 : 3)], { env, stdio: "inherit" });
let ended = null;
app.on("exit", (code) => { ended = code; }).on("error", (error) => { throw error; });

let browser;
for (let i = 0; !browser && i < 120; i++) {
  assert.equal(ended, null, `The app stopped by itself (${ended})`);
  await sleep(500);
  browser = await chromium.connectOverCDP(`http://127.0.0.1:${PORT}`).catch(() => null);
}
assert.ok(browser, "The app doesn't start");
const [page] = browser.contexts()[0].pages();
const { platform } = process, title = page.locator("#title");
let studio;
if (WITH_DOCKER && platform !== "win32") {
  // The first time, this also makes the container
  for (let shown, i = 0; !studio; i++) {
    const text = await title.textContent();
    if (text !== shown) console.log(shown = text);
    assert.ok(i < 900 && ended === null && /^$|^Opening|^Getting everything ready/.test(text), await page.locator("#log").textContent());
    await sleep(1000);
    // Studio's page is in a session of its own, so Playwright doesn't see it
    const pages = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
    if (await page.locator("#start").isHidden()) studio = pages.find(({ url, title }) => url.startsWith("http://127.0.0.1:") && title === "Pi Image Studio");
  }
} else {
  // Docker on GitHub's Windows computers is there, but it isn't Docker Desktop
  await title.filter({ hasText: WITH_DOCKER ? /Change one thing in Docker|isn't running|one more part|Virtualisation/ : "First, get Docker" }).waitFor({ timeout: 90_000 });
  const text = await page.locator("#start").innerText();
  console.log(text);
  if (!WITH_DOCKER) assert.match(text, platform === "win32" ? /Docker Desktop for Windows/ : platform === "darwin" ? /Docker Desktop for Mac/ : /Terminal/);
}
const folder = (await page.locator("#folder").textContent()).replace(/^~/, homedir());
if (process.env.PICTURE) await writeFile(process.env.PICTURE, await page.screenshot());

// Not with kill(), because an AppImage starts the app as a program of its own
await (await browser.newBrowserCDPSession()).send("Browser.close").catch(() => {});
for (let i = 0; ended === null && i < 240; i++) await sleep(250);
assert.equal(ended, 0, "The app doesn't close");
// Not by its address, because the app can send that to another port
if (studio) assert.equal(execFileSync("docker", ["ps", "--quiet", "--filter", `label=com.docker.compose.project.working_dir=${folder}`], { encoding: "utf8" }), "", "Studio still runs");
console.log("\nThe app works.");
process.exit();
