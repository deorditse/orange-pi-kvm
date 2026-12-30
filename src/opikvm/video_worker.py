from __future__ import annotations

import asyncio
import fcntl
import os
import signal
import stat
import struct
from pathlib import Path

from .config import Settings
from .hardware import resolve_video_device
from .video import FrameParser, ffmpeg_command


async def _finish_cleanup(awaitable) -> None:
    """Keep ownership until cleanup finishes, even after repeated cancellation.

    Shield each wait, not just the first one. A cancelled cleanup task is terminal:
    inspecting its result below propagates cancellation instead of spinning.
    Python 3.9 has no Task.uncancel().
    """
    cleanup = asyncio.ensure_future(awaitable)
    cancelled = False
    while not cleanup.done():
        try:
            await asyncio.shield(cleanup)
        except asyncio.CancelledError:
            cancelled = True
    cleanup.result()
    if cancelled:
        raise asyncio.CancelledError()


class VideoWorker:
    def __init__(self, settings: Settings, socket_path: str = "/run/opikvm/video.sock") -> None:
        self.settings = settings
        self.socket_path = Path(socket_path)
        self.clients: set[asyncio.StreamWriter] = set()
        self._clients_changed = None
        self._handlers: set[asyncio.Task] = set()
        self._stopping = False

    def _demand_event(self) -> asyncio.Event:
        # Construct inside the running loop (Python 3.9 Event is loop-bound).
        if self._clients_changed is None:
            self._clients_changed = asyncio.Event()
        return self._clients_changed

    async def client_connected(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        # An accept callback can be scheduled before close() but delivered after
        # shutdown. Reject it without registering demand or a shutdown handler.
        if self._stopping:
            writer.close()
            if writer.transport is not None:
                writer.transport.abort()
            try:
                await writer.wait_closed()
            except (OSError, ConnectionError):
                pass
            return
        handler = asyncio.current_task()
        if handler is not None:
            self._handlers.add(handler)
        self.clients.add(writer)
        self._demand_event().set()
        try:
            # wait_closed alone never initiates a close when the reader sees EOF.
            # Viewers only receive frames; any incoming byte also ends a session.
            await reader.read(1)
        finally:
            self._close_client(writer)
            try:
                await writer.wait_closed()
            except (OSError, ConnectionError):
                pass
            finally:
                self._handlers.discard(handler)

    def _close_client(self, writer: asyncio.StreamWriter) -> None:
        self.clients.discard(writer)
        self._demand_event().set()
        writer.close()
        if writer.transport is not None:
            writer.transport.abort()

    async def broadcast(self, frame: bytes) -> None:
        packet = struct.pack("!I", len(frame)) + frame
        dead: list[asyncio.StreamWriter] = []
        for writer in tuple(self.clients):
            transport = writer.transport
            # Length-prefixed JPEG packets cannot be replaced after a partial
            # write. Never append another frame behind an undelivered packet:
            # abort this consumer instead of building stale application history.
            # Kernel/proxy/browser queues remain separate acceptance boundaries.
            if transport is not None and transport.get_write_buffer_size() > 0:
                dead.append(writer)
                continue
            try:
                writer.write(packet)
            except (OSError, ConnectionError):
                dead.append(writer)
        for writer in dead:
            self._close_client(writer)

    async def capture_once(self) -> None:
        device = resolve_video_device(self.settings.video_device)
        if not device:
            await asyncio.sleep(2)
            return
        creation = asyncio.create_task(asyncio.create_subprocess_exec(
            *ffmpeg_command(self.settings, device),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        ))
        process = None
        try:
            process = await asyncio.shield(creation)
            assert process.stdout is not None
            parser = FrameParser()
            while chunk := await process.stdout.read(65536):
                frames = parser.feed(chunk)
                if frames:
                    # Only independent JPEG frames may be skipped this way.
                    # Keep parser partial bytes for the next read, but prefer
                    # the newest complete frame already available in this read.
                    await self.broadcast(frames[-1])
        finally:
            async def cleanup() -> None:
                # The spawn may own a child before it returns its Process handle.
                owned = process if process is not None else await creation
                try:
                    os.killpg(owned.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(owned.wait(), timeout=.5)
                except asyncio.TimeoutError:
                    pass
                finally:
                    # The leader exiting does not imply its descendants exited.
                    try:
                        os.killpg(owned.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    await owned.wait()
            await _finish_cleanup(cleanup())

    async def run(self) -> None:
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        # Keep the lock inode stable across restarts; unlinking it allows two owners.
        lock_fd = os.open(str(self.socket_path) + '.lock',
                          os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            await self._serve()
        finally:
            os.close(lock_fd)

    async def _serve(self) -> None:
        try:
            previous = self.socket_path.lstat()
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISSOCK(previous.st_mode) or previous.st_uid != os.getuid():
                raise RuntimeError('Unexpected video socket path')
            # Observe kernel ownership without connecting to a possibly live feed.
            # A cooperative flock alone cannot protect an older/unrelated server.
            # On the supported Linux runtime a closed stale socket has no entry.
            try:
                with open('/proc/net/unix', 'rb') as table:
                    sockets = table.read(1024 * 1024 + 1)
            except OSError as error:
                raise RuntimeError('Cannot establish video socket ownership') from error
            if len(sockets) > 1024 * 1024:
                raise RuntimeError('Cannot establish video socket ownership')
            paths = {str(self.socket_path), str(self.socket_path.absolute())}
            for entry in os.fsdecode(sockets).splitlines()[1:]:
                fields = entry.split(None, 7)
                if len(fields) == 8 and fields[7] in paths:
                    raise RuntimeError('Video socket is still owned by a live process')
            current = self.socket_path.lstat()
            if (current.st_dev, current.st_ino) != (previous.st_dev, previous.st_ino):
                raise RuntimeError('Video socket changed during ownership observation')
            self.socket_path.unlink()
        server = await asyncio.start_unix_server(self.client_connected, path=str(self.socket_path))
        bound = self.socket_path.lstat()
        os.chmod(self.socket_path, 0o660)
        async with server:
            capture = asyncio.create_task(self.capture_loop())
            try:
                await server.serve_forever()
            finally:
                self._stopping = True
                async def cleanup() -> None:
                    server.close()
                    await server.wait_closed()
                    capture.cancel()
                    await asyncio.gather(capture, return_exceptions=True)
                    for writer in tuple(self.clients):
                        self._close_client(writer)
                    handlers = tuple(self._handlers)
                    for handler in handlers:
                        handler.cancel()
                    await asyncio.gather(*handlers, return_exceptions=True)
                    try:
                        current = self.socket_path.lstat()
                        if (current.st_dev, current.st_ino) == (bound.st_dev, bound.st_ino):
                            self.socket_path.unlink()
                    except FileNotFoundError:
                        pass
                # run() retains the flock until every owned resource is gone.
                await _finish_cleanup(cleanup())

    async def capture_loop(self) -> None:
        changed = self._demand_event()
        while True:
            while not self.clients:
                changed.clear()
                await changed.wait()
            capture = asyncio.create_task(self._capture_retry_loop())
            try:
                while self.clients:
                    changed.clear()
                    demand = asyncio.create_task(changed.wait())
                    try:
                        done, _ = await asyncio.wait((capture, demand), return_when=asyncio.FIRST_COMPLETED)
                        if capture in done:
                            await capture
                    finally:
                        demand.cancel()
                        await asyncio.gather(demand, return_exceptions=True)
            finally:
                capture.cancel()
                await asyncio.gather(capture, return_exceptions=True)

    async def _capture_retry_loop(self) -> None:
        while True:
            try:
                await self.capture_once()
                await asyncio.sleep(1)
            except (OSError, RuntimeError):
                await asyncio.sleep(2)


def main() -> None:
    settings = Settings()
    settings.validate()
    asyncio.run(VideoWorker(settings).run())


if __name__ == "__main__":
    main()
