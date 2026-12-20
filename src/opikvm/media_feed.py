"""One event-loop-local pre-encode mailbox. No codec, socket, capture or HID IO.

This bounds pending application bytes only, not encoder/IPC/browser buffers.
Frames must be independently droppable raw/JPEG frames, NOT H.264 references.
"""
import asyncio
import time
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class MediaFrame:
    epoch: int
    sequence: int
    data: bytes
    captured_ns: int


class MailboxClosed(RuntimeError):
    """The requested epoch ended; obtain a new authorized epoch explicitly."""


class LatestFrameMailbox:
    """Single-loop latest-wins handoff; consumers compete, not broadcast."""

    def __init__(self, *, max_bytes: int, max_age_ns: int,
                 clock_ns: Callable[[], int] = time.monotonic_ns) -> None:
        if type(max_bytes) is not int or not 1 <= max_bytes <= 16*1024*1024:
            raise ValueError('Frame capacity must be 1..16 MiB')
        if type(max_age_ns) is not int or not 1 <= max_age_ns <= 1_000_000_000:
            raise ValueError('Frame age limit must be 1..1,000,000,000 ns')
        if not callable(clock_ns):
            raise ValueError('A monotonic nanosecond clock is required')
        self._max_bytes = max_bytes
        self._max_age_ns = max_age_ns
        self._clock_ns = clock_ns
        self._epoch = 0
        self._closed = True
        self._last_sequence = -1
        self._pending = None
        self._ready = asyncio.Event()

    def begin_epoch(self) -> int:
        self._ready.set()
        self._epoch += 1
        self._closed = False
        self._last_sequence = -1
        self._pending = None
        self._ready = asyncio.Event()
        return self._epoch

    def close(self, epoch: int) -> bool:
        if self._closed or type(epoch) is not int or epoch != self._epoch:
            return False
        self._closed = True
        self._pending = None
        self._ready.set()
        return True

    @property
    def pending_bytes(self) -> int:
        self._expire()
        return len(self._pending.data) if self._pending is not None else 0

    def _expire(self) -> None:
        if self._pending is not None and self._clock_ns() - self._pending.captured_ns > self._max_age_ns:
            self._pending = None
            self._ready.clear()

    def publish(self, epoch: int, sequence: int, data: bytes, *, captured_ns=None) -> bool:
        if self._closed or type(epoch) is not int or epoch != self._epoch:
            return False
        if type(sequence) is not int or not 0 <= sequence <= 2**63 - 1 or type(data) is not bytes:
            return False
        now = self._clock_ns()
        captured = now if captured_ns is None else captured_ns
        if type(captured) is not int or not 0 <= captured <= 2**63 - 1:
            return False
        if sequence <= self._last_sequence:
            return False
        self._last_sequence = sequence
        self._expire()
        if not 0 < len(data) <= self._max_bytes or not 0 <= now - captured <= self._max_age_ns:
            return False
        self._pending = MediaFrame(epoch, sequence, data, captured)
        self._ready.set()
        return True

    async def receive(self, epoch: int) -> MediaFrame:
        while True:
            if self._closed or type(epoch) is not int or epoch != self._epoch:
                raise MailboxClosed('Frame epoch is no longer active')
            self._expire()
            if self._pending is not None:
                frame, self._pending = self._pending, None
                self._ready.clear()
                return frame
            await self._ready.wait()
