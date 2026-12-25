// The only things the start page can do. The app checks each of them again (see main.js).
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("app", {
  act: (name) => ipcRenderer.send("act", String(name)),
  height: (pixels) => ipcRenderer.send("height", Number(pixels)),
  onShow: (tell) => ipcRenderer.on("show", (_event, state) => tell(state)),
  onLog: (tell) => ipcRenderer.on("log", (_event, lines) => tell(lines)),
});
