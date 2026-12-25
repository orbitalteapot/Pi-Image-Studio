// Starts the app from an installer on a computer "without" Docker, and looks at the first screen.
// node test/smoke.js path/to/the/program

import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { chromium } from "playwright-core";

const PORT = 9333;
const home = await mkdtemp(path.join(tmpdir(), "studio-"));
const { NODE_OPTIONS, ...env } = process.env;
const app = spawn(process.argv[2], [`--remote-debugging-port=${PORT}`, `--user-data-dir=${home}`, ...process.argv.slice(3)], {
  env: { ...env, PI_STUDIO_DOCKER: path.join(home, "there-is-no-docker") }, stdio: "inherit" });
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
await page.locator("#title", { hasText: "First, get Docker" }).waitFor({ timeout: 60_000 });
const text = await page.locator("#start").innerText();
console.log(text);
const { platform } = process;
assert.match(text, platform === "win32" ? /Docker Desktop for Windows/ : platform === "darwin" ? /Docker Desktop for Mac/ : /Terminal/);
if (process.env.PICTURE) await writeFile(process.env.PICTURE, await page.screenshot());

// Not with kill(), because an AppImage starts the app as a program of its own
await (await browser.newBrowserCDPSession()).send("Browser.close").catch(() => {});
for (let i = 0; ended === null && i < 80; i++) await sleep(250);
assert.equal(ended, 0, "The app doesn't close");
console.log("\nThe app works.");
process.exit();
