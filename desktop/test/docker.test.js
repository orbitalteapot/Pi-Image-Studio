// Finding Docker and understanding what it says, for all systems on any computer.

import assert from "node:assert/strict";
import { test } from "node:test";
import { diagnose, engines, environment, findDocker, isOlder } from "../src/docker.js";

const mac = { platform: "darwin", env: { PATH: "/usr/bin:/bin" }, home: "/Users/zoë" };
const windows = { platform: "win32", env: { Path: "C:\\Windows\\System32", ProgramFiles: "C:\\Program Files", LOCALAPPDATA: "C:\\Users\\Zoë\\AppData\\Local" }, home: "C:\\Users\\Zoë" };
const linux = { platform: "linux", env: { PATH: "/usr/bin" }, home: "/home/zoë" };
const only = (...files) => (file) => files.includes(file);

test("finds docker outside the short PATH of a graphical program", () => {
  for (const [on, file] of [
    [mac, "/usr/local/bin/docker"], [mac, "/opt/homebrew/bin/docker"], [mac, "/Users/zoë/.orbstack/bin/docker"], [mac, "/Users/zoë/.rd/bin/docker"],
    [mac, "/Applications/Docker.app/Contents/Resources/bin/docker"],
    [windows, "C:\\Program Files\\Docker\\Docker\\resources\\bin\\docker.exe"], [windows, "C:\\Users\\Zoë\\AppData\\Local\\Programs\\DockerDesktop\\resources\\bin\\docker.exe"],
    [windows, "C:\\Users\\Zoë\\.rd\\bin\\docker.exe"],
    [linux, "/usr/bin/docker"], [linux, "/snap/bin/docker"], [linux, "/home/zoë/bin/docker"],
  ]) assert.equal(findDocker(on, only(file)), file);
  for (const on of [mac, windows, linux]) assert.equal(findDocker(on, only()), null);
});

test("a docker in PATH comes first, and PI_STUDIO_DOCKER is the only one if it is set", () => {
  assert.equal(findDocker({ ...linux, env: { PATH: "/opt/mine:/usr/bin" } }, only("/usr/bin/docker", "/opt/mine/docker")), "/opt/mine/docker");
  const on = { ...linux, env: { ...linux.env, PI_STUDIO_DOCKER: "/nowhere/docker" } };
  assert.equal(findDocker(on, only("/usr/bin/docker")), null);
  assert.equal(findDocker(on, only("/nowhere/docker")), "/nowhere/docker");
});

test("other programs get a complete PATH, and nothing that belongs to the AppImage", () => {
  const { PATH, Path } = environment(windows);
  assert.equal(Path, undefined);
  assert.ok(PATH.startsWith("C:\\Windows\\System32;C:\\Program Files\\Docker\\Docker\\resources\\bin;"));
  const env = environment({ ...linux, env: { APPDIR: "/tmp/.mount_x", PATH: "/tmp/.mount_x:/usr/bin", LD_LIBRARY_PATH: "/tmp/.mount_x/usr/lib", XDG_DATA_DIRS: "/tmp/.mount_x/usr/share/:/usr/share" } });
  assert.ok(env.PATH.startsWith("/usr/bin:"));
  assert.equal(env.LD_LIBRARY_PATH, undefined);
  assert.equal(env.XDG_DATA_DIRS, "/usr/share");
});

test("compares versions", () => {
  for (const [version, than, older] of [["24.0.7", "25.0", true], ["25.0.0", "25.0", false], ["29.0.1", "25.0", false], ["v2.24.3\n", "2.24.4", true], ["2.24.4-desktop.1", "2.24.4", false],
    ["5.0", "2.24.4", false], ["2.9", "2.24.4", true], ["dev", "25.0", false]]) assert.equal(isOlder(version, than), older, version);
});

