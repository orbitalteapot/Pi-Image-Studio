Your own Docker apps. Make a folder for each one, with a `compose.yaml` in it:

    customize/apps/blog/compose.yaml

It ends up in `/opt/compose/blog` on the Pi, and starts by itself. Docker is added to the image for you, and downloads the app the first time the Pi has internet. To get a newer version later, type `pi-update` on the Pi.
