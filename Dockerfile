FROM debian:trixie-slim

ENV DEBIAN_FRONTEND=noninteractive

# First group: what pi-gen needs (its "depends" files). Second group: what our own program
# needs to check settings, hash the password and draw the boot animations.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        arch-test bc ca-certificates curl debootstrap dosfstools e2fsprogs fdisk file git gpg \
        kmod libcap2-bin parted pigz qemu-user quilt rsync udev xxd xz-utils zerofree zip \
        fonts-dejavu-core fonts-droid-fallback fonts-inter fonts-jetbrains-mono fonts-nanum \
        fonts-noto-color-emoji locales openssl python3 python3-pil tzdata xkb-data \
    && rm -rf /var/lib/apt/lists/*

# pi-gen is pinned so that a build that works today still works tomorrow. The packages inside
# your image are always the latest ones. To update, copy the newest commit of each branch from
# https://github.com/RPi-Distro/pi-gen (branch "arm64" for 64-bit, "master" for 32-bit).
ARG PIGEN_ARM64=ac7da68984dee90bee0e581a3dd2af067ec824bd
ARG PIGEN_ARMHF=ef670ac8d460d683c25cebdfededcdf782d7ae92
ADD https://github.com/RPi-Distro/pi-gen.git#${PIGEN_ARM64} /pi-gen/arm64
ADD https://github.com/RPi-Distro/pi-gen.git#${PIGEN_ARMHF} /pi-gen/armhf
ENV PIGEN_ARM64=${PIGEN_ARM64} PIGEN_ARMHF=${PIGEN_ARMHF} PYTHONDONTWRITEBYTECODE=1

COPY builder/ /builder/
# Files from Windows don't know that they are programs
RUN chmod +x /builder/pi-image && find /builder -name '*.sh' -exec chmod +x {} + \
    && python3 -m compileall -q /builder/piimage

VOLUME /work
WORKDIR /project
ENTRYPOINT ["/builder/pi-image"]
CMD ["build"]