/** Answers instead of the real programs: a list of [text in the command, code, output, errors]. */
const fake = (...answers) => async (file, args) => {
  const [, code, out = "", err = ""] = answers.find(([text]) => [file, ...args].join(" ").includes(text)) ?? ["", null];
  return { code, out, err };
};
const server = (Version, Os = "linux") => ["version --format", 0, JSON.stringify({ Client: {}, Server: { Version, Os } })];
const noServer = (err) => ["version --format", 1, '{"Client":{},"Server":null}\n', err];

test("tells the problems with Docker apart", async () => {
  const compose = ["compose version", 0, "2.40.1\n"];
  const ask = (on, ...answers) => diagnose("docker", on, fake(...answers));
  assert.equal(await diagnose(null, linux), "missing");
  assert.equal(await ask(linux, server("29.0.1"), compose), "ready");
  assert.equal(await ask(linux, server("20.10.24"), compose), "old");
  assert.equal(await ask(linux, server("29.0.1"), ["compose version", 0, "2.20.0"]), "old");
  assert.equal(await ask(linux, server("29.0.1"), ["compose version", 1, "", "docker: 'compose' is not a docker command."]), "old");
  assert.equal(await ask(windows, server("29.0.1", "windows"), compose), "windowsContainers");
  assert.equal(await ask(linux, ["version --format", 0, '{"Client":{"Name":"Podman"}}', "Emulate Docker CLI using podman."]), "podman");
  assert.equal(await ask(linux, noServer("permission denied while trying to connect to the docker API at unix:///var/run/docker.sock")), "denied");
  assert.equal(await ask(linux, noServer("Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?")), "stopped");
  assert.equal(await ask(mac, noServer("request returned Internal Server Error for API route and version")), "stopped");
  assert.equal(await ask(mac), "stopped", "docker doesn't answer in time");
  assert.equal(await ask(mac, noServer("permission denied while trying to connect to the docker API at unix:///var/run/docker.sock")), "stopped", "another account started Docker");
  assert.equal(await diagnose("/snap/bin/docker", linux, fake(server("29.0.1"), compose)), "snap");
});

test("on Windows, sees that virtualisation or WSL is missing", async () => {
  const stopped = noServer("failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine; The system cannot find the file specified.");
  const ask = (virtual, wsl) => diagnose("docker", windows, fake(stopped, ["VirtualizationFirmwareEnabled", 0, virtual], ["wsl.exe", wsl]));
  assert.equal(await ask("False\r\nFalse\r\n", 1), "noVirtualisation");
  assert.equal(await ask("False\r\nTrue\r\n", 1), "noWsl");
  assert.equal(await ask("True\r\nFalse\r\n", 0), "stopped", "Windows says False when Hyper-V already uses it");
  assert.equal(await ask("", 0), "stopped", "nothing is known, so nothing is claimed");
});

test("starts the program that was used last", () => {
  const names = (on, context, ...files) => engines(on, context, only(...files)).map((engine) => engine.name);
  assert.deepEqual(names(mac, "orbstack", "/Applications/Docker.app", "/Applications/OrbStack.app"), ["OrbStack", "Docker Desktop"]);
  assert.deepEqual(names(mac, "", "/Applications/Docker.app", "/opt/homebrew/bin/colima"), ["Docker Desktop", "Colima"]);
  assert.deepEqual(engines(windows, "", only("C:\\Program Files\\Docker\\Docker\\Docker Desktop.exe"))[0].start, ["C:\\Program Files\\Docker\\Docker\\Docker Desktop.exe"]);
  assert.deepEqual(names(linux, "desktop-linux\n", "/opt/docker-desktop", "/usr/lib/systemd/system/docker.service"), ["Docker Desktop", "Docker"]);
  assert.deepEqual(names(linux, "default\n", "/opt/docker-desktop", "/usr/lib/systemd/system/docker.service"), ["Docker", "Docker Desktop"]);
  assert.deepEqual(names(linux, ""), []);
});
