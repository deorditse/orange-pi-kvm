from __future__ import annotations

import json
import asyncio
import ipaddress
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from .auth import BasicAuth
from .config import Settings
from .hardware import resolve_video_device
from .hid import HIDController, HIDUnavailable
from .network import NetworkError, NetworkManager
from .state import ApplianceStateStore, StateError
from .system import ALLOWED_SERVICES, HelperClient, SystemActionError
from .tailscale import TailscaleClient
from .video import VideoStreamer

BASE_DIR = Path(__file__).resolve().parents[2]
WEB_DIR = BASE_DIR / "web"

settings = Settings()
settings.validate()
state_store = ApplianceStateStore(settings.state_path)
auth = BasicAuth(verifier=state_store.authenticate)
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

app = FastAPI(title="Orange Pi KVM", docs_url=None, redoc_url=None, openapi_url=None)
input_session_lock = asyncio.Lock()
input_session_active = False


class SetupRequest(BaseModel):
    ssid: str = Field(min_length=1, max_length=32)
    wifi_password: str = Field(default="", max_length=63)
    hidden: bool = False
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8, max_length=256)
    hostname: str = Field(min_length=1, max_length=63)
    tailscale_auth_key: str = Field(default="", max_length=512)


class VideoSettingsRequest(BaseModel):
    size: str
    fps: int
    quality: int


class InteractiveTailscaleRequest(BaseModel):
    ssid: str = Field(min_length=1, max_length=32)
    wifi_password: str = Field(default="", max_length=63)
    hidden: bool = False


class RestartRequest(BaseModel):
    service: str
    confirm: bool = False


class RebootRequest(BaseModel):
    confirm: bool = False


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-real-ip")
    return forwarded or (request.client.host if request.client else "")


def _is_setup_client(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network("192.168.4.0/24")
    except ValueError:
        return False


def require(request: Request, *, allow_setup_default: bool = False) -> None:
    auth.require_request(request)
    state = state_store.load()
    credentials = auth.credentials(request.headers.get("authorization"))
    if not state.onboarding_complete and credentials == ("123", "123"):
        if not allow_setup_default or not _is_setup_client(_client_ip(request)):
            raise HTTPException(status_code=403, detail="Default credentials are restricted to setup mode")


def _problem(exc: Exception, status_code: int = 400) -> HTTPException:
    return HTTPException(status_code=status_code, detail=str(exc))


def _bounded_input_int(value: object, minimum: int, maximum: int) -> int:
    if type(value) is not int:
        raise ValueError("Input value must be an integer")
    return max(minimum, min(maximum, value))


def _udc_states() -> dict[str, str]:
    states: dict[str, str] = {}
    for state_file in Path("/sys/class/udc").glob("*/state"):
        try:
            states[state_file.parent.name] = state_file.read_text().strip()
        except OSError:
            states[state_file.parent.name] = "unreadable"
    return states


@app.get("/")
async def index(request: Request) -> FileResponse:
    require(request, allow_setup_default=True)
    return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/app.js")
async def javascript(request: Request) -> FileResponse:
    require(request, allow_setup_default=True)
    return FileResponse(WEB_DIR / "app.js", media_type="text/javascript")


@app.get("/style.css")
async def stylesheet(request: Request) -> FileResponse:
    require(request, allow_setup_default=True)
    return FileResponse(WEB_DIR / "style.css", media_type="text/css")


@app.get("/api/status")
async def status(request: Request) -> JSONResponse:
    require(request, allow_setup_default=True)
    video_device = resolve_video_device(settings.video_device)
    udc = _udc_states()
    try:
        network_status = network.status()
    except NetworkError as exc:
        network_status = {"mode": "unavailable", "error": str(exc)}
    state = state_store.load()
    return JSONResponse(
        {
            "keyboard": hid.keyboard.available,
            "mouse": hid.mouse.available,
            "managed_computer": any(value == "configured" for value in udc.values()),
            "video": bool(video_device and Path(video_device).exists()),
            "video_device": video_device,
            "video_service": Path("/run/opikvm/video.sock").exists(),
            "video_settings": {"size": settings.video_size, "fps": settings.video_fps, "quality": settings.video_quality},
            "udc": udc,
            "network": network_status,
            "tailscale": tailscale.status(),
            "onboarding_complete": state.onboarding_complete,
            "hostname": state.hostname,
        }
    )


@app.get("/api/network/scan")
async def scan_networks(request: Request) -> JSONResponse:
    require(request, allow_setup_default=True)
    try:
        return JSONResponse({"networks": network.scan()})
    except NetworkError as exc:
        raise _problem(exc, 503) from exc


@app.get("/api/setup/status")
async def setup_status(request: Request) -> JSONResponse:
    require(request, allow_setup_default=True)
    state = state_store.load()
    return JSONResponse({"complete": state.onboarding_complete, "hostname": state.hostname})


@app.post("/api/setup/complete")
async def complete_setup(payload: SetupRequest, request: Request) -> JSONResponse:
    require(request, allow_setup_default=True)
    try:
        state_store.prepare_onboarding(payload.username, payload.password, payload.hostname)
        helper.connect_wifi(payload.ssid, payload.wifi_password, hidden=payload.hidden)
        if payload.tailscale_auth_key:
            helper.tailscale_key(payload.tailscale_auth_key)
        for _ in range(15):
            if tailscale.status().get("connected"):
                break
            await asyncio.sleep(2)
        else:
            raise SystemActionError("Tailscale did not reach connected state")
        helper.set_hostname(payload.hostname)
        helper.complete_state(payload.username, payload.password, payload.hostname)
        return JSONResponse({"ok": True, "message": "Configuration saved; reconnect using the new network and credentials"})
    except (StateError, SystemActionError) as exc:
        try:
            helper.setup_mode()
        except SystemActionError:
            pass
        raise _problem(exc) from exc


@app.post("/api/tailscale/login")
async def tailscale_login(payload: InteractiveTailscaleRequest, request: Request) -> JSONResponse:
    require(request, allow_setup_default=True)
    try:
        if state_store.load().onboarding_complete:
            output = await asyncio.to_thread(helper.tailscale_login)
            url = next((token for token in output.split() if token.startswith("https://login.tailscale.com/")), "")
            if not url:
                raise SystemActionError("Tailscale did not provide an authorization URL")
            return JSONResponse({"ok": True, "url": url})
        await asyncio.to_thread(
            helper.tailscale_interactive,
            payload.ssid,
            payload.wifi_password,
            hidden=payload.hidden,
        )
        return JSONResponse({"ok": True, "message": "Setup Wi-Fi will return; waiting for authorization URL"})
    except SystemActionError as exc:
        raise _problem(exc, 502) from exc


@app.get("/api/tailscale/login-url")
async def tailscale_login_url(request: Request) -> JSONResponse:
    require(request, allow_setup_default=True)
    if state_store.load().onboarding_complete:
        raise HTTPException(status_code=409, detail="Onboarding is already complete")
    try:
        url = helper.tailscale_login_url().strip()
        if not url.startswith("https://login.tailscale.com/"):
            raise SystemActionError("Authorization URL is not ready")
        return JSONResponse({"url": url})
    except SystemActionError as exc:
        raise _problem(exc, 404) from exc


@app.post("/api/video/settings")
async def update_video(payload: VideoSettingsRequest, request: Request) -> JSONResponse:
    require(request)
    try:
        helper.apply_video(payload.size, payload.fps, payload.quality)
        return JSONResponse({"ok": True})
    except SystemActionError as exc:
        raise _problem(exc) from exc


@app.post("/api/system/restart")
async def restart_service(payload: RestartRequest, request: Request) -> JSONResponse:
    require(request)
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="Confirmation required")
    if payload.service not in ALLOWED_SERVICES:
        raise HTTPException(status_code=400, detail="Service is not allowed")
    try:
        helper.restart(payload.service)
        return JSONResponse({"ok": True})
    except SystemActionError as exc:
        raise _problem(exc, 502) from exc


