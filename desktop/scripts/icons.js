// Draws all icons from Studio's favicon.svg: npm run icons. Needs a Chromium for Playwright.

import { readFile } from "node:fs/promises";
import path from "node:path";
import { chromium } from "playwright-core";

const HERE = path.join(import.meta.dirname, "..");
const svg = (await readFile(path.join(HERE, "../builder/studio/favicon.svg"), "utf8")).replace("<svg ", '<svg width="100%" height="100%" ');
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM });
const page = await browser.newPage();

/** Mac icons have empty space around them. */
async function draw(file, size, space = 0) {
  await page.setViewportSize({ width: size, height: size });
  await page.setContent(`<body style="margin:0;padding:${size * space}px;box-sizing:border-box;height:100vh;background:none">${svg}</body>`);
  await page.screenshot({ path: path.join(HERE, file), omitBackground: true });
}

await draw("build/icon.png", 1024);
await draw("build/icon-mac.png", 1024, 100 / 1024);
for (const size of [16, 32, 48, 64, 128, 256, 512]) await draw(`build/linux/${size}x${size}.png`, size); // Linux doesn't make them smaller itself
await draw("page/icon.png", 256);
await draw("page/tray.png", 32);
await browser.close();
