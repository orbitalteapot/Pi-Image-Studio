// Folders, ports, progress, messages and Raspberry Pi Imager.

import assert from "node:assert/strict";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import net from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { defaultFolder, prepareFolder, projectIn } from "../src/folder.js";
import { command, findImager, listFor } from "../src/imager.js";
import { distroFrom, dockerPage, screen, SCREENS } from "../src/messages.js";
import { freePort, isFree, madeBy, Progress, reason, versionOf } from "../src/studio.js";
import { isNewer, lookForUpdate, newest, newsIn } from "../src/updates.js";

const ROOT = path.join(import.meta.dirname, "../..");

async function temporary(t) {
  const folder = await mkdtemp(path.join(tmpdir(), "Pi Studio é "));
  t.after(() => rm(folder, { recursive: true, force: true }));
  return folder;
}

test("the project folder is in Documents, but not in the cloud", () => {
  const windows = { platform: "win32", home: "C:\\Users\\Zoë", documents: "C:\\Users\\Zoë\\Documents", env: { OneDrive: "C:\\Users\\Zoë\\OneDrive" } };
  assert.equal(defaultFolder(windows), "C:\\Users\\Zoë\\Documents\\Pi Image Studio");
  assert.equal(defaultFolder({ ...windows, documents: "C:\\Users\\Zoë\\OneDrive\\Dokumente" }), "C:\\Users\\Zoë\\Pi Image Studio");
  assert.equal(defaultFolder({ ...windows, documents: "D:\\Documents" }), "D:\\Documents\\Pi Image Studio");
  assert.equal(defaultFolder({ ...windows, documents: "\\\\server\\zoë\\Documents" }), "C:\\Users\\Zoë\\Pi Image Studio");
  assert.equal(defaultFolder({ platform: "darwin", home: "/Users/zoë", documents: "/Users/zoë/Documents", env: {} }), "/Users/zoë/Pi Image Studio");
  assert.equal(defaultFolder({ platform: "linux", home: "/home/zoë", documents: "/home/zoë/Dokumente", env: {} }), "/home/zoë/Dokumente/Pi Image Studio");
});

test("a new folder gets the template, and later nothing in it changes", async (t) => {
  const folder = path.join(await temporary(t), "Pi Image Studio");
  await prepareFolder(folder, ROOT);
  const packages = path.join(folder, "customize/packages.txt");
  assert.equal(await readFile(packages, "utf8"), await readFile(path.join(ROOT, "customize/packages.txt"), "utf8"));
  await writeFile(packages, "cowsay\n");
  await writeFile(path.join(folder, "config.env"), "APPS=\"git\"\n");
  await writeFile(path.join(folder, "config.example.env"), "# From an older app\n");
  await rm(path.join(folder, "customize/setup.sh"));
  await prepareFolder(folder, ROOT);
  assert.equal(await readFile(packages, "utf8"), "cowsay\n");
  assert.equal(await readFile(path.join(folder, "config.env"), "utf8"), "APPS=\"git\"\n");
  assert.equal(await readFile(path.join(folder, "config.example.env"), "utf8"), await readFile(path.join(ROOT, "config.example.env"), "utf8"), "it explains the settings of this app");
  await assert.rejects(readFile(path.join(folder, "customize/setup.sh")), "a file that someone removed stays away");
  await rm(path.join(folder, "customize/apps"), { recursive: true });
  await prepareFolder(folder, ROOT);
  assert.ok(await readFile(path.join(folder, "customize/apps/README.md")), "a newer app can have new folders");
});

test("a chosen folder is used itself, unless there are other things in it", async (t) => {
  const folder = await temporary(t);
  assert.equal(await projectIn(folder), folder);
  await writeFile(path.join(folder, "holiday.jpg"), "");
  assert.equal(await projectIn(folder), path.join(folder, "Pi Image Studio"));
  await mkdir(path.join(folder, "customize"));
  assert.equal(await projectIn(folder), folder);
});

test("finds a free port", async (t) => {
  assert.equal(await freePort([], async () => true), 8080);
  assert.equal(await freePort([8080], async (port) => port !== 8081), 8082);
  assert.equal(await freePort([], async () => false), 0);
  const server = net.createServer().listen(0, "0.0.0.0"); // On all addresses, not only on 127.0.0.1
  await new Promise((resolve) => server.on("listening", resolve));
  t.after(() => server.close());
  assert.equal(await isFree(server.address().port), false);
});