@app.post("/api/system/reboot")
async def reboot(payload: RebootRequest, request: Request) -> JSONResponse:
    require(request)
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="Confirmation required")
    try:
        helper.reboot()
        return JSONResponse({"ok": True, "message": "Orange Pi is rebooting"})
    except SystemActionError as exc:
        raise _problem(exc, 502) from exc


@app.get("/stream.mjpeg")
async def stream(request: Request) -> StreamingResponse:
    require(request)
    return StreamingResponse(
        video.frames(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.websocket("/ws/input")
async def input_socket(websocket: WebSocket) -> None:
    global input_session_active
    if not await auth.require_websocket(websocket):
        return
    state = state_store.load()
    if not state.onboarding_complete:
        await websocket.close(code=4403, reason="KVM input is disabled until onboarding completes")
        return
    async with input_session_lock:
        if input_session_active:
            await websocket.close(code=4429, reason="Another KVM input session is active")
            return
        input_session_active = True
    try:
        await websocket.accept()
        while True:
            message = json.loads(await websocket.receive_text())
            kind = message.get("type")
            try:
                if kind == "key":
                    hid.keyboard.event(str(message.get("code", "")), bool(message.get("down")))
                elif kind == "mouse":
                    hid.mouse.event(
                        dx=_bounded_input_int(message.get("dx", 0), -4096, 4096),
                        dy=_bounded_input_int(message.get("dy", 0), -4096, 4096),
                        wheel=_bounded_input_int(message.get("wheel", 0), -120, 120),
                        buttons=_bounded_input_int(message.get("buttons", 0), 0, 7),
                    )
                elif kind == "release":
                    hid.release_all()
                elif kind == "cad":
                    hid.keyboard.ctrl_alt_delete()
                else:
                    await websocket.send_json({"ok": False, "error": "Unknown input event"})
                    continue
                await websocket.send_json({"ok": True})
            except (HIDUnavailable, ValueError) as exc:
                await websocket.send_json({"ok": False, "error": str(exc)})
    except (WebSocketDisconnect, json.JSONDecodeError):
        pass
    finally:
        async with input_session_lock:
            input_session_active = False
        try:
            hid.release_all()
        except HIDUnavailable:
            pass


@app.get("/healthz")
async def health(request: Request) -> JSONResponse:
    require(request)
    return JSONResponse({"ok": True})
