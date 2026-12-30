"""Bounded advisory profile decisions, not media authorization or an encoder.

The runtime must separately enforce strict direct admission, actual codec/IDR
restart and owned-process cleanup. This controller never selects a transport,
opens a device, or grants authority based on client telemetry.
"""
import time

from .media_policy import DEFAULT_PROFILE, PROFILES

_PROFILE_ORDER = ('480p15', '720p15', '720p20')
_SECOND = 1000000000


class ProfileController:
    """One advisory controller per media epoch; construct anew on reconnect.

    Call observe() with fresh bounded integer measurements at least every 2s.
    Missing/invalid samples erase upgrade credit. Units are bits/s, loss parts
    per million, milliseconds and application-owned pending bytes. These
    conservative thresholds are policy defaults, not measured performance.

    Upgrade one rung after 20s with >=1.5x next-profile bitrate, <=1% loss,
    <=200ms RTT, <=100ms jitter buffering and no pending egress. Downgrade one
    rung for any backlog, >=3% loss, >=400ms RTT, >=200ms jitter buffering or
    <1.2x current bitrate. All switches obey a 5s floor; neutral observations
    hold quality but reset the upgrade interval. State/memory are constant size.
    """

    def __init__(self, *, clock_ns=time.monotonic_ns):
        if not callable(clock_ns):
            raise ValueError('A monotonic nanosecond clock is required')
        self._clock_ns = clock_ns
        self._profile = DEFAULT_PROFILE
        self._stable_since = None
        self._last_switch = None
        self._last_observation = None

    @property
    def profile(self):
        return self._profile

    def observe(self, *, available_bitrate_bps, loss_ppm, rtt_ms,
                jitter_buffer_ms, pending_bytes):
        for value, maximum in ((available_bitrate_bps, 100000000),
                               (loss_ppm, 1000000), (rtt_ms, 60000),
                               (jitter_buffer_ms, 60000), (pending_bytes, 16*1024*1024)):
            if type(value) is not int or not 0 <= value <= maximum:
                self._stable_since = None
                raise ValueError('Invalid bounded media feedback')
        now = self._clock_ns()
        if (type(now) is not int or not 0 <= now <= 2**63 - 1 or
                (self._last_observation is not None and now < self._last_observation)):
            self._stable_since = None
            raise ValueError('Invalid monotonic media observation time')
        if self._last_observation is not None and now - self._last_observation > 2 * _SECOND:
            self._stable_since = None
        self._last_observation = now
        index = _PROFILE_ORDER.index(self._profile)
        target = min(index + 1, len(_PROFILE_ORDER) - 1)
        may_switch = self._last_switch is None or now - self._last_switch >= 5 * _SECOND
        congested = (pending_bytes > 0 or loss_ppm >= 30000 or
                     rtt_ms >= 400 or jitter_buffer_ms >= 200 or
                     available_bitrate_bps < PROFILES[self._profile].bitrate_bps * 6 // 5)
        if congested:
            self._stable_since = None
            if index > 0 and may_switch:
                self._profile = _PROFILE_ORDER[index - 1]
                self._last_switch = now
            return self._profile
        healthy = (pending_bytes == 0 and loss_ppm <= 10000 and
                   rtt_ms <= 200 and jitter_buffer_ms <= 100 and
                   available_bitrate_bps >= PROFILES[_PROFILE_ORDER[target]].bitrate_bps * 3 // 2)
        if not healthy:
            self._stable_since = None
        elif self._stable_since is None:
            self._stable_since = now
        elif now - self._stable_since >= 20 * _SECOND and may_switch and target != index:
            self._profile = _PROFILE_ORDER[target]
            self._last_switch = now
            self._stable_since = now
        return self._profile
