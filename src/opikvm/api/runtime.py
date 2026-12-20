from __future__ import annotations

import asyncio
from typing import Optional
from ..auth import BasicAuth
from ..sessions import SessionStore, LoginLimiter
from ..config import Settings
from ..hid import HIDController
from ..network import NetworkManager
from ..state import ApplianceStateStore
from ..system import HelperClient
from ..tailscale import TailscaleClient
from ..video import VideoStreamer
settings = Settings()
settings.validate()
state_store = ApplianceStateStore(settings.state_path)
auth = BasicAuth(verifier=lambda username, password: state_store.authenticate(username, password))
sessions = SessionStore()
login_limiter = LoginLimiter()
verified_generation: Optional[str] = None
hid = HIDController(settings.keyboard_device, settings.mouse_device)
video = VideoStreamer(settings)
network = NetworkManager(
    interface=settings.wifi_interface,
    setup_profile=settings.setup_profile,
    setup_ssid=settings.setup_ssid,
    setup_password=settings.setup_password,
    setup_address=settings.setup_address,
)
tailscale = TailscaleClient()
helper = HelperClient(settings.helper_path)
input_session_lock = asyncio.Lock()
input_session_active = False
