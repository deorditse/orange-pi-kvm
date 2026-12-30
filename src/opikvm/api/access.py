from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
from typing import Optional
from urllib.parse import urlsplit
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection
from ..sessions import COOKIE_NAME
from ..hid import HIDUnavailable
from ..network import NetworkError
from ..state import StateError
from ..system import HelperClient, SystemActionError
from . import runtime


SETUP_ROUTES = {
    ('GET', '/api/status'), ('GET', '/api/setup/status'),
    ('POST', '/api/setup/verify'), ('GET', '/api/network/scan'),
    ('GET', '/api/setup/update/status'), ('POST', '/api/setup/update/check'),
    ('POST', '/api/setup/update/continue'),
    ('POST', '/api/network/connect'), ('GET', '/api/network/transaction'),
    ('GET', '/api/tailscale/status'), ('POST', '/api/tailscale/login'),
    ('GET', '/api/tailscale/login-url'), ('POST', '/api/tailscale/key'),
}


async def authentication_boundary(request: Request, call_next):
    public = {'/', '/app.js', '/style.css', '/api/auth/session', '/api/auth/login',
              '/api/auth/password', '/api/auth/logout', '/api/bootstrap/status',
              '/api/bootstrap/complete', '/api/setup/bootstrap', '/healthz'}
    try:
        if request.url.path == '/api/auth/login':
            _require_origin(request)
            if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
                raise HTTPException(status_code=415, detail='JSON is required')
        if request.url.path not in public:
            require(request)
        return await call_next(request)
    except HTTPException as exc:
        return JSONResponse({'detail': exc.detail}, status_code=exc.status_code, headers=exc.headers)
    except StateError:
        return JSONResponse({'detail': 'Appliance credentials are unavailable'}, status_code=503)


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
    return request.url.scheme in {"https", "wss"} or (
        peer in {"127.0.0.1", "::1"} and request.headers.get("x-forwarded-proto") == "https")


def _require_ui(request: Request) -> None:
    # The login shell contains no appliance state or protected media.
    return None


def _generation(state) -> str:
    return hashlib.sha256((state.username + ':' + state.password_hash + ':' + state.password_salt
                           + ':' + str(state.password_change_required)).encode()).hexdigest()


def _transport_scope(request) -> Optional[str]:
    secure = _https(request)
    restricted = runtime.state_store.load().password_change_required
    # Configured HTTPS accounts may use tailnet; factory claims may not.
    if secure and not restricted:
        return 'https'
    observed = runtime.network.login_path(_client_ip(request))
    if secure:
        return 'https' if observed is not None else None
    if observed and observed.startswith('ap:'):
        return observed + ':' + _client_ip(request)
    return None


def _same_origin(request) -> bool:
    try:
        secure = _https(request)
        scheme = 'https' if secure else 'http'
        origin = urlsplit(request.headers.get('origin', ''))
        target = urlsplit(scheme + '://' + request.headers.get('host', ''))
        port = 443 if secure else 80
        return (origin.scheme == scheme and bool(origin.hostname) and origin.hostname == target.hostname
                and (origin.port or port) == (target.port or port) and not origin.username
                and not origin.password and not origin.path and not origin.query and not origin.fragment)
    except ValueError:
        return False


def _require_origin(request) -> None:
    if not _same_origin(request):
        raise HTTPException(status_code=403, detail='Matching appliance Origin is required')


def _cookie_session(request):
    state = runtime.state_store.load()
    scope = _transport_scope(request)
    return runtime.sessions.get(request.cookies.get(COOKIE_NAME, ''), _generation(state), scope or '')


def _principal(request, *, restricted=False):
    state = runtime.state_store.load()
    if COOKIE_NAME in request.cookies:
        session = _cookie_session(request)
        if session is None:
            raise HTTPException(status_code=401, detail='Authentication required')
        if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
            _require_origin(request)
            if not hmac.compare_digest(request.headers.get('x-csrf-token', ''), session.csrf_token):
                raise HTTPException(status_code=403, detail='CSRF proof is required')
        username = session.username
    else:
        if request.headers.get('origin'):
            raise HTTPException(status_code=403, detail='Browser session is required')
        runtime.auth.require_request(request)
        username = runtime.auth.credentials(request.headers.get('authorization'))[0]
    if state.password_change_required and not restricted:
        raise HTTPException(status_code=403, detail='Password replacement is required')
    # Bind admission to the snapshot preceding proof validation, never a later rotation.
    request.state.auth_generation = _generation(state)
    return username


def require(request: Request, *, allow_setup_default: bool = False) -> str:
    _principal(request)
    setup_route = (request.method, request.url.path) in SETUP_ROUTES
    transaction = request.url.path.removeprefix('/api/network/transactions/')
    if (request.method == 'GET' and request.url.path.startswith('/api/network/transactions/')
            and len(transaction) == 32 and all(c in '0123456789abcdef' for c in transaction)):
        setup_route = True
    if runtime.verified_generation != request.state.auth_generation and not setup_route:
        raise HTTPException(status_code=403, detail='Connection setup is required')
    return request.state.auth_generation


