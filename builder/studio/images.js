// The page "Your images": what is in the output folder, with the guide of each one.

import { $, api, h, icon, toast } from "./tools.js";

const page = $("images");
let options = {}, deleted = () => {};

/** forget(file) is called when an image is gone. */
export function setUp(groups, forget) {
  const label = (name) => new Map(groups.flatMap((group) => group.settings).find((setting) => setting.name === name).options.map((option) => [option.value, option.label]));
  options = { type: label("IMAGE_TYPE"), arch: label("ARCH") };
  deleted = forget;
}

const size = (bytes) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.round(bytes / 1e6)} MB`);
const when = (seconds) => new Date(seconds * 1000).toLocaleString("en-GB", { day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit" });

/** The page comes into view. */
export async function show() {
  document.title = "Your images · Pi Image Studio";
  const title = h("h1", { tabindex: "-1" }, "Your images"), content = h("div");
  page.replaceChildren(h("div", {}, title, content, h("div", { class: "buttons" }, h("a", { class: "button secondary", href: "#settings" }, "Back to the settings"))));
  title.focus({ preventScroll: true });
  try {
    draw(content, (await api("api/images")).images);
  } catch (error) {
    content.replaceChildren(h("p", { class: "lead" }, error.message));
  }
}

function draw(content, images) {
  if (!images.length) return content.replaceChildren(h("p", { class: "lead" }, "There are no images yet. When you have built one, you find it here and in the ", h("strong", {}, "output"), " folder of the project."));
  content.replaceChildren(
    h("p", { class: "lead" }, "They are in the ", h("strong", {}, "output"), ` folder of the project${images.length > 1 ? `, and use ${size(images.reduce((sum, image) => sum + image.bytes, 0))} together` : ""}. The file with the same name that ends in .info lists every package in the image.`),
    h("ul", { class: "rows made" }, ...images.map((image) => h("li", {},
      h("div", {},
        h("strong", {}, image.file),
        h("p", { class: "help" }, `${when(image.made)}, ${size(image.bytes)}`),
        h("p", { class: "help" }, `${options.type.get(image.type)} for ${options.arch.get(image.arch)}${image.setup ? `. Made with the setup “${image.setup}”` : ""}`)),
      image.guide && h("a", { class: "button secondary", href: `api/images/guide?file=${encodeURIComponent(image.file)}`, target: "_blank", rel: "noreferrer", "aria-label": `Open the guide of ${image.file}` }, "Open guide"),
      h("button", { type: "button", class: "quiet", title: "Delete", "aria-label": `Delete ${image.file}`, onclick: () => askToDelete(content, image.file) }, icon("bin"))))));
}

function askToDelete(content, file) {
  const dialog = h("dialog", { "aria-labelledby": "delete-title", onclose: () => dialog.remove() },
    h("h2", { id: "delete-title" }, "Delete this image?"),
    h("p", { class: "which-file" }, file),
    h("p", {}, "It's removed from your computer, together with its guide. You can't undo this. A Pi that already uses it just keeps working."),
    h("form", { method: "dialog", class: "buttons" },
      h("button", { type: "button", class: "primary", onclick: async () => {
        dialog.close();
        try {
          draw(content, (await api("api/images/delete", { file })).images);
          deleted(file);
          page.querySelector("h1").focus({ preventScroll: true });
          toast("The image is deleted.");
        } catch (error) { toast(error.message); }
      } }, "Delete it"),
      h("button", { type: "button", class: "secondary", onclick: () => dialog.close() }, "Keep it")));
  document.body.append(dialog);
  dialog.showModal();
}
