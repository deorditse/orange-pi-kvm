from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit
from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from ..sessions import COOKIE_NAME
from ..hid import HIDUnavailable
from ..hid_async import HIDOperationRevoked as _InputRevoked, run_hid as _run_hid
from ..state import StateError
from ..system import ALLOWED_SERVICES, SystemActionError
from . import access, runtime

router = APIRouter(dependencies=[Depends(access.require_control)])
UPDATE_STATUS_PATH = Path('/var/lib/opikvm-update/status.json')
INPUT_IDLE_TIMEOUT = 10.0  # clients send no-op ping while explicitly controlling
INPUT_SEND_TIMEOUT = 1.0


class SetupRequest(BaseModel):
    ssid: Optional[str] = Field(default=None, min_length=1, max_length=32)
    wifi_password: str = Field(default="", max_length=63)
    hidden: bool = False
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8, max_length=256)
    hostname: str = Field(min_length=1, max_length=63)
    current_password: str = Field(default="", max_length=256)


class PanelSettingsRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    username: Optional[str] = Field(default=None, min_length=1, max_length=64)
    password: Optional[str] = Field(default=None, min_length=8, max_length=256)
    hostname: Optional[str] = Field(default=None, min_length=1, max_length=63)


class VideoSettingsRequest(BaseModel):
    size: str
    fps: int
    quality: int


class RestartRequest(BaseModel):
    service: str
    confirm: bool = False


class RebootRequest(BaseModel):
    confirm: bool = False


async def _input_close(websocket, **kwargs):
    try:
        await asyncio.wait_for(websocket.close(**kwargs), timeout=INPUT_SEND_TIMEOUT)
    except (asyncio.TimeoutError, WebSocketDisconnect):
        pass


async def _input_reply(websocket, payload):
    await asyncio.wait_for(websocket.send_json(payload), timeout=INPUT_SEND_TIMEOUT)


def _input_authorized(websocket, generation, cookie_mode):
    try:
        current = runtime.state_store.load()
        return (not current.password_change_required and current.onboarding_complete
                and access._generation(current) == generation
                and runtime.verified_generation == generation
                and (not cookie_mode or access._cookie_session(websocket) is not None))
    except StateError:
        return False


def _recheck_authority(request: Request, generation: str) -> None:
    if access._generation(runtime.state_store.load()) != generation:
        raise HTTPException(status_code=409, detail='Credentials changed; log in again')
    if access.require(request) != generation:
        raise HTTPException(status_code=409, detail='Credentials changed; log in again')


def _bounded_input_int(value: object, minimum: int, maximum: int) -> int:
    if type(value) is not int:
        raise ValueError("Input value must be an integer")
    return max(minimum, min(maximum, value))


@router.post("/api/setup/complete")
async def complete_setup(payload: SetupRequest, request: Request) -> JSONResponse:
    generation = access.require(request, allow_setup_default=True)
    try:
        await asyncio.to_thread(runtime.state_store.prepare_onboarding, payload.username, payload.password, payload.hostname)
        data = payload.model_dump(exclude_none=True)
        if runtime.state_store.load().onboarding_complete:
            data['current_username'] = await asyncio.to_thread(access._reauthenticate, request, payload.current_password)
        _recheck_authority(request, generation)
        def provision():
            _recheck_authority(request, generation)
            return runtime.helper.provision(data)
        result = await asyncio.to_thread(provision)
        return JSONResponse(result, status_code=202 if 'id' in result else 200)
    except (StateError, SystemActionError) as exc:
        raise access._problem(exc) from exc


@router.get('/api/settings')
async def get_settings(request: Request) -> JSONResponse:
    access._require_configured(request)
    generation = request.state.auth_generation
    tailnet = await asyncio.to_thread(runtime.tailscale.status)
    _recheck_authority(request, generation)
    state = runtime.state_store.load()
    return JSONResponse({'username': state.username, 'hostname': state.hostname,
                         'onboarding_complete': state.onboarding_complete,
                         'video': {'size': runtime.settings.video_size, 'fps': runtime.settings.video_fps, 'quality': runtime.settings.video_quality},
                         'tailscale': tailnet})