test("shows how far the first start is", async () => {
  const progress = new Progress(), seen = [];
  for (const line of (await readFile(path.join(import.meta.dirname, "fake/build.txt"), "utf8")).split("\n")) {
    progress.add(line);
    const { done, steps } = progress.state;
    seen.push([done, steps.findIndex((step) => step.state === "current")]);
  }
  for (let i = 1; i < seen.length; i++) assert.ok(seen[i][0] >= seen[i - 1][0] && seen[i][1] >= seen[i - 1][1], `line ${i}`);
  assert.deepEqual([...new Set(seen.map(([, step]) => step))], [0, 1, 2, 3, 4]);
  assert.ok(seen.at(-1)[0] > 0.95 && seen.at(-1)[0] < 1);
});

test("explains errors", () => {
  for (const [output, name] of [
    ["failed to solve: write /x: no space left on device", "diskFull"],
    ["Bind for 127.0.0.1:8080 failed: port is already allocated", "port"],
    ["ports are not available: exposing port TCP 127.0.0.1:8080 -> 127.0.0.1:0: listen tcp4 127.0.0.1:8080: bind: address already in use", "port"],
    ["Error response from daemon: mounts denied: \nThe path /Volumes/x is not shared from the host and is not known to Docker.", "folder"],
    ["failed to do request: Head \"https://registry-1.docker.io/v2/\": dial tcp: lookup registry-1.docker.io: no such host", "offline"],
    ["Err:1 http://deb.debian.org/debian trixie InRelease\n  Temporary failure resolving 'deb.debian.org'", "offline"],
    ["something new", "failed"],
  ]) assert.equal(reason(output), name, output);
});

