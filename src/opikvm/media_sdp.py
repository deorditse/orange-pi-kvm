"""Strict bounded H264 WHEP input, NOT authentication or path verification.

Only one recvonly H264 payload (packetization-mode=1, baseline level 3.1),
MID 0, RTP/RTCP mux, DTLS actpass and media-scoped ICE credentials are
supported. Broad default Chrome codec offers require codec preferences before
submission; unsupported formats are rejected, not silently negotiated.

expected_peer_ipv4 MUST be supplied by authenticated trusted-proxy/Tailscale
admission, never SDP or a caller-controlled forwarding header. This module
performs no I/O. It cannot authorize a session or prove a direct transport.
Never log input, result.sdp, binding private fields, or upstream parse errors.
"""
from dataclasses import dataclass, field, replace
import hmac
import ipaddress
import re

MAX_SDP_BYTES = 32768
MAX_LINES = 256
MAX_LINE_BYTES = 1024
MAX_CANDIDATES = 32
MAX_CANDIDATE_BYTES = 512

class SDPValidationError(ValueError):
    """Fixed non-reflecting error, including for capability-bearing inputs."""
    def __init__(self):
        super().__init__("unsupported or invalid SDP")

def _check(ok):
    if not ok:
        raise SDPValidationError()

def _match(pattern, value):
    return re.fullmatch(pattern, value, flags=re.ASCII) is not None

def _peer(value):
    _check(type(value) is str and _match(r"[0-9.]{7,15}", value))
    try:
        address = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError:
        raise SDPValidationError() from None
    _check(str(address) == value and address in ipaddress.IPv4Network("100.64.0.0/10"))
    return value

def _lines(value):
    _check(type(value) is str and 0 < len(value) <= MAX_SDP_BYTES)
    _check(all(32 <= ord(c) <= 126 or c in "\r\n" for c in value))
    clean = value.replace("\r\n", "\n")
    _check("\r" not in clean)
    lines = clean.split("\n")
    if lines[-1] == "":
        lines.pop()
    _check(0 < len(lines) <= MAX_LINES)
    _check(all(0 < len(l) <= MAX_LINE_BYTES and l == l.strip() for l in lines))
    return lines

@dataclass(frozen=True)
class IceBinding:
    """Ephemeral memory-only binding, NOT a session/auth token."""
    mid: str
    payload_type: int
    expected_peer_ipv4: str
    _ufrag: str = field(repr=False)
    _pwd: str = field(repr=False)
    _seen_candidates: tuple = field(default=(), repr=False)

@dataclass(frozen=True)
class ValidatedSDP:
    """Forward only sdp; discard raw input. Repr excludes all SDP/capabilities."""
    sdp: str = field(repr=False)
    binding: IceBinding = field(repr=False)
    forwarded_candidates: int
    stripped_candidates: int
    requires_backend_confirmation: bool = True

_EXTMAP_URIS = frozenset((
    "urn:ietf:params:rtp-hdrext:toffset",
    "http://www.webrtc.org/experiments/rtp-hdrext/abs-send-time",
    "urn:3gpp:video-orientation",
    "http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01",
    "http://www.webrtc.org/experiments/rtp-hdrext/playout-delay",
    "http://www.webrtc.org/experiments/rtp-hdrext/video-content-type",
    "http://www.webrtc.org/experiments/rtp-hdrext/video-timing",
    "http://www.webrtc.org/experiments/rtp-hdrext/color-space",
    "urn:ietf:params:rtp-hdrext:sdes:mid",
    "urn:ietf:params:rtp-hdrext:sdes:rtp-stream-id",
    "urn:ietf:params:rtp-hdrext:sdes:repaired-rtp-stream-id",
))
_FEEDBACK = frozenset(("goog-remb", "transport-cc", "ccm fir", "nack", "nack pli"))

def _credentials(attrs):
    ufrag, pwd = attrs.get("ice-ufrag", ""), attrs.get("ice-pwd", "")
    _check(_match(r"[A-Za-z0-9+/]{4,256}", ufrag))
    _check(_match(r"[A-Za-z0-9+/]{22,256}", pwd))
    return ufrag, pwd

def _media(line):
    match = re.fullmatch(r"m=video 9 UDP/TLS/RTP/SAVPF ([0-9]{2,3})", line)
    _check(match is not None)
    pt = int(match.group(1))
    _check(96 <= pt <= 127 and str(pt) == match.group(1))
    return pt


