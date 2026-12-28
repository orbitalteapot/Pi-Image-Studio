import path from "node:path";
import { versionOf } from "./src/studio.js";

// Makes the installers: npm run build. Signing starts by itself when the certificates are in the
// environment: CSC_LINK and CSC_KEY_PASSWORD on a Mac, WIN_CSC_LINK and WIN_CSC_KEY_PASSWORD on Windows.
// With APPLE_ID, APPLE_APP_SPECIFIC_PASSWORD and APPLE_TEAM_ID, Apple checks the Mac app too.

for (const name of ["CSC_LINK", "WIN_CSC_LINK", "APPLE_ID"]) if (!process.env[name]) delete process.env[name]; // GitHub gives an empty text for a secret that isn't there

const publish = null; // The app doesn't update itself. Only null for each system leaves out the files for that
const signedMac = Boolean(process.env.CSC_LINK);

export default {
  appId: "io.github.orbitalteapot.pi-image-studio",
  productName: "Pi Image Studio",
  copyright: "MIT licence",
  files: ["src", "page"],
  // The project itself stays outside the archive, because Docker reads it. What someone added in Studio while trying it out stays at home
  extraResources: [
    ...["Dockerfile", ".dockerignore", "compose.yaml", "config.example.env"].map((name) => ({ from: `../${name}`, to: `project/${name}` })),
    { from: "../builder", to: "project/builder", filter: ["**/*", "!**/__pycache__/**"] },
    { from: "../customize", to: "project/customize", filter: ["**/*", "!splash/logo.*", "!splash/animation.*", "!wallpaper.*", "!kernel/kernel.config"] },
    { from: "../LICENSE", to: "LICENSE.txt" },
    "compose.desktop.yaml",
  ],
  // Some kinds of files can be left out without a word, and then a part of Studio would only be missing in the app
  async afterPack({ appOutDir, packager }) {
    if (await versionOf(path.join(packager.getResourcesDir(appOutDir), "project")) !== await versionOf(path.join(import.meta.dirname, ".."))) throw new Error("Some files in builder/ didn't come along. Files such as .gitignore are always left out");
  },
  electronLanguages: ["en-US", "en"], // Of Chromium's own texts
  // The app can't be used to run other programs with its name and permissions
  electronFuses: {
    runAsNode: false, enableNodeOptionsEnvironmentVariable: false, enableNodeCliInspectArguments: false,
    onlyLoadAppFromAsar: true, enableEmbeddedAsarIntegrityValidation: true,
  },

  win: { publish, target: [{ target: "nsis", arch: ["x64", "arm64"] }], icon: "build/icon.png" },
  nsis: { artifactName: "Pi-Image-Studio-Windows.${ext}", oneClick: true, perMachine: false, differentialPackage: false }, // One file for both processors

  mac: {
    publish, target: [{ target: "dmg", arch: "universal" }], icon: "build/icon-mac.png", category: "public.app-category.utilities", darkModeSupport: true,
    // Without any signature, macOS says that an app for Apple silicon is damaged. "-" is a signature without a name
    ...(signedMac ? { hardenedRuntime: true, notarize: Boolean(process.env.APPLE_ID) } : { identity: "-", hardenedRuntime: false, notarize: false }),
  },
  dmg: { artifactName: "Pi-Image-Studio-Mac.${ext}", title: "Pi Image Studio", writeUpdateInfo: false },

  linux: {
    publish, target: ["AppImage", "deb"], artifactName: "Pi-Image-Studio-Linux-${arch}.${ext}", icon: "build/linux", executableName: "pi-image-studio", syncDesktopName: true,
    category: "Utility", synopsis: "Make your own Raspberry Pi OS", maintainer: "orbitalteapot <https://github.com/orbitalteapot/Pi-Image-Studio>",
    description: "Make your own Raspberry Pi OS, with your login, Wi-Fi, apps and boot animation already in it.",
  },
  toolsets: { appimage: "1.0.3" }, // Starts on systems without FUSE 2, such as new versions of Ubuntu
};
