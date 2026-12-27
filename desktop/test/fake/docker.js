#!/usr/bin/env node
// Pretends to be docker. FAKE is a folder: "mode" says how it behaves, "calls" gets every command.

import { spawn } from "node:child_process";
import { appendFileSync, existsSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

const file = (name) => path.join(process.env.FAKE, name);
const args = process.argv.slice(2), command = args.join(" ");
const mode = existsSync(file("mode")) ? readFileSync(file("mode"), "utf8").trim() : "ready";
appendFileSync(file("calls"), `${command}\n`);

const fail = (text, code = 1) => { console.error(text); process.exit(code); };
/** The one that runs. */
function container() {
  try {
    const found = JSON.parse(readFileSync(file("container"), "utf8"));
    process.kill(found.pid, 0); // Only asks if it's there
    return found;
  } catch { return null; }
}

if (args[0] === "version") {
  if (mode === "stopped") fail("failed to connect to the docker API at unix:///var/run/docker.sock; check if the path is correct and if the daemon is running");
  if (mode === "denied") fail("permission denied while trying to connect to the docker API at unix:///var/run/docker.sock");
  console.log(JSON.stringify({ Client: {}, Server: { Version: mode === "old" ? "20.10.24" : "29.0.1", Os: mode === "windows" ? "windows" : "linux" } }));
} else if (command.startsWith("compose version")) console.log("5.0.0");
else if (args[0] === "context") console.log("default");
else if (args[0] === "image") {
  if (!existsSync(file("image"))) fail("Error: No such image: pi-image");
  console.log(readFileSync(file("image"), "utf8"));
} else if (args[0] === "inspect") {
  const { port, folder } = container();
  console.log(JSON.stringify([{ Config: { Labels: { "com.docker.compose.project.working_dir": folder } }, NetworkSettings: { Ports: { "8080/tcp": [{ HostPort: String(port) }] } } }]));
} else if (command.includes(" ps ")) { if (container()) console.log("0123456789ab"); }
else if (command.includes(" build ")) {
  // The lines of a real build, quicker
  for (const line of readFileSync(path.join(import.meta.dirname, "build.txt"), "utf8").split("\n")) {
    if (mode === "offline" && line.includes("FROM")) fail("failed to solve: debian:trixie-slim: failed to resolve source metadata: dial tcp: lookup registry-1.docker.io: no such host");
    if (mode === "full" && line.includes("exporting")) fail("failed to solve: write /var/lib/docker/tmp: no space left on device");
    if (mode === "broken" && line.includes("[2/7]")) fail("something new");
    console.error(line);
    if (line.includes("[2/7]") && mode === "slow") await sleep(3000);
    await sleep(mode === "slow" ? 8 : 0);
  }
  writeFileSync(file("image"), process.env.PI_STUDIO_VERSION);
} else if (command.includes(" up ")) {
  const port = Number(process.env.PI_STUDIO_PORT);
  if (mode === "slow") await sleep(1500);
  if (mode === "taken" && port === 8180) fail("Bind for 127.0.0.1:8180 failed: port is already allocated");
  const child = spawn(process.execPath, [path.join(import.meta.dirname, "studio.js"), String(port)], { detached: true, stdio: "ignore" });
  child.unref();
  if (container()) process.kill(container().pid); // The container is replaced
  writeFileSync(file("container"), JSON.stringify({ port, pid: child.pid, folder: args[args.indexOf("--project-directory") + 1] }));
  appendFileSync(file("calls"), `the container has started on ${port}\n`);
} else if (/ (stop|down) /.test(`${command} `)) {
  if (mode === "slow") await sleep(1500);
  if (container()) process.kill(container().pid);
  rmSync(file("container"), { force: true });
}
