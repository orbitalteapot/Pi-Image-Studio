Make your own Raspberry Pi image without a terminal. Download the file for your computer and open it:

| Your computer | File |
| --- | --- |
| Windows | Pi-Image-Studio-Windows.exe |
| Mac | Pi-Image-Studio-Mac.dmg |
| Ubuntu, Debian and similar | Pi-Image-Studio-Linux-amd64.deb |
| Other Linux | Pi-Image-Studio-Linux-x86_64.AppImage |

## What's new in 1.1

- Build your own kernel, the core of the system. A menu shows all its options, with a search and an explanation
- Choose the version of Raspberry Pi OS. New versions appear in the list by themselves
- Add any package, and lines for `config.txt`, under "Your extras". Studio looks first if the packages exist
- Correct the Wi-Fi with a file on the SD card. You don't need a new image when you get a new router
- Type `pi-update` on the Pi to update the system and your apps. Apps in Docker can also update themselves every week
- See all your images on one page. A new one no longer replaces an older one
- Use more than one SSH key, one for each of your computers
- The app tells you when there is a new version. You can turn that off in the Help menu

The Wi-Fi file and `pi-update` are in images that you make with this version. Your own kernel needs about 15 GB of extra disk space, and the first one takes a while.

## Good to know

**Do you already have the app?** Close it and install the new one over it. Your settings and images stay. The first start takes a few minutes again.

The app needs Docker, and helps you to get it. Your computer may warn about the app, because it isn't signed. [This is how you open it anyway](https://github.com/orbitalteapot/Pi-Image-Studio#the-app-no-terminal-needed).

**SHA256SUMS** lets you check that a download is complete.
