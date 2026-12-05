from __future__ import annotations

import json
import asyncio
import ipaddress
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.exceptions import RequestValidationError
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
UPDATE_STATUS_PATH = Path('/var/lib/opikvm-update/status.json')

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


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Pydantic's default error includes input objects, including submitted secrets.
    return JSONResponse({'detail': 'Invalid request fields'}, status_code=422)


input_session_lock = asyncio.Lock()
input_session_active = False


class SetupRequest(BaseModel):
    ssid: Optional[str] = Field(default=None, min_length=1, max_length=32)
    wifi_password: str = Field(default="", max_length=63)
    hidden: bool = False
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8, max_length=256)
    hostname: str = Field(min_length=1, max_length=63)
    current_password: str = Field(default="", max_length=256)


class BootstrapRequest(BaseModel):
    token: str = Field(min_length=1, max_length=256)
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8, max_length=256)
    hostname: str = Field(min_length=1, max_length=63)


class PanelSettingsRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    username: Optional[str] = Field(default=None, min_length=1, max_length=64)
    password: Optional[str] = Field(default=None, min_length=8, max_length=256)
    hostname: Optional[str] = Field(default=None, min_length=1, max_length=63)


class TailscaleKeyRequest(BaseModel):
    auth_key: str = Field(min_length=1, max_length=512)


class VideoSettingsRequest(BaseModel):
    size: str
    fps: int
    quality: int


class NetworkRequest(BaseModel):
    ssid: str = Field(min_length=1, max_length=32)
    wifi_password: str = Field(default="", max_length=63)
    hidden: bool = False


class RestartRequest(BaseModel):
    service: str
    confirm: bool = False


class RebootRequest(BaseModel):
    confirm: bool = False


def _client_ip(request: Request) -> str:
    peer = request.client.host if request.client else ""
    # Uvicorn proxy-header rewriting must be disabled: this is the socket peer.
    if peer in {"127.0.0.1", "::1"}:
        forwarded = request.headers.get("x-real-ip", "")
        try:
            return str(ipaddress.ip_address(forwarded))
        except ValueError:
            pass
    return peer


def _https(request: Request) -> bool:
    peer = request.client.host if request.client else ""
    return request.url.scheme == "https" or (
        peer in {"127.0.0.1", "::1"} and request.headers.get("x-forwarded-proto") == "https")


def _require_ui(request: Request) -> None:
    if not state_store.load().onboarding_complete and _https(request) and not request.headers.get('authorization'):
        return
    require(request, allow_setup_default=True)


def _require_configured(request: Request) -> None:
    require(request)
    if not state_store.load().onboarding_complete:
        raise HTTPException(status_code=403, detail="Complete local onboarding first")


def _reauthenticate(request: Request, password: str) -> str:
    credentials = auth.credentials(request.headers.get('authorization'))
    if not credentials or not state_store.authenticate(credentials[0], password):
        raise HTTPException(status_code=403, detail='Current credentials are required')
    return credentials[0]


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
        # A home LAN can use the same subnet. Source addressing alone must not
        # enable public defaults while infrastructure Wi-Fi is active.
        try:
            observed = network.status()
            setup_active = observed.get('mode') == 'setup' and observed.get('state') == 'connected'
        except NetworkError:
            setup_active = False
        if not setup_active:
            raise HTTPException(status_code=403, detail="Default credentials require an active setup access point")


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
    _require_ui(request)
    return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/app.js")
async def javascript(request: Request) -> FileResponse:
    _require_ui(request)
    return FileResponse(WEB_DIR / "app.js", media_type="text/javascript")


@app.get("/style.css")
async def stylesheet(request: Request) -> FileResponse:
    _require_ui(request)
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
        data = payload.model_dump(exclude_none=True)
        if state_store.load().onboarding_complete:
            data['current_username'] = _reauthenticate(request, payload.current_password)
        result = await asyncio.to_thread(helper.provision, data)
        return JSONResponse(result, status_code=202 if 'id' in result else 200)
    except (StateError, SystemActionError) as exc:
        raise _problem(exc) from exc


