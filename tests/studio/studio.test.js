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

test("a finished image only explains what is in it", async (t) => {
  const it = await open(t);
  const { page } = it, wifi = page.locator(".todo li", { hasText: "pi-wifi.txt" }), update = page.locator(".todo li", { hasText: "pi-update" });
  const build = async () => {
    await page.locator("#go").click();
    await it.heading("Your image is ready");
    await page.locator(".todo li").first().waitFor();
  };
  await it.logIn();
  await it.showAdvanced();
  await page.locator("#field-HOTSPOT_NAME").fill("Caravan");
  await page.locator("#field-HOTSPOT_PASSWORD").fill("hunter22");
  await build();
  assert.deepEqual([await wifi.count(), await update.count()], [0, 1]);

  // A TV that nobody can log in on
  await page.getByRole("link", { name: "Back to the settings" }).click();
  await page.locator("#field-HOTSPOT_NAME").fill("");
  await page.locator(".preset", { hasText: /TV|media/i }).first().click();
  await it.row("ENABLE_SSH").getByRole("switch").uncheck();
  await build();
  assert.deepEqual([await wifi.count(), await update.count()], [1, 0]);
  it.noErrors();
});

test("another country takes its time zone along", async (t) => {
  const it = await open(t, { zone: "America/Chicago" });
  const { page } = it, country = page.locator("#field-WPA_COUNTRY"), zone = page.locator("#field-TIMEZONE_DEFAULT");
  const choose = async (field, text) => {
    await field.fill(text);
    await page.getByRole("option").first().click();
  };
  assert.equal(await zone.inputValue(), "America/Chicago");
  await it.logIn();
  await it.button("Save").click();
  await it.says("Saved");
  await page.reload();
  await page.locator("#settings").waitFor();
  await choose(country, "Norway");
  await it.says("The time zone");
  assert.equal(await zone.inputValue(), "Europe/Oslo");

  // What you did choose yourself stays, and so does another zone of the new country
  await choose(zone, "Los Angeles");
  await choose(country, "United States");
  await it.says(/^(?!.*time zone).*keyboard/);
  assert.equal(await zone.inputValue(), "America/Los Angeles");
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
  await page.getByRole("switch", { name: "Faster timer", checked: true }).waitFor(); // Asked again when you come back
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

  // What is for another version or model isn't lost when you undo something
  await page.evaluate(async () => {
    const { number } = await (await fetch("api/kernel/state")).json();
    await fetch("api/kernel/undo", { method: "POST", headers: { "X-Pi-Image": "1" }, body: JSON.stringify({ menu: number, text: "CONFIG_LATER=y\n" }) });
  });
  await option("BTRFS_FS").getByRole("radio", { name: "Off" }).click();
  await it.says("Also changed, because they belong together");
  await page.locator("#toast").getByRole("button", { name: "Undo" }).click();
  await page.locator(".kernel .dock").getByText("1 option changed").waitFor();
  await page.locator(".changes li", { hasText: "LATER" }).getByText("Not in this version").waitFor();
  await it.button("Forget LATER").click();
  await dock.getByText("Nothing changed yet").waitFor();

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

test("leaving the options while they load", async (t) => {
  const it = await open(t);
  const { page } = it, option = optionIn(page), model = page.getByLabel("Show the options for"), toast = page.locator("#toast.shown");
  const isAt = async (hash, id) => {
    await page.waitForTimeout(400); // Longer than an answer takes
    assert.deepEqual(await page.evaluate(() => [location.hash, document.title]), [hash, "Pi Image Studio"]);
    assert.ok(await page.locator(id).isVisible());
  };
  await it.choose("KERNEL", /^Build your own/);
  await page.getByRole("link", { name: "Open all kernel options" }).click();
  await it.heading("Kernel options");
  await page.locator(".index a", { hasText: "Kernel Features" }).click();
  await it.heading("Kernel Features");
  await page.route(/api\/kernel\/page/, async (route) => {
    await new Promise((resolve) => { setTimeout(resolve, 250); });
    await route.continue().catch(() => {}); // The page may not wait for it
  });
  // Leaving the field saves the number, and the page is asked for again
  await option("NR_CPUS").getByRole("textbox").fill("8");
  await page.locator(".kernel .dock").getByRole("link", { name: "Done" }).click();
  await isAt("#settings", "#settings");
  await page.goBack();
  await it.heading("Kernel Features");
  await page.locator(".index a", { hasText: "File systems" }).click();
  await page.locator(".kernel .dock").getByRole("link", { name: "Done" }).click();
  await isAt("#settings", "#settings");
  // The same when the menu has another number now, or isn't there any more
  const leave = async () => {
    await page.locator(".kernel .dock").getByRole("link", { name: "Done" }).click();
    await isAt("#settings", "#settings");
  };
  for (const index of [1, 0]) {
    await page.goBack();
    await it.heading("File systems");
    await model.selectOption({ index });
    await page.locator("#kernel-steps li").first().waitFor();
    await leave();
  }
  await page.goto(`${it.address}#kernel/999999`);
  await leave();
  assert.equal(await toast.count(), 0);
  await page.unroute(/api\/kernel\/page/);

  // Another change ends the offer to undo the one before, also a switch in the settings and another model
  const turnOff = async () => {
    await page.goto(`${it.address}#kernel/search/btrfs`);
    await option("BTRFS_FS").getByRole("radio", { name: "Built in" }).click();
    await option("BTRFS_FS").getByRole("radio", { name: "Off" }).click();
    await it.says("Also changed, because they belong together");
  };
  await turnOff();
  await page.locator(".kernel .dock").getByRole("link", { name: "Done" }).click();
  await page.getByRole("switch", { name: "Faster timer" }).check();
  assert.equal(await toast.count(), 0);
  await turnOff();
  await model.selectOption({ label: "Pi 5" });
  assert.equal(await toast.count(), 0);

  // You came back while it was opening
  await page.locator("#kernel-steps li").first().waitFor();
  await page.getByRole("link", { name: "Back to the settings" }).click();
  await page.getByRole("link", { name: "Show progress" }).click();
  await page.locator("#kernel-steps li").first().waitFor();
  await it.elsewhere("api/kernel/close", {});
  await it.button("Open them again").click();
  await model.waitFor();
  assert.equal(await model.inputValue(), "2712");

  // Something went wrong in Studio
  await page.route(/api\/kernel\/page/, (route) => route.fulfill({ status: 422, json: { error: "Something went wrong" } }));
  await page.locator(".index a", { hasText: "File systems" }).click();
  await it.button("Open the options again").click();
  await page.unroute(/api\/kernel\/page/);
  await page.locator("#kernel-steps li").first().waitFor();
  await it.heading("Kernel options");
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

  // An older pi-gen can have other models
  await it.showAdvanced();
  const asked = page.waitForRequest(/kernel\/models\?.*pigen=tested/);
  await it.choose("PIGEN_VERSION", /^Tested/);
  await asked;
  await it.choose("PIGEN_VERSION", /^Newest/);

  // So can an older version of Raspberry Pi OS
  await it.choose("OS_VERSION", "bookworm");
  await it.row("KERNEL_MODELS").getByLabel("Pi 5").waitFor({ state: "detached" });

  // Without going to another window it is enough to change a setting a bit later
  await page.clock.install();
  online = false;
  await it.choose("OS_VERSION", /^Newest/);
  await it.row("KERNEL_MODELS").getByText("Couldn't reach github.com").waitFor();
  online = true;
  await page.clock.fastForward(6000);
  await page.getByLabel("Name on the network", { exact: true }).fill("workshop");
  await it.row("KERNEL_MODELS").getByLabel("Pi 5").waitFor();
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
    await it.showAdvanced();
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
