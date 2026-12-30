"""Independent read-only media acceptance probes; sockets only, no UVC."""
import asyncio
import socket
import struct
import unittest
from unittest.mock import patch

from opikvm.config import Settings
from opikvm.video import FrameParser, VideoStreamer
from opikvm.video_worker import VideoWorker
from opikvm.media_adaptation import ProfileController

SECOND = 10**9
GOOD = dict(available_bitrate_bps=4000000, loss_ppm=0, rtt_ms=50,
            jitter_buffer_ms=20, pending_bytes=0)


class ParserBoundaryTests(unittest.TestCase):
    def test_exact_limit_and_oversize_all_two_part_splits(self):
        exact = b'\xff\xd8' + b'a' * 12 + b'\xff\xd9'
        large = b'\xff\xd8' + b'b' * 13 + b'\xff\xd9'
        fresh = b'\xff\xd8fresh\xff\xd9'
        for frame, expected in ((exact, [exact, fresh]), (large, [fresh])):
            stream = frame + fresh
            for cut in range(len(stream) + 1):
                with self.subTest(length=len(frame), cut=cut):
                    parser = FrameParser(max_buffer=16)
                    result = parser.feed(stream[:cut]) + parser.feed(stream[cut:])
                    self.assertEqual(result, expected)
                    self.assertLessEqual(parser.buffer_size, 16)

    def test_bytewise_noise_oversize_then_fresh_and_partial_tail(self):
        parser = FrameParser(max_buffer=16)
        fresh = b'\xff\xd8fresh\xff\xd9'
        stream = b'noise' * 20 + b'\xff\xd8' + b'x' * 60 + b'\xff\xd9' + fresh + b'\xff'
        frames = []
        for value in stream:
            frames += parser.feed(bytes([value]))
            self.assertLessEqual(parser.buffer_size, 16)
        self.assertEqual(frames, [fresh])
        self.assertEqual(parser.feed(b'\xd8next\xff\xd9'), [b'\xff\xd8next\xff\xd9'])

    def test_batch_keeps_latest_complete_and_unfinished_next(self):
        parser = FrameParser(max_buffer=32)
        old, fresh = b'\xff\xd8old\xff\xd9', b'\xff\xd8fresh\xff\xd9'
        frames = parser.feed(old + fresh + b'\xff\xd8next')
        self.assertEqual(frames, [old, fresh])
        self.assertEqual(frames[-1], fresh)
        self.assertEqual(parser.feed(b'\xff\xd9'), [b'\xff\xd8next\xff\xd9'])


class ControllerBoundaryTests(unittest.TestCase):
    def test_exact_upgrade_threshold_and_single_nanosecond_boundary(self):
        now = [0]
        controller = ProfileController(clock_ns=lambda: now[0])
        for second in range(20):
            now[0] = second * SECOND
            self.assertEqual(controller.observe(**dict(GOOD, available_bitrate_bps=1500000)), '480p15')
        now[0] = 20 * SECOND - 1
        self.assertEqual(controller.observe(**dict(GOOD, available_bitrate_bps=1500000)), '480p15')
        now[0] += 1
        self.assertEqual(controller.observe(**dict(GOOD, available_bitrate_bps=1500000)), '720p15')
        now[0] = 25 * SECOND - 1
        self.assertEqual(controller.observe(**dict(GOOD, pending_bytes=1)), '720p15')
        now[0] += 1
        self.assertEqual(controller.observe(**dict(GOOD, pending_bytes=1)), '480p15')

    def test_sample_gap_exactly_two_seconds_vs_one_ns_late(self):
        for excess, expected in ((0, '720p15'), (1, '480p15')):
            now = [0]
            controller = ProfileController(clock_ns=lambda: now[0])
            for second in range(0, 20, 2):
                now[0] = second * SECOND
                controller.observe(**GOOD)
            now[0] = 20 * SECOND + excess
            self.assertEqual(controller.observe(**GOOD), expected)

    def test_neutral_and_congested_threshold_neighbors(self):
        pairs = [('loss_ppm', 29999, 30000), ('rtt_ms', 399, 400),
                 ('jitter_buffer_ms', 199, 200),
                 ('available_bitrate_bps', 1200000, 1199999),
                 ('pending_bytes', 0, 1)]
        for field, neutral, congested in pairs:
            for value, expected in ((neutral, '720p15'), (congested, '480p15')):
                with self.subTest(field=field, value=value):
                    now = [0]
                    controller = ProfileController(clock_ns=lambda: now[0])
                    for second in range(21):
                        now[0] = second * SECOND
                        controller.observe(**GOOD)
                    now[0] = 25 * SECOND
                    self.assertEqual(controller.observe(**dict(GOOD, **{field: value})), expected)

    def test_reconnect_has_no_shared_upgrade_credit_or_mutable_profiles(self):
        from opikvm.media_policy import PROFILES
        now = [0]
        first = ProfileController(clock_ns=lambda: now[0])
        for second in range(41):
            now[0] = second * SECOND
            first.observe(**GOOD)
        self.assertEqual(first.profile, '720p20')
        second = ProfileController(clock_ns=lambda: now[0])
        self.assertEqual(second.profile, '480p15')
        self.assertEqual(second.observe(**GOOD), '480p15')
        with self.assertRaises(TypeError):
            PROFILES['480p15'] = PROFILES['720p20']


class SocketBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def connected_pair(self):
        a, b = socket.socketpair()
        first = await asyncio.open_connection(sock=a)
        second = await asyncio.open_connection(sock=b)
        return first, second

    async def close_writers(self, *writers):
        for writer in writers:
            writer.close()
            writer.transport.abort()
        await asyncio.wait_for(asyncio.gather(*(w.wait_closed() for w in writers), return_exceptions=True), 1)

    async def test_real_stream_fragmentation_and_coalesced_packets(self):
        (reader, writer), (_, producer) = await self.connected_pair()
        generator = VideoStreamer(Settings()).frames()
        task = None
        try:
            with patch('opikvm.video.asyncio.open_unix_connection', return_value=(reader, writer)):
                task = asyncio.create_task(anext(generator))
                frame = b'\xff\xd8one\xff\xd9'
                packet = struct.pack('!I', len(frame)) + frame
                for byte in packet[:-1]:
                    producer.write(bytes([byte]))
                    await producer.drain()
                    await asyncio.sleep(0)
                    self.assertFalse(task.done(), 'No partially framed JPEG may be yielded')
                producer.write(packet[-1:] + struct.pack('!I', len(frame)) + frame)
                await producer.drain()
                expected = b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + frame + b'\r\n'
                self.assertEqual(await asyncio.wait_for(task, 1), expected)
                self.assertEqual(await asyncio.wait_for(anext(generator), 1), expected)
        finally:
            if task is not None and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            await generator.aclose()
            await self.close_writers(writer, producer)

    async def test_invalid_length_and_truncated_stream_never_yield(self):
        cases = [struct.pack('!I', n) for n in (0, 1, 3, 16777217, 2**32-1)]
        packet = struct.pack('!I', 8) + b'abcdefgh'
        cases += [packet[:cut] for cut in (0, 1, 3, 4, 5, 11)]
        for data in cases:
            with self.subTest(data=data.hex()):
                (reader, writer), (_, producer) = await self.connected_pair()
                generator = VideoStreamer(Settings()).frames()
                task = None
                try:
                    with patch('opikvm.video.asyncio.open_unix_connection', return_value=(reader, writer)):
                        task = asyncio.create_task(anext(generator))
                        producer.write(data)
                        await producer.drain()
                        producer.write_eof()
                        for _ in range(30):
                            if writer.is_closing():
                                break
                            await asyncio.sleep(.001)
                        self.assertTrue(writer.is_closing(), 'Bad framing must close its IPC connection')
                        self.assertFalse(task.done(), 'Bad or truncated framing must not yield bytes')
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
                finally:
                    if task is not None and not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
                    await generator.aclose()
                    await self.close_writers(writer, producer)

    async def test_backpressure_disconnect_has_eof_and_no_healthy_viewer_damage(self):
        worker = VideoWorker(Settings())
        pairs = []
        try:
            for _ in range(3):
                a, b = socket.socketpair()
                a.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
                source = await asyncio.open_connection(sock=a)
                sink = await asyncio.open_connection(sock=b)
                pairs.append((source, sink))
                worker.clients.add(source[1])
            slow = pairs[0][0][1]
            prior = struct.pack('!I', 131072) + b'x' * 131072
            slow.write(prior)
            self.assertGreater(slow.transport.get_write_buffer_size(), 0)
            for sequence in range(12):
                frame = b'\xff\xd8new' + bytes([sequence]) + b'\xff\xd9'
                await worker.broadcast(frame)
                packet = struct.pack('!I', len(frame)) + frame
                for _, (peer_reader, _) in pairs[1:]:
                    self.assertEqual(await asyncio.wait_for(peer_reader.readexactly(len(packet)), 1), packet)
                self.assertEqual(worker.clients, {pair[0][1] for pair in pairs[1:]})
            received = await asyncio.wait_for(pairs[0][1][0].read(), 1)
            self.assertEqual(received, prior[:len(received)])
            self.assertLess(len(received), len(prior))
            self.assertEqual(slow.transport.get_write_buffer_size(), 0)
            self.assertTrue(slow.is_closing())
        finally:
            await self.close_writers(*(w for pair in pairs for _, w in pair))
            worker.clients.clear()

    async def test_one_pending_byte_also_disconnects_only_affected_writer(self):
        worker = VideoWorker(Settings())
        a, b = socket.socketpair()
        writer = None
        try:
            a.setblocking(False)
            a.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
            for _ in range(1000):
                try:
                    a.send(b'x' * 4096)
                except BlockingIOError:
                    break
            else:
                self.fail('Disposable socket did not reach backpressure')
            _, writer = await asyncio.open_connection(sock=a)
            writer.write(b'x')
            self.assertEqual(writer.transport.get_write_buffer_size(), 1)
            worker.clients.add(writer)
            await worker.broadcast(b'\xff\xd8fresh\xff\xd9')
            self.assertNotIn(writer, worker.clients)
            self.assertTrue(writer.is_closing())
        finally:
            if writer is not None:
                await self.close_writers(writer)
            else:
                a.close()
            b.close()

    async def test_no_lingering_probe_tasks(self):
        current = asyncio.current_task()
        self.assertEqual([t for t in asyncio.all_tasks() if t is not current and not t.done()], [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
