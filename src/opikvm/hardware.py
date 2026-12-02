from __future__ import annotations

import os
import subprocess
from pathlib import Path


def find_uvc_video_device(sysfs_root: Path = Path("/sys/class/video4linux")) -> str | None:
    """Return the first UVC node that advertises Video Capture capability."""
    for sysdev in sorted(sysfs_root.glob("video*")):
        try:
            driver = Path(os.path.realpath(sysdev / "device" / "driver")).name
        except OSError:
            continue
        if driver == "uvcvideo":
            device = f"/dev/{sysdev.name}"
            if sysfs_root != Path("/sys/class/video4linux"):
                return device
            try:
                result = subprocess.run(
                    ["v4l2-ctl", "-D", "-d", device],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
            except (OSError, subprocess.SubprocessError):
                continue
            if "Video Capture" in result.stdout:
                return device
    return None


def resolve_video_device(configured: str) -> str | None:
    if configured != "auto":
        return configured
    return find_uvc_video_device()