@app.get('/api/bootstrap/status')
async def bootstrap_status(request: Request) -> JSONResponse:
    complete = state_store.load().onboarding_complete
    return JSONResponse({'complete': complete, 'bootstrap_available': not complete and _https(request)},
                        headers={'Cache-Control': 'no-store'})


@app.post('/api/bootstrap/complete')
@app.post('/api/setup/bootstrap')
async def bootstrap_setup(payload: BootstrapRequest, request: Request) -> JSONResponse:
    if not _https(request):
        raise HTTPException(status_code=403, detail='HTTPS is required for console bootstrap')
    if state_store.load().onboarding_complete:
        raise HTTPException(status_code=409, detail='Onboarding is already complete')
    try:
        state_store.prepare_onboarding(payload.username, payload.password, payload.hostname)
        data = payload.model_dump(exclude={'token'})
        data['bootstrap_token'] = payload.token
        return JSONResponse(await asyncio.to_thread(helper.provision, data))
    except (StateError, SystemActionError) as exc:
        raise HTTPException(status_code=403, detail='Bootstrap denied; token may be invalid, expired or rate limited') from exc


@app.get('/api/settings')
async def get_settings(request: Request) -> JSONResponse:
    _require_configured(request)
    state = state_store.load()
    return JSONResponse({'username': state.username, 'hostname': state.hostname,
                         'onboarding_complete': state.onboarding_complete,
                         'video': {'size': settings.video_size, 'fps': settings.video_fps, 'quality': settings.video_quality},
                         'tailscale': tailscale.status()})


@app.get('/api/updates/status')
async def update_status(request: Request) -> JSONResponse:
    _require_configured(request)
    try:
        data = json.loads(UPDATE_STATUS_PATH.read_text())
        fields = {'installed_sha', 'available_sha', 'failed_sha', 'last_check', 'updated_at', 'error', 'rollback_error'}
        result = {key: value for key, value in data.items() if key in fields}
    except (OSError, ValueError, AttributeError):
        result = {'last_check': 'unavailable', 'installed_sha': None, 'available_sha': None}
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@app.post('/api/settings/credentials')
@app.post('/api/settings/hostname')
@app.post('/api/settings')
async def panel_settings(payload: PanelSettingsRequest, request: Request) -> JSONResponse:
    _require_configured(request)
    username = _reauthenticate(request, payload.current_password)
    data = payload.model_dump(exclude_none=True)
    data['current_username'] = username
    if (payload.username is None) != (payload.password is None):
        raise HTTPException(status_code=400, detail='Provide both replacement username and password')
    if payload.username is not None:
        data['hostname'] = payload.hostname or state_store.load().hostname
    try:
        if payload.username is not None:
            state_store.prepare_onboarding(data['username'], data['password'], data['hostname'])
        return JSONResponse(await asyncio.to_thread(helper.provision, data))
    except (StateError, SystemActionError) as exc:
        raise _problem(exc) from exc


@app.post('/api/network/connect')
async def connect_network(payload: NetworkRequest, request: Request) -> JSONResponse:
    _require_configured(request)
    try:
        return JSONResponse(await asyncio.to_thread(helper.provision, payload.model_dump()), status_code=202)
    except SystemActionError as exc:
        raise _problem(exc) from exc


@app.get('/api/network/transactions/{transaction}')
async def transaction_status(transaction: str, request: Request) -> JSONResponse:
    require(request, allow_setup_default=True)
    try:
        return JSONResponse(await asyncio.to_thread(helper.transaction_status, transaction))
    except SystemActionError as exc:
        raise _problem(exc, 404) from exc


@app.get('/api/network/transaction')
async def latest_transaction(request: Request) -> JSONResponse:
    require(request, allow_setup_default=True)
    try:
        return JSONResponse(await asyncio.to_thread(helper.latest_transaction))
    except SystemActionError as exc:
        raise _problem(exc, 404) from exc


