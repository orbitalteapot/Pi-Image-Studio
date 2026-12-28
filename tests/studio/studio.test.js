// What people do in Studio, in a real browser. The build and the kernel are pretended: see serve.py.
//
//   npm ci && npx playwright-core install chromium-headless-shell && npm test
//
// PICTURES=folder saves what every screen looks like.

import assert from "node:assert/strict";
import { test } from "node:test";
import { open } from "./open.js";

test("from a starting point to a finished image", async (t) => {
  const it = await open(t);
  const server = it.page.locator(".preset", { hasText: "Home server" });
  await server.click();
  await it.says("You chose “Home server”");
  assert.equal(await server.getAttribute("aria-pressed"), "true");
  await it.page.locator("#problems-button", { hasText: "2 things left to do" }).waitFor();
  await it.picture("settings");

  await it.button("Build image").click();
  await it.row("FIRST_USER_NAME").locator(".problem:not(:empty)").waitFor();
  assert.equal(await it.page.evaluate(() => document.activeElement.id), "field-FIRST_USER_NAME");
  await it.logIn();
  await it.page.getByText("Ready to build").waitFor();
  await it.button("Build image").click();
  await it.heading("Building your image");
  await it.page.locator(".steps .current", { hasText: "Downloading the base system" }).waitFor();
  await it.picture("building");

  await it.heading("Your image is ready");
  assert.equal(await it.page.title(), "Your image is ready · Pi Image Studio");
  await it.page.getByText("output/raspberrypi-lite-arm64.img.xz").waitFor();
  await it.page.getByText("ssh kari@raspberrypi.local", { exact: true }).waitFor();
  await it.page.locator(".todo li", { hasText: "Fill in the file pi-wifi.txt" }).waitFor();
  await it.page.locator(".todo li", { hasText: "Type pi-update" }).waitFor();
  await it.page.locator(".links li", { hasText: "https://raspberrypi.local:9090" }).waitFor();
  await it.picture("done");

  // The password is only in config.env
  await it.page.reload();
  await it.heading("Your image is ready");
  await it.page.getByRole("link", { name: "Back to the settings" }).click();
  assert.equal(await it.page.locator("#field-FIRST_USER_NAME").inputValue(), "kari");
  assert.ok(!(await it.page.content()).includes("hunter22"));
  await it.page.getByRole("link", { name: "Show your finished image" }).waitFor();
  it.noErrors();
});

test("stop a build and start it again", async (t) => {
  const it = await open(t);
  await it.logIn();
  await it.page.getByLabel("Name on the network", { exact: true }).fill("slow");
  await it.button("Build image").click();
  await it.heading("Building your image");
  const dialog = it.page.getByRole("dialog");
  await it.button("Stop the build").click();
  await it.picture("stop");
  await dialog.getByRole("button", { name: "Keep building" }).click();
  await it.button("Stop the build").click();
  await dialog.getByRole("button", { name: "Stop the build" }).click();
  await it.heading("The build was stopped");
  await it.button("Start again").click();
  await it.heading("Building your image");

  // From the settings you can go back to it, but not start another one
  await it.page.getByRole("link", { name: "Back to the settings" }).click();
  await it.page.getByRole("button", { name: /^Show the build, \d+%$/ }).click();
  await it.heading("Building your image");
  await it.button("Stop the build").click();
  await dialog.getByRole("button", { name: "Stop the build" }).click();
  await it.heading("The build was stopped");
  it.noErrors();
});

test("a failed build says why, and can be tried again", async (t) => {
  const it = await open(t);
  await it.logIn();
  const name = it.page.getByLabel("Name on the network", { exact: true });
  await name.fill("broken");
  await it.button("Build image").click();
  await it.heading("The build didn't work");
  await it.page.getByText("The package “nginks” doesn't exist").waitFor();
  await it.page.getByText("E: Unable to locate package nginks").first().waitFor();
  await it.picture("failed");
  await it.button("Try again").click();
  await it.heading("Building your image");
  await it.heading("The build didn't work");
  await it.page.getByRole("link", { name: "Back to the settings" }).click();
  await name.fill("mypi");
  await it.button("Build image").click();
  await it.heading("Your image is ready");
  await it.page.getByText("output/mypi-lite-arm64.img.xz").waitFor();
  it.noErrors();
});

test("a setup for every Pi", async (t) => {
  const it = await open(t);
  const name = it.page.getByLabel("Name on the network", { exact: true }), button = it.page.locator("#setup-button");
  await it.logIn();
  await name.fill("living-room");
  const first = await it.page.locator("#setup-name").innerText();
  await button.click();
  await it.button("New setup").click();
  await it.page.getByLabel("Name", { exact: true }).fill("workshop");
  await it.button("Create").click();
  await it.says("“workshop” starts as a copy");
  assert.equal(await name.inputValue(), "living-room");
  await it.button("Name it").click();
  await it.page.keyboard.type("workshop-pi");
  await it.button("Save").click();
  await it.says("Saved");

  await button.click();
  await it.picture("setups");
  await it.button(first).click();
  await it.says("You're now using");
  assert.equal(await name.inputValue(), "living-room");
  await button.click();
  await it.button("workshop").click();
  await it.says("You're now using “workshop”");
  assert.equal(await name.inputValue(), "workshop-pi");
  it.noErrors();
});

