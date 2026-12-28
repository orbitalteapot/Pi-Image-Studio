// The project folder: the user's own settings, files and images. It is never inside the app.

import { cp, mkdir, readdir, readFile, stat, writeFile } from "node:fs/promises";
import path from "node:path";

export const NAME = "Pi Image Studio";

/**
 * Documents, unless it is copied to the cloud: images are several gigabytes and contain passwords.
 * On a Mac that can't be seen from here. Docker would also need permission for Documents there.
 */
export function defaultFolder({ platform, env, home, documents }) {
  const { join, relative, isAbsolute } = platform === "win32" ? path.win32 : path.posix;
  const inside = (folder) => folder && !relative(folder, documents).startsWith("..") && !isAbsolute(relative(folder, documents));
  const cloud = [env.OneDrive, env.OneDriveConsumer, env.OneDriveCommercial].some(inside);
  const network = documents.startsWith("\\\\"); // Docker can't use those
  return join(platform === "darwin" || cloud || network ? home : documents, NAME);
}

const exists = (file) => stat(file).then(() => true, () => false);

/** A project folder stays what it is. In a folder with other things, the project gets its own folder. */
export async function projectIn(folder) {
  const names = await readdir(folder).catch(() => []);
  const isProject = ["config.env", "customize", "compose.yaml"].some((name) => names.includes(name));
  const empty = names.every((name) => name.startsWith(".") || name === "desktop.ini");
  return isProject || empty ? folder : path.join(folder, NAME);
}

/** Creates what is missing. Nothing that is already there is changed, except the file that explains all settings of this version. */
export async function prepareFolder(folder, files) {
  await mkdir(path.join(folder, "output"), { recursive: true });
  const fresh = !await exists(path.join(folder, "customize"));
  const example = path.join(folder, "config.example.env"), current = await readFile(path.join(files, "config.example.env"));
  if (!await readFile(example).then((old) => old.equals(current), () => false)) await writeFile(example, current).catch(() => {}); // Studio works without it
  if (fresh) {
    await cp(path.join(files, "customize"), path.join(folder, "customize"), { recursive: true, force: false });
    return mkdir(path.join(folder, "customize", "files"), { recursive: true }); // Empty folders aren't in the app
  }
  // A newer version of the app can have new folders, with a file that explains them
  for (const entry of await readdir(path.join(files, "customize"), { withFileTypes: true })) {
    const name = path.join("customize", entry.name);
    if (entry.isDirectory() && !await exists(path.join(folder, name))) await cp(path.join(files, name), path.join(folder, name), { recursive: true, force: false });
  }
}
