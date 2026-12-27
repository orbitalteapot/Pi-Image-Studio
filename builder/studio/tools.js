// Small helpers that the other files share.

/** Makes an element: h("p", {class: "help"}, "text", otherElement) */
export function h(tag, attributes = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (name.startsWith("on")) element.addEventListener(name.slice(2), value);
    else if (value === true) element.setAttribute(name, "");
    else if (value !== false && value != null) element.setAttribute(name, value);
  }
  element.append(...children.filter((child) => child != null && child !== false));
  return element;
}

/** aria-current needs a value: an empty one means no. */
export function markCurrent(element, yes, value = "true") {
  if (yes) element.setAttribute("aria-current", value);
  else element.removeAttribute("aria-current");
}

export const $ = (id) => document.getElementById(id);

/** In the desktop app nobody has seen a terminal. */
export const inApp = navigator.userAgent.includes("Electron/");
export const GONE = `Studio doesn't answer. ${inApp ? "One moment please." : "Is \"docker compose up\" still running?"}`;

// Some browsers are set up to remember nothing. Then these preferences last until the page is closed
export function remember(name, value) {
  try { localStorage.setItem(name, value); } catch { /* Not remembered */ }
}
export function remembered(name) {
  try { return localStorage.getItem(name); } catch { return null; }
}

const ICONS = {
  check: "M3.5 8.5l3 3 6-7",
  close: "M4 4l8 8M12 4l-8 8",
  add: "M8 3v10M3 8h10",
  copy: "M6 5.5h7v8H6zM10 5.5v-3H3v8h3",
  edit: "M3 13l.6-2.8L10.8 3l2.2 2.2-7.2 7.2zM9.3 4.5l2.2 2.2",
  search: "M7 12.2A5.2 5.2 0 1 0 7 1.8a5.2 5.2 0 0 0 0 10.4zM10.8 10.8L14 14",
  next: "M6 3.5l4.5 4.5L6 12.5",
  down: "M4 6l4 4 4-4",
  lock: "M4 7.5h8v6H4zM5.6 7.5V5a2.4 2.4 0 0 1 4.8 0v2.5",
  bin: "M3 4.5h10M6.2 4.5V3h3.6v1.5M4.3 4.5l.6 8.5h6.2l.6-8.5M6.8 7v3.8M9.2 7v3.8",
};

export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", ICONS[name]);
  svg.append(path);
  return svg;
}

/** GET without a body, otherwise POST. Throws an Error with a message for the user. */
export async function api(path, body, { method, signal } = {}) {
  let response;
  try {
    response = await fetch(path, {
      method: method ?? (body === undefined ? "GET" : "POST"),
      headers: { "X-Pi-Image": "1", ...(api.setup && { "X-Pi-Setup": encodeURIComponent(api.setup) }) },
      body: body === undefined || body instanceof Blob ? body : JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error(GONE);
  }
  const answer = await response.json();
  if (!response.ok) throw Object.assign(new Error(answer.error), answer, { status: response.status });
  return answer;
}

export function debounce(action, wait) {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => action(...args), wait);
  };
}

/** Gives the user a file. */
export function download(name, text, type) {
  const link = h("a", { href: URL.createObjectURL(new Blob([text], { type })), download: name });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

let toastTimer;
/** A short message at the bottom, optionally with one button. */
export function toast(message, button, action) {
  const box = $("toast");
  box.replaceChildren(message, button ? h("button", { type: "button", onclick: () => { box.classList.remove("shown"); action(); } }, button) : "");
  box.classList.add("shown");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.classList.remove("shown"), button ? 9000 : 5000);
}