const optionIn = (page) => (name) => page.locator(".option", { has: page.locator(`code:text-is("CONFIG_${name}")`) });

test("the options of your own kernel", async (t) => {
  const it = await open(t);
  const { page } = it;
  const option = optionIn(page);
  const changes = page.locator(".changes"), dock = page.locator(".kernel .dock");
  await it.choose("KERNEL", /^Build your own/);
  await page.locator("#field-KERNEL_VERSION option", { hasText: "6.18, recommended" }).waitFor({ state: "attached" });
  await page.getByRole("link", { name: "Open all kernel options" }).click();
  await page.locator("#kernel-steps li", { hasText: "Downloading Linux" }).waitFor();
  await it.heading("Kernel options");
  await it.picture("kernel");

  // Search, and see what an option is for
  await page.keyboard.press("/");
  await page.keyboard.type("btrfs");
  await page.getByText("3 options found").first().waitFor();
  await it.button("Btrfs filesystem support").click();
  await page.getByText("a general purpose copy-on-write filesystem").waitFor();
  await it.button("Btrfs POSIX Access Control Lists").click();
  await page.getByText("Linux has no explanation for this one").waitFor();
  assert.deepEqual(await page.locator(".explained:visible").evaluateAll((all) => all.flatMap((one) => [...one.childNodes].filter((node) => node.nodeType === Node.TEXT_NODE).map((node) => node.data))), []);
  await it.button("Btrfs POSIX Access Control Lists").click();
  await it.picture("kernel-search");

  // A change takes others along, and Undo brings everything back
  await option("BTRFS_FS").getByRole("radio", { name: "Off" }).click();
  await it.says("Also changed, because they belong together: BTRFS_FS_POSIX_ACL");
  await option("BTRFS_FS_POSIX_ACL").getByText("Needs").waitFor();
  await page.locator("#toast").getByRole("button", { name: "Undo" }).click();
  await dock.getByText("Nothing changed yet").waitFor();
  await option("BTRFS_FS").locator("input[value=m]:checked").waitFor();

  await option("BTRFS_FS").getByRole("radio", { name: "Built in" }).click();
  await dock.getByText("1 option changed").waitFor();
  await page.locator(".index a", { hasText: "Kernel Features" }).click();
  await it.heading("Kernel Features");
  await page.getByRole("radio", { name: /^1000 HZ/ }).click();
  await dock.getByText("2 options changed").waitFor();
  const processors = option("NR_CPUS").getByRole("textbox");
  await processors.fill("9999");
  await processors.press("Enter");
  await option("NR_CPUS").getByText("must be a number from 2 to 4096").waitFor();
  await processors.fill("8");
  await processors.press("Enter");
  await dock.getByText("3 options changed").waitFor();
  await it.picture("kernel-changed");
  await changes.getByRole("button", { name: "Undo your change of Btrfs filesystem support" }).click();
  await dock.getByText("2 options changed").waitFor();
  await it.button("Reset all").click();
  await dock.getByText("Nothing changed yet").waitFor();
  await page.locator("#toast").getByRole("button", { name: "Undo" }).click();
  await dock.getByText("2 options changed").waitFor();

  // An address from another version of Linux
  await page.goto(`${it.address}#kernel/77`);
  await it.says("The kernel doesn't have this menu");
  await it.heading("Kernel options");

  // The switches in the settings are about the same options
  await dock.getByRole("link", { name: "Done" }).click();
  await page.getByText("You changed 2 options").waitFor();
  const timer = page.getByRole("switch", { name: "Faster timer" });
  assert.ok(await timer.isChecked());
  await timer.uncheck();
  await page.getByText("You changed 1 option").waitFor();
  it.noErrors();
});

