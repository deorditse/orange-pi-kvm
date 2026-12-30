from __future__ import annotations

import asyncio
import hmac
from typing import Optional
from urllib.parse import urlsplit
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from ..sessions import COOKIE_NAME
from ..network import NetworkError
from ..state import StateError
from ..system import SystemActionError
from . import access, runtime

router = APIRouter()


class BootstrapRequest(BaseModel):
    token: str = Field(min_length=1, max_length=256)
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8, max_length=256)
    hostname: str = Field(min_length=1, max_length=63)


class TailscaleKeyRequest(BaseModel):
    auth_key: str = Field(min_length=1, max_length=512)


class TailscaleLoginRequest(BaseModel):
    retry: bool = Field(default=False, strict=True)


class SetupUpdateContinueRequest(BaseModel):
    job_id: str = Field(min_length=32, max_length=32, pattern='^[a-f0-9]{32}$')


class NetworkRequest(BaseModel):
    ssid: str = Field(min_length=1, max_length=32)
    wifi_password: str = Field(default="", max_length=63)
    hidden: bool = False


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


@router.get('/api/auth/session')
async def auth_session(request: Request):
    return JSONResponse(access._description(request, access._cookie_session(request)), headers={'Cache-Control': 'no-store'})


@router.post('/api/auth/login')
async def auth_login(payload: LoginRequest, request: Request):
    access._require_origin(request)
    if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
        raise HTTPException(status_code=415, detail='JSON is required')
    scope = access._transport_scope(request)
    if scope is None:
        raise HTTPException(status_code=403, detail='Secure local access is required')
    delay = runtime.login_limiter.retry_after(access._client_ip(request))
    if delay:
        raise HTTPException(status_code=429, detail='Retry login later', headers={'Retry-After': str(delay)})
    validated = runtime.state_store.load()
    if not runtime.state_store.authenticate(payload.username, payload.password):
        runtime.login_limiter.failure(access._client_ip(request))
        raise HTTPException(status_code=401, detail='Invalid credentials')
    if COOKIE_NAME in request.cookies:
        runtime.sessions.revoke(request.cookies[COOKIE_NAME])
    return access._session_response(request, payload.username, validated)


class PasswordRequest(BaseModel):
    password: str = Field(min_length=8, max_length=256)
    password_confirmation: str = Field(min_length=1, max_length=256)
    current_password: str = Field(min_length=1, max_length=256)
    username: Optional[str] = Field(default=None, min_length=1, max_length=64)


@router.post('/api/auth/password')
async def auth_password(payload: PasswordRequest, request: Request):
    if COOKIE_NAME not in request.cookies:
        raise HTTPException(status_code=401, detail='Browser session is required')
    username = access._principal(request, restricted=True)
    previous = runtime.state_store.load()
    if not previous.password_change_required and runtime.verified_generation != request.state.auth_generation:
        raise HTTPException(status_code=403, detail='Connection setup is required')
    if not hmac.compare_digest(payload.password.encode(), payload.password_confirmation.encode()):
        raise HTTPException(status_code=400, detail='Passwords do not match')
    if not runtime.state_store.authenticate(username, payload.current_password):
        raise HTTPException(status_code=403, detail='Current credentials are required')
    replacement = payload.username if payload.username is not None else username
    try:
        prepared = runtime.state_store.prepare_onboarding(replacement, payload.password, previous.hostname)
        replacement = prepared.username
        data = {'current_username': username, 'current_password': payload.current_password,
                'username': replacement, 'password': payload.password, 'hostname': previous.hostname}
        if previous.password_change_required:
            data['first_login'] = True
        await asyncio.to_thread(runtime.helper.provision, data)
    except (StateError, SystemActionError) as exc:
        raise HTTPException(status_code=400, detail='Password replacement failed') from exc
    runtime.sessions.revoke_all()
    await access.release_input_async()
    current = runtime.state_store.load()
    if (current.password_change_required or current.username != replacement
            or not hmac.compare_digest(current.password_hash, runtime.state_store._derive(payload.password, current.password_salt))):
        raise HTTPException(status_code=409, detail='Credentials changed; log in again')
    return access._session_response(request, current.username, current)


