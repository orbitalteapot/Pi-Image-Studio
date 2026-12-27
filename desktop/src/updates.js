// Looks on GitHub for a newer version of this app. The app isn't signed, so it only tells: it can't replace itself.
// Anything can be in the answer, so only a version that looks like one is used, and plain text.

const RELEASES = "https://api.github.com/repos/orbitalteapot/Pi-Image-Studio/releases?per_page=100"; // Ready-made images are in this list too
const LARGEST = 5_000_000;
const VERSION = /^(\d{1,9})\.(\d{1,9})\.(\d{1,9})(?:-([0-9a-z-]+(?:\.[0-9a-z-]+)*))?$/i;

/** The order of semver.org: 1.9.0, 1.10.0-beta.2, 1.10.0-beta.10, 1.10.0. */
export function isNewer(version, than) {
  const [a, b] = [version, than].map((text) => VERSION.exec(text));
  if (!a || !b) return false;
  for (const i of [1, 2, 3]) if (Number(a[i]) !== Number(b[i])) return Number(a[i]) > Number(b[i]);
  if (!a[4] || !b[4]) return !a[4] && Boolean(b[4]);
  const [mine, other] = [a[4].split("."), b[4].split(".")];
  for (let i = 0; i < Math.min(mine.length, other.length); i++) {
    if (mine[i] === other[i]) continue;
    const numbers = [mine[i], other[i]].map((part) => /^\d+$/.test(part));
    if (numbers[0] && numbers[1]) return Number(mine[i]) > Number(other[i]);
    return numbers[0] !== numbers[1] ? numbers[1] : mine[i] > other[i];
  }
  return mine.length > other.length;
}

/** The first sentence of the first points under "What's new", as plain text. */
export function newsIn(notes) {
  const found = [];
  let inside = false;
  for (const line of String(notes ?? "").slice(0, 20_000).split("\n").map((line) => line.slice(0, 400))) {
    if (line.startsWith("#")) inside = /^#+ *what.s new/i.test(line);
    const point = inside && /^\s*[-*] +(.*)/.exec(line)?.[1];
    if (!point) continue;
    // \p{C} also has the characters that turn text around
    const text = point.replace(/\[([^[\]]*)\]\([^()]*\)/g, "$1").replace(/\*\*|`/g, "").replace(/[\p{C}\s]+/gu, " ").trim().split(". ")[0].replace(/\.$/, "");
    if (text) found.push(text.length > 120 ? `${text.slice(0, 119).trimEnd()}…` : text);
  }
  return found.slice(0, 4);
}

/** The newest version that is newer than this one: {version, news}. Early versions are only for people who already use one. */
export function newest(releases, current) {
  let best = null;
  for (const release of Array.isArray(releases) ? releases : []) {
    const version = /^app-(.+)$/.exec(release?.tag_name)?.[1];
    if (!version || release.draft || ((release.prerelease || version.includes("-")) && !current.includes("-"))) continue;
    if (isNewer(version, best?.version ?? current)) best = { version, news: newsIn(release.body) };
  }
  return best;
}

/** Throws when there is no internet. PI_STUDIO_RELEASES is another address to ask, for tests. */
export async function lookForUpdate(fetch, current) {
  const answer = await fetch(process.env.PI_STUDIO_RELEASES ?? RELEASES, {
    headers: { Accept: "application/vnd.github+json", "Accept-Language": "en", "User-Agent": "Pi-Image-Studio" }, credentials: "omit", cache: "no-store", signal: AbortSignal.timeout(20_000) });
  if (!answer.ok) throw new Error(`GitHub answered with ${answer.status}`);
  const parts = [];
  let size = 0;
  for await (const part of answer.body) {
    size += part.length;
    if (size > LARGEST) throw new Error("This is too much to be the list");
    parts.push(part);
  }
  return newest(JSON.parse(Buffer.concat(parts).toString("utf8")), current);
}