@router.get('/api/updates/status')
async def update_status(request: Request) -> JSONResponse:
    access._require_configured(request)
    try:
        data = json.loads(UPDATE_STATUS_PATH.read_text())
        fields = {'installed_sha', 'available_sha', 'failed_sha', 'last_check', 'updated_at', 'error', 'rollback_error'}
        result = {key: value for key, value in data.items() if key in fields}
    except (OSError, ValueError, AttributeError):
        result = {'last_check': 'unavailable', 'installed_sha': None, 'available_sha': None}
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.post('/api/settings/credentials')
@router.post('/api/settings/hostname')
@router.post('/api/settings')
async def panel_settings(payload: PanelSettingsRequest, request: Request) -> JSONResponse:
    access._require_configured(request)
    generation = request.state.auth_generation
    username = await asyncio.to_thread(access._reauthenticate, request, payload.current_password)
    _recheck_authority(request, generation)
    data = payload.model_dump(exclude_none=True)
    data['current_username'] = username
    if (payload.username is None) != (payload.password is None):
        raise HTTPException(status_code=400, detail='Provide both replacement username and password')
    if payload.username is not None:
        data['hostname'] = payload.hostname or runtime.state_store.load().hostname
    try:
        if payload.username is not None:
            await asyncio.to_thread(runtime.state_store.prepare_onboarding, data['username'], data['password'], data['hostname'])
            _recheck_authority(request, generation)
        def provision():
            _recheck_authority(request, generation)
            return runtime.helper.provision(data)
        result = await asyncio.to_thread(provision)
        if payload.username is not None:
            runtime.sessions.revoke_all()
            await _run_hid(access._release_input, _cleanup=True)
        else:
            _recheck_authority(request, generation)
        return JSONResponse(result)
    except (StateError, SystemActionError) as exc:
        raise access._problem(exc) from exc


@router.post("/api/video/settings")
async def update_video(payload: VideoSettingsRequest, request: Request) -> JSONResponse:
    generation = access.require(request)
    def apply_video():
        # Executor admission may follow revocation while its worker was busy.
        _recheck_authority(request, generation)
        return runtime.helper.apply_video(payload.size, payload.fps, payload.quality)
    try:
        await asyncio.to_thread(apply_video)
        _recheck_authority(request, generation)
        return JSONResponse({"ok": True})
    except SystemActionError as exc:
        raise access._problem(exc) from exc


@router.post("/api/system/restart")
async def restart_service(payload: RestartRequest, request: Request) -> JSONResponse:
    generation = access.require(request)
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="Confirmation required")
    if payload.service not in ALLOWED_SERVICES:
        raise HTTPException(status_code=400, detail="Service is not allowed")
    def restart():
        _recheck_authority(request, generation)
        return runtime.helper.restart(payload.service)
    try:
        await asyncio.to_thread(restart)
        _recheck_authority(request, generation)
        return JSONResponse({"ok": True})
    except SystemActionError as exc:
        raise access._problem(exc, 502) from exc


@router.post("/api/system/reboot")
async def reboot(payload: RebootRequest, request: Request) -> JSONResponse:
    generation = access.require(request)
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="Confirmation required")
    def invoke_reboot():
        _recheck_authority(request, generation)
        return runtime.helper.reboot()
    try:
        await asyncio.to_thread(invoke_reboot)
        _recheck_authority(request, generation)
        return JSONResponse({"ok": True, "message": "Orange Pi is rebooting"})
    except SystemActionError as exc:
        raise access._problem(exc, 502) from exc


