// Finds Docker, tells what is wrong with it, and starts it.

import { spawn } from "node:child_process";
import { accessSync, constants, existsSync, statSync } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";

// Dockerfile adds a Git repository (Docker 25), and compose.desktop.yaml uses !override (Compose 2.24.4)
export const OLDEST_DOCKER = "25.0";
export const OLDEST_COMPOSE = "2.24.4";

const POWERSHELL = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command"];

export const computer = () => ({ platform: process.platform, env: process.env, home: homedir() });

/** Programs opened from the Dock or the Start menu get a short PATH, so these folders are searched as well. */
export function usualFolders({ platform, env, home }) {
  if (platform === "win32") {
    const programs = env.ProgramW6432 ?? env.ProgramFiles ?? "C:\\Program Files";
    const own = `${env.LOCALAPPDATA ?? `${home}\\AppData\\Local`}\\Programs`;
    return [`${programs}\\Docker\\Docker\\resources\\bin`, `${own}\\DockerDesktop\\resources\\bin`, `${home}\\.rd\\bin`,
      `${own}\\Rancher Desktop\\resources\\resources\\win32\\bin`, `${programs}\\Rancher Desktop\\resources\\resources\\win32\\bin`];
  }
  if (platform === "darwin") {
    return ["/usr/local/bin", "/opt/homebrew/bin", `${home}/.docker/bin`, `${home}/.orbstack/bin`, `${home}/.rd/bin`, "/opt/local/bin",
      "/Applications/Docker.app/Contents/Resources/bin", `${home}/Applications/Docker.app/Contents/Resources/bin`,
      "/Applications/OrbStack.app/Contents/MacOS/xbin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"];
  }
  return ["/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin", "/snap/bin", `${home}/bin`, `${home}/.docker/bin`, `${home}/.rd/bin`,
    "/opt/docker-desktop/bin", "/home/linuxbrew/.linuxbrew/bin"];
}

/** The environment for programs we start. Docker looks for its own helpers in PATH too. */
export function environment(on = computer()) {
  const windows = on.platform === "win32", separator = windows ? ";" : ":";
  const env = {}, folders = [];
  for (const [name, value] of Object.entries(on.env)) {
    if (/^path$/i.test(name) && (windows || name === "PATH")) folders.push(...value.split(separator));
    // An AppImage points to its own libraries, which other programs can't use
    else if (on.env.APPDIR && ["LD_LIBRARY_PATH", "XDG_DATA_DIRS", "GSETTINGS_SCHEMA_DIR"].includes(name)) {
      const others = value.split(":").filter((folder) => folder && !folder.startsWith(on.env.APPDIR));
      if (others.length) env[name] = others.join(":");
    } else env[name] = value;
  }
  const mine = on.env.APPDIR;
  env.PATH = [...new Set([...folders, ...usualFolders(on)])].filter((folder) => folder && !(mine && folder.startsWith(mine))).join(separator);
  return env;
}

export function isProgram(file) {
  try {
    accessSync(file, constants.X_OK);
    return statSync(file).isFile();
  } catch { return false; }
}

/** PI_STUDIO_DOCKER is for a docker in an unusual place, and for tests. */
export function findDocker(on = computer(), exists = isProgram) {
  if (on.env.PI_STUDIO_DOCKER) return exists(on.env.PI_STUDIO_DOCKER) ? on.env.PI_STUDIO_DOCKER : null;
  const { join } = on.platform === "win32" ? path.win32 : path.posix;
  const [separator, name] = on.platform === "win32" ? [";", "docker.exe"] : [":", "docker"];
  return environment(on).PATH.split(separator).map((folder) => join(folder, name)).find(exists) ?? null;
}

