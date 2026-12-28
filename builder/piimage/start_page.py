"""output/START-HERE.html: what to do with the finished image. Has no passwords in it."""

import base64
from collections.abc import Sequence
from html import escape
from pathlib import Path
from string import Template

from .apps import APPS
from .prepare import has_wifi_file, make_splash
from .settings import Values, split_list
from .splash import SplashError
from .themes import THEMES

TEMPLATE = Path(__file__).with_name("start-page.html")


def code(text: str) -> str:
    return f"<code>{escape(text)}</code>"


def link(url: str, text: str = "") -> str:
    return f'<a href="{escape(url)}">{escape(text or url)}</a>'


def picture(values: Values, project: Path) -> str:
    try:
        splash = make_splash(values, project)
    except SplashError:  # The logo was removed during the build. The image is fine
        return ""
    if not splash:
        return ""
    data = base64.b64encode(splash.preview(960, 540)).decode()
    return f'<img class="screen" width="960" height="540" alt="The boot screen of your Pi" src="data:image/webp;base64,{data}">'


def setup_step(values: Values) -> str:
    """Only in an image for other people, who fill in their own password and Wi-Fi"""
    if values["SHARE_IMAGE"] != "1":
        return ""
    return ("<li><h3>Fill in your password and Wi-Fi</h3><ul>"
            "<li>Take the card out of your computer and put it back in.</li>"
            "<li>Open the drive called <b>bootfs</b>. If Windows asks to format a drive, choose <b>Cancel</b>.</li>"
            f"<li>Open the file {code('pi-setup.txt')} in it, choose a password, and fill in your Wi-Fi if you use that. Save the file.</li></ul></li>")


def network_help(values: Values) -> str:
    if values["SHARE_IMAGE"] == "1":
        return (f"<p>It joins the Wi-Fi that you filled in, or uses a network cable. If something in {code('pi-setup.txt')} isn't right, the screen says what. "
                f"It's also in the file {code('pi-setup-problem.txt')} on the card.</p>")
    if values["HOTSPOT_NAME"]:
        return f"<p>Your Pi makes its own Wi-Fi network. Connect to <b>{escape(values['HOTSPOT_NAME'])}</b> first, with the hotspot password you chose.</p>"
    if values["WPA_ESSID"]:
        return f"<p>It connects to your Wi-Fi <b>{escape(values['WPA_ESSID'])}</b> by itself.</p>"
    return "<p>Connect a network cable first: there is no Wi-Fi set up in this image.</p>"


def login_help(values: Values, host: str) -> str:
    user, page = values["FIRST_USER_NAME"], values["KIOSK_URL"]
    parts = []
    if page:
        parts.append(f"<p>The screen shows {link(page)} as soon as the Pi has started.</p>")
    desktop = values["IMAGE_TYPE"] != "lite" and not page
    if desktop:
        opens = "The desktop opens by itself." if values["AUTOLOGIN"] == "1" else f"When the desktop asks, log in as {code(user)} with the password you chose."
        parts.append(f"<p>Connect a screen, a keyboard and a mouse. {opens}</p>")
    if values["ENABLE_SSH"] == "1":
        proof = "You need the SSH key you added." if values["PUBKEY_ONLY_SSH"] == "1" else "Use the password you chose. Nothing shows while you type it."
        parts.append(f"<p>{'Or to' if desktop else 'To'} log in from another computer, open Terminal there (on Windows: PowerShell) and type:</p><pre>ssh {escape(user)}@{escape(host)}</pre>"
                     f"<p>Answer <b>yes</b> the first time. {proof}</p>")
        if values["SHARE_IMAGE"] == "1":
            parts.append(f"<p>If you changed the name in {code('pi-setup.txt')}, use that instead of {code(values['TARGET_HOSTNAME'])} everywhere.</p>")
    elif values["IMAGE_TYPE"] == "lite" and "kodi" in split_list(values["APPS"]):
        parts.append("<p>Kodi starts on the TV. You can't log in on this Pi, because SSH is off. Turn it on and build again if you want to.</p>")
    elif not desktop:
        first = "Connect a keyboard, press Ctrl+Alt+F2," if page else "Connect a screen and a keyboard,"
        parts.append(f"<p>{first} and log in as {code(user)} with the password you chose. SSH is off.</p>")
    if values["CONNECT_KEY"]:
        parts.append(f"<p>Or open {link('https://connect.raspberrypi.com')} in any browser. "
                     "Your Connect key works once, and only for six hours after you made it, so don't wait too long with the first start.</p>")
    if values["ENABLE_SSH"] == "1" or values["CONNECT_KEY"] or "kodi" not in split_list(values["APPS"]) or desktop:  # You can log in
        parts.append(f"<p>To update the Pi and its apps now and then, type {code('pi-update')}.</p>")
        parts.append(f"<p>Do you have an older Pi? Put its SD card in a USB card reader, connect that to the new Pi, and type {code('pi-restore')} there to copy your files and apps. To make a backup on a USB drive, type {code('pi-backup')}.</p>")
    return "".join(parts)


