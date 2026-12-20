"""Narrow MediaMTX v1.22.1 loopback adapter (stdlib, Python 3.9).

NOT an admission/security authority: callers enforce owner/auth/generation,
Origin and SDP/candidate policy before calling. No arbitrary upstream URLs.
Transport/POST failures can leave an upstream peer: callers must reconcile via
control API or fail closed at provider lifecycle level; errors never mean closed.
No process management, retry, proxy environment, redirect or logging here.
"""
import asyncio
import base64
import json
import math
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from uuid import UUID
from typing import Optional
from weakref import WeakKeyDictionary

MAX_SDP = 65536
MAX_BODY = 262144
MAX_HEADERS = 16384
# At most 8 active sockets, 128 retained handles, 1024 chunks per response.
# Full exchange deadline includes connect/write/read; no retry or queued work.

class ProviderError(Exception):
    """Safe error: no upstream body, credentials, Location or SDP."""
    def __init__(self, reason, *, status=None, control_id=None):
        super().__init__(reason)
        self.status = status
        self.control_id = control_id

class OwnedLocation:
    """Opaque identity handle, valid only in the creating adapter."""
    __slots__ = ('__weakref__',)
    def __repr__(self):
        return '<OwnedLocation>'

@dataclass(frozen=True)
class OfferResult:
    answer: str = field(repr=False)
    control_id: str
    location: OwnedLocation = field(repr=False)



@dataclass(frozen=True)
class SessionInfo:
    control_id: str
    path: str
    state: str
    established: bool
    local_candidate: str
    remote_candidate: str
    bytes_sent: Optional[int] = None
    bytes_received: Optional[int] = None
    outbound_bytes: Optional[int] = None
    inbound_bytes: Optional[int] = None

@dataclass(frozen=True)
class SessionPage:
    items: tuple
    item_count: int
    page_count: int


def _session(value):
    if type(value) is not dict or len(value) > 48:
        raise ValueError()
    control_id = _uuid(value.get('id'))
    for key in ('path', 'state', 'localCandidate', 'remoteCandidate'):
        if (type(value.get(key)) is not str or len(value[key]) > 1024 or
                any(ord(c) < 32 or ord(c) == 127 for c in value[key])):
            raise ValueError()
    if value['state'] not in ('read', 'publish') or type(value.get('peerConnectionEstablished')) is not bool:
        raise ValueError()
    strings = {'id', 'created', 'expiresAt', 'path', 'state', 'localCandidate',
               'remoteCandidate', 'remoteAddr', 'query', 'user', 'userAgent'}
    counters = {'bytesReceived', 'bytesSent', 'inboundBytes', 'inboundRTCPPackets',
        'inboundRTPPackets', 'inboundRTPPacketsLost', 'outboundBytes',
        'outboundFramesDiscarded', 'outboundRTCPPackets', 'outboundRTPPackets',
        'rtcpPacketsReceived', 'rtcpPacketsSent', 'rtpPacketsLost',
        'rtpPacketsReceived', 'rtpPacketsSent'}
    numbers = {'inboundRTPPacketsJitter', 'rtpPacketsJitter'}
    for key, entry in value.items():
        if key in strings:
            if entry is None and key == 'expiresAt':
                continue
            if type(entry) is str and len(entry) <= 4096:
                continue
        elif key == 'peerConnectionEstablished' and type(entry) is bool:
            continue
        elif key in counters and type(entry) is int and 0 <= entry <= 2**64 - 1:
            continue
        elif key in numbers and type(entry) in (int, float) and 0 <= entry <= 2**64 - 1 and math.isfinite(entry):
            continue
        raise ValueError()
    return SessionInfo(control_id, value['path'], value['state'],
        value['peerConnectionEstablished'], value['localCandidate'], value['remoteCandidate'],
        value.get('bytesSent'), value.get('bytesReceived'), value.get('outboundBytes'), value.get('inboundBytes'))


