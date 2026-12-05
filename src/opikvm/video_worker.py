from __future__ import annotations

import asyncio
import os
import struct
from pathlib import Path

from .config import Settings
from .hardware import resolve_video_device
from .video import FrameParser, ffmpeg_command


class VideoWorker:
    def __init__(self, settings: Settings, socket_path: str = "/run/opikvm/video.sock") -> None:
        self.settings = settings
        self.socket_path = Path(socket_path)
        self.clients: set[asyncio.StreamWriter] = set()

    async def client_connected(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.clients.add(writer)
        try:
            # wait_closed alone never initiates a close when the reader sees EOF.
            # Viewers only receive frames; any incoming byte also ends a session.
            await reader.read(1)
        finally:
            self.clients.discard(writer)
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, ConnectionError):
                pass

    async def broadcast(self, frame: bytes) -> None:
        packet = struct.pack("!I", len(frame)) + frame
        dead: list[asyncio.StreamWriter] = []
        for writer in tuple(self.clients):
            transport = writer.transport
            if transport is not None and transport.get_write_buffer_size() > 2 * 1024 * 1024:
                dead.append(writer)
                continue
            try:
                writer.write(packet)
            except (OSError, ConnectionError):
                dead.append(writer)
        for writer in dead:
            self.clients.discard(writer)
            writer.close()

    async def capture_once(self) -> None:
        device = resolve_video_device(self.settings.video_device)
        if not device:
            await asyncio.sleep(2)
            return
        process = await asyncio.create_subprocess_exec(
            *ffmpeg_command(self.settings, device),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        assert process.stdout is not None
        parser = FrameParser()
        try:
            while chunk := await process.stdout.read(65536):
                for frame in parser.feed(chunk):
                    await self.broadcast(frame)
        finally:
            if process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=2)
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()

    async def run(self) -> None:
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.socket_path.unlink()
        except FileNotFoundError:
            pass
        server = await asyncio.start_unix_server(self.client_connected, path=str(self.socket_path))
        os.chmod(self.socket_path, 0o660)
        async with server:
            capture = asyncio.create_task(self.capture_loop())
            try:
                await server.serve_forever()
            finally:
                capture.cancel()
                await asyncio.gather(capture, return_exceptions=True)

    async def capture_loop(self) -> None:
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