def app_card(key: str, host: str, user: str) -> str:
    app = APPS[key]
    address, usage = app.link.format(host=host, user=user), app.usage.format(host=host, user=user)
    how = f"<p>{link(address, address.removeprefix('http://'))}</p>" if address else ""
    if not address and not usage and app.desktop:
        how = "<p>It's in the menu of the desktop.</p>"
    if usage:  # Commands start with a small letter, sentences don't
        how += f"<p>{code(usage) if usage[0].islower() else escape(usage)}</p>"
    return f"<li><h3>{escape(app.label)}</h3><p class=quiet>{escape(app.description)}</p>{how}</li>"


def app_section(apps: Sequence[str], host: str, user: str) -> str:
    if not apps:
        return ""
    wait = ""
    if any(APPS[key].container for key in apps):
        names = " and ".join(filter(None, [", ".join([APPS[key].label for key in apps if APPS[key].container][:-1]),
                                           [APPS[key].label for key in apps if APPS[key].container][-1]]))
        wait = f"<p>The Pi downloads {escape(names)} the first time it starts. That needs internet, and can take ten minutes or more.</p>"
    return f"<h2>Your apps</h2>{wait}<ul class=apps>{''.join(app_card(key, host, user) for key in apps)}</ul>"


def address_help(values: Values, host: str) -> str:
    if values["STATIC_IP"]:
        address = values["STATIC_IP"].split("/")[0]
        return f"Your Pi always has the address {code(address)}. Use that instead of {code(host)}."
    if values["HOTSPOT_NAME"]:
        return f"Use the address {code('10.42.0.1')} instead of {code(host)}."
    return (f"Wait a few minutes after the first start and try again. If it still doesn't work, open your router's page, "
            f"find {code(values['TARGET_HOSTNAME'])} in the list of devices, and use its address (such as {code('192.168.1.23')}) instead of {code(host)}.")


def trouble(values: Values, host: str) -> str:
    """Questions and answers for when something doesn't work"""
    answers = {f"{host} isn't found": address_help(values, host)}
    if values["SHARE_IMAGE"] == "1":
        answers["The Wi-Fi doesn't work"] = (
            f"Turn the Pi off and put its card in your computer. Fill in the Wi-Fi in {code('pi-setup.txt')} once more, save the file, and start the Pi with the card again.")
    elif has_wifi_file(values):
        answers["The Wi-Fi doesn't work, or you have a new router" if values["WPA_ESSID"] else "You want to use Wi-Fi"] = (
            f"You don't need a new image. Turn the Pi off and put its card in your computer. Open the drive called <b>bootfs</b>, and in it the file {code('pi-wifi.txt')}. "
            "If Windows asks to format a drive, choose <b>Cancel</b>. Fill in the Wi-Fi, save the file, and start the Pi with the card again. "
            f"If it still doesn't work, look if there is a file {code('pi-wifi-problem.txt')} on the card. It says what is wrong.")
    if values["ENABLE_SSH"] == "1":
        answers["SSH says that the host identification has changed"] = (
            f"That is normal when you used the same name for an earlier image. Type {code('ssh-keygen -R ' + host)} once, and log in again.")
    if values["SPLASH"] in THEMES:
        answers["The animation doesn't end"] = (
            "Connect a keyboard and press Esc to see the messages behind it."
            + ("" if values["SHARE_IMAGE"] == "1" else " To always see them, choose Text as the boot animation and build again."))
    return "".join(f"<h3>{escape(question)}</h3><p>{answer}</p>" for question, answer in answers.items())


def write_start_page(path: Path, values: Values, apps: Sequence[str], image: str, project: Path) -> None:
    name, user = values["TARGET_HOSTNAME"], values["FIRST_USER_NAME"]
    host = f"{name}.local"
    path.write_text(Template(TEMPLATE.read_text(encoding="utf-8")).substitute(
        name=escape(name), host=escape(host), image=escape(image), picture=picture(values, project), setup=setup_step(values), network=network_help(values),
        share="The image doesn't have your passwords in it, so you can share it. Everything in your customize folder is in it."
        if values["SHARE_IMAGE"] == "1" else "The image has your passwords in it, so don't share it. This page doesn't.",
        login=login_help(values, host), apps=app_section(apps, host, user), trouble=trouble(values, host),
    ), encoding="utf-8")