@app.get('/api/tailscale/status')
async def tailscale_status(request: Request) -> JSONResponse:
    _require_configured(request)
    return JSONResponse(tailscale.status())


@app.post('/api/tailscale/key')
async def tailscale_key(payload: TailscaleKeyRequest, request: Request) -> JSONResponse:
    _require_configured(request)
    try:
        await asyncio.to_thread(helper.tailscale_key, payload.auth_key)
        return JSONResponse({'ok': True, 'tailscale': tailscale.status()})
    except SystemActionError as exc:
        raise _problem(exc, 502) from exc


def _valid_tailscale_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        return parsed.scheme == 'https' and parsed.netloc == 'login.tailscale.com' and bool(parsed.path.strip('/'))
    except ValueError:
        return False


@app.post("/api/tailscale/login")
async def tailscale_login(request: Request) -> JSONResponse:
    _require_configured(request)
    try:
        output = await asyncio.to_thread(helper.tailscale_login)
        url = next((token for token in output.split() if _valid_tailscale_url(token)), '')
        if not url:
            raise SystemActionError('Tailscale did not provide an authorization URL')
        return JSONResponse({'ok': True, 'url': url})
    except SystemActionError as exc:
        raise _problem(exc, 502) from exc


@app.get("/api/tailscale/login-url")
async def tailscale_login_url(request: Request) -> JSONResponse:
    _require_configured(request)
    try:
        url = helper.tailscale_login_url().strip()
        if not _valid_tailscale_url(url):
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
    # Cached Basic credentials alone do not authorize a foreign browser Origin.
    try:
        origin = urlsplit(websocket.headers.get('origin', ''))
        secure = websocket.url.scheme in {'wss', 'https'} or (
            websocket.client and websocket.client.host in {'127.0.0.1', '::1'} and
            websocket.headers.get('x-forwarded-proto') == 'https')
        scheme = 'https' if secure else 'http'
        target = urlsplit(scheme + '://' + websocket.headers.get('host', ''))
        default_port = 443 if secure else 80
        valid_origin = (origin.scheme == scheme and origin.hostname == target.hostname and
                        bool(origin.hostname) and (origin.port or default_port) == (target.port or default_port) and
                        not origin.username and not origin.password and not origin.path and
                        not origin.query and not origin.fragment)
    except ValueError:
        valid_origin = False
    if not valid_origin:
        await websocket.close(code=4403, reason='Matching appliance Origin is required')
        return
    if not await auth.require_websocket(websocket):
        return
    state = state_store.load()
    if not state.onboarding_complete:
        await websocket.close(code=4403, reason="KVM input is disabled until onboarding completes")
        return
    generation = (state.username, state.password_hash, state.password_salt)
    async with input_session_lock:
        if input_session_active:
            await websocket.close(code=4429, reason="Another KVM input session is active")
            return
        input_session_active = True
    try:
        await websocket.accept()
        while True:
            # Also revoke idle sessions after credential replacement.
            try:
                raw = await asyncio.wait_for(websocket.receive_text(), timeout=1)
            except asyncio.TimeoutError:
                raw = None
            current = state_store.load()
            if not current.onboarding_complete or generation != (current.username, current.password_hash, current.password_salt):
                await websocket.close(code=4403, reason='Credentials changed; reconnect')
                return
            if raw is None:
                continue
            message = json.loads(raw)
            if not isinstance(message, dict):
                await websocket.close(code=4400, reason='Input object required')
                return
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
            try:
                hid.release_all()
            except HIDUnavailable:
                pass
            finally:
                input_session_active = False


@app.get("/healthz")
async def health(request: Request) -> JSONResponse:
    if not (request.client and request.client.host in {'127.0.0.1', '::1'} and
            _client_ip(request) in {'127.0.0.1', '::1'}):
        require(request)
    return JSONResponse({'status': 'ok'})
