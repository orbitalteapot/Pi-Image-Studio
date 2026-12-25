// The real app, with a pretended docker. PICTURES=folder saves what every screen looks like.

import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { mkdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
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

test("uses another port when the first one is taken", async (t) => {
  const it = await open(t, { mode: "taken" });
  const page = await it.studio();
  assert.notEqual(new URL(page.url()).port, "8180");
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
  await it.start.locator("#done", { hasText: "my-pi.img.xz" }).waitFor();
  await it.picture("done");
  assert.deepEqual([await it.menu("show-image"), await it.menu("open-imager")], [true, true]);
  await it.act("show-image");
  await until(async () => (await it.asked()).at(-1) === "The image isn't there any more");
  await mkdir(path.join(it.folder, "output"), { recursive: true });
  await writeFile(path.join(it.folder, "output/my-pi.img.xz"), "");
  await it.start.locator("#show").click();
  await until(async () => (await it.links()).at(-1) === path.join(it.folder, "output/my-pi.img.xz"));
  await it.start.locator("#imager").click();
  await until(async () => (await it.links()).at(-1) === "https://www.raspberrypi.com/software/");
  await it.start.locator("#close").click();
  await it.start.locator("#done").waitFor({ state: "hidden" });
  assert.equal(await it.menu("show-image"), false);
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
  await next.start.locator("#done", { hasText: "my-pi.img.xz" }).waitFor();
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
  const starts = async () => (await it.calls()).filter((call) => / up |has started/.test(call)).map((call) => /--project-directory .*?(\w+) --progress/.exec(call)?.[1] ?? call);
  await choose("one");
  await until(async () => (await starts()).length === 3);
  await choose("two");
  await it.studio();
  assert.deepEqual((await starts()).slice(2), ["one", "the container has started", "two", "the container has started"], "two at once get in each other's way");
});
