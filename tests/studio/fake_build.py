"""Pretends to build, in a few seconds. The name of the Pi decides what happens: "broken" fails, and "slow" goes on until you stop it."""

import json
import os
import signal
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from support import settings


def emit(**event) -> None:
    print(json.dumps(event), flush=True)


def stop(*_) -> None:
    emit(type="failed", message="Stopped.", log=[])
    sys.exit(130)


signal.signal(signal.SIGTERM, stop)
name = settings.load(Path(os.environ["PROJECT_DIR"]) / "config.env", environment={}).values["TARGET_HOSTNAME"]
only_kernel = "kernel" in sys.argv
steps = [("prepare", "Getting things ready", 20)] + ([("kernel-v8", "Building the kernel for Pi 3, 4 and Zero 2 W", 3600)] if only_kernel else
                                                     [("stage0", "Downloading the base system", 720), ("export-image", "Creating the image file", 600)])
emit(type="plan", steps=[{"key": key, "label": label, "seconds": seconds} for key, label, seconds in steps], reused=not only_kernel)
for key, _, _ in steps:
    emit(type="step", key=key, time="13:20:52")
    for i in range(5):
        emit(type="log", line=f"{key}: line {i} " + "with-a-very-long-word-in-it" * 10)
        time.sleep(0.1)
if name == "slow":
    time.sleep(120)
if name == "broken":
    emit(type="failed", message="The package “nginks” doesn't exist. Look in customize/packages.txt.", log=["E: Unable to locate package nginks"])
elif only_kernel:
    emit(type="note", text="This kernel has no NET_SCH_FQ_PIE, so that option isn't in it.")
    emit(type="done", kernel=["linux-image-6.18.70-studio-rpi-v8_1_arm64.deb", "linux-image-6.18.70-studio-rpi-2712_1_arm64.deb"], version="6.18.70-studio-rpi-v8", minutes=74)
else:
    emit(type="done", image=f"{name}-lite-arm64.img.xz", megabytes=612, minutes=35)
