from __future__ import annotations

import asyncio
import struct
from collections.abc import AsyncIterator

from .config import Settings


class FrameParser:
    def __init__(self, max_buffer: int = 8 * 1024 * 1024) -> None:
        self.max_buffer = max_buffer
        self._buffer = bytearray()

    @property
    def buffer_size(self) -> int:
        return len(self._buffer)

    def feed(self, chunk: bytes) -> list[bytes]:
        self._buffer.extend(chunk)
        frames: list[bytes] = []
        while True:
            start = self._buffer.find(b"\xff\xd8")
            end = self._buffer.find(b"\xff\xd9", start + 2) if start >= 0 else -1
            if start < 0 or end < 0:
                if len(self._buffer) > self.max_buffer:
                    if start >= 0:
                        del self._buffer[:start]
                        if len(self._buffer) > self.max_buffer:
                            del self._buffer[:-self.max_buffer]
                    else:
                        del self._buffer[:-2]
                break
            if end + 2 - start <= self.max_buffer:
                frames.append(bytes(self._buffer[start : end + 2]))
            del self._buffer[: end + 2]
        return frames


def ffmpeg_command(settings: Settings, device: str) -> list[str]:
    settings.validate()
    args = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "v4l2",
        "-input_format", settings.video_input_format, "-video_size", settings.video_size,
        "-framerate", str(settings.video_fps), "-i", device, "-an",
    ]
    if settings.video_copy and settings.video_input_format.lower() in {"mjpeg", "jpeg"}:
        args += ["-c:v", "copy"]
    else:
        args += ["-c:v", "mjpeg", "-q:v", str(settings.video_quality)]
    return args + ["-f", "mjpeg", "pipe:1"]


class VideoStreamer:
    """Authenticated web-side client for the dedicated video worker socket."""

    def __init__(self, settings: Settings, socket_path: str = "/run/opikvm/video.sock") -> None:
        self.settings = settings
        self.socket_path = socket_path

    async def frames(self) -> AsyncIterator[bytes]:
        while True:
            try:
                reader, writer = await asyncio.open_unix_connection(self.socket_path)
                try:
                    while True:
                        size = struct.unpack("!I", await reader.readexactly(4))[0]
                        if not 4 <= size <= 16 * 1024 * 1024:
                            raise RuntimeError("Invalid video frame size")
                        frame = await reader.readexactly(size)
                        yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
                finally:
                    writer.close()
                    await writer.wait_closed()
            except (OSError, asyncio.IncompleteReadError, RuntimeError):
                await asyncio.sleep(1)