@router.post('/api/auth/logout')
async def auth_logout(request: Request):
    if COOKIE_NAME not in request.cookies:
        raise HTTPException(status_code=401, detail='Browser session is required')
    access._principal(request, restricted=True)
    runtime.sessions.revoke(request.cookies[COOKIE_NAME])
    await access.release_input_async()
    response = JSONResponse(access._description(request), headers={'Cache-Control': 'no-store'})
    response.delete_cookie(COOKIE_NAME, path='/', secure=access._https(request), httponly=True, samesite='strict')
    return response


@router.get("/api/network/scan")
async def scan_networks(request: Request) -> JSONResponse:
    generation = access.require(request, allow_setup_default=True)
    try:
        networks = await asyncio.to_thread(runtime.network.scan)
        if access.require(request, allow_setup_default=True) != generation:
            raise HTTPException(status_code=409, detail='Credentials changed; log in again')
        return JSONResponse({"networks": networks})
    except NetworkError as exc:
        raise access._problem(exc, 503) from exc


@router.get("/api/setup/status")
async def setup_status(request: Request) -> JSONResponse:
    generation = access.require(request, allow_setup_default=True)
    result = await access._observe_connection_status(request, generation, allow_setup_default=True)
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.post('/api/setup/verify')
async def verify_connection(request: Request) -> JSONResponse:
    generation = access.require(request)
    result = await access._observe_connection_status(request, generation)
    if not result['setup']['update'] or result['setup']['update'].get('resolved') is not True:
        raise HTTPException(status_code=409, detail='Resolve the application update step before verification')
    if not result['setup']['wifi_ready'] or not result['setup']['tailscale_ready']:
        raise HTTPException(status_code=409, detail='Connect Wi-Fi and authorize Tailscale before verification')
    if not result['setup']['tls_ready']:
        raise HTTPException(status_code=409, detail='Wait for trusted Tailscale HTTPS before verification')
    current = runtime.state_store.load()
    if current.password_change_required or access._generation(current) != generation:
        raise HTTPException(status_code=409, detail='Credentials changed; log in again')
    runtime.verified_generation = generation
    result['setup'].update(complete=True, step='ready')
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.get('/api/setup/update/status')
async def setup_update_status(request: Request) -> JSONResponse:
    access.require(request)
    result = await asyncio.to_thread(access._setup_update_state)
    if result is None:
        raise HTTPException(status_code=503, detail='Update status is unavailable')
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.post('/api/setup/update/check')
async def setup_update_check(request: Request) -> JSONResponse:
    generation = access.require(request)
    try:
        observed = await asyncio.to_thread(runtime.network.status)
        if runtime.network.lan_ready(observed) is not True:
            raise HTTPException(status_code=409, detail='Connect Wi-Fi before checking for updates')
        if access._generation(runtime.state_store.load()) != generation:
            raise HTTPException(status_code=409, detail='Credentials changed; log in again')
        result = await asyncio.to_thread(runtime.helper.setup_update_check)
    except (SystemActionError, NetworkError) as exc:
        raise HTTPException(status_code=503, detail='Unable to request update check') from exc
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.post('/api/setup/update/continue')
async def setup_update_continue(payload: SetupUpdateContinueRequest, request: Request) -> JSONResponse:
    access.require(request)
    try:
        result = await asyncio.to_thread(runtime.helper.setup_update_continue, payload.job_id)
    except SystemActionError as exc:
        raise HTTPException(status_code=409, detail='Continuation is unavailable for this update operation') from exc
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.get('/api/bootstrap/status')
async def bootstrap_status(request: Request) -> JSONResponse:
    complete = runtime.state_store.load().onboarding_complete
    return JSONResponse({'complete': complete, 'bootstrap_available': not complete and access._https(request)},
                        headers={'Cache-Control': 'no-store'})


