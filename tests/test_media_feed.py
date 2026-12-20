import asyncio
import unittest
from dataclasses import FrozenInstanceError


class MediaFeedTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancelled_receivers_do_not_steal_a_later_frame(self):
        from opikvm.media_feed import LatestFrameMailbox, MailboxClosed
        box = LatestFrameMailbox(max_bytes=8, max_age_ns=100, clock_ns=lambda: 1000)
        first = box.begin_epoch()
        for _ in range(20):
            waiter = asyncio.create_task(box.receive(first))
            await asyncio.sleep(0)
            waiter.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await waiter
        old = asyncio.create_task(box.receive(first))
        await asyncio.sleep(0)
        second = box.begin_epoch()
        try:
            with self.assertRaises(MailboxClosed):
                await asyncio.wait_for(old, .5)
            self.assertTrue(box.publish(second, 1, b'fresh'))
            self.assertEqual((await asyncio.wait_for(box.receive(second), .5)).data, b'fresh')
            self.assertEqual(box.pending_bytes, 0)
        finally:
            old.cancel()
            await asyncio.gather(old, return_exceptions=True)

    async def test_constructor_rejects_unbounded_or_ambiguous_capacity(self):
        from opikvm.media_feed import LatestFrameMailbox
        for field in ('max_bytes', 'max_age_ns'):
            limit = 16*1024*1024 if field == 'max_bytes' else 1_000_000_000
            for value in (True, False, None, [], {}, '8', 8.0, -1, 0, limit+1, 2**64):
                args = dict(max_bytes=8, max_age_ns=100)
                args[field] = value
                with self.subTest(field=field, value=repr(value)), self.assertRaises(ValueError):
                    LatestFrameMailbox(**args)
        for value in (None, True, 123, [], {}):
            with self.subTest(clock=repr(value)), self.assertRaises(ValueError):
                LatestFrameMailbox(max_bytes=8, max_age_ns=100, clock_ns=value)

    async def test_malformed_epoch_cannot_close_or_consume_the_live_epoch(self):
        from opikvm.media_feed import LatestFrameMailbox, MailboxClosed
        box = LatestFrameMailbox(max_bytes=8, max_age_ns=100, clock_ns=lambda: 1000)
        epoch = box.begin_epoch()
        self.assertTrue(box.publish(epoch, 1, b'good'))
        for value in (True, False, 1.0, '1', None, [], {}, -1, 0, 2**64):
            with self.subTest(value=repr(value)):
                self.assertFalse(box.close(value))
                with self.assertRaises(MailboxClosed):
                    await asyncio.wait_for(box.receive(value), .5)
                self.assertEqual(box.pending_bytes, 4)
        self.assertEqual((await box.receive(epoch)).data, b'good')

    async def test_malformed_publish_cannot_replace_the_pending_frame(self):
        from opikvm.media_feed import LatestFrameMailbox
        box = LatestFrameMailbox(max_bytes=8, max_age_ns=100, clock_ns=lambda: 1000)
        epoch = box.begin_epoch()
        self.assertTrue(box.publish(epoch, 1, b'good'))
        invalid = []
        for field in ('epoch', 'sequence'):
            for value in (True, False, None, [], {}, '1', 1.0, -1, 2**64):
                invalid.append((field, value))
        for value in (True, [], {}, None, bytearray(b'bad'), memoryview(b'bad'), 'bad'):
            invalid.append(('data', value))
        for value in (True, False, [], {}, '1000', 1000.0, -1, 2**64):
            invalid.append(('captured_ns', value))
        for field, value in invalid:
            args = dict(epoch=epoch, sequence=2, data=b'bad', captured_ns=1000)
            args[field] = value
            with self.subTest(field=field, value=repr(value)[:50]):
                self.assertFalse(box.publish(**args))
                self.assertEqual(box.pending_bytes, 4)
        self.assertEqual((await box.receive(epoch)).data, b'good')
        self.assertTrue(box.publish(epoch, 2, b'fresh'))

    async def test_close_and_epoch_rotation_wake_waiters_and_discard_history(self):
        from opikvm.media_feed import LatestFrameMailbox, MailboxClosed
        box = LatestFrameMailbox(max_bytes=8, max_age_ns=100, clock_ns=lambda: 1000)
        first = box.begin_epoch()
        waiter = asyncio.create_task(box.receive(first))
        try:
            await asyncio.sleep(0)
            self.assertTrue(box.close(first))
            with self.assertRaises(MailboxClosed):
                await asyncio.wait_for(waiter, .5)
            self.assertFalse(box.close(first))
            self.assertFalse(box.publish(first, 9, b'old'))
            second = box.begin_epoch()
            self.assertGreater(second, first)
            self.assertFalse(box.close(first))
            self.assertFalse(box.publish(first, 999, b'old'))
            self.assertTrue(box.publish(second, 1, b'fresh'))
            with self.assertRaises(MailboxClosed):
                await asyncio.wait_for(box.receive(first), .5)
            self.assertEqual((await asyncio.wait_for(box.receive(second), .5)).data, b'fresh')
            self.assertTrue(box.publish(second, 2, b'pending'))
            third = box.begin_epoch()
            self.assertEqual(box.pending_bytes, 0)
            with self.assertRaises(MailboxClosed):
                await asyncio.wait_for(box.receive(second), .5)
            self.assertTrue(box.publish(third, 1, b'new'))
            self.assertTrue(box.close(third))
            self.assertEqual(box.pending_bytes, 0)
            with self.assertRaises(MailboxClosed):
                await asyncio.wait_for(box.receive(third), .5)
        finally:
            waiter.cancel()
            await asyncio.gather(waiter, return_exceptions=True)

    async def test_byte_age_and_sequence_caps_prevent_backlog_or_replay(self):
        from opikvm.media_feed import LatestFrameMailbox
        now = [1000]
        box = LatestFrameMailbox(max_bytes=4, max_age_ns=100, clock_ns=lambda: now[0])
        epoch = box.begin_epoch()
        self.assertTrue(box.publish(epoch, 1, b'1234', captured_ns=900))
        self.assertFalse(box.publish(epoch, 1, b'dupe'))
        self.assertFalse(box.publish(epoch, 0, b'old'))
        self.assertEqual((await asyncio.wait_for(box.receive(epoch), .5)).data, b'1234')
        self.assertFalse(box.publish(epoch, 2, b'large'))
        self.assertEqual(box.pending_bytes, 0)
        self.assertFalse(box.publish(epoch, 3, b'old', captured_ns=899))
        self.assertFalse(box.publish(epoch, 4, b'new', captured_ns=1001))
        self.assertFalse(box.publish(epoch, 3, b'redo'))
        self.assertTrue(box.publish(epoch, 5, b'yes'))
        now[0] = 1101
        self.assertEqual(box.pending_bytes, 0)
        waiter = asyncio.create_task(box.receive(epoch))
        try:
            await asyncio.sleep(.01)
            self.assertFalse(waiter.done(), 'expired frame must not be delivered')
            self.assertTrue(box.publish(epoch, 6, b'live'))
            self.assertEqual((await asyncio.wait_for(waiter, .5)).sequence, 6)
        finally:
            waiter.cancel()
            await asyncio.gather(waiter, return_exceptions=True)

    async def test_slow_consumer_retains_only_latest_frame(self):
        from opikvm.media_feed import LatestFrameMailbox
        box = LatestFrameMailbox(max_bytes=8, max_age_ns=100, clock_ns=lambda: 1000)
        epoch = box.begin_epoch()
        for seq in range(1, 1001):
            self.assertTrue(box.publish(epoch, seq, b'new'))
            self.assertEqual(box.pending_bytes, 3)
        frame = await asyncio.wait_for(box.receive(epoch), .5)
        self.assertEqual((frame.epoch, frame.sequence, frame.data, frame.captured_ns),
                         (epoch, 1000, b'new', 1000))
        self.assertEqual(box.pending_bytes, 0)
        with self.assertRaises(FrozenInstanceError):
            frame.sequence = 4
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(box.receive(epoch), .01)
