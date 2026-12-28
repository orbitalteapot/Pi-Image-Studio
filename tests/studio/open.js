// Opens Studio in a browser, with a project of its own for every test.

import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { after, before } from "node:test";
import { chromium } from "playwright-core";

const ROOT = path.join(import.meta.dirname, "../..");
const FIRST = 8201, MOST = 20;
const SERVE = ["tests/studio/serve.py", ...Array.from({ length: MOST }, (_, i) => String(FIRST + i))];
// These are refused when something isn't filled in, isn't possible, or belongs to what was open just before. The page explains it, but the browser logs it too
const REFUSED = /\/api\/(check|save|kernel\/(set|page\?.*))$/;

let server, browser, port = FIRST;

before(async () => {
  // In the container, because Studio needs its fonts and lists. PYTHON=python3 does it without Docker
  const [command, ...begin] = process.env.PYTHON ? [process.env.PYTHON]
    : ["docker", "compose", "run", "--rm", "-T", "--publish", `127.0.0.1:${FIRST}-${FIRST + MOST - 1}:${FIRST}-${FIRST + MOST - 1}`, "--entrypoint", "python3", "pi"];
  server = spawn(command, [...begin, ...SERVE], { cwd: ROOT, stdio: ["pipe", "pipe", "inherit"] });
  await new Promise((resolve, reject) => {
    server.stdout.on("data", (text) => { if (String(text).includes("Ready")) resolve(); });
    server.on("error", reject);
    server.on("exit", (code) => reject(new Error(`Studio didn't start (code ${code})`)));
  });
  browser = await chromium.launch();
});

after(async () => {
  await browser?.close();
  if (server?.exitCode === null) {
    const gone = new Promise((resolve) => server.on("exit", resolve));
    server.stdin.end();
    await gone;
  }
});

/** What the tests need: page, the place of a setting, and short ways to do what every test does. */
export async function open(t, { width = 1280, height = 900, dark = false, zone = "Europe/Oslo" } = {}) {
  const address = `http://localhost:${port++}/`, errors = [];
  const context = await browser.newContext({ viewport: { width, height }, colorScheme: dark ? "dark" : "light", locale: "en-GB", timezoneId: zone });
  const page = await context.newPage();
  page.setDefaultTimeout(10_000);
  page.on("pageerror", (error) => errors.push(error.stack));
  page.on("console", (message) => {
    if (message.type() === "error" && !(/status of 4(09|12|22)/.test(message.text()) && REFUSED.test(message.location().url))) errors.push(`${message.text()} ${message.location().url}`);
  });
  await page.goto(address);
  await page.locator("#settings").waitFor();

  /** A picture of every screen, with PICTURES=folder. */
  const picture = async (name) => {
    if (!process.env.PICTURES) return;
    await mkdir(process.env.PICTURES, { recursive: true });
    await page.waitForTimeout(500);
    await page.screenshot({ path: path.join(process.env.PICTURES, `${name}.png`) });
  };
  t.after(async () => {
    if (!t.passed) await picture(`went wrong in ${t.name}`);
    await context.close();
  });

  return {
    page, address, picture,
    button: (name) => page.getByRole("button", { name, exact: true }),
    heading: (name) => page.getByRole("heading", { level: 1, name }).waitFor(),
    says: (text) => page.locator("#toast.shown", { hasText: text }).waitFor(),
    /** Does something behind the back of this page, like another tab. */
    elsewhere: (path, body) => page.evaluate(async ([to, what]) => { await fetch(to, { method: "POST", headers: { "X-Pi-Image": "1" }, body: JSON.stringify(what) }); }, [path, body]),
    row: (name) => page.locator(`#row-${name}`),
    choose: (setting, name) => page.locator(`#row-${setting}`).getByRole("radio", { name }).check(),
    showAdvanced: () => page.evaluate(() => { for (const part of document.querySelectorAll("#sections details")) part.open = true; }),
    logIn: async () => {
      await page.getByLabel("Username", { exact: true }).fill("kari");
      await page.getByLabel("Password", { exact: true }).fill("hunter22");
    },
    noErrors: () => assert.deepEqual(errors, []),
  };
}