@router.get("/stream.mjpeg")
async def stream(request: Request) -> StreamingResponse:
    generation = access.require(request)
    cookie_mode = COOKIE_NAME in request.cookies

    async def authorized_frames():
        async for frame in runtime.video.frames():
            try:
                current = runtime.state_store.load()
                if current.password_change_required or access._generation(current) != generation:
                    return
                if cookie_mode and access._cookie_session(request) is None:
                    return
            except StateError:
                return
            yield frame

    return StreamingResponse(
        authorized_frames(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@router.websocket("/ws/input")
async def input_socket(websocket: WebSocket) -> None:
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
        await _input_close(websocket, code=4403, reason='Matching appliance Origin is required')
        return
    # Capture before either proof is validated so a concurrent rotation cannot upgrade it.
    state = runtime.state_store.load()
    cookie_mode = COOKIE_NAME in websocket.cookies
    session = access._cookie_session(websocket) if cookie_mode else None
    if cookie_mode:
        if session is None:
            await _input_close(websocket, code=4401, reason="Authentication required")
            return
    elif not await runtime.auth.require_websocket(websocket):
        return
    if not state.onboarding_complete:
        await _input_close(websocket, code=4403, reason="KVM input is disabled until onboarding completes")
        return
    if runtime.verified_generation != access._generation(state):
        await _input_close(websocket, code=4403, reason='Connection setup is required')
        return
    generation = access._generation(state)
    async with runtime.input_session_lock:
        busy = bool(runtime.input_session_active)
        if not busy:
            runtime.input_session_active = True
    if busy:
        await _input_close(websocket, code=4429, reason="Another KVM input session is active")
        return
    authorized = lambda: _input_authorized(websocket, generation, cookie_mode)
    try:
        await websocket.accept()
        last_input = asyncio.get_running_loop().time()
        while True:
            # Also revoke idle sessions after credential replacement.
            try:
                remaining = INPUT_IDLE_TIMEOUT - (asyncio.get_running_loop().time() - last_input)
                if remaining <= 0:
                    await _input_close(websocket, code=4408, reason='Input liveness expired; reconnect explicitly')
                    return
                raw = await asyncio.wait_for(websocket.receive_text(), timeout=min(1, remaining))
            except asyncio.TimeoutError:
                raw = None
            if not _input_authorized(websocket, generation, cookie_mode):
                await _input_close(websocket, code=4403, reason='Credentials changed; reconnect')
                return
            if raw is None:
                continue
            last_input = asyncio.get_running_loop().time()
            message = json.loads(raw)
            if not isinstance(message, dict):
                await _input_close(websocket, code=4400, reason='Input object required')
                return
            kind = message.get("type")
            try:
                if kind == "key":
                    await _run_hid(runtime.hid.keyboard.event, str(message.get("code", "")), bool(message.get("down")), _authorized=authorized)
                elif kind == "mouse":
                    await _run_hid(runtime.hid.mouse.event,
                        dx=_bounded_input_int(message.get("dx", 0), -4096, 4096),
                        dy=_bounded_input_int(message.get("dy", 0), -4096, 4096),
                        wheel=_bounded_input_int(message.get("wheel", 0), -120, 120),
                        buttons=_bounded_input_int(message.get("buttons", 0), 0, 7),
                        _authorized=authorized,
                    )
                elif kind == "release":
                    await _run_hid(runtime.hid.release_all, _authorized=authorized)
                elif kind == "ping":
                    pass  # application liveness proof, never a USB operation
                elif kind == "cad":
                    await _run_hid(runtime.hid.keyboard.ctrl_alt_delete, _authorized=authorized)
                else:
                    await _input_reply(websocket, {"ok": False, "error": "Unknown input event"})
                    continue
                if not _input_authorized(websocket, generation, cookie_mode):
                    await _input_close(websocket, code=4403, reason='Credentials changed; reconnect')
                    return
                await _input_reply(websocket, {"ok": True})
            except (HIDUnavailable, ValueError) as exc:
                if not authorized():
                    raise _InputRevoked from exc
                await _input_reply(websocket, {"ok": False, "error": str(exc)})
    except _InputRevoked:
        await _input_close(websocket, code=4403, reason='Credentials changed; reconnect')
    except asyncio.TimeoutError:
        await _input_close(websocket, code=4408, reason='Input acknowledgement timed out; reconnect explicitly')
    except (WebSocketDisconnect, json.JSONDecodeError):
        pass
    finally:
        async with runtime.input_session_lock:
            try:
                await _run_hid(runtime.hid.release_all, _cleanup=True)
            except HIDUnavailable:
                pass
            finally:
                runtime.input_session_active = False
