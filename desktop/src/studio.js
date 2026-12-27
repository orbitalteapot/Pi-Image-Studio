// Runs Studio with the project's own compose.yaml, and listens to what its builds say.

import { createHash } from "node:crypto";
import { readdir, readFile } from "node:fs/promises";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { environment, run } from "./docker.js";

const HOST = "127.0.0.1";
const LABEL = "studio.files";
export const FIRST_PORT = Number(process.env.PI_STUDIO_PORT) || 8080; // The first one to try

// ---- Ports ----

/** Another program can use a port on all addresses, and some systems then still let us use it on 127.0.0.1. */
export async function isFree(port) {
  const answered = await new Promise((resolve) => {
    const socket = net.connect({ host: HOST, port, timeout: 1000 });
    socket.on("connect", () => { socket.destroy(); resolve(true); }).on("error", () => resolve(false)).on("timeout", () => { socket.destroy(); resolve(true); });
  });
  return !answered && await new Promise((resolve) => {
    const server = net.createServer().on("error", () => resolve(false));
    server.listen(port, HOST, () => server.close(() => resolve(true)));
  });
}

export async function freePort(skip = [], free = isFree, first = FIRST_PORT) {
  for (let port = first; port < first + 20; port++) if (!skip.includes(port) && await free(port)) return port;
  return 0; // Docker picks one
}

// ---- What went wrong ----

/** The name of a screen in messages.js that explains why a command failed. */
export function reason(output) {
  if (/no space left on device|disk quota exceeded|not enough free space/i.test(output)) return "diskFull";
  if (/port is already allocated|ports are not available|address already in use|bind: An attempt was made/i.test(output)) return "port";
  if (/mounts denied|not shared from the host|is not a known to Docker|error while creating mount source path/i.test(output)) return "folder";
  if (/no such host|could not resolve|temporary failure (in name resolution|resolving)|network is unreachable|no route to host|i\/o timeout|TLS handshake timeout|failed to resolve source metadata|could not connect to|failed to fetch|dial tcp|unable to access/i.test(output)) return "offline";
  return "failed";
}

// ---- The first start ----

const STEPS = [
  { key: "system", label: "Download a small Linux system", weight: 15 },
  { key: "tools", label: "Install the tools", weight: 120 },
  { key: "pigen", label: "Get Raspberry Pi's build tool", weight: 15 },
  { key: "pack", label: "Put everything together", weight: 40 },
  { key: "open", label: "Open Studio", weight: 5 },
];

/** Turns the lines of "docker compose build" into the steps above. */
export class Progress {
  part = Object.fromEntries(STEPS.map((step) => [step.key, 0]));
  parts = new Map(); // BuildKit's number of a part: its step
  layers = new Map();
  packages = 0;
  touched = 0;

  add(line) {
    const [, id, text] = /^#(\d+) (.*)/.exec(line.trim()) ?? [];
    if (!id) return;
    const command = /^\[(?:\w+ )?\d+\/\d+\] (.*)/.exec(text)?.[1] ?? "";
    if (command.startsWith("FROM ")) this.parts.set(id, "system");
    else if (command.startsWith("RUN apt-get")) this.parts.set(id, "tools");
    else if (command.startsWith("ADD ")) this.parts.set(id, "pigen");
    else if (command || text.startsWith("exporting to image")) this.parts.set(id, "pack");
    const step = this.parts.get(id);
    if (step) this[step](text, /^(DONE|CACHED)/.test(text));
  }

  // BuildKit says that the base system is done before it has been downloaded. It is there when the next step does something
  system(text) {
    const [, layer, done, total] = /^(sha256:\w+) ([\d.]+)[kM]?B \/ ([\d.]+)MB/.exec(text) ?? [];
    if (!layer) return;
    this.layers.set(layer, [Number(done), Number(total)]);
    const sum = (i) => [...this.layers.values()].reduce((all, sizes) => all + sizes[i], 0);
    this.set("system", 0.95 * sum(0) / sum(1));
  }

  tools(text, done) {
    if (done || /^\d/.test(text)) this.set("system", 1);
    if (done) this.set("tools", 1);
    this.packages ||= Number(/ (\d+) newly installed/.exec(text)?.[1] ?? 0);
    if (this.packages && /^[\d.]+ (Get:|Unpacking |Setting up )/.test(text)) this.set("tools", Math.min(0.98, ++this.touched / (3 * this.packages)));
  }

  pigen(_text, done) { if (done) this.set("pigen", Math.min(0.9, this.part.pigen + 0.2)); }

  pack(text, done) {
    for (const before of ["system", "tools", "pigen"]) this.set(before, 1);
    if (/^exporting layers .*done/.test(text)) this.set("pack", 0.7);
    else if (text.startsWith("exporting")) this.set("pack", 0.4);
    else if (done) this.set("pack", this.part.pack < 0.4 ? this.part.pack + 0.1 : 1);
  }

  set(step, part) { this.part[step] = Math.max(this.part[step], part); }

  /** The image was made. */
  finish() { for (const key of ["system", "tools", "pigen", "pack"]) this.part[key] = 1; }

