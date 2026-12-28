// What the start screen says: title, one sentence, a button and sometimes a few steps.

const DOCS = "https://docs.docker.com";

/** The official page for this system. On a Mac and on Windows it has one button for each processor. */
export function dockerPage({ platform, arch, distro = "" }) {
  if (platform === "win32") return { url: `${DOCS}/desktop/setup/install/windows-install/`, choose: `Docker Desktop for Windows - ${arch === "arm64" ? "Arm" : "x86_64"}` };
  if (platform === "darwin") return { url: `${DOCS}/desktop/setup/install/mac-install/`, choose: `Docker Desktop for Mac with ${arch === "arm64" ? "Apple silicon" : "Intel chip"}` };
  const names = distro.split(/\s+/);
  const known = ["raspbian", "ubuntu", "debian", "fedora", "centos", "rhel"].find((name) => names.includes(name));
  const page = { raspbian: "raspberry-pi-os/", rhel: "", undefined: "" }[known] ?? `${known}/`;
  return { url: `${DOCS}/engine/install/${page}` };
}

/** The words in /etc/os-release that tell which Linux this is, for example "linuxmint ubuntu debian". */
export const distroFrom = (text) => ["ID", "ID_LIKE"].map((name) => new RegExp(`^${name}="?([^"\n]*)"?$`, "m").exec(text)?.[1] ?? "").join(" ").trim();

const again = { label: "Try again", action: "again" };
const start = { label: "Start Docker", action: "start-docker" };
const waits = "This window goes on by itself when Docker is ready.";

