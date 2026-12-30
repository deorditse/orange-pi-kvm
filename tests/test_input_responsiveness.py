"""Concurrent backend input checks with real admission and disposable HID writers."""
import asyncio
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest.mock import patch

import test_control_fsm as fixture
from starlette.requests import Request
from fastapi import HTTPException
from opikvm.api import access, control, runtime
from opikvm.sessions import COOKIE_NAME


class InputResponsivenessTests(unittest.IsolatedAsyncioTestCase):
    setUpClass = classmethod(fixture.ControllerFSMTests.setUpClass.__func__)
    asyncSetUp = fixture.ControllerFSMTests.asyncSetUp
    asyncTearDown = fixture.ControllerFSMTests.asyncTearDown
    new_token = fixture.ControllerFSMTests.new_token
    start = fixture.ControllerFSMTests.start
    accepted = fixture.ControllerFSMTests.accepted
    assert_closed = fixture.ControllerFSMTests.assert_closed

    def request(self, path='/api/settings', method='GET'):
        return Request({'type': 'http', 'scheme': 'https', 'path': path, 'method': method,
                        'query_string': b'', 'client': ('192.0.2.20', 12345), 'server': ('testserver', 443),
                        'headers': [(b'host', b'testserver'), (b'origin', b'https://testserver'),
                                    (b'cookie', (COOKIE_NAME + '=' + self.token).encode()),
                                    (b'x-csrf-token', access._cookie_session(self._cookie_request()).csrf_token.encode())]})

    def _cookie_request(self):
        return Request({'type': 'http', 'scheme': 'https', 'method': 'GET', 'path': '/',
                        'client': ('192.0.2.20', 12345), 'headers': [(b'host', b'testserver'), (b'cookie', (COOKIE_NAME + '=' + self.token).encode())]})

    async def test_slow_contender_rejection_cannot_delay_owner_release(self):
        owner = await self.accepted()
        self.assertEqual(await owner.event({'type': 'key', 'code': 'KeyA', 'down': True}), {'ok': True})
        contender = self.start(token=self.new_token())
        original_send = contender.socket._send
        entered, proceed = asyncio.Event(), asyncio.Event()
        async def send(message):
            if message['type'] == 'websocket.close':
                entered.set()
                await proceed.wait()
            await original_send(message)
        contender.socket._send = send
        departing = None
        try:
            await asyncio.wait_for(entered.wait(), 1)
            departing = asyncio.create_task(owner.disconnect())
            await asyncio.sleep(0.03)
            self.assertTrue(owner.task.done(), 'contender network close held lifecycle lock')
            self.assertEqual(self.hid.keyboard.report(), bytes(8))
        finally:
            proceed.set()
            await asyncio.gather(contender.task, *([departing] if departing else []), return_exceptions=True)

    async def test_hostname_result_rechecks_cookie_after_helper(self):
        def provision(*args):
            self.sessions.revoke(self.token)
            return {'ok': True}
        with patch.object(self.store, 'authenticate', return_value=True), \
                patch.object(runtime.helper, 'provision', side_effect=provision):
            with self.assertRaises(HTTPException):
                await control.panel_settings(control.PanelSettingsRequest(current_password='fixture', hostname='fixture-kvm'),
                                             self.request('/api/settings', 'POST'))

    async def test_panel_rotation_release_does_not_block_event_loop(self):
        done = threading.Event()
        def release():
            threading.Event().wait(0.2)
            done.set()
        with patch.object(self.store, 'prepare_onboarding', return_value=self.initial_state), \
                patch.object(self.store, 'authenticate', return_value=True), \
                patch.object(runtime.helper, 'provision', return_value={'ok': True}), \
                patch.object(self.hid, 'release_all', side_effect=release):
            task = asyncio.create_task(control.panel_settings(
                control.PanelSettingsRequest(current_password='fixture', username='new-user', password='new-fixture-password'),
                self.request('/api/settings', 'POST')))
            try:
                await asyncio.sleep(0.03)
                self.assertFalse(done.is_set(), 'rotation release blocked event loop')
            finally:
                await task

    async def test_input_verified_gate_is_rechecked_after_admission(self):
        socket = await self.accepted()
        runtime.verified_generation = None
        await socket.text(json.dumps({'type': 'key', 'code': 'KeyA', 'down': True}))
        await self.assert_closed(socket, 4403)
        reports = [call.args[0] for call in self.hid.keyboard.writer.write.call_args_list]
        self.assertEqual(reports, [bytes(8)])

    async def test_revoked_input_waiting_for_worker_never_sends_stale_key(self):
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
        entered, proceed = threading.Event(), threading.Event()
        def occupy_worker():
            entered.set()
            if not proceed.wait(2):
                raise AssertionError('fixture worker deadline')
        blocker = asyncio.create_task(asyncio.to_thread(occupy_worker))
        socket = await self.accepted()
        try:
            for _ in range(100):
                if entered.is_set():
                    break
                await asyncio.sleep(0.001)
            self.assertTrue(entered.is_set())
            await socket.text(json.dumps({'type': 'key', 'code': 'KeyA', 'down': True}))
            await asyncio.sleep(0.02)
            self.sessions.revoke(self.token)
        finally:
            proceed.set()
            await blocker
        await self.assert_closed(socket, 4403)
        reports = [call.args[0] for call in self.hid.keyboard.writer.write.call_args_list]
        self.assertTrue(reports)
        self.assertTrue(all(report == bytes(8) for report in reports), reports)

    async def test_cancelled_input_waiting_for_worker_never_sends_stale_key(self):
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
        entered, proceed = threading.Event(), threading.Event()
        def occupy_worker():
            entered.set()
            if not proceed.wait(2):
                raise AssertionError('fixture worker deadline')
        blocker = asyncio.create_task(asyncio.to_thread(occupy_worker))
        socket = await self.accepted()
        try:
            for _ in range(100):
                if entered.is_set():
                    break
                await asyncio.sleep(0.001)
            self.assertTrue(entered.is_set())
            await socket.text(json.dumps({'type': 'key', 'code': 'KeyA', 'down': True}))
            await asyncio.sleep(0.02)
            socket.task.cancel()
            await asyncio.sleep(0.01)
        finally:
            proceed.set()
            await blocker
            await asyncio.gather(socket.task, return_exceptions=True)
        reports = [call.args[0] for call in self.hid.keyboard.writer.write.call_args_list]
        self.assertTrue(reports)
        self.assertTrue(all(report == bytes(8) for report in reports), reports)
        self.assertEqual(self.hid.keyboard.report(), bytes(8))

    async def test_setup_password_verification_does_not_delay_input(self):
        socket = await self.accepted()
        done = threading.Event()
        def authenticate(*args):
            threading.Event().wait(0.2)
            done.set()
            return True
        with patch.object(self.store, 'authenticate', side_effect=authenticate), \
                patch.object(self.store, 'prepare_onboarding', return_value=self.initial_state), \
                patch.object(runtime.helper, 'provision', return_value={'ok': True}):
            task = asyncio.create_task(control.complete_setup(
                control.SetupRequest(username='new-user', password='new-fixture-password', hostname='fixture-kvm', current_password='fixture'),
                self.request('/api/setup/complete', 'POST')))
            try:
                await asyncio.sleep(0.02)
                self.assertEqual(await socket.event({'type': 'release'}), {'ok': True})
                self.assertFalse(done.is_set(), 'setup password verification blocked input')
            finally:
                await task
        await socket.disconnect()

    async def test_revocation_during_password_preparation_cannot_start_provision(self):
        def prepare(*args):
            self.sessions.revoke(self.token)
            return self.initial_state
        with patch.object(self.store, 'prepare_onboarding', side_effect=prepare), \
                patch.object(self.store, 'authenticate', return_value=True), \
                patch.object(runtime.helper, 'provision', return_value={'ok': True}) as provision:
            with self.assertRaises(HTTPException):
                await control.panel_settings(control.PanelSettingsRequest(current_password='fixture', username='new-user', password='new-fixture-password'),
                                             self.request('/api/settings', 'POST'))
            provision.assert_not_called()

    async def test_password_preparation_does_not_delay_input(self):
        socket = await self.accepted()
        for endpoint, payload, path in (
                (control.panel_settings, control.PanelSettingsRequest(current_password='fixture', username='new-user', password='new-fixture-password'), '/api/settings'),
                (control.complete_setup, control.SetupRequest(username='new-user', password='new-fixture-password', hostname='fixture-kvm', current_password='fixture'), '/api/setup/complete')):
            with self.subTest(endpoint=endpoint.__name__):
                done = threading.Event()
                def prepare(*args):
                    threading.Event().wait(0.2)
                    done.set()
                    return self.initial_state
                # This test concerns expensive preparation, not credential verification.
                with patch.object(self.store, 'prepare_onboarding', side_effect=prepare), \
                        patch.object(self.store, 'authenticate', return_value=True), \
                        patch.object(runtime.helper, 'provision', return_value={'ok': True}), \
                        patch.object(runtime.sessions, 'revoke_all'):
                    task = asyncio.create_task(endpoint(payload, self.request(path, 'POST')))
                    try:
                        await asyncio.sleep(0.02)
                        self.assertEqual(await socket.event({'type': 'release'}), {'ok': True})
                        self.assertFalse(done.is_set(), 'password preparation blocked input')
                    finally:
                        await task
        await socket.disconnect()

    async def test_revoked_password_verification_cannot_start_provision(self):
        for endpoint, payload, path in (
                (control.panel_settings, control.PanelSettingsRequest(current_password='fixture', hostname='fixture-kvm'), '/api/settings'),
                (control.complete_setup, control.SetupRequest(username='new-user', password='new-fixture-password', hostname='fixture-kvm', current_password='fixture'), '/api/setup/complete')):
            with self.subTest(endpoint=endpoint.__name__):
                self.token = self.new_token()
                def authenticate(*args):
                    self.sessions.revoke(self.token)
                    return True
                with patch.object(self.store, 'authenticate', side_effect=authenticate), \
                        patch.object(self.store, 'prepare_onboarding', return_value=self.initial_state), \
                        patch.object(runtime.helper, 'provision', return_value={'ok': True}) as provision:
                    with self.assertRaises(HTTPException):
                        await endpoint(payload, self.request(path, 'POST'))
                    provision.assert_not_called()

    async def test_panel_password_verification_does_not_delay_input(self):
        socket = await self.accepted()
        done = threading.Event()
        def authenticate(*args):
            threading.Event().wait(0.2)
            done.set()
            return True
        with patch.object(self.store, 'authenticate', side_effect=authenticate), \
                patch.object(runtime.helper, 'provision', return_value={'ok': True}):
            task = asyncio.create_task(control.panel_settings(
                control.PanelSettingsRequest(current_password='fixture', hostname='fixture-kvm'),
                self.request('/api/settings', 'POST')))
            try:
                await asyncio.sleep(0.01)
                self.assertEqual(await socket.event({'type': 'release'}), {'ok': True})
                self.assertFalse(done.is_set(), 'password verification blocked input')
            finally:
                await task
        await socket.disconnect()

    async def test_blocked_revocation_close_cannot_retain_held_input(self):
        socket = await self.accepted()
        self.assertEqual(await socket.event({'type': 'key', 'code': 'KeyA', 'down': True}), {'ok': True})
        original_send = socket.socket._send
        async def send(message):
            if message['type'] == 'websocket.close':
                await asyncio.Event().wait()
            await original_send(message)
        socket.socket._send = send
        with patch.object(control, 'INPUT_SEND_TIMEOUT', 0.05, create=True):
            self.sessions.revoke(self.token)
            await socket.text(json.dumps({'type': 'ping'}))
            await asyncio.sleep(0.15)
            self.assertTrue(socket.task.done(), 'blocked close retained held input indefinitely')
            self.assertEqual(self.hid.keyboard.report(), bytes(8))

    async def test_blocked_ack_has_bounded_lifetime_and_releases(self):
        socket = await self.accepted()
        original_send = socket.socket._send
        async def send(message):
            if message['type'] == 'websocket.send':
                await asyncio.Event().wait()
            await original_send(message)
        socket.socket._send = send
        with patch.object(control, 'INPUT_SEND_TIMEOUT', 0.05, create=True):
            await socket.text(json.dumps({'type': 'key', 'code': 'KeyA', 'down': True}))
            await asyncio.sleep(0.15)
            self.assertTrue(socket.task.done(), 'blocked ACK retained held input indefinitely')
            self.assertEqual(self.hid.keyboard.report(), bytes(8))
            self.assertFalse(runtime.input_session_active)
            message = await socket.next()
            self.assertEqual((message['type'], message['code']), ('websocket.close', 4408))

    async def test_silent_half_open_input_expires_and_releases(self):
        with patch.object(control, 'INPUT_IDLE_TIMEOUT', 0.05, create=True):
            socket = await self.accepted()
            self.assertEqual(await socket.event({'type': 'key', 'code': 'KeyA', 'down': True}), {'ok': True})
            await asyncio.sleep(0.1)
            self.assertTrue(socket.task.done(), 'silent input socket kept held keys indefinitely')
            await self.assert_closed(socket, 4408)
            self.assertEqual(self.hid.keyboard.report(), bytes(8))

    async def test_input_ping_ack_never_writes_hid(self):
        socket = await self.accepted()
        self.assertEqual(await socket.event({'type': 'ping'}), {'ok': True})
        self.hid.keyboard.writer.write.assert_not_called()
        self.hid.mouse.writer.write.assert_not_called()
        await socket.disconnect()

    async def test_revocation_during_usb_write_closes_before_ack_and_releases(self):
        for failure in (False, True):
            with self.subTest(failure=failure):
                self.token = self.new_token()
                socket = await self.accepted()
                def write(report):
                    if any(report):
                        self.sessions.revoke(self.token)
                        if failure:
                            from opikvm.hid import HIDUnavailable
                            raise HIDUnavailable('fixture offline')
                with patch.object(self.hid.keyboard.writer, 'write', side_effect=write):
                    await socket.text(json.dumps({'type': 'key', 'code': 'KeyA', 'down': True}))
                    await self.assert_closed(socket, 4403)
                self.assertEqual(self.hid.keyboard.report(), bytes(8))

    async def test_repeated_cancellation_drains_worker_before_releasing_ownership(self):
        socket = await self.accepted()
        entered, proceed = threading.Event(), threading.Event()
        reports = []
        def write(report):
            reports.append(report)
            if any(report):
                entered.set()
                if not proceed.wait(2):
                    raise AssertionError('fixture worker deadline')
        with patch.object(self.hid.keyboard.writer, 'write', side_effect=write):
            try:
                await socket.text(json.dumps({'type': 'key', 'code': 'KeyA', 'down': True}))
                for _ in range(100):
                    if entered.is_set():
                        break
                    await asyncio.sleep(0.001)
                self.assertTrue(entered.is_set())
                socket.task.cancel()
                await asyncio.sleep(0.01)
                socket.task.cancel()
                await asyncio.sleep(0.01)
                self.assertFalse(socket.task.done(), 'cancelled owner abandoned its USB worker')
                self.assertTrue(runtime.input_session_active)
            finally:
                proceed.set()
                await asyncio.gather(socket.task, return_exceptions=True)
            self.assertEqual(self.hid.keyboard.report(), bytes(8))
            self.assertEqual(reports[-1], bytes(8))
            self.assertFalse(runtime.input_session_active)

    async def test_usb_backpressure_does_not_block_event_loop(self):
        socket = await self.accepted()
        entered, finished = threading.Event(), threading.Event()
        def write(report):
            entered.set()
            threading.Event().wait(0.2)
            finished.set()
        with patch.object(self.hid.keyboard.writer, 'write', side_effect=write):
            task = asyncio.create_task(socket.event({'type': 'key', 'code': 'KeyA', 'down': True}))
            try:
                await asyncio.sleep(0.02)
                self.assertTrue(entered.is_set())
                self.assertFalse(finished.is_set(), 'USB backpressure blocked unrelated loop work')
            finally:
                await task
        await socket.disconnect()

    async def test_operational_helpers_recheck_authority_after_await(self):
        for name, endpoint, payload, path in (
                ('apply_video', control.update_video, control.VideoSettingsRequest(size='640x480', fps=15, quality=50), '/api/video/settings'),
                ('restart', control.restart_service, control.RestartRequest(service='opikvm-video', confirm=True), '/api/system/restart'),
                ('reboot', control.reboot, control.RebootRequest(confirm=True), '/api/system/reboot')):
            with self.subTest(helper=name):
                self.token = self.new_token()
                request = self.request(path, 'POST')
                with patch.object(runtime.helper, name, side_effect=lambda *args: self.sessions.revoke(self.token)):
                    with self.assertRaises(HTTPException):
                        await endpoint(payload, request)

    async def test_slow_operational_helpers_do_not_delay_input(self):
        socket = await self.accepted()
        for name, endpoint, payload, path in (
                ('apply_video', control.update_video, control.VideoSettingsRequest(size='640x480', fps=15, quality=50), '/api/video/settings'),
                ('restart', control.restart_service, control.RestartRequest(service='opikvm-video', confirm=True), '/api/system/restart'),
                ('reboot', control.reboot, control.RebootRequest(confirm=True), '/api/system/reboot')):
            with self.subTest(helper=name):
                done = threading.Event()
                def operation(*args):
                    threading.Event().wait(0.2)
                    done.set()
                with patch.object(runtime.helper, name, side_effect=operation):
                    task = asyncio.create_task(endpoint(payload, self.request(path, 'POST')))
                    try:
                        await asyncio.sleep(0.01)
                        self.assertEqual(await socket.event({'type': 'release'}), {'ok': True})
                        self.assertFalse(done.is_set(), 'helper blocked input event loop')
                    finally:
                        await task
        await socket.disconnect()

    async def test_settings_rechecks_authority_after_observation(self):
        request = self.request()
        for change in ('cookie', 'generation', 'verified'):
            with self.subTest(change=change):
                self.store.save(self.initial_state)
                runtime.verified_generation = access._generation(self.initial_state)
                self.token = self.new_token()
                request = self.request()
                def status():
                    if change == 'cookie':
                        self.sessions.revoke(self.token)
                    elif change == 'generation':
                        self.store.save(replace(self.initial_state, username='rotated'))
                    else:
                        runtime.verified_generation = None
                    return {'state': 'Running'}
                with patch.object(runtime.tailscale, 'status', side_effect=status):
                    with self.assertRaises(HTTPException):
                        await control.get_settings(request)

    async def test_slow_settings_observation_does_not_delay_input(self):
        socket = await self.accepted()
        done = threading.Event()
        def status():
            threading.Event().wait(0.2)
            done.set()
            return {'state': 'Running'}
        with patch.object(runtime.tailscale, 'status', side_effect=status):
            task = asyncio.create_task(control.get_settings(self.request()))
            try:
                await asyncio.sleep(0.01)
                self.assertEqual(await socket.event({'type': 'release'}), {'ok': True})
                self.assertFalse(done.is_set(), 'settings observation blocked input event loop')
            finally:
                await task
        await socket.disconnect()


if __name__ == '__main__':
    unittest.main()