_PRIVATE_HOSTS = tuple(ipaddress.IPv4Network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))

def _uint(token, low, high):
    _check(_match(r"[0-9]{1,10}", token))
    number = int(token)
    _check(low <= number <= high and str(number) == token)
    return number

def _candidate(line, peer, ufrag):
    _check(len(line) <= MAX_CANDIDATE_BYTES)
    words = line[len("a=candidate:"):].split(" ")
    _check(8 <= len(words) <= 16 and len(words) % 2 == 0)
    foundation, component, transport, priority, host, port, typ, kind = words[:8]
    _check(_match(r"[A-Za-z0-9+/]{1,32}", foundation))
    _check(component == "1" and transport == "udp" and typ == "typ" and kind == "host")
    _uint(priority, 1, 4294967295)
    _uint(port, 1024, 65535)
    extensions = set()
    for key, value in zip(words[8::2], words[9::2]):
        _check(key not in extensions)
        extensions.add(key)
        if key == "ufrag":
            _check(value == ufrag)
        else:
            _check(key in ("generation", "network-id", "network-cost"))
            _uint(value, 0, {"generation": 255, "network-id": 65535, "network-cost": 999}[key])
    # Never resolve caller-provided DNS/mDNS or send probes to private hosts.
    mdns = _match(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.local", host)
    if mdns:
        return False, (host, port)
    _check(_match(r"[0-9.]{7,15}", host))
    try:
        address = ipaddress.IPv4Address(host)
    except ipaddress.AddressValueError:
        raise SDPValidationError() from None
    _check(str(address) == host)
    if any(address in network for network in _PRIVATE_HOSTS):
        return False, (host, port)
    _check(host == peer)
    return True, (host, port)

def _filter_candidates(lines, peer, ufrag, previous=()):
    candidates = [l for l in lines if l.startswith("a=candidate:")]
    _check(len(previous) + len(candidates) <= MAX_CANDIDATES)
    seen = set(previous)
    dropped, forward = set(), 0
    for line in candidates:
        keep, identity = _candidate(line, peer, ufrag)
        _check(identity not in seen)
        seen.add(identity)
        if keep:
            forward += 1
        else:
            dropped.add(line)
    # A stripped host offer can still initiate checks to the server's candidate;
    # backend must confirm the ACTUAL remote UDP tailnet address (possibly prflx).
    # Neither candidate presence nor an empty sanitized offer is active admission.
    clean = [l for l in lines if l not in dropped and not (dropped and l == "a=end-of-candidates")]
    return clean, forward, len(dropped), tuple(sorted(seen))

def validate_offer(sdp, *, expected_peer_ipv4):
    """Validate the constrained initial offer. No renegotiation is supported."""
    peer = _peer(expected_peer_ipv4)
    lines = _lines(sdp)
    _check(len(lines) >= 6 and lines[0] == "v=0" and lines[2:4] == ["s=-", "t=0 0"])
    _check(_match(r"o=- [0-9]{1,20} [0-9]{1,20} IN IP4 (127\.0\.0\.1|0\.0\.0\.0)", lines[1]))
    _check(all(int(n) <= 18446744073709551615 for n in lines[1].split(" ")[1:3]))
    media_indexes = [i for i, l in enumerate(lines) if l.startswith("m=")]
    _check(len(media_indexes) == 1 and media_indexes[0] >= 4)
    index = media_indexes[0]
    session = lines[4:index]
    _check(len(session) == len(set(session)))
    _check("a=group:BUNDLE 0" in session)
    _check(all(l in ("a=group:BUNDLE 0", "a=extmap-allow-mixed", "a=msid-semantic: WMS", "a=msid-semantic:WMS") for l in session))
    _check(sum(l.startswith("a=msid-semantic:") for l in session) <= 1)
    pt = _media(lines[index])
    _check(lines[index + 1:index + 2] == ["c=IN IP4 0.0.0.0"])
    attrs, seen, ext_ids, ext_uris = {}, set(), set(), set()
    for line in lines[index + 2:]:
        if line.startswith("a=candidate:"):
            _check("end-of-candidates" not in attrs)
            continue
        _check(line not in seen)
        seen.add(line)
        if line == "a=rtcp:9 IN IP4 0.0.0.0":
            continue
        _check(line.startswith("a="))
        key, sep, val = line[2:].partition(":")
        if key in ("rtcp-fb", "extmap"):
            if key == "rtcp-fb":
                _check(val.startswith(str(pt) + " ") and val[len(str(pt))+1:] in _FEEDBACK)
            else:
                parts = val.split(" ")
                _check(len(parts) == 2 and _match(r"[1-9][0-9]?", parts[0]))
                _check(int(parts[0]) <= 14 and parts[1] in _EXTMAP_URIS)
                _check(parts[0] not in ext_ids and parts[1] not in ext_uris)
                ext_ids.add(parts[0]); ext_uris.add(parts[1])
            continue
        _check(key not in attrs)
        attrs[key] = val
        allowed = {"recvonly": "", "rtcp-mux": "", "rtcp-rsize": "",
                   "rtcp-xr": "rcvr-rtt=all", "end-of-candidates": "",
                   "ice-options": "trickle", "setup": "actpass", "mid": "0",
                   "rtpmap": str(pt) + " H264/90000"}
        if key in allowed:
            _check(val == allowed[key] and bool(sep) == bool(val))
        elif key == "fingerprint":
            _check(_match(r"sha-256 (?:[0-9A-Fa-f]{2}:){31}[0-9A-Fa-f]{2}", val))
        elif key == "fmtp":
            _check(val.startswith(str(pt) + " "))
            params = val[len(str(pt))+1:].split(";")
            _check(len(params) == 3)
            parsed = {}
            for param in params:
                k, eq, v = param.partition("=")
                _check(eq and k not in parsed)
                parsed[k] = v
            _check(parsed.get("level-asymmetry-allowed") == "1" and
                   parsed.get("packetization-mode") == "1" and
                   parsed.get("profile-level-id") in ("42e01f", "42001f"))
        else:
            _check(key in ("ice-ufrag", "ice-pwd"))
    _check(all(k in attrs for k in ("recvonly", "rtcp-mux", "ice-ufrag", "ice-pwd", "fingerprint", "setup", "mid", "rtpmap", "fmtp")))
    ufrag, pwd = _credentials(attrs)
    binding = IceBinding("0", pt, peer, ufrag, pwd)
    clean, forward, stripped, seen_candidates = _filter_candidates(lines, peer, ufrag)
    binding = replace(binding, _seen_candidates=seen_candidates)
    return ValidatedSDP("\r\n".join(clean) + "\r\n", binding, forward, stripped)


def validate_ice_fragment(sdp, *, binding, expected_peer_ipv4):
    """Validate PATCH against the *server-held* current binding.

    Caller must serialize PATCH operations and replace the saved binding with
    result.binding after successful processing, to enforce the cumulative quota.
    Caller must ALSO bind HTTP session/owner/generation and backend resource ID,
    recheck current admission, limit request rate/lifetime and revoke on failure.
    This parser does not accept restart, renegotiation or optional credentials:
    MediaMTX 1.22.1 restarts ICE when PATCH ufrag changes; prevent that here.
    Only session-scoped fragment credentials followed by the same m=/MID are
    supported (WHEP-style fragment); media-scoped variants are rejected.
    """
    peer = _peer(expected_peer_ipv4)
    _check(type(binding) is IceBinding)
    _check(peer == binding.expected_peer_ipv4)
    lines = _lines(sdp)
    _check(len(lines) >= 4 and lines[0].startswith("a=ice-ufrag:") and
           lines[1].startswith("a=ice-pwd:"))
    ufrag, pwd = _credentials({"ice-ufrag": lines[0][12:], "ice-pwd": lines[1][10:]})
    _check(hmac.compare_digest(ufrag, binding._ufrag) and hmac.compare_digest(pwd, binding._pwd))
    _check(_media(lines[2]) == binding.payload_type and lines[3] == "a=mid:" + binding.mid)
    tail = lines[4:]
    if tail and tail[-1] == "a=end-of-candidates":
        tail = tail[:-1]
    _check(all(l.startswith("a=candidate:") for l in tail))
    clean, forwarded, stripped, seen = _filter_candidates(lines, peer, ufrag, binding._seen_candidates)
    return ValidatedSDP("\r\n".join(clean) + "\r\n",
                        replace(binding, _seen_candidates=seen), forwarded, stripped)