test("the options when something else happens", async (t) => {
  const it = await open(t);
  const { page } = it;
  const option = optionIn(page), dock = page.locator(".kernel .dock"), model = page.getByLabel("Show the options for");
  await it.choose("KERNEL", /^Build your own/);
  await page.getByRole("link", { name: "Open all kernel options" }).click();
  await page.locator("#kernel-steps li").first().waitFor();
  await it.elsewhere("api/kernel/close", {});
  await it.heading("The options were closed");
  await it.button("Open them again").click();
  await it.heading("Kernel options");

  // Another model has other numbers for its menus
  await page.locator("#options .way", { hasText: "Device Drivers" }).click();
  await page.locator("#options .way", { hasText: "Network device support" }).click();
  await it.heading("Network device support");
  await model.selectOption({ label: "Pi 5" });
  await page.locator("#kernel-steps li").first().waitFor();
  await it.heading("Network device support");
  await page.locator(".trail", { hasText: "Device Drivers" }).waitFor();
  await page.locator(".index a", { hasText: "File systems" }).click();
  await it.heading("File systems");
  await page.goBack();
  await it.heading("Network device support");
  await page.goBack(); // To a page of the first model
  await it.heading("Device Drivers");
  await page.locator(".index a", { hasText: "File systems" }).click();

  // Undo is only for the last change
  await option("BTRFS_FS").getByRole("radio", { name: "Off" }).click();
  await it.says("Also changed, because they belong together");
  await page.locator(".index a", { hasText: "Kernel Features" }).click();
  await option("NR_CPUS").getByRole("textbox").fill("8");
  await option("NR_CPUS").getByRole("textbox").press("Enter");
  await dock.getByText("2 options changed").waitFor();
  assert.equal(await page.locator("#toast.shown").count(), 0);

  // The setup gets another name, and the options stay open
  await page.locator("#setup-button").click();
  await page.getByRole("button", { name: /^Rename / }).click();
  await page.locator("#new-name").fill("Garage");
  await it.button("Rename").click();
  await page.locator("#setup-name", { hasText: "Garage" }).waitFor();
  await page.getByRole("radio", { name: /^1000 HZ/ }).click();
  await dock.getByText("3 options changed").waitFor();

  await it.elsewhere("api/kernel/close", {});
  await page.getByRole("radio", { name: /^100 HZ/ }).click();
  await it.heading("These options aren't open any more");
  await page.getByText("Your last change isn't saved. Everything before it is").waitFor();
  await it.button("Open them again").click();
  await it.heading("Kernel Features");
  await page.locator("input[data-focus=HZ_1000]:checked").waitFor();
  assert.equal(await model.inputValue(), "2712");
  it.noErrors();
});

test("the versions of the kernel come when there is internet again", async (t) => {
  const it = await open(t);
  const { page } = it;
  let online = false;
  await page.route(/api\/kernel\/(versions|models)/, (route) => (online ? route.continue() : route.fulfill({ json: { error: "Couldn't reach github.com" } })));
  await it.choose("KERNEL", /^Build your own/);
  await it.row("KERNEL_VERSION").getByText("Couldn't reach github.com").waitFor();
  online = true;
  await page.evaluate(() => { dispatchEvent(new Event("focus")); });
  await page.locator("#field-KERNEL_VERSION option", { hasText: "6.18, recommended" }).waitFor({ state: "attached" });
  await it.row("KERNEL_MODELS").getByLabel("Pi 5").waitFor();
  assert.equal(await page.getByText("Couldn't reach github.com").count(), 0);
  // The older pi-gen can have other models
  const asked = page.waitForRequest(/kernel\/models\?.*pigen=tested/);
  await page.evaluate(() => { for (const part of document.querySelectorAll("#sections details")) part.open = true; });
  await it.choose("PIGEN_VERSION", /^Tested/);
  await asked;
  it.noErrors();
});

test("only the kernel, which needs no login", async (t) => {
  const it = await open(t);
  await it.choose("KERNEL", /^Build your own/);
  await it.button("Build only the kernel").click();
  await it.heading("Building your kernel");
  await it.heading("Your kernel is ready");
  await it.page.getByText("sudo apt install ./linux-image-6.18.70-studio-rpi-2712_1_arm64.deb").waitFor();
  await it.page.locator(".per-model strong", { hasText: "Pi 5" }).first().waitFor();
  await it.page.getByText("This kernel has no NET_SCH_FQ_PIE").waitFor();
  await it.picture("kernel-done");
  it.noErrors();
});

for (const dark of [false, true]) {
  test(`${dark ? "dark" : "light"}, on a phone`, async (t) => {
    const it = await open(t, { width: 320, height: 700, dark });
    const { page } = it;
    /** Nothing sticks out, so you never have to scroll sideways. */
    const fits = async (name) => {
      await it.picture(`${dark ? "dark" : "light"}-${name}`);
      assert.deepEqual(await page.evaluate(() => (document.documentElement.scrollWidth <= innerWidth ? []
        : [...document.querySelectorAll("body *")].filter((node) => node.getBoundingClientRect().right > innerWidth + 1).map((node) => `${node.tagName} ${node.id || node.className}`))), [], name);
    };
    const background = await page.evaluate(() => getComputedStyle(document.body).backgroundColor.match(/\d+/g).map(Number));
    assert.ok(background.every((part) => (dark ? part < 60 : part > 195)), String(background));

    await it.logIn();
    await it.choose("IMAGE_TYPE", /^Desktop(?! \+)/);
    await it.choose("KERNEL", /^Build your own/);
    await page.evaluate(() => { for (const part of document.querySelectorAll("#sections details")) part.open = true; });
    await fits("settings");
    await page.getByRole("link", { name: "Open all kernel options" }).click();
    await it.heading("Kernel options");
    await fits("kernel");
    await page.getByRole("searchbox").fill("btrfs");
    await page.getByText("3 options found").first().waitFor();
    await fits("kernel-search");
    await page.locator(".kernel .dock").getByRole("link", { name: "Done" }).click();
    await it.button("Build image").click();
    await it.heading("Building your image");
    await fits("building");
    await it.heading("Your image is ready");
    await fits("done");
    it.noErrors();
  });
}
