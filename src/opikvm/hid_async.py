"""Await serialized HID work without abandoning an in-flight executor call."""
from __future__ import annotations

import asyncio
import threading


class HIDOperationRevoked(Exception):
    pass


async def run_hid(operation, *args, _cleanup=False, _authorized=None, **kwargs):
    # Exactly one awaited USB operation per owner, never a background input queue.
    # Cancellation cannot stop a thread: retain its Future and drain it before
    # releasing ownership. Queued non-cleanup work is skipped after cancellation.
    stop = threading.Event()
    def invoke():
        if not stop.is_set():
            if _authorized is not None and not _authorized():
                raise HIDOperationRevoked
            return operation(*args, **kwargs)
    worker = asyncio.get_running_loop().run_in_executor(None, invoke)
    cancelled = False
    while True:
        try:
            result = await asyncio.shield(worker)
            break
        except asyncio.CancelledError:
            cancelled = True
            if not _cleanup:
                stop.set()
        except Exception:
            if cancelled:
                raise asyncio.CancelledError
            raise
    if cancelled:
        raise asyncio.CancelledError
    return result
