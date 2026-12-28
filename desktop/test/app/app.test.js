// The real app, with a pretended docker. PICTURES=folder saves what every screen looks like.

import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { mkdir, readFile, rm, writeFile } from "node:fs/promises";
import http from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { setTimeout as sleep } from "node:timers/promises";
import { open, until } from "./open.js";

test("without Docker it opens the download page, and goes on when Docker is there", async (t) => {
  const it = await open(t);
  await it.title("First, get Docker");
  await it.picture("missing");
  await it.answer();
  await it.start.locator("#button").click();
  assert.match((await until(it.links))[0], /^https:\/\/docs\.docker\.com\//);
  await it.mode("slow");
  await it.install();
  await it.title("Getting everything ready");
  await it.start.locator("#parts .current", { hasText: "Install the tools" }).waitFor();
  await it.start.locator("#details summary").click();
  await it.picture("building");
  await it.studio();
  assert.ok(existsSync(path.join(it.folder, "customize/packages.txt")));
});

test("stopped, no permission and too old", async (t) => {
  const it = await open(t, { mode: "stopped" });
  await it.title("Docker isn't running");
  await it.picture("stopped");
  for (const [mode, title] of [["denied", "Your account may not use Docker yet"], ["old", "Docker needs an update"], ["windows", "Change one thing in Docker"]]) {
    await it.mode(mode);
    await it.title(title);
    await it.picture(mode);
  }
});

test("says what to do when permission can't be given from here", async (t) => {
  const it = await open(t, { mode: "denied" });
  await it.title("Your account may not use Docker yet");
  await writeFile(path.join(it.home, "bin with space/pkexec"), "#!/bin/sh\nexit 127\n", { mode: 0o755 });
  await it.start.locator("#button").click();
  await it.start.locator("#steps", { hasText: "sudo usermod -aG docker" }).waitFor();
  await it.picture("denied-again");
});

test("a screen that waits doesn't change, so a screen reader stays quiet", async (t) => {
  const it = await open(t, { mode: "stopped" });
  await it.title("Docker isn't running");
  await it.start.evaluate(() => {
    globalThis.changes = 0;
    new MutationObserver((all) => { changes += all.length; }).observe(document.getElementById("start"), { subtree: true, childList: true, characterData: true });
  });
  const asked = (await it.calls()).length;
  await until(async () => (await it.calls()).length >= asked + 3, "it asks docker again");
  assert.equal(await it.start.evaluate(() => globalThis.changes), 0);
});

test("dark mode", async (t) => {
  const it = await open(t, { dark: true });
  await it.title("First, get Docker");
  await it.picture("dark-missing");
  await it.mode("slow");
  await it.install();
  await it.start.locator("#parts .current", { hasText: "Install the tools" }).waitFor();
  await it.picture("dark-building");
});

test("no internet, and then again with internet", async (t) => {
  const it = await open(t, { mode: "offline" });
  await it.title("No internet connection");
  await it.picture("offline");
  await it.mode("full");
  await it.start.locator("#button").click();
  await it.title("The disk is full");
  await it.picture("full");
  await it.mode("ready");
  await it.start.locator("#button").click();
  await it.studio();
});

test("Docker stops while Studio is being made", async (t) => {
  const it = await open(t, { mode: "slow" });
  await it.title("Getting everything ready");
  await it.mode("stopped");
  await writeFile(it.file("image"), "");
  await it.act("again");
  await it.title("Docker isn't running");
});

test("a guide opens in the browser, at the port that Studio really has", async (t) => {
  const other = http.createServer().listen(8180, "127.0.0.1");
  t.after(() => other.close());
  const it = await open(t, { mode: "ready" });
  const page = await it.studio();
  await it.answer();
  await page.evaluate(() => document.getElementById("guide").click());
  const [link] = await until(async () => { const links = await it.links(); return links.length && links; });
  assert.match(link, /^http:\/\/127\.0\.0\.1:\d+\/api\/images\/guide\?file=a\.img$/);
  assert.notEqual(new URL(link).port, "8180");
  assert.equal((await fetch(link)).status, 200);
});

test("shows Studio in the window, and closes it properly", async (t) => {
  const it = await open(t, { mode: "ready" });
  const page = await it.studio();
  await until(async () => await it.window("getTitle") === "Pi Image Studio");
  await it.answer();
  // Studio has nothing of the app or of Node, and stays where it is
  assert.deepEqual(await page.evaluate(() => [typeof window.app, typeof window.require, typeof window.process, Notification.permission]), ["undefined", "undefined", "undefined", "denied"]);
  await page.evaluate(() => { for (const id of ["away", "blank"]) document.getElementById(id).click(); });
  await until(async () => (await it.links()).length === 2);
  assert.deepEqual((await it.links()).sort(), ["https://example.com/", "https://example.com/new"]);
  assert.match(page.url(), /^http:\/\/127\.0\.0\.1:\d+\/$/);
  await page.evaluate(() => document.getElementById("local").click());
  await until(() => page.url().endsWith("/other"));

  await it.app.evaluate(({ BrowserWindow }) => { BrowserWindow.getAllWindows()[0].setBounds({ x: 20, y: 30, width: 900, height: 640 }); });
  await it.close();
  await it.closed();
  assert.ok((await it.calls()).some((call) => call.endsWith("stop studio")));
  assert.equal(it.running(), false);

  const next = await open(t, { mode: "ready", home: it.home });
  await next.studio();
  const { width, height } = await next.window("getBounds");
  assert.deepEqual([width, height], [900, 640]);
  assert.equal((await next.calls()).filter((call) => call.includes(" build ")).length, 1, "the container is made only once");
});

test("asks before settings that aren't saved are lost", async (t) => {
  const it = await open(t, { mode: "ready" });
  const page = await it.studio();
  await page.fill("#name", "a change");
  await page.click("h1");
  await it.answer(1, 0);
  await it.close();
  await until(async () => (await it.asked()).length === 1);
  assert.equal(await page.inputValue("#name"), "a change");
  await it.close();
  await it.closed();
});

test("settings that aren't saved are still there when Docker comes back", async (t) => {
  const it = await open(t, { mode: "ready" });
  const page = await it.studio();
  await page.fill("#name", "a change");
  await page.click("h1");
  await it.answer(1, 0);
  await it.mode("stopped");
  await it.stopStudio();
  await it.title("Docker isn't running");
  await it.close();
  await until(async () => (await it.asked()).length === 1, "it asks before it closes");
  await it.mode("ready");
  assert.equal(await it.studio(), page);
  await until(() => it.menu("free-space"));
  assert.equal(await page.inputValue("#name"), "a change");
  await it.close();
  await it.closed();
  assert.equal(it.running(), false);
});

test("settings that aren't saved are still there when another program has taken the port", async (t) => {
  const it = await open(t, { mode: "ready" });
  const page = await it.studio();
  await page.fill("#name", "a change");
  await page.evaluate(() => {
    globalThis.heard = [];
    new EventSource("/api/build/events").onmessage = ({ data }) => { heard.push(JSON.parse(data).type); };
  });
  await until(() => page.evaluate(() => heard.length));
  await it.mode("stopped");
  await it.stopStudio();
  const asked = [], other = http.createServer((request, response) => { asked.push(request); response.writeHead(404).end(); });
  t.after(() => { other.closeAllConnections(); other.close(); });
  await until(() => new Promise((resolve) => { other.once("error", () => resolve(false)).listen(8180, "127.0.0.1", () => resolve(true)); }), "the port is taken");
  await it.title("Docker isn't running");
  await sleep(4000); // The page tries again every three seconds
  await page.evaluate(() => { heard.length = 0; });
  await it.mode("ready");
  assert.equal(await it.studio(), page);
  assert.equal(await page.inputValue("#name"), "a change");
  assert.ok((await it.calls()).includes("the container has started on 8181"));
  await until(() => page.evaluate(() => heard.length), "the page hears Studio again");
  assert.match(await page.evaluate(async () => (await fetch("/api/save", { method: "POST" })).text()), /Studio/);
  assert.deepEqual(asked.filter((request) => request.headers["user-agent"]).map((request) => request.url), [], "the other program gets nothing from the page");
});

test("uses another port when the first one is taken", async (t) => {
  const it = await open(t, { mode: "taken" });
  const page = await it.studio();
  assert.equal(new URL(page.url()).port, "8180", "the page remembers things for this address");
  assert.ok((await it.calls()).some((call) => call === "the container has started on 8181"));
});

test("a build goes on in the background, keeps the computer awake and ends with a message", async (t) => {
  const it = await open(t, { mode: "ready" });
  await it.studio();
  await it.told();
  await it.app.evaluate(({ powerSaveBlocker }) => {
    globalThis.awake = 0;
    const { start, stop } = powerSaveBlocker;
    powerSaveBlocker.start = (kind) => { globalThis.awake++; return start.call(powerSaveBlocker, kind); };
    powerSaveBlocker.stop = (id) => { globalThis.awake--; return stop.call(powerSaveBlocker, id); };
  });
  const awake = (number) => until(async () => await it.app.evaluate(() => globalThis.awake) === number, `awake is ${number}`);
  it.says({ type: "started" });
  await awake(1);
  await it.answer(2, 0);
  await it.close(); // Cancel
  await until(async () => (await it.asked()).length === 1);
  assert.equal(await it.window("isVisible"), true);
  await it.close(); // Keep building
  await until(async () => !await it.window("isVisible"));
  assert.equal(it.running(), true);

  it.says({ type: "done", image: "my-pi.img.xz" });
  await awake(0);
  assert.deepEqual(await until(async () => { const told = await it.told(); return told.length && told; }), ["Your image is ready"]);
  await it.app.evaluate(({ app }) => { app.emit("second-instance"); });
  await until(() => it.window("isVisible"));
  await it.start.locator("#made", { hasText: "my-pi.img.xz" }).waitFor();
  await it.picture("done");
  assert.deepEqual([await it.menu("show-made"), await it.menu("open-imager")], [true, true]);
  await it.act("show-made");
  await until(async () => (await it.asked()).at(-1) === "The image isn't there any more");
  await mkdir(path.join(it.folder, "output"), { recursive: true });
  await writeFile(path.join(it.folder, "output/my-pi.img.xz"), "");
  await it.start.locator("#show").click();
  await until(async () => (await it.links()).at(-1) === path.join(it.folder, "output/my-pi.img.xz"));
  await it.start.locator("#imager").click();
  await until(async () => (await it.links()).at(-1) === "https://www.raspberrypi.com/software/");
  await it.start.locator("#hide-made").click();
  await it.start.locator("#made").waitFor({ state: "hidden" });
  assert.equal(await it.menu("show-made"), false);
});

test("a build of only the kernel", async (t) => {
  const it = await open(t, { mode: "ready" });
  await it.studio();
  await it.told();
  it.says({ type: "started", only: "kernel" });
  await until(async () => !await it.menu("free-space"));
  await it.answer(2);
  await it.close(); // Cancel
  await until(async () => (await it.asked()).at(-1) === "Your kernel is still being built");
  const file = "linux-image-6.18.70-studio-rpi-v8_1_arm64.deb";
  await mkdir(path.join(it.folder, "output/kernel"), { recursive: true });
  await writeFile(path.join(it.folder, "output/kernel", file), "");
  await it.app.evaluate(({ BrowserWindow }) => { BrowserWindow.getAllWindows()[0].isFocused = () => false; });
  it.says({ type: "done", kernel: [file], version: "6.18.70-studio-rpi-v8", minutes: 12 });
  await it.start.locator("#made", { hasText: "Your kernel is ready." }).waitFor();
  assert.deepEqual(await it.told(), ["Your kernel is ready"]);
  assert.deepEqual([await it.start.locator("#imager").isHidden(), await it.menu("open-imager"), await it.menu("show-made")], [true, false, true]);
  await it.picture("kernel");
  await it.start.locator("#show").click();
  await until(async () => (await it.links()).at(-1) === path.join(it.folder, "output/kernel", file));
  // The next one is an image again
  it.says({ type: "started" });
  await it.start.locator("#made").waitFor({ state: "hidden" });
  it.says({ type: "done", image: "my-pi.img.xz" });
  await it.start.locator("#imager").waitFor();
});

/** Answers like GitHub, and remembers what it was asked. */
async function github(t, releases) {
  const asked = [], server = http.createServer((request, response) => {
    asked.push({ url: request.url, ...request.headers });
    response.setHeader("Content-Type", "application/json").end(JSON.stringify(releases()));
  }).listen(0, "127.0.0.1");
  await new Promise((resolve) => server.on("listening", resolve));
  t.after(() => { server.closeAllConnections(); server.close(); });
  return { asked, env: { PI_STUDIO_RELEASES: `http://127.0.0.1:${server.address().port}/releases` } };
}
const release = (version, more) => ({ tag_name: `app-${version}`, draft: false, prerelease: false, html_url: "https://evil.example/",
  body: "Make images.\n\n## What's new\n\n- Choose your **own** kernel\n- <img src=x onerror=alert(1)> is only text\n", ...more });

test("tells about a new version, but not during a build and not twice", async (t) => {
  const { asked, env } = await github(t, () => [{ ...release("9.0.0"), tag_name: "images-2099-01-01" }, release("8.0.0", { draft: true }), release("2.10.0"), release("2.9.0")]);
  const it = await open(t, { mode: "ready", env });
  await it.studio();
  await it.answer();
  await it.start.locator("#update", { hasText: "Pi Image Studio 2.10.0 is here. Choose your own kernel · <img src=x onerror=alert(1)> is only text" }).waitFor();
  await it.picture("update");
  assert.equal(asked.length, 1);
  assert.deepEqual([asked[0]["user-agent"], asked[0]["accept-language"]], ["Pi-Image-Studio", "en"]);
  assert.deepEqual([asked[0].cookie, asked[0].referer, asked[0].origin], [undefined, undefined, undefined]);
  it.says({ type: "started" });
  await it.start.locator("#update").waitFor({ state: "hidden" });
  it.says({ type: "done", image: "my-pi.img.xz" });
  await it.start.locator("#hide-made").click();
  await it.start.locator("#get-update").click();
  assert.deepEqual(await until(async () => { const links = await it.links(); return links.length && links; }), ["https://github.com/orbitalteapot/Pi-Image-Studio/releases/tag/app-2.10.0"]);
  await it.start.locator("#hide-update").click();
  await it.start.locator("#update").waitFor({ state: "hidden" });
  await it.act("look-for-update"); // From the menu it always answers
  await until(async () => (await it.asked()).at(-1) === "Pi Image Studio 2.10.0 is here");
  await it.close();
  await it.closed();

  const next = await open(t, { mode: "ready", home: it.home, env });
  await next.studio();
  await until(() => asked.length === 3);
  await sleep(500);
  assert.equal(await next.start.locator("#update").isHidden(), true);
});

test("a new version can be the way out when nothing works, and it can be turned off", async (t) => {
  const { asked, env } = await github(t, () => [release("2.0.0")]);
  const it = await open(t, { mode: "broken", env });
  await it.title("That didn't work");
  await it.start.locator("#update").waitFor();
  await it.picture("broken");
  await it.act("tell-updates");
  await it.start.locator("#update").waitFor({ state: "hidden" });
  await it.close();
  await it.closed();
  const next = await open(t, { mode: "broken", home: it.home, env });
  await next.title("That didn't work");
  assert.equal(asked.length, 1, "it doesn't even ask");
  assert.equal(await next.app.evaluate(({ Menu }) => Menu.getApplicationMenu().getMenuItemById("tell-updates").checked), false);
  await next.act("tell-updates");
  await next.start.locator("#update").waitFor();
});

test("no internet and strange answers are no reason to say anything", async (t) => {
  let answer = { message: "API rate limit exceeded" };
  const { asked, env } = await github(t, () => answer);
  const it = await open(t, { mode: "ready", env });
  await it.studio();
  await until(() => asked.length === 1);
  await it.answer();
  answer = [null, 3, { tag_name: 5 }, { tag_name: "app-" }, release("../../evil"), release("1.0.0"), release("99.0.0", { prerelease: true }), release("99.0.0-beta.1")];
  await it.act("look-for-update");
  await until(async () => (await it.asked()).at(-1) === "You have the newest version");
  assert.equal(await it.start.locator("#update").isHidden(), true);
});

test("stopping the build closes the app", async (t) => {
  const it = await open(t, { mode: "ready" });
  await it.studio();
  it.says({ type: "started" });
  await it.answer(1);
  await until(async () => {
    await it.close().catch(() => {});
    return (await it.asked().catch(() => ["closed"])).length;
  });
  await it.closed();
  assert.equal(it.running(), false);
});

test("stopping the build also asks before settings that aren't saved are lost", async (t) => {
  const it = await open(t, { mode: "ready" });
  const page = await it.studio();
  await page.fill("#name", "a change");
  await page.click("h1");
  it.says({ type: "started" });
  await until(async () => !await it.menu("free-space"));
  await it.answer(1, 1);
  await it.close();
  await until(async () => (await it.asked()).length === 2);
  assert.deepEqual(await it.asked(), ["Your image is still being built", "Close without saving?"]);
  assert.equal(it.running(), true);
});

test("an AppImage that is opened again while it closes, comes back", async (t) => {
  const it = await open(t, { mode: "ready", env: { APPIMAGE: path.join(tmpdir(), `again-${process.pid}`) } });
  await it.studio();
  const program = await it.app.evaluate(() => process.env.APPIMAGE);
  t.after(() => rm(program, { force: true }));
  await writeFile(program, `#!/bin/sh\necho "$@" > "${it.file("again")}"\n`, { mode: 0o755 });
  await it.mode("slow");
  await it.close();
  await until(async () => !await it.window("isVisible"));
  await it.app.evaluate(({ app }) => { app.emit("second-instance"); });
  await it.closed();
  await until(() => existsSync(it.file("again")));
  assert.equal(it.running(), false);
});

test("goes on with a build after a crash", async (t) => {
  const it = await open(t, { mode: "ready" });
  await it.studio();
  it.says({ type: "started" });
  it.crash();
  await it.closed();
  assert.equal(it.running(), true);
  const next = await open(t, { mode: "ready", home: it.home });
  await next.studio();
  assert.equal((await next.calls()).filter((call) => call.includes(" up ")).length, 1, "the container isn't started again");
  next.says({ type: "done", image: "my-pi.img.xz" });
  await next.start.locator("#made", { hasText: "my-pi.img.xz" }).waitFor();
});

test("Docker stops during a build, while the window is closed", async (t) => {
  const it = await open(t, { mode: "ready" });
  await it.studio();
  await it.told();
  it.says({ type: "started" });
  await until(async () => !await it.menu("free-space"));
  await it.answer(0);
  await it.close(); // Keep building
  await until(async () => !await it.window("isVisible"));
  await it.mode("stopped");
  await it.stopStudio();
  await until(async () => (await it.start.locator("#text").textContent()).includes("while your image was being built"));
  assert.deepEqual(await it.told(), ["Your image wasn't finished"]);
  await it.app.evaluate(({ app }) => { app.emit("second-instance"); });
  await it.picture("interrupted");
});

test("frees up disk space when the disk is full", async (t) => {
  const it = await open(t, { mode: "full" });
  await it.title("The disk is full");
  assert.equal(await it.menu("free-space"), true);
  await it.answer(0);
  await it.mode("ready");
  await it.start.locator("#second").click();
  await it.studio();
  assert.ok((await it.calls()).some((call) => call.endsWith("down --volumes")));
});

test("freeing up disk space keeps settings that aren't saved", async (t) => {
  const it = await open(t, { mode: "ready" });
  const page = await it.studio();
  await page.fill("#name", "a change");
  await it.answer(0);
  await it.act("free-space");
  await until(async () => (await it.calls()).filter((call) => call.includes(" up ")).length === 2);
  assert.equal(await it.studio(), page);
  assert.equal(await page.inputValue("#name"), "a change");
  assert.equal((await it.asked()).length, 1);
});

test("starts with the usual settings when its own file is damaged", async (t) => {
  const it = await open(t, { mode: "ready" });
  await it.studio();
  const state = await it.app.evaluate(({ app }) => `${app.getPath("userData")}/state.json`);
  await it.close();
  await it.closed();
  assert.ok(JSON.parse(await readFile(state, "utf8")).bounds);
  await writeFile(state, "null");
  const next = await open(t, { mode: "ready", home: it.home });
  await next.studio();
});

test("another project folder, and freeing up disk space", async (t) => {
  const it = await open(t, { mode: "ready" });
  await it.studio();
  const other = path.join(it.home, "Meine Bilder");
  await mkdir(other);
  await writeFile(path.join(other, "holiday.jpg"), "");
  await it.app.evaluate(({ dialog }, other) => { dialog.showOpenDialog = async () => ({ filePaths: [other] }); }, other);
  await it.act("choose-folder");
  await until(() => existsSync(path.join(other, "Pi Image Studio/customize")));
  await until(async () => (await it.calls()).filter((call) => call.includes(" up ")).length === 2);
  await until(() => it.menu("free-space"));
  await it.answer(0);
  await it.act("free-space");
  await until(async () => (await it.calls()).some((call) => call.endsWith("down --volumes")));
  await until(async () => (await it.calls()).filter((call) => call.includes(" up ")).length === 3);
});

test("another project folder, and right after that another one", async (t) => {
  const it = await open(t, { mode: "ready" });
  await it.studio();
  await it.mode("slow");
  const choose = async (name) => {
    await mkdir(path.join(it.home, name));
    await it.app.evaluate(({ dialog }, chosen) => { dialog.showOpenDialog = async () => ({ filePaths: [chosen] }); }, path.join(it.home, name));
    await it.act("choose-folder");
  };
  const starts = async () => (await it.calls()).filter((call) => / up |has started/.test(call)).map((call) => /--project-directory .*?(\w+) --progress/.exec(call)?.[1] ?? "started");
  await choose("one");
  await until(async () => (await starts()).length === 3);
  await choose("two");
  await it.studio();
  assert.deepEqual((await starts()).slice(2), ["one", "started", "two", "started"], "two at once get in each other's way");
});
