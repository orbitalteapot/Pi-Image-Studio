Your own kernel, the core of the system. This folder only counts when you choose "Build your own" in Studio, or `KERNEL="custom"` in `config.env`.

- `kernel.config`: the options that you changed. Studio writes it for you. You can also write it yourself, one option per line:

      CONFIG_HZ_1000=y
      CONFIG_MINIX_FS=m
      # CONFIG_BTRFS_FS is not set

  `y` = built in, `m` = a separate driver that is loaded when it's needed. All other options stay the way Raspberry Pi has them. If an option isn't possible, the build says so and leaves it out.
- `anything.patch`: a change to the source code, for example for a new screen or sound card. They are added in the order of their names, so `01-screen.patch` comes before `02-sound.patch`.

## On a Pi that you already have

You don't need a new image to update a kernel. `docker compose run --rm pi kernel` builds only the kernel, and puts it in `output/kernel`. Copy the file for your model to the Pi, and run this there:

    sudo apt install ./linux-image-*.deb
    sudo reboot

`uname -r` shows which kernel is in use. Yours ends with `-studio-rpi-` and the model. The Pi uses the kernel with the highest version. If that isn't yours, the installation tells you what to do.

## Good to know

- If you build a kernel for only some models, the others keep Raspberry Pi's kernel. But all models share the folder with overlays (the files for screens, sound cards and so on), and in a new image it has the ones of your kernel. So build for all models if a patch changes an overlay, or if you chose another version of Linux or an older Raspberry Pi OS. Updates on the Pi put back the overlays of the kernel that this Pi uses.
- Your own kernel gets no updates with `apt` or `pi-update`. Build it again now and then, because new versions repair security problems.
- To go back to the kernel of Raspberry Pi, for example on a Pi 4: `sudo apt install linux-image-rpi-v8`. On a Pi 5 it's `linux-image-rpi-2712`. Then restart.
- Programs that build their own driver on the Pi (their names often end with `-dkms`) don't work with your own kernel.
- If you share the image or the kernel with other people, also tell them which version you used, and give them the files in this folder. The license of Linux (GPL) asks for that.
