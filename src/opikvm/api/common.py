from __future__ import annotations

import asyncio
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from ..hardware import resolve_video_device
from . import access, runtime

router = APIRouter()
BASE_DIR = Path(__file__).resolve().parents[3]
WEB_DIR = BASE_DIR / 'web'


def _udc_states() -> dict[str, str]:
    states: dict[str, str] = {}
    for state_file in Path("/sys/class/udc").glob("*/state"):
        try:
            states[state_file.parent.name] = state_file.read_text().strip()
        except OSError:
            states[state_file.parent.name] = "unreadable"
    return states


@router.get("/")
async def index(request: Request) -> FileResponse:
    access._require_ui(request)
    return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-store"})


@router.get("/app.js")
async def javascript(request: Request) -> FileResponse:
    access._require_ui(request)
    return FileResponse(WEB_DIR / "app.js", media_type="text/javascript")


@router.get("/style.css")
async def stylesheet(request: Request) -> FileResponse:
    access._require_ui(request)
    return FileResponse(WEB_DIR / "style.css", media_type="text/css")


@router.get("/api/status")
async def status(request: Request) -> JSONResponse:
    generation = access.require(request, allow_setup_default=True)
    result = await access._observe_connection_status(request, generation, allow_setup_default=True)
    if not result['setup']['complete']:
        return JSONResponse(result, headers={'Cache-Control': 'no-store'})
    video_device = await asyncio.to_thread(resolve_video_device, runtime.settings.video_device)
    if access.require(request, allow_setup_default=True) != generation:
        raise HTTPException(status_code=409, detail='Credentials changed; log in again')
    udc = _udc_states()
    return JSONResponse(
        {
            **result,
            "keyboard": runtime.hid.keyboard.available,
            "mouse": runtime.hid.mouse.available,
            "managed_computer": any(value == "configured" for value in udc.values()),
            "video": bool(video_device and Path(video_device).exists()),
            "video_device": video_device,
            "video_service": Path("/run/opikvm/video.sock").exists(),
            "video_settings": {"size": runtime.settings.video_size, "fps": runtime.settings.video_fps, "quality": runtime.settings.video_quality},
            "udc": udc,
        }
    )


@router.get("/healthz")
async def health(request: Request) -> JSONResponse:
    if not (request.client and request.client.host in {'127.0.0.1', '::1'} and
            access._client_ip(request) in {'127.0.0.1', '::1'}):
        access.require(request)
    return JSONResponse({'status': 'ok'})
