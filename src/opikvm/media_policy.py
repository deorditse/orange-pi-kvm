"""Provider-independent output policy; not V4L2 capture configuration."""
from dataclasses import dataclass
from types import MappingProxyType
from ipaddress import IPv4Address, IPv4Network


@dataclass(frozen=True)
class OutputProfile:
    width: int
    height: int
    fps: int
    bitrate_bps: int


def _positive_int(value, maximum=2**31 - 1):
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError('Expected bounded positive integer')
    return value


def fitted_size(profile: str, source_width: int, source_height: int) -> tuple[int, int]:
    """Aspect-fit even dimensions (round down <=2px); letterbox, never stretch.

    Caller must pad to the profile canvas and keep input mapping on source
    coordinates. These rates/dimensions apply to encoding, not capture hardware.
    """
    if type(profile) is not str or profile not in PROFILES:
        raise ValueError('Unknown output profile')
    w, h = _positive_int(source_width), _positive_int(source_height)
    p = PROFILES[profile]
    if p.width * h <= p.height * w:
        out = (p.width, (h * p.width // w) // 2 * 2)
    else:
        out = ((w * p.height // h) // 2 * 2, p.height)
    if min(out) < 2:
        raise ValueError('Source aspect ratio cannot fit encoder canvas')
    return out


DEFAULT_PROFILE = '480p15'
PROFILES = MappingProxyType({
    '480p15': OutputProfile(854, 480, 15, 500000),
    '720p15': OutputProfile(1280, 720, 15, 1000000),
    '720p20': OutputProfile(1280, 720, 20, 2000000),
})


@dataclass(frozen=True)
class DirectTransport:
    transport: str
    underlay: str


def validate_direct_transport(selected: dict, *, expected_local: str,
                              expected_peer: str, underlay: str = 'unknown') -> DirectTransport:
    """Bounded policy only, NOT signalling/session authorization.

    Call only after backend auth/setup/Origin/generation gates. Confirmation
    flags must come from trusted server observations, never browser stats.
    ICE UDP alone cannot establish Tailscale directness or VPN-free underlay.
    No automatic fallback is provided; legacy mode is a separate caller choice.
    """
    required = {'protocol': 'udp', 'local_type': 'host',
                'state': 'succeeded', 'nominated': True, 'udp_confirmed': True,
                'tailnet_direct_confirmed': True}
    fields = set(required) | {'remote_type', 'local_address', 'remote_address', 'local_port', 'remote_port'}
    if type(selected) is not dict or len(selected) != len(fields) or set(selected) != fields:
        raise ValueError('Invalid transport observation schema')
    if type(underlay) is not str or underlay not in ('unknown', 'managed-vpn'):
        raise ValueError('Underlay cannot be inferred VPN-free')
    for key, value in required.items():
        if type(selected[key]) is not type(value) or selected[key] != value:
            raise ValueError('Strict direct UDP is not confirmed')
    # Pion can observe an authorized tailnet peer as prflx, without any relay.
    if type(selected['remote_type']) is not str or selected['remote_type'] not in ('host', 'prflx'):
        raise ValueError('Strict direct UDP is not confirmed')
    for field in ('local_port', 'remote_port'):
        _positive_int(selected[field], 65535)
    for field, expected in (('local_address', expected_local), ('remote_address', expected_peer)):
        actual = selected[field]
        if _tailnet_address(actual) != _tailnet_address(expected):
            raise ValueError('Unexpected tailnet endpoint')
    return DirectTransport('direct-tailnet-udp', underlay)


def _tailnet_address(value):
    if type(value) is not str or not 7 <= len(value) <= 15:
        raise ValueError('Invalid tailnet IPv4 address')
    address = IPv4Address(value)
    if str(address) != value or address not in IPv4Network('100.64.0.0/10'):
        raise ValueError('Endpoint is not a canonical tailnet IPv4 address')
    return address

