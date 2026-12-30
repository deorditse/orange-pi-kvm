"""Onboarding lifecycle must not block other active control on USB/network I/O."""
import asyncio
import threading
import unittest
from unittest.mock import patch

import test_control_fsm as fixture
import test_input_responsiveness as input_fixture
from opikvm.api import onboarding, runtime


class InputLifecycleResponsivenessTests(unittest.IsolatedAsyncioTestCase):
    setUpClass = classmethod(fixture.ControllerFSMTests.setUpClass.__func__)
    asyncSetUp = fixture.ControllerFSMTests.asyncSetUp
    asyncTearDown = fixture.ControllerFSMTests.asyncTearDown
    new_token = fixture.ControllerFSMTests.new_token
    start = fixture.ControllerFSMTests.start
    accepted = fixture.ControllerFSMTests.accepted
    assert_closed = fixture.ControllerFSMTests.assert_closed
    request = input_fixture.InputResponsivenessTests.request
    _cookie_request = input_fixture.InputResponsivenessTests._cookie_request

    async def test_logout_usb_release_runs_off_loop(self):
        entered, proceed = threading.Event(), threading.Event()
        def release():
            entered.set()
            proceed.wait(.3)
        with patch.object(self.hid, 'release_all', side_effect=release):
            task = asyncio.create_task(onboarding.auth_logout(self.request('/api/auth/logout', 'POST')))
            try:
                await asyncio.sleep(.03)
                self.assertTrue(entered.is_set())
                self.assertFalse(task.done(), 'USB release blocked the application event loop')
            finally:
                proceed.set()
                await asyncio.gather(task, return_exceptions=True)
            self.assertEqual(task.result().status_code, 200)

    async def test_wifi_scan_runs_off_loop(self):
        entered, proceed = threading.Event(), threading.Event()
        def scan():
            entered.set()
            proceed.wait(.3)
            return []
        with patch.object(runtime.network, 'scan', side_effect=scan):
            task = asyncio.create_task(onboarding.scan_networks(self.request('/api/network/scan')))
            try:
                await asyncio.sleep(.03)
                self.assertTrue(entered.is_set())
                self.assertFalse(task.done(), 'Wi-Fi scan blocked the application event loop')
            finally:
                proceed.set()
                await asyncio.gather(task, return_exceptions=True)
            self.assertEqual(task.result().status_code, 200)