test("every screen is complete on every system", () => {
  for (const platform of ["win32", "darwin", "linux"]) for (const name of SCREENS) {
    const { title, text, button, busy, progress, log } = screen(name, { platform, arch: "arm64", folder: "/somewhere" });
    assert.ok(title && text, name);
    assert.ok(button || busy || progress !== undefined || log, `${name} leaves someone without anything to do`);
    assert.doesNotMatch(title + text, /undefined|—/);
  }
  assert.match(screen("closed", { wasBuilding: "kernel" }).text, /^Your kernel wasn't finished/);
  assert.match(screen("denied", { platform: "linux", refused: "zoë" }).steps.join(), /docker zoë,/);
});

test("opens the right download page", () => {
  const page = (platform, arch, distro) => dockerPage({ platform, arch, distro });
  assert.match(page("darwin", "arm64").choose, /Apple silicon/);
  assert.match(page("darwin", "x64").choose, /Intel/);
  assert.match(page("win32", "arm64").choose, /Arm/);
  assert.equal(page("linux", "x64", distroFrom('NAME="Linux Mint"\nID=linuxmint\nID_LIKE="ubuntu debian"\n')).url, "https://docs.docker.com/engine/install/ubuntu/");
  assert.equal(page("linux", "arm64", distroFrom("ID=debian\n")).url, "https://docs.docker.com/engine/install/debian/");
  assert.equal(page("linux", "x64", distroFrom("ID=arch\n")).url, "https://docs.docker.com/engine/install/");
});

test("the version changes with the files", async (t) => {
  const folder = await temporary(t);
  await mkdir(path.join(folder, "builder/apps"), { recursive: true });
  await writeFile(path.join(folder, "Dockerfile"), "FROM debian");
  await writeFile(path.join(folder, "builder/apps/a.sh"), "1");
  const before = await versionOf(folder);
  assert.equal(await versionOf(folder), before);
  await writeFile(path.join(folder, "builder/apps/a.sh"), "2");
  assert.notEqual(await versionOf(folder), before);
});

test("finds Raspberry Pi Imager and gives it the image", () => {
  const only = (file) => (other) => file === other;
  assert.equal(findImager({ platform: "darwin", env: {}, home: "/Users/z" }, only("/Applications/Raspberry Pi Imager.app")), "/Applications/Raspberry Pi Imager.app");
  assert.equal(findImager({ platform: "win32", env: { ProgramFiles: "C:\\Program Files" }, home: "" }, only("C:\\Program Files\\Raspberry Pi Ltd\\Imager\\rpi-imager.exe")), "C:\\Program Files\\Raspberry Pi Ltd\\Imager\\rpi-imager.exe");
  assert.equal(findImager({ platform: "linux", env: {}, home: "/home/z" }, () => false), null);
  assert.deepEqual(command("/usr/bin/rpi-imager", "/l", "linux"), ["/usr/bin/rpi-imager", "--repo", "/l"]);
  assert.deepEqual(command("/snap/bin/rpi-imager", "/l", "linux"), ["/snap/bin/rpi-imager"]);
  const { os_list: [system], imager } = listFor(path.join(path.sep, "home", "zoë", "Pi Image Studio", "output", "my pi.img.xz"));
  assert.match(system.url, /^file:\/\/\/.*Pi%20Image%20Studio\/output\/my%20pi\.img\.xz$/);
  assert.equal(imager.devices.length, 1, "Imager has nothing to choose without a device");
  assert.equal(system.init_format, undefined, "Imager would ask for settings that are already in the image");
});

test("knows what a build made", () => {
  assert.deepEqual(madeBy({ type: "done", image: "my-pi.img.xz", megabytes: 600 }), { file: "my-pi.img.xz", kernel: false });
  assert.deepEqual(madeBy({ type: "done", kernel: ["linux-image-a.deb", "linux-image-b.deb"] }), { file: path.join("kernel", "linux-image-a.deb"), kernel: true });
  assert.deepEqual(madeBy({ type: "done", kernel: ["../../a.deb"] }).file, path.join("kernel", "a.deb"));
  assert.deepEqual(madeBy({ type: "done", kernel: [] }), { file: "kernel", kernel: true });
});

test("puts versions in the right order", () => {
  const order = ["0.9.9", "1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.0.1", "1.9.0", "1.10.0", "2.0.0", "10.0.0"];
  order.forEach((a, i) => order.forEach((b, j) => assert.equal(isNewer(a, b), i > j, `${a} and ${b}`)));
  for (const strange of ["", "1.2", "v2.0.0", "2.0.0/../..", "2.0.0 ", "2.0.0-", "2.0.0-a..b", "9".repeat(400), "1.0.0\n2.0.0", undefined]) assert.equal(isNewer(strange, "1.0.0"), false, strange);
});

test("finds the newest version of the app between the images", () => {
  const release = (tag_name, more) => ({ tag_name, draft: false, prerelease: false, body: "", ...more });
  const list = [release("images-2030-01-01"), release("app-1.2.0"), release("app-1.10.0"), release("app-3.0.0", { draft: true }), release("app-2.0.0", { prerelease: true }), release("app-2.0.0-beta.1")];
  assert.equal(newest(list, "1.1.0").version, "1.10.0");
  assert.equal(newest(list, "1.10.0"), null);
  assert.equal(newest(list, "2.0.0-alpha").version, "2.0.0", "someone with an early version hears about the next one");
  for (const strange of [null, {}, "x", [], [null], [{}], [{ tag_name: "app-<b>" }]]) assert.equal(newest(strange, "1.1.0"), null);
});

test("shows what is new as short, plain text", async () => {
  const notes = "Intro\n- not this\n\n## What’s new in 1.1\r\n\r\n- **Your own** `kernel`, see [the page](https://example.com/a). It has 1.5 more\r\n* two.\n  - \u202eevil\u0007 text\n-no\n\n## Download\n- nor this";
  assert.deepEqual(newsIn(notes), ["Your own kernel, see the page", "two", "evil text"]);
  assert.deepEqual(newsIn(undefined), []);
  assert.deepEqual(newsIn({}), []);
  const [long] = newsIn(`# What's new\n- ${"word ".repeat(500)}`);
  assert.ok(long.length <= 120 && long.endsWith("…"));
  const before = Date.now();
  newsIn(`## What's new\n${`- ${"[(".repeat(200)}\n`.repeat(200)}`);
  assert.ok(Date.now() - before < 1000);
  const ours = newsIn(await readFile(path.join(ROOT, "desktop/RELEASE.md"), "utf8"));
  assert.ok(ours.length >= 3 && ours.every((point) => !point.endsWith("…")), "the notes of this version fit in the notice of the one before");
});

test("doesn't read an endless answer", async () => {
  const answer = (parts) => async () => ({ ok: true, body: (async function* () { for (let i = 0; i < parts; i++) yield new Uint8Array(1_000_000).fill(32); yield Buffer.from("[]"); })() });
  assert.equal(await lookForUpdate(answer(1), "1.0.0"), null);
  await assert.rejects(lookForUpdate(answer(Infinity), "1.0.0"));
  await assert.rejects(lookForUpdate(async () => ({ ok: false, status: 403 }), "1.0.0"));
});