/** Runs a program. It never throws: code is null if it couldn't start or took too long. */
export function run(file, args, { timeout = 30_000, onLine, signal, env = environment(), cwd = homedir() } = {}) {
  return new Promise((resolve) => {
    let out = "", err = "", rest = "", ended = false;
    const child = spawn(file, args, { env, cwd, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
    const finish = (code) => {
      if (ended) return;
      ended = true;
      clearTimeout(timer);
      signal?.removeEventListener("abort", stop);
      if (rest) onLine?.(rest);
      resolve({ code, out, err });
    };
    const stop = () => {
      // On Windows the programs that docker started itself would go on
      if (process.platform === "win32" && child.pid) spawn("taskkill", ["/pid", String(child.pid), "/T", "/F"], { windowsHide: true }).on("error", () => {});
      else child.kill();
      finish(null);
    };
    const timer = timeout ? setTimeout(stop, timeout) : undefined;
    const read = (text) => {
      if (!onLine) return;
      const lines = (rest + text).split(/\r?\n/);
      rest = lines.pop();
      lines.forEach(onLine);
    };
    child.stdout.setEncoding("utf8").on("data", (text) => { out += text; read(text); });
    child.stderr.setEncoding("utf8").on("data", (text) => { err += text; read(text); });
    child.on("error", (error) => { err += error.message; finish(null); });
    child.on("close", finish);
    if (signal?.aborted) stop();
    signal?.addEventListener("abort", stop);
  });
}

/** True if a version is older. Versions that aren't numbers, such as "dev", are never too old. */
export function isOlder(version, than) {
  const numbers = (text) => (/\d+(\.\d+)*/.exec(text)?.[0] ?? "999").split(".").map(Number);
  const [a, b] = [numbers(version), numbers(than)];
  for (let i = 0; i < b.length; i++) if ((a[i] ?? 0) !== b[i]) return (a[i] ?? 0) < b[i];
  return false;
}

/** "ready", or the name of a screen in messages.js. */
export async function diagnose(docker, on = computer(), start = run) {
  if (!docker) return "missing";
  if (on.platform === "linux" && docker.startsWith("/snap/")) return "snap"; // It can't read our files
  const answer = await start(docker, ["version", "--format", "{{json .}}"]);
  if (/podman/i.test(answer.out + answer.err)) return "podman";
  let server;
  try { server = JSON.parse(answer.out).Server; } catch { /* It says what is wrong on the other stream */ }
  if (!server) {
    // On a Mac it only means that Docker was last used by another person
    if (on.platform !== "darwin" && /permission denied|access is denied/i.test(answer.err)) return "denied";
    return on.platform === "win32" ? windowsProblem(start) : "stopped";
  }
  if (server.Os === "windows") return "windowsContainers";
  if (isOlder(server.Version, OLDEST_DOCKER)) return "old";
  const compose = await start(docker, ["compose", "version", "--short"]);
  return compose.code !== 0 || isOlder(compose.out, OLDEST_COMPOSE) ? "old" : "ready";
}

/** Docker Desktop doesn't start without these. Both answers are the same in every language of Windows. */
async function windowsProblem(start) {
  const [file, ...args] = POWERSHELL;
  const virtual = await start(file, [...args, "[bool](Get-CimInstance Win32_ComputerSystem).HypervisorPresent; "
    + "[bool]((Get-CimInstance Win32_Processor).VirtualizationFirmwareEnabled -contains $true)"]);
  if (/^False\s+False\s*$/.test(virtual.out)) return "noVirtualisation";
  return (await start("wsl.exe", ["--status"])).code === 0 ? "stopped" : "noWsl";
}

/** The programs that can run Docker on this computer, the one that was used last first. */
export function engines(on = computer(), context = "", exists = existsSync) {
  const { platform, env, home } = on;
  let all;
  if (platform === "win32") {
    const programs = env.ProgramW6432 ?? env.ProgramFiles ?? "C:\\Program Files", own = `${env.LOCALAPPDATA ?? `${home}\\AppData\\Local`}\\Programs`;
    const app = (name, context, ...files) => files.map((file) => ({ name, context, file, start: [file] }));
    all = [...app("Docker Desktop", "desktop", `${programs}\\Docker\\Docker\\Docker Desktop.exe`, `${own}\\DockerDesktop\\Docker Desktop.exe`),
      ...app("Rancher Desktop", "rancher", `${own}\\Rancher Desktop\\Rancher Desktop.exe`, `${programs}\\Rancher Desktop\\Rancher Desktop.exe`)];
  } else if (platform === "darwin") {
    const app = (name, context, file) => ["/Applications", `${home}/Applications`].map((folder) => `${folder}/${file}`)
      .map((file) => ({ name, context, file, start: ["/usr/bin/open", "-a", file] }));
    all = [...app("Docker Desktop", "desktop", "Docker.app"), ...app("OrbStack", "orbstack", "OrbStack.app"), ...app("Rancher Desktop", "rancher", "Rancher Desktop.app"),
      ...["/opt/homebrew/bin/colima", "/usr/local/bin/colima"].map((file) => ({ name: "Colima", context: "colima", file, start: [file, "start"] }))];
  } else {
    all = [{ name: "Docker Desktop", context: "desktop", file: "/opt/docker-desktop", start: ["systemctl", "--user", "start", "docker-desktop"] },
      ...["/usr/lib/systemd/system/docker.service", "/lib/systemd/system/docker.service", "/etc/systemd/system/docker.service"]
        .map((file) => ({ name: "Docker", context: "default", file, start: ["systemctl", "start", "docker"] }))]; // Linux asks for the password in a window
  }
  const matches = (engine) => (context.includes(engine.context) ? 0 : 1);
  return all.filter((engine) => exists(engine.file)).sort((a, b) => matches(a) - matches(b));
}

export async function startDocker(docker) {
  const context = docker ? (await run(docker, ["context", "show"])).out : "";
  const [engine] = engines(computer(), context);
  if (!engine) return false;
  const [file, ...args] = engine.start;
  if (process.platform === "win32") {
    spawn(file, args, { env: environment(), detached: true, stdio: "ignore" }).on("error", () => {}).unref();
    return true;
  }
  return (await run(file, args, { timeout: 300_000 })).code === 0;
}

/** Adds this account to the group that may use Docker. Linux asks for the password in a window. */
export async function allowDocker(user) {
  return (await run("pkexec", ["usermod", "--append", "--groups", "docker", user], { timeout: 300_000 })).code === 0;
}

/** Windows asks for permission itself. */
export async function installWsl() {
  const [file, ...args] = POWERSHELL;
  return (await run(file, [...args, "Start-Process wsl.exe -ArgumentList '--install --no-distribution' -Verb RunAs -Wait"], { timeout: 0 })).code === 0;
}