  get state() {
    const total = STEPS.reduce((sum, step) => sum + step.weight, 0);
    const current = STEPS.find((step) => this.part[step.key] < 1)?.key;
    return {
      done: STEPS.reduce((sum, step) => sum + step.weight * this.part[step.key], 0) / total,
      steps: STEPS.map(({ key, label }) => ({ label, state: this.part[key] >= 1 ? "done" : key === current ? "current" : "" })),
    };
  }
}

// ---- Docker ----

/** Changes when the files in the app change, so that an update makes a new container. */
export async function versionOf(files) {
  const hash = createHash("sha256");
  const add = async (name) => hash.update(`${name}\0`).update(await readFile(path.join(files, name))).update("\0");
  await add("Dockerfile");
  const names = (await readdir(path.join(files, "builder"), { recursive: true, withFileTypes: true })).filter((entry) => entry.isFile())
    .map((entry) => path.relative(files, path.join(entry.parentPath, entry.name)).replaceAll("\\", "/"));
  for (const name of names.sort()) if (!name.includes("__pycache__")) await add(name);
  return hash.digest("hex").slice(0, 16);
}

export class Studio {
  /** files is the project as it is in the app, and changes is compose.desktop.yaml. */
  constructor(docker, files, changes) { [this.docker, this.files, this.changes] = [docker, files, changes]; }

  compose(args, { folder, port = 8080, version = "", ...options } = {}) {
    const files = [path.join(this.files, "compose.yaml"), this.changes].flatMap((file) => ["--file", file]);
    const env = { ...environment(), PI_STUDIO_FILES: this.files, PI_STUDIO_PORT: String(port), PI_STUDIO_VERSION: version };
    return run(this.docker, ["compose", ...files, "--project-directory", folder ?? this.files, "--progress", "plain", ...args], { env, timeout: 0, ...options });
  }

  /** The container of an earlier start, also one from "docker compose up" in a terminal. */
  async running() {
    const id = (await this.compose(["ps", "--quiet", "studio"])).out.trim().split("\n")[0];
    if (!id) return null;
    try {
      const [{ Config, NetworkSettings }] = JSON.parse((await run(this.docker, ["inspect", id])).out);
      const port = Number(NetworkSettings.Ports["8080/tcp"][0].HostPort);
      return { port, folder: Config.Labels["com.docker.compose.project.working_dir"], building: (await probe(port))?.state === "running" };
    } catch { return null; }
  }

  async hasImage(version) {
    const [, image] = /^ *image: *(\S+)/m.exec(await readFile(path.join(this.files, "compose.yaml"), "utf8"));
    const answer = await run(this.docker, ["image", "inspect", "--format", `{{index .Config.Labels "${LABEL}"}}`, image]);
    return answer.code === 0 && answer.out.trim() === version;
  }

  build(version, options) { return this.compose(["build", "studio"], { version, ...options }); }
  start(options) { return this.compose(["up", "--detach", "--no-build", "studio"], options); }

  /** On some computers a folder that Docker may not see is simply empty. */
  async seesFolder(options) {
    return (await this.compose(["exec", "--no-TTY", "studio", "test", "-d", "/project/customize"], options)).code === 0;
  }

  /** compose.yaml gives a build a minute to clean up. */
  stop() { return this.compose(["stop", "studio"], { timeout: 90_000 }); }
  removeSaved() { return this.compose(["down", "--volumes"], { timeout: 180_000 }); }
}

// ---- Talking to Studio ----

/** Opens the stream with everything a build says. onEvent gets one object at a time. */
export function listen(port, onEvent, onEnd, last = 0) {
  let rest = "";
  const request = http.get({ host: HOST, port, path: "/api/build/events", headers: { "Last-Event-ID": String(last) }, timeout: 40_000 }, (response) => {
    if (response.statusCode !== 200 || !response.headers.server?.startsWith("PiImageStudio")) return request.destroy();
    response.setEncoding("utf8").on("data", (text) => {
      const parts = (rest + text).split("\n\n");
      rest = parts.pop();
      for (const part of parts) {
        const data = part.split("\n").find((line) => line.startsWith("data: "));
        if (data) onEvent(JSON.parse(data.slice(6)));
      }
    });
  });
  let ended = false;
  const end = () => { if (!ended) { ended = true; onEnd(); } };
  request.on("timeout", () => request.destroy()).on("error", end).on("close", end); // Studio sends something every 15 seconds
  return () => { ended = true; request.destroy(); };
}

/** What a build made: {file, kernel}, with the file in the output folder. Building only the kernel gives packages instead of an image. */
export function madeBy({ image, kernel }) {
  if (image) return { file: image, kernel: false };
  return { file: path.join("kernel", ...(kernel ?? []).slice(0, 1).map((name) => path.basename(name))), kernel: true };
}

/** Studio's first words, {state: "idle"}, or null if nothing answers. */
export function probe(port) {
  return new Promise((resolve) => {
    const close = listen(port, (event) => { close(); clearTimeout(timer); resolve(event); }, () => { clearTimeout(timer); resolve(null); });
    const timer = setTimeout(() => { close(); resolve(null); }, 5000);
  });
}

export async function answers(port, { seconds = 60, signal } = {}) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end && !signal?.aborted;) {
    if (await probe(port)) return true;
    await new Promise((resolve) => setTimeout(resolve, 300));
  }
  return false;
}