@router.post('/api/bootstrap/complete')
@router.post('/api/setup/bootstrap')
async def bootstrap_setup(payload: BootstrapRequest, request: Request) -> JSONResponse:
    if not access._https(request):
        raise HTTPException(status_code=403, detail='HTTPS is required for console bootstrap')
    if runtime.state_store.load().onboarding_complete:
        raise HTTPException(status_code=409, detail='Onboarding is already complete')
    try:
        runtime.state_store.prepare_onboarding(payload.username, payload.password, payload.hostname)
        data = payload.model_dump(exclude={'token'})
        data['bootstrap_token'] = payload.token
        return JSONResponse(await asyncio.to_thread(runtime.helper.provision, data))
    except (StateError, SystemActionError) as exc:
        raise HTTPException(status_code=403, detail='Bootstrap denied; token may be invalid, expired or rate limited') from exc


@router.post('/api/network/connect')
async def connect_network(payload: NetworkRequest, request: Request) -> JSONResponse:
    access._require_configured(request)
    try:
        return JSONResponse(await asyncio.to_thread(runtime.helper.provision, payload.model_dump()), status_code=202)
    except SystemActionError as exc:
        raise access._problem(exc) from exc


@router.get('/api/network/transactions/{transaction}')
async def transaction_status(transaction: str, request: Request) -> JSONResponse:
    access.require(request, allow_setup_default=True)
    try:
        return JSONResponse(await asyncio.to_thread(runtime.helper.transaction_status, transaction))
    except SystemActionError as exc:
        raise access._problem(exc, 404) from exc


@router.get('/api/network/transaction')
async def latest_transaction(request: Request) -> JSONResponse:
    access.require(request, allow_setup_default=True)
    try:
        return JSONResponse(await asyncio.to_thread(runtime.helper.latest_transaction))
    except SystemActionError as exc:
        raise access._problem(exc, 404) from exc


@router.get('/api/tailscale/status')
async def tailscale_status(request: Request) -> JSONResponse:
    access._require_configured(request)
    return JSONResponse(runtime.tailscale.status())


@router.post('/api/tailscale/key')
async def tailscale_key(payload: TailscaleKeyRequest, request: Request) -> JSONResponse:
    access._require_configured(request)
    try:
        await asyncio.to_thread(runtime.helper.tailscale_key, payload.auth_key)
        return JSONResponse({'ok': True, 'tailscale': runtime.tailscale.status()})
    except SystemActionError as exc:
        raise access._problem(exc, 502) from exc


def _valid_tailscale_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        return parsed.scheme == 'https' and parsed.netloc == 'login.tailscale.com' and bool(parsed.path.strip('/'))
    except ValueError:
        return False


@router.post("/api/tailscale/login")
async def tailscale_login(request: Request, payload: Optional[TailscaleLoginRequest] = None) -> JSONResponse:
    access._require_configured(request)
    if runtime.tailscale.status().get('state') == 'Running':
        raise HTTPException(status_code=409, detail='Tailscale is already authorized; refresh device status')
    try:
        if payload and payload.retry:
            output = await asyncio.to_thread(runtime.helper.tailscale_login_retry)
        else:
            output = await asyncio.to_thread(runtime.helper.tailscale_login)
        url = next((token for token in output.split() if _valid_tailscale_url(token)), '')
        if not url:
            raise SystemActionError('Tailscale did not provide an authorization URL')
        return JSONResponse({'ok': True, 'url': url})
    except SystemActionError as exc:
        raise access._problem(exc, 502) from exc


@router.get("/api/tailscale/login-url")
async def tailscale_login_url(request: Request) -> JSONResponse:
    access._require_configured(request)
    try:
        url = runtime.helper.tailscale_login_url().strip()
        if not _valid_tailscale_url(url):
            raise SystemActionError("Authorization URL is not ready")
        return JSONResponse({"url": url})
    except SystemActionError as exc:
        raise access._problem(exc, 404) from exc