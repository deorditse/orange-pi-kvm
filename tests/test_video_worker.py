import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from opikvm.config import Settings
from opikvm.video_worker import VideoWorker


class VideoWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_unplugged_or_exited_capture_is_rate_limited(self):
        worker = VideoWorker(Settings())
        delays = []
        async def exited():
            pass
        async def stop_after_delay(delay):
            delays.append(delay)
            raise asyncio.CancelledError()
        worker.capture_once = exited
        # A bounded second call cancels the old tight loop too.
        calls = 0
        async def bounded_exited():
            nonlocal calls
            calls += 1
            if calls == 2:
                raise asyncio.CancelledError()
        worker.capture_once = bounded_exited
        with patch('opikvm.video_worker.asyncio.sleep', side_effect=stop_after_delay):
            with self.assertRaises(asyncio.CancelledError):
                await worker.capture_loop()
        self.assertTrue(delays, 'ffmpeg EOF immediately respawns without backoff')

    async def test_disconnected_viewer_is_removed(self):
        worker = VideoWorker(Settings())
        async def on_connect(reader, writer):
            await worker.client_connected(reader, writer)
        # Relative Unix paths avoid macOS sockaddr_un limits with long TMPDIR.
        with tempfile.TemporaryDirectory() as directory:
            old = os.getcwd()
            os.chdir(directory)
            server = None
            writer = None
            try:
                server = await asyncio.start_unix_server(on_connect, path='video.sock')
                reader, writer = await asyncio.open_unix_connection('video.sock')
                for _ in range(10):
                    if worker.clients:
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(len(worker.clients), 1)
                writer.close()
                await writer.wait_closed()
                for _ in range(20):
                    if not worker.clients:
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(len(worker.clients), 0, 'disconnected browser leaks a worker client')
            finally:
                if writer:
                    writer.close()
                if server:
                    server.close()
                    await server.wait_closed()
                for client in tuple(worker.clients):
                    client.close()
                await asyncio.sleep(.01)
                os.chdir(old)


if __name__ == '__main__':
    unittest.main()
