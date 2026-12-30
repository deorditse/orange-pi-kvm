"""Independent read-only review fixtures; no devices, network or root actions."""
import asyncio
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import test_control_fsm as fixture
import test_input_responsiveness as request_fixture
from fastapi import HTTPException
from opikvm.api import control, onboarding, runtime
from opikvm.hid_async import run_hid


class AdversarialReview(unittest.IsolatedAsyncioTestCase):
    setUpClass = classmethod(fixture.ControllerFSMTests.setUpClass.__func__)
    asyncSetUp = fixture.ControllerFSMTests.asyncSetUp
    asyncTearDown = fixture.ControllerFSMTests.asyncTearDown
    new_token = fixture.ControllerFSMTests.new_token
    start = fixture.ControllerFSMTests.start
    accepted = fixture.ControllerFSMTests.accepted
    assert_closed = fixture.ControllerFSMTests.assert_closed
    request = request_fixture.InputResponsivenessTests.request
    _cookie_request = request_fixture.InputResponsivenessTests._cookie_request

    async def test_real_heartbeat_interval_preserves_idle_held_key_then_expires(self):
        self.assertEqual(control.INPUT_IDLE_TIMEOUT, 10.0)
        socket = await self.accepted()
        await socket.event({'type':'key', 'code':'KeyA', 'down':True})
        writes = self.hid.keyboard.writer.write.call_count
        for _ in range(6):
            await asyncio.sleep(2)
            self.assertEqual(await socket.event({'type':'ping'}), {'ok':True})
            self.assertFalse(socket.task.done())
            self.assertNotEqual(self.hid.keyboard.report(), bytes(8))
            self.assertEqual(self.hid.keyboard.writer.write.call_count, writes)
        await asyncio.sleep(10.1)
        await self.assert_closed(socket, 4408)
        self.assertEqual(self.hid.keyboard.report(), bytes(8))

    async def test_cleanup_survives_twenty_cancellations_until_thread_finishes(self):
        entered, proceed = threading.Event(), threading.Event()
        calls = []
        def cleanup():
            entered.set()
            if not proceed.wait(3):
                raise AssertionError('fixture cleanup deadline')
            calls.append('released')
        task = asyncio.create_task(run_hid(cleanup, _cleanup=True))
        try:
            for _ in range(1000):
                if entered.is_set(): break
                await asyncio.sleep(.001)
            self.assertTrue(entered.is_set())
            for _ in range(20):
                task.cancel()
                await asyncio.sleep(.001)
                self.assertFalse(task.done())
            self.assertEqual(calls, [])
        finally:
            proceed.set()
            result = await asyncio.gather(task, return_exceptions=True)
        self.assertIsInstance(result[0], asyncio.CancelledError)
        self.assertEqual(calls, ['released'])

    async def test_cancelled_logout_still_drains_neutral_release(self):
        socket = await self.accepted()
        await socket.event({'type':'key','code':'KeyA','down':True})
        entered, proceed = threading.Event(), threading.Event()
        original = self.hid.release_all
        def release():
            entered.set()
            if not proceed.wait(3): raise AssertionError('fixture deadline')
            original()
        with patch.object(self.hid, 'release_all', side_effect=release):
            task = asyncio.create_task(onboarding.auth_logout(self.request('/api/auth/logout','POST')))
            try:
                for _ in range(1000):
                    if entered.is_set(): break
                    await asyncio.sleep(.001)
                self.assertTrue(entered.is_set())
                for _ in range(5):
                    task.cancel()
                    await asyncio.sleep(.001)
                    self.assertFalse(task.done())
            finally:
                proceed.set()
                await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(self.hid.keyboard.report(), bytes(8))
        await socket.text(json.dumps({'type':'ping'}))
        await self.assert_closed(socket,4403)

    async def test_scan_revoked_during_observation_returns_no_network_data(self):
        def scan():
            self.sessions.revoke(self.token)
            return [{'ssid':'fixture-private'}]
        with patch.object(runtime.network,'scan',side_effect=scan):
            with self.assertRaises(HTTPException):
                await onboarding.scan_networks(self.request('/api/network/scan'))

    async def test_revoked_queued_operational_actions_do_not_execute(self):
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
        cases = (
            ('apply_video',control.update_video,control.VideoSettingsRequest(size='640x480',fps=15,quality=50),'/api/video/settings'),
            ('restart',control.restart_service,control.RestartRequest(service='opikvm-video',confirm=True),'/api/system/restart'),
            ('reboot',control.reboot,control.RebootRequest(confirm=True),'/api/system/reboot'),
        )
        for name, endpoint, payload, path in cases:
            with self.subTest(helper=name):
                self.token = self.new_token()
                request = self.request(path,'POST')
                entered, proceed = threading.Event(), threading.Event()
                def occupy():
                    entered.set()
                    if not proceed.wait(3): raise AssertionError('fixture saturation deadline')
                blocker = asyncio.create_task(asyncio.to_thread(occupy))
                task = None
                with patch.object(runtime.helper,name,return_value=None) as helper:
                    try:
                        for _ in range(1000):
                            if entered.is_set(): break
                            await asyncio.sleep(.001)
                        self.assertTrue(entered.is_set())
                        task = asyncio.create_task(endpoint(payload,request))
                        await asyncio.sleep(.02)
                        self.assertFalse(task.done())
                        helper.assert_not_called()
                        self.sessions.revoke(self.token)
                    finally:
                        proceed.set()
                        await blocker
                    with self.assertRaises(HTTPException):
                        await task
                    helper.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)