async def require_control(connection: HTTPConnection) -> None:
    # HTTP router admission also holds when mounted without the composition middleware.
    # WebSockets retain their explicit same-Origin/proof/setup checks before accept/lock.
    if connection.scope['type'] == 'http':
        generation = require(Request(connection.scope))
        if runtime.verified_generation != generation:
            raise HTTPException(status_code=403, detail='Connection setup is required')


def _require_configured(request: Request) -> None:
    require(request)


def _reauthenticate(request: Request, password: str) -> str:
    username = _principal(request)
    if not runtime.state_store.authenticate(username, password):
        raise HTTPException(status_code=403, detail='Current credentials are required')
    return username


def _description(request, session=None):
    state = runtime.state_store.load()
    result = {'authenticated': session is not None, 'password_change_required': state.password_change_required,
              'factory_login_available': (state.password_change_required and state.username == 'admin'
                  and hmac.compare_digest(state.password_hash, runtime.state_store._derive('12345678', state.password_salt))
                  and _transport_scope(request) is not None)}
    if session is not None:
        result.update(username=session.username, csrf_token=session.csrf_token)
    return result


def _session_response(request, username, state=None):
    current = runtime.state_store.load()
    if state is not None and _generation(current) != _generation(state):
        raise HTTPException(status_code=409, detail='Credentials changed; log in again')
    state = state or current
    token, session = runtime.sessions.create(username, _generation(state), state.password_change_required,
                                     _transport_scope(request))
    response = JSONResponse(_description(request, session), headers={'Cache-Control': 'no-store'})
    response.set_cookie(COOKIE_NAME, token, max_age=600 if session.restricted else 28800,
                        secure=_https(request), httponly=True, samesite='strict', path='/')
    return response


async def release_input_async():
    # Lifecycle callers must drain the same worker as control, not block the loop
    # on the shared HID lock or abandon a release after caller cancellation.
    from ..hid_async import run_hid
    await run_hid(_release_input, _cleanup=True)


def _release_input():
    try:
        runtime.hid.release_all()
    except HIDUnavailable:
        pass


def _problem(exc: Exception, status_code: int = 400) -> HTTPException:
    return HTTPException(status_code=status_code, detail=str(exc))


def _setup_update_state():
    try:
        value = runtime.helper.setup_update_status()
        return HelperClient._update_result(json.dumps(value))
    except (SystemActionError, TypeError, ValueError):
        return None


async def _observe_connection_status(request: Request, generation: str, *, allow_setup_default=False) -> dict:
    # NetworkManager, local discovery and updater observation run subprocesses.
    # Never stop input/media processing while waiting for those observations.
    result = await asyncio.to_thread(_connection_status, generation)
    if _generation(runtime.state_store.load()) != generation:
        raise HTTPException(status_code=409, detail='Credentials changed; log in again')
    if require(request, allow_setup_default=allow_setup_default) != generation:
        raise HTTPException(status_code=409, detail='Credentials changed; log in again')
    return result


def _connection_status(generation: str) -> dict:
    try:
        observed = runtime.network.status()
        wifi_ready = runtime.network.lan_ready(observed) is True
    except NetworkError:
        observed = {'mode': 'unavailable'}
        wifi_ready = False
    tailnet = runtime.tailscale.status()
    own = [value for key in ('own_ips', 'ips') for value in (
        tailnet.get(key) if isinstance(tailnet.get(key), list) else []) if isinstance(value, str)]
    addresses = []
    for value in own:
        try:
            addresses.append(ipaddress.ip_address(value))
        except ValueError:
            continue
    tailscale_ready = (tailnet.get('connected') is True and tailnet.get('state') == 'Running'
                      and any(address in ipaddress.ip_network('100.64.0.0/10')
                              or address in ipaddress.ip_network('fd7a:115c:a1e0::/48')
                              for address in addresses))
    tls = tailnet.get('tls')
    tls_ready = tailscale_ready and isinstance(tls, dict) and tls.get('ready') is True
    complete = runtime.verified_generation == generation
    update = _setup_update_state()
    update_resolved = isinstance(update, dict) and update.get('resolved') is True
    state = runtime.state_store.load()
    return {'network': observed, 'tailscale': tailnet, 'hostname': state.hostname,
            'onboarding_complete': state.onboarding_complete,
            'setup': {'complete': complete, 'wifi_ready': wifi_ready, 'tailscale_ready': tailscale_ready, 'tls_ready': tls_ready, 'update': update,
                      'step': 'ready' if complete else 'wifi' if not wifi_ready else
                              'update' if not update_resolved else 'tailscale' if not tailscale_ready else 'verify'}}