// Opens Raspberry Pi Imager with the finished image already in its list.

import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { writeFile } from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { computer, environment, run } from "./docker.js";

export const DOWNLOAD = "https://www.raspberrypi.com/software/";

export function findImager({ platform, env, home } = computer(), exists = existsSync) {
  if (platform === "win32") {
    return [env.ProgramW6432 ?? env.ProgramFiles, env["ProgramFiles(x86)"]].filter(Boolean)
      .flatMap((programs) => [`${programs}\\Raspberry Pi Ltd\\Imager\\rpi-imager.exe`, `${programs}\\Raspberry Pi Imager\\rpi-imager.exe`]).find(exists) ?? null;
  }
  if (platform === "darwin") return ["/Applications", `${home}/Applications`].map((folder) => `${folder}/Raspberry Pi Imager.app`).find(exists) ?? null;
  return ["/usr/bin/rpi-imager", "/usr/local/bin/rpi-imager", "/snap/bin/rpi-imager", "/var/lib/flatpak/exports/bin/org.raspberrypi.rpi-imager",
    `${home}/.local/share/flatpak/exports/bin/org.raspberrypi.rpi-imager`].find(exists) ?? null;
}

/**
 * Imager doesn't accept an image on its command line, but it does accept a list of systems
 * (--repo). This is a list with one system in it. It has no "init_format", so Imager skips the
 * customisation step: the image already has all settings.
 */
export function listFor(image, date = new Date()) {
  return {
    imager: { default_os: "Your image", devices: [{ name: "Raspberry Pi", description: "The Pi you made this image for", icon: "", tags: [], default: true, matching_type: "inclusive" }] },
    os_list: [{ name: "Your image", description: `${path.basename(image)}, made with Pi Image Studio`, icon: "", url: pathToFileURL(image).href,
      release_date: date.toISOString().slice(0, 10), devices: [] }],
  };
}

/** The program to start. Snap and Flatpak versions can't read our list, so they start without it. */
export function command(imager, list, platform = process.platform) {
  // Imager runs as administrator on Windows, and only Start-Process can ask for that
  if (platform === "win32") return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "Start-Process -FilePath $env:PI_IMAGER -ArgumentList ('--repo \"' + $env:PI_LIST + '\"')"];
  if (platform === "darwin") return ["/usr/bin/open", "-n", "-a", imager, "--args", "--repo", list];
  return /snap|flatpak/.test(imager) ? [imager] : [imager, "--repo", list];
}

/** True if Imager was started. */
export async function openImager(imager, image, list) {
  await writeFile(list, JSON.stringify(listFor(image), null, 2));
  const [file, ...args] = command(imager, list);
  const env = { ...environment(), PI_IMAGER: imager, PI_LIST: list };
  if (process.platform !== "linux") return (await run(file, args, { env, timeout: 120_000 })).code === 0;
  return new Promise((resolve) => {
    const child = spawn(file, args, { env, detached: true, stdio: "ignore" });
    child.on("error", () => resolve(false)).on("spawn", () => { child.unref(); resolve(true); });
  });
}
