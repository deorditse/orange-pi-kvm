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
from ..state import StateError
from ..system import ALLOWED_SERVICES, SystemActionError
from . import access, runtime

router = APIRouter(dependencies=[Depends(access.require_control)])
UPDATE_STATUS_PATH = Path('/var/lib/opikvm-update/status.json')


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


def _bounded_input_int(value: object, minimum: int, maximum: int) -> int:
    if type(value) is not int:
        raise ValueError("Input value must be an integer")
    return max(minimum, min(maximum, value))


@router.post("/api/setup/complete")
async def complete_setup(payload: SetupRequest, request: Request) -> JSONResponse:
    access.require(request, allow_setup_default=True)
    try:
        runtime.state_store.prepare_onboarding(payload.username, payload.password, payload.hostname)
        data = payload.model_dump(exclude_none=True)
        if runtime.state_store.load().onboarding_complete:
            data['current_username'] = access._reauthenticate(request, payload.current_password)
        result = await asyncio.to_thread(runtime.helper.provision, data)
        return JSONResponse(result, status_code=202 if 'id' in result else 200)
    except (StateError, SystemActionError) as exc:
        raise access._problem(exc) from exc


@router.get('/api/settings')
async def get_settings(request: Request) -> JSONResponse:
    access._require_configured(request)
    state = runtime.state_store.load()
    return JSONResponse({'username': state.username, 'hostname': state.hostname,
                         'onboarding_complete': state.onboarding_complete,
                         'video': {'size': runtime.settings.video_size, 'fps': runtime.settings.video_fps, 'quality': runtime.settings.video_quality},
                         'tailscale': runtime.tailscale.status()})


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
    username = access._reauthenticate(request, payload.current_password)
    data = payload.model_dump(exclude_none=True)
    data['current_username'] = username
    if (payload.username is None) != (payload.password is None):
        raise HTTPException(status_code=400, detail='Provide both replacement username and password')
    if payload.username is not None:
        data['hostname'] = payload.hostname or runtime.state_store.load().hostname
    try:
        if payload.username is not None:
            runtime.state_store.prepare_onboarding(data['username'], data['password'], data['hostname'])
        result = await asyncio.to_thread(runtime.helper.provision, data)
        if payload.username is not None:
            runtime.sessions.revoke_all()
            access._release_input()
        return JSONResponse(result)
    except (StateError, SystemActionError) as exc:
        raise access._problem(exc) from exc


@router.post("/api/video/settings")
async def update_video(payload: VideoSettingsRequest, request: Request) -> JSONResponse:
    access.require(request)
    try:
        runtime.helper.apply_video(payload.size, payload.fps, payload.quality)
        return JSONResponse({"ok": True})
    except SystemActionError as exc:
        raise access._problem(exc) from exc


@router.post("/api/system/restart")
async def restart_service(payload: RestartRequest, request: Request) -> JSONResponse:
    access.require(request)
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="Confirmation required")
    if payload.service not in ALLOWED_SERVICES:
        raise HTTPException(status_code=400, detail="Service is not allowed")
    try:
        runtime.helper.restart(payload.service)
        return JSONResponse({"ok": True})
    except SystemActionError as exc:
        raise access._problem(exc, 502) from exc


@router.post("/api/system/reboot")
async def reboot(payload: RebootRequest, request: Request) -> JSONResponse:
    access.require(request)
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="Confirmation required")
    try:
        runtime.helper.reboot()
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
        await websocket.close(code=4403, reason='Matching appliance Origin is required')
        return
    # Capture before either proof is validated so a concurrent rotation cannot upgrade it.
    state = runtime.state_store.load()
    cookie_mode = COOKIE_NAME in websocket.cookies
    session = access._cookie_session(websocket) if cookie_mode else None
    if cookie_mode:
        if session is None:
            await websocket.close(code=4401, reason="Authentication required")
            return
    elif not await runtime.auth.require_websocket(websocket):
        return
    if not state.onboarding_complete:
        await websocket.close(code=4403, reason="KVM input is disabled until onboarding completes")
        return
    if runtime.verified_generation != access._generation(state):
        await websocket.close(code=4403, reason='Connection setup is required')
        return
    generation = (state.username, state.password_hash, state.password_salt)
    async with runtime.input_session_lock:
        if runtime.input_session_active:
            await websocket.close(code=4429, reason="Another KVM input session is active")
            return
        runtime.input_session_active = True
    try:
        await websocket.accept()
        while True:
            # Also revoke idle sessions after credential replacement.
            try:
                raw = await asyncio.wait_for(websocket.receive_text(), timeout=1)
            except asyncio.TimeoutError:
                raw = None
            current = runtime.state_store.load()
            if (current.password_change_required or generation != (current.username, current.password_hash, current.password_salt)
                    or (cookie_mode and access._cookie_session(websocket) is None)):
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
                    runtime.hid.keyboard.event(str(message.get("code", "")), bool(message.get("down")))
                elif kind == "mouse":
                    runtime.hid.mouse.event(
                        dx=_bounded_input_int(message.get("dx", 0), -4096, 4096),
                        dy=_bounded_input_int(message.get("dy", 0), -4096, 4096),
                        wheel=_bounded_input_int(message.get("wheel", 0), -120, 120),
                        buttons=_bounded_input_int(message.get("buttons", 0), 0, 7),
                    )
                elif kind == "release":
                    runtime.hid.release_all()
                elif kind == "cad":
                    runtime.hid.keyboard.ctrl_alt_delete()
                else:
                    await websocket.send_json({"ok": False, "error": "Unknown input event"})
                    continue
                await websocket.send_json({"ok": True})
            except (HIDUnavailable, ValueError) as exc:
                await websocket.send_json({"ok": False, "error": str(exc)})
    except (WebSocketDisconnect, json.JSONDecodeError):
        pass
    finally:
        async with runtime.input_session_lock:
            try:
                runtime.hid.release_all()
            except HIDUnavailable:
                pass
            finally:
                runtime.input_session_active = False
