"""Freshness at real worker IPC boundaries; no camera or media listeners."""
import asyncio
import socket
import struct
import sys
import unittest
from unittest.mock import patch

from opikvm.config import Settings
from opikvm.video import FrameParser
from opikvm.video_worker import VideoWorker


class VideoFreshnessTests(unittest.IsolatedAsyncioTestCase):
    async def test_complete_oversized_jpeg_is_discarded_before_egress(self):
        parser = FrameParser(max_buffer=16)
        fresh = b'\xff\xd8ok\xff\xd9'
        self.assertEqual(parser.feed(b'\xff\xd8' + b'x' * 17 + b'\xff\xd9' + fresh), [fresh])
        self.assertEqual(parser.buffer_size, 0)

    async def test_capture_batch_sends_only_latest_complete_independent_jpeg(self):
        worker = VideoWorker(Settings())
        outgoing, peer = socket.socketpair()
        peer.setblocking(False)
        _, writer = await asyncio.open_connection(sock=outgoing)
        worker.clients.add(writer)
        latest = b'\xff\xd8new\xff\xd9'
        command = [sys.executable, '-c',
                   "import os; os.write(1, b'\\xff\\xd8old\\xff\\xd9\\xff\\xd8new\\xff\\xd9')"]
        try:
            # Substitute only hardware discovery/argv, not the parser, pipe,
            # subprocess lifetime, framing, broadcaster or Unix socket.
            with patch('opikvm.video_worker.resolve_video_device', return_value='/fixture-only'), \
                 patch('opikvm.video_worker.ffmpeg_command', return_value=command):
                await asyncio.wait_for(worker.capture_once(), 3)
            packet = await asyncio.wait_for(
                asyncio.get_running_loop().sock_recv(peer, 1024), 1)
            self.assertEqual(packet, struct.pack('!I', len(latest)) + latest,
                             'A read batch must not replay old independently decodable JPEGs')
        finally:
            writer.close()
            writer.transport.abort()
            await writer.wait_closed()
            peer.close()

    async def test_pending_partial_packet_disconnects_only_slow_consumer(self):
        worker = VideoWorker(Settings())
        peers, writers = [], []
        try:
            for _ in range(2):
                outgoing, peer = socket.socketpair()
                outgoing.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
                peer.setblocking(False)
                peers.append(peer)
                _, writer = await asyncio.open_connection(sock=outgoing)
                writers.append(writer)
                worker.clients.add(writer)
            slow, healthy = writers
            # Seed a real partially sent packet, far below the old 2 MiB limit.
            slow.write(struct.pack('!I', 65536) + b'x' * 65536)
            pending = slow.transport.get_write_buffer_size()
            self.assertGreater(pending, 0, 'Fixture must reach real socket backpressure')
            self.assertLess(pending, 2 * 1024 * 1024)
            await worker.broadcast(b'fresh')
            self.assertNotIn(slow, worker.clients,
                             'A partially queued packet cannot be replaced safely; close rather than append history')
            self.assertTrue(slow.is_closing())
            self.assertIn(healthy, worker.clients)
            packet = await asyncio.wait_for(
                asyncio.get_running_loop().sock_recv(peers[1], 1024), 1)
            self.assertEqual(packet, struct.pack('!I', 5) + b'fresh')
            self.assertEqual(slow.transport.get_write_buffer_size(), 0)
        finally:
            for writer in writers:
                writer.close()
                writer.transport.abort()
            await asyncio.gather(*(w.wait_closed() for w in writers), return_exceptions=True)
            for peer in peers:
                peer.close()
