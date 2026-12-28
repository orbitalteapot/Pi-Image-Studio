// Pretends to be Studio in its container. What is added to the file "events" is sent as something the build says.

import { existsSync, readFileSync, writeFileSync } from "node:fs";
import http from "node:http";
import path from "node:path";

const events = path.join(process.env.FAKE, "events");
if (!existsSync(events)) writeFileSync(events, "");
// After the test. One that stays keeps the connections of the app open, and then the tests never end
setInterval(() => existsSync(process.env.FAKE) || process.exit(), 200);
const read = () => readFileSync(events, "utf8").split("\n").filter(Boolean).map((line, i) => ({ id: i + 1, ...JSON.parse(line) }));

http.createServer((request, response) => {
  response.setHeader("Server", "PiImageStudio");
  // The app can send its page here through a proxy, and then the whole address is in the request
  if (new URL(request.url, "http://studio").pathname !== "/api/build/events") {
    response.setHeader("Content-Type", "text/html");
    return response.end(`<!DOCTYPE html><title>Pi Image Studio</title><h1>Studio</h1>
      <a id="local" href="/other">here</a> <a id="away" href="https://example.com/">away</a> <a id="blank" href="https://example.com/new" target="_blank">new</a> <a id="guide" href="api/images/guide?file=a.img" target="_blank">guide</a>
      <input id="name"><script>addEventListener("beforeunload", (e) => { if (document.getElementById("name").value) e.preventDefault(); });</script>`);
  }
  response.setHeader("Content-Type", "text/event-stream");
  let last = Number(request.headers["last-event-id"] ?? 0);
  const state = { started: "running" }[read().at(-1)?.type] ?? read().at(-1)?.type ?? "idle";
  const send = (event) => response.write(`data: ${JSON.stringify(event)}\n\n`);
  send({ type: "hello", now: Date.now() / 1000, state });
  const timer = setInterval(() => {
    for (const event of read()) if (event.id > last) { send(event); last = event.id; }
  }, 50);
  request.on("close", () => clearInterval(timer));
}).listen(Number(process.argv[2]), "127.0.0.1");