const screens = {
  looking: () => ({ title: "Opening Pi Image Studio", text: "Just a moment.", busy: true }),

  missing: (on) => {
    const { choose } = dockerPage(on);
    const personal = "Docker Desktop is free for personal use. Large companies need a paid plan.";
    return {
      title: "First, get Docker",
      text: `Pi Image Studio needs Docker to build your image. ${choose ? personal : "Docker is free."}`,
      button: { label: "Go to the download page", action: "get-docker" },
      steps: choose ? [
        `On the page that opens, choose “${choose}”.`,
        on.platform === "darwin" ? "Open the downloaded file and drag Docker to your Applications." : "Open the downloaded file and follow the steps. If Windows asks to restart, do that.",
        "Open Docker once. If it asks you to sign in, you can skip that.",
      ] : ["Follow the page that opens. You copy a few lines from it into the Terminal app.", "Come back here when you're done."],
      note: waits,
    };
  },

  stopped: ({ wasBuilding, startFailed }) => ({
    title: "Docker isn't running",
    text: wasBuilding ? `It stopped while your ${wasBuilding} was being built. Start it and build again: the parts that were done are used again.`
      : "Pi Image Studio needs it to build your image.",
    button: start, note: startFailed ? "Docker couldn't be started from here. Open it yourself, and this window goes on by itself." : waits,
  }),

  starting: ({ slow }) => ({
    title: "Starting Docker", text: "This can take a minute or two.", busy: true,
    note: slow ? "This takes longer than usual. Open Docker yourself to see if something is wrong." : "If Docker shows a question, answer that first.",
    button: slow ? { ...start, label: "Try again" } : null,
  }),

  denied: (on) => (on.platform === "win32" ? {
    title: "Your account may not use Docker", text: "Docker is running, but this Windows account doesn't have permission to use it.",
    button: again,
    steps: ["Ask the person who set up this computer to add your account to the group “docker-users”.", "Sign out of Windows and sign in again."],
  } : {
    title: "Your account may not use Docker yet", text: "Docker is running, but it only listens to the administrator. You can change that now, with your password.",
    button: { label: "Give permission", action: "allow-docker" },
    steps: on.refused ? ["That didn't work. Open the Terminal app instead.", `Type this and press Enter: sudo groupadd -f docker && sudo usermod -aG docker ${on.refused}`, "Restart your computer."]
      : ["Press the button and type your password.", "If this message comes back, restart your computer once."],
    note: "Only do this on your own computer. Programs that may use Docker can change everything on it.",
  }),

  snap: () => ({
    title: "This needs another version of Docker", text: "Your Docker comes from the snap store. That version can't read the files of other apps, so Pi Image Studio can't work with it.",
    button: { label: "Go to the download page", action: "get-docker" },
    steps: ["Open the Terminal app, type this and press Enter: sudo snap remove docker", "Then press the button and follow the page that opens."],
    note: "Removing it also deletes the containers and images that you have in Docker now.",
  }),

  old: (on) => ({
    title: "Docker needs an update", text: "This version of Docker is too old for Pi Image Studio, or a part of it is missing.",
    button: { label: "Go to the download page", action: "get-docker" },
    steps: on.platform === "linux" ? ["Follow the page that opens. It replaces the old version.", "Come back here when you're done."]
      : ["Open Docker and look for an update in its settings, or install the newest version from the page.", "Come back here when you're done."],
    note: waits,
  }),

  podman: (on) => ({ ...screens.missing(on), text: "This computer has Podman, which is similar to Docker. Pi Image Studio only works with Docker itself." }),

  windowsContainers: () => ({
    title: "Change one thing in Docker", text: "Docker is set to Windows containers, and Pi Image Studio needs Linux containers.",
    button: again, steps: ["Right-click the whale next to the clock.", "Choose “Switch to Linux containers”."], note: waits,
  }),

  noVirtualisation: () => ({
    title: "Virtualisation is switched off", text: "Docker needs this part of your computer's processor. You switch it on in the settings that open before Windows starts.",
    button: { label: "Show me how", action: "show-virtualisation" }, second: { ...start, label: "Start Docker anyway" },
    steps: ["Open the page and look up your brand of computer.", "Switch on virtualisation. It can also be called VT-x, AMD-V or SVM.", "Start Windows and open Pi Image Studio again."],
  }),

  noWsl: () => ({
    title: "Windows needs one more part", text: "Docker uses a part of Windows called WSL 2, and it isn't installed yet.",
    button: { label: "Install it", action: "install-wsl" }, second: { ...start, label: "Start Docker anyway" },
    steps: ["Press the button and allow the change.", "Restart your computer when it's done.", "Open Pi Image Studio again."],
  }),

  building: ({ update }) => ({
    title: update ? "Updating Studio" : "Getting everything ready",
    text: update ? "The new version is being set up. This takes a few minutes." : "This takes a few minutes, but only the first time. You can do something else meanwhile.",
    log: true,
  }),
  cleaning: () => ({ title: "Making room", text: "The saved base system is being removed.", busy: true }),
  opening: () => ({ title: "Opening Pi Image Studio", text: "Just a moment.", busy: true }),

  offline: () => ({
    title: "No internet connection", text: "Pi Image Studio has to download a few things. Check your connection and try again.",
    note: "A VPN or a strict firewall can also be the reason.", button: again, log: true,
  }),
  diskFull: () => ({
    title: "The disk is full", text: "Make some room on your computer and try again. You need about 12 GB, and more for an image with a desktop. Your own kernel takes about 15 GB on top of that.",
    note: "Docker Desktop also has its own limit: look in its settings, under Resources.", button: again, second: { label: "Remove the saved base system", action: "free-space" }, log: true,
  }),
  port: () => ({ title: "Another program is in the way", text: "Pi Image Studio couldn't find a free place to listen on this computer. Close other programs that use Docker and try again.", button: again, log: true }),
  folder: ({ folder }) => ({
    title: "Docker can't use your folder", text: `Docker isn't allowed to see ${folder}. Choose a folder inside your personal folder.`,
    button: { label: "Choose another folder", action: "choose-folder" }, second: again, log: true,
  }),
  noFolder: ({ folder }) => ({
    title: "Your folder can't be used", text: `Pi Image Studio can't save files in ${folder}.`,
    button: { label: "Choose another folder", action: "choose-folder" }, second: again,
  }),
  failed: () => ({
    title: "That didn't work", text: "Something went wrong while starting. Trying again often helps, because downloads sometimes fail.",
    note: "If it keeps happening, the details below say why.", button: again, log: true, open: true,
  }),
  closed: ({ wasBuilding }) => ({
    title: "Studio has stopped",
    text: wasBuilding ? `Your ${wasBuilding} wasn't finished, because Docker stopped. Build it again: the parts that were done are used again.` : "Docker was closed, or something else stopped it.",
    button: { label: "Open it again", action: "again" },
  }),
};

export const SCREENS = Object.keys(screens);
export const screen = (name, on) => ({ name, ...screens[name](on) });
