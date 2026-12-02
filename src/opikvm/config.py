from __future__ import annotations

import os
from dataclasses import dataclass, field


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    host: str = field(default_factory=lambda: os.getenv("KVM_HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: int(os.getenv("KVM_PORT", "8000")))
    keyboard_device: str = field(default_factory=lambda: os.getenv("KVM_KEYBOARD_DEVICE", "/dev/hidg0"))
    mouse_device: str = field(default_factory=lambda: os.getenv("KVM_MOUSE_DEVICE", "/dev/hidg1"))
    video_device: str = field(default_factory=lambda: os.getenv("KVM_VIDEO_DEVICE", "auto"))
    video_size: str = field(default_factory=lambda: os.getenv("KVM_VIDEO_SIZE", "1280x720"))
    video_fps: int = field(default_factory=lambda: int(os.getenv("KVM_VIDEO_FPS", "30")))
    video_input_format: str = field(default_factory=lambda: os.getenv("KVM_VIDEO_INPUT_FORMAT", "mjpeg"))
    video_copy: bool = field(default_factory=lambda: _bool("KVM_VIDEO_COPY", True))
    video_quality: int = field(default_factory=lambda: int(os.getenv("KVM_VIDEO_QUALITY", "5")))
    state_path: str = field(default_factory=lambda: os.getenv("KVM_STATE_PATH", "/etc/opikvm/state.json"))
    helper_path: str = field(default_factory=lambda: os.getenv("KVM_HELPER_PATH", "/usr/local/sbin/opikvm-helper"))
    setup_ssid: str = field(default_factory=lambda: os.getenv("KVM_SETUP_SSID", "OrangePi-KVM-Setup"))
    setup_password: str = field(default_factory=lambda: os.getenv("KVM_SETUP_PASSWORD", "12345678"))
    setup_address: str = field(default_factory=lambda: os.getenv("KVM_SETUP_ADDRESS", "192.168.4.1/24"))
    setup_profile: str = field(default_factory=lambda: os.getenv("KVM_SETUP_PROFILE", "opikvm-setup"))
    wifi_interface: str = field(default_factory=lambda: os.getenv("KVM_WIFI_INTERFACE", ""))
    network_recovery_timeout: int = field(default_factory=lambda: int(os.getenv("KVM_NETWORK_RECOVERY_TIMEOUT", "60")))

    def validate(self) -> None:
        if not 1 <= self.port <= 65535:
            raise RuntimeError("KVM_PORT must be between 1 and 65535")
        if not 8 <= len(self.setup_password) <= 63:
            raise RuntimeError("KVM_SETUP_PASSWORD must contain 8-63 characters")
        if not 5 <= self.network_recovery_timeout <= 90:
            raise RuntimeError("KVM_NETWORK_RECOVERY_TIMEOUT must be between 5 and 90 seconds")
        if self.video_size not in {"640x480", "1280x720", "1920x1080"}:
            raise RuntimeError("KVM_VIDEO_SIZE is not allowed")
        if self.video_fps not in {10, 15, 20, 25, 30, 60}:
            raise RuntimeError("KVM_VIDEO_FPS is not allowed")
        if not 2 <= self.video_quality <= 31:
            raise RuntimeError("KVM_VIDEO_QUALITY must be between 2 and 31")
