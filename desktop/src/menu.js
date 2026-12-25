// The menu bar, and the menu for a right click in Studio.

import { Menu } from "electron";

const isMac = process.platform === "darwin";
const separator = { type: "separator" };

/** act does what the buttons on the start screen do. */
export function setMenu(act) {
  const item = (label, action, more) => ({ label, click: () => act(action), ...more });
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    ...(isMac ? [{ role: "appMenu" }] : []),
    { label: "File", submenu: [
      item("Open your project folder", "open-folder", { accelerator: "CmdOrCtrl+O" }),
      item("Use another project folder...", "choose-folder"),
      separator,
      item("Show your image", "show-image", { id: "show-image", enabled: false }),
      item("Open Raspberry Pi Imager", "open-imager", { id: "open-imager", enabled: false }),
      separator,
      item("Free up disk space...", "free-space", { id: "free-space" }),
      ...(isMac ? [separator, { role: "close" }] : [separator, { role: "quit" }]),
    ] },
    { label: "Edit", submenu: [{ role: "undo" }, { role: "redo" }, separator, { role: "cut" }, { role: "copy" }, { role: "paste" }, { role: "selectAll" }] },
    { label: "View", submenu: [{ role: "resetZoom" }, { role: "zoomIn" }, { role: "zoomIn", accelerator: "CmdOrCtrl+=", visible: false }, { role: "zoomOut" }, separator, { role: "togglefullscreen" }] },
    ...(isMac ? [{ role: "windowMenu" }] : []),
    { role: "help", submenu: [
      item("How it works", "help"),
      item("Report a problem", "report"),
      ...(isMac ? [] : [separator, { role: "about" }]),
    ] },
  ]));
}

export function contextMenu({ editFlags, isEditable, selectionText }) {
  if (isEditable) {
    return Menu.buildFromTemplate([{ role: "cut", enabled: editFlags.canCut }, { role: "copy", enabled: editFlags.canCopy }, { role: "paste", enabled: editFlags.canPaste }, separator, { role: "selectAll" }]);
  }
  return selectionText ? Menu.buildFromTemplate([{ role: "copy" }]) : null;
}