def _json(headers, body):
    def integer(token):
        if len(token) > 20:
            raise ValueError()
        return int(token)
    def decimal(token):
        if len(token) > 64:
            raise ValueError()
        return float(token)
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError()
            result[key] = value
        return result
    try:
        if headers.get('content-type', '').split(';')[0].strip().lower() != 'application/json':
            raise ValueError()
        return json.loads(body.decode('utf-8'), object_pairs_hook=pairs,
                          parse_int=integer, parse_float=decimal,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (ValueError, UnicodeError, RecursionError):
        raise ProviderError('Invalid control response') from None


def _origin(value):
    try:
        parsed = urlsplit(value)
        if (type(value) is not str or parsed.scheme != 'http' or
                parsed.hostname not in ('127.0.0.1', '::1') or
                parsed.username is not None or parsed.password is not None or
                parsed.path or parsed.query or parsed.fragment or
                parsed.port is None or not 1 <= parsed.port <= 65535):
            raise ValueError()
        host = parsed.hostname
        authority = ('[%s]' % host if ':' in host else host) + ':%d' % parsed.port
        if value != 'http://' + authority:
            raise ValueError()
        return host, parsed.port, authority
    except (ValueError, TypeError, AttributeError):
        raise ValueError('Expected canonical numeric loopback HTTP origin with port') from None


def _uuid(value):
    if type(value) is not str or len(value) != 36:
        raise ValueError('Expected canonical UUID')
    try:
        if str(UUID(value)) != value:
            raise ValueError()
    except (ValueError, AttributeError):
        raise ValueError('Expected canonical UUID') from None
    return value


def _sdp(value):
    if type(value) is not str or not value or len(value) > MAX_SDP:
        raise ValueError('Invalid bounded SDP')
    try:
        data = value.encode('ascii')
    except UnicodeError:
        raise ValueError('Invalid bounded SDP') from None
    plain = value.replace('\r\n', '')
    if (len(data) > MAX_SDP or not value.startswith('v=0\r\n') or
            not value.endswith('\r\n') or any(ord(c) < 32 or ord(c) == 127 for c in plain) or
            '\x00' in value or any(len(line) > 4096 for line in value.splitlines()) or
            not all(any(line.startswith(prefix) for line in value.splitlines())
                    for prefix in ('o=', 's=', 't=', 'm=video '))):
        raise ValueError('Invalid bounded SDP')
    return data


class MediaMTXProvider:
    def __init__(self, whep_origin, control_origin, *, username, password, timeout=1.0):
        self._whep = _origin(whep_origin)
        self._control = _origin(control_origin)
        if (type(username) is not str or type(password) is not str or
                not 1 <= len(username) <= 256 or not 1 <= len(password) <= 256 or
                ':' in username or any(ord(c) < 32 or ord(c) == 127 for c in username + password)):
            raise ValueError('Invalid Basic credentials')
        if type(timeout) not in (int, float) or not 0.01 <= timeout <= 2:
            raise ValueError('Timeout must be between 0.01 and 2 seconds')
        self._authorization = 'Basic ' + base64.b64encode((username + ':' + password).encode()).decode()
        self._timeout = timeout
        self._locations = WeakKeyDictionary()
        self._inflight = 0

    async def _request(self, origin, method, path, body=b'', content_type=None, extra=None):
        async def exchange():
            writer = None
            try:
                reader, writer = await asyncio.open_connection(origin[0], origin[1], limit=MAX_HEADERS)
                headers = {'Host': origin[2], 'Authorization': self._authorization,
                           'Connection': 'close', 'Content-Length': str(len(body))}
                if content_type:
                    headers['Content-Type'] = content_type
                headers.update(extra or {})
                writer.write((method + ' ' + path + ' HTTP/1.1\r\n' +
                    ''.join(k + ': ' + v + '\r\n' for k,v in headers.items()) + '\r\n').encode('ascii') + body)
                await writer.drain()
                raw = await reader.readuntil(b'\r\n\r\n')
                if len(raw) > MAX_HEADERS:
                    raise ProviderError('Oversize HTTP headers')
                lines = raw.decode('ascii').split('\r\n')
                match = re.fullmatch(r'HTTP/1\.[01] ([1-5][0-9]{2}) [\t\x20-\x7e]*', lines[0])
                if not match:
                    raise ProviderError('Malformed HTTP response')
                status = int(match.group(1))
                result = {}
                for line in lines[1:-2]:
                    key, sep, value = line.partition(':')
                    key = key.lower()
                    if not sep or not re.fullmatch(r'[a-z0-9-]+', key) or key in result:
                        raise ProviderError('Malformed HTTP headers')
                    if any((ord(char) < 32 and char != '\t') or ord(char) == 127 for char in value):
                        raise ProviderError('Malformed HTTP headers')
                    result[key] = value.strip(' \t')
                length = result.get('content-length')
                encoding = result.get('transfer-encoding')
                if encoding is not None:
                    if encoding.lower() != 'chunked' or length is not None:
                        raise ProviderError('Unsupported HTTP framing')
                    chunks, size, count = [], 0, 0
                    while True:
                        line = await reader.readuntil(b'\r\n')
                        if len(line) > 32 or not re.fullmatch(b'[0-9a-fA-F]{1,8}\r\n', line):
                            raise ProviderError('Invalid HTTP chunk')
                        amount = int(line[:-2], 16)
                        count += 1
                        size += amount
                        if size > MAX_BODY or count > 1024:
                            raise ProviderError('Oversize HTTP body')
                        if not amount:
                            if await reader.readexactly(2) != b'\r\n':
                                raise ProviderError('Unsupported HTTP trailers')
                            break
                        chunks.append(await reader.readexactly(amount))
                        if await reader.readexactly(2) != b'\r\n':
                            raise ProviderError('Invalid HTTP chunk')
                    data = b''.join(chunks)
                elif length is None:
                    data = await reader.read(MAX_BODY + 1)
                    # No-length responses must end at EOF, not first available chunk.
                    while len(data) <= MAX_BODY:
                        more = await reader.read(MAX_BODY + 1 - len(data))
                        if not more:
                            break
                        data += more
                else:
                    if not re.fullmatch(r'[0-9]{1,9}', length) or int(length) > MAX_BODY:
                        raise ProviderError('Oversize or malformed HTTP body')
                    data = await reader.readexactly(int(length))
                if len(data) > MAX_BODY:
                    raise ProviderError('Oversize HTTP body')
                return status, result, data
            finally:
                if writer is not None:
                    writer.close()
                    writer.transport.abort()  # Never wait for buffered egress on failure/cancel.
                    await writer.wait_closed()
        if self._inflight >= 8:
            raise ProviderError('Media provider request capacity exhausted')
        self._inflight += 1
        try:
            return await asyncio.wait_for(exchange(), self._timeout)
        except ProviderError:
            raise
        except (OSError, ValueError, UnicodeError, asyncio.TimeoutError,
                asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            raise ProviderError('Media provider transport failure') from None
        finally:
            self._inflight -= 1

    async def offer(self, sdp):
        data = _sdp(sdp)
        if len(self._locations) + self._inflight >= 128:
            raise ProviderError('Media provider session capacity exhausted')
        status, headers, body = await self._request(self._whep, 'POST', '/video/whep', data, 'application/sdp')
        if status != 201:
            raise ProviderError('WHEP offer failed', status=status)
        control_id = None
        try:
            control_id = _uuid(headers.get('id'))
            location = headers.get('location', '')
            prefix = '/video/whep/'
            if not location.startswith(prefix):
                raise ValueError()
            _uuid(location[len(prefix):])
            if headers.get('content-type', '').split(';')[0].strip().lower() != 'application/sdp':
                raise ValueError()
            answer = body.decode('ascii')
            _sdp(answer)
        except (ValueError, UnicodeError):
            raise ProviderError('Invalid WHEP answer', control_id=control_id) from None
        token = OwnedLocation()
        self._locations[token] = location
        return OfferResult(answer, control_id, token)

    def _owned(self, location):
        if type(location) is not OwnedLocation or location not in self._locations:
            raise ValueError('Location is not owned by this adapter')
        return self._locations[location]

    async def patch(self, location, fragment):
        path = self._owned(location)
        if (type(fragment) is not str or not 1 <= len(fragment) <= MAX_SDP or
                not fragment.endswith('\r\n') or
                any(ord(c) < 32 or ord(c) >= 127 for c in fragment.replace('\r\n', '')) or
                any(len(line) > 4096 for line in fragment.splitlines())):
            raise ValueError('Invalid bounded ICE fragment')
        status, _, _ = await self._request(self._whep, 'PATCH', path,
            fragment.encode('ascii'), 'application/trickle-ice-sdpfrag', {'If-Match': '*'})
        if status != 204:
            raise ProviderError('WHEP PATCH failed', status=status)

    async def delete(self, location):
        """True: DELETE acknowledged; False: upstream already absent (404).

        Failure raises, never means closed. Caller can confirm using get().
        Handle remains retryable until caller drops it; map uses weak keys.
        """
        status, _, _ = await self._request(self._whep, 'DELETE', self._owned(location))
        if status not in (200, 404):
            raise ProviderError('WHEP DELETE failed', status=status)
        return status == 200

    async def get(self, control_id):
        """Return sanitized session observation, or None only for actual 404."""
        control_id = _uuid(control_id)
        status, headers, body = await self._request(self._control, 'GET', '/v3/webrtc/sessions/get/' + control_id)
        if status == 404:
            return None
        if status != 200:
            raise ProviderError('Control GET failed', status=status)
        try:
            result = _session(_json(headers, body))
            if result.control_id != control_id:
                raise ValueError()
            return result
        except ValueError:
            raise ProviderError('Invalid control session') from None

    async def list(self, *, page=0, items_per_page=100):
        """One bounded page, not an implicit complete inventory. Caller paginates."""
        if (type(page) is not int or not 0 <= page <= 10000 or
                type(items_per_page) is not int or not 1 <= items_per_page <= 100):
            raise ValueError('Invalid pagination')
        status, headers, body = await self._request(self._control, 'GET',
            '/v3/webrtc/sessions/list?page=%d&itemsPerPage=%d' % (page, items_per_page))
        if status != 200:
            raise ProviderError('Control LIST failed', status=status)
        value = _json(headers, body)
        try:
            if type(value) is not dict or set(value) != {'items', 'itemCount', 'pageCount'}:
                raise ValueError()
            for key in ('itemCount', 'pageCount'):
                if type(value[key]) is not int or not 0 <= value[key] <= 1000000:
                    raise ValueError()
            if type(value['items']) is not list or len(value['items']) > items_per_page:
                raise ValueError()
            items = tuple(_session(item) for item in value['items'])
            if len({item.control_id for item in items}) != len(items) or len(items) > value['itemCount']:
                raise ValueError()
            expected_pages = (value['itemCount'] + items_per_page - 1) // items_per_page
            if expected_pages != value['pageCount']:
                raise ValueError()
            expected_items = min(items_per_page, max(0, value['itemCount'] - page * items_per_page))
            if len(items) != expected_items:
                raise ValueError()
            return SessionPage(items, value['itemCount'], value['pageCount'])
        except ValueError:
            raise ProviderError('Invalid control page') from None

    async def kick(self, control_id):
        """True: kick acknowledged, False: already absent; failures raise.

        Acknowledgement is not independent closure proof: caller follows get().
        """
        status, headers, body = await self._request(self._control, 'POST',
            '/v3/webrtc/sessions/kick/' + _uuid(control_id))
        if status == 404:
            return False
        if status != 200:
            raise ProviderError('Control KICK failed', status=status)
        if _json(headers, body) != {'status': 'ok'}:
            raise ProviderError('Invalid control acknowledgement')
        return True
