"""Finite controller transition inventory; real admission, no live HID or sockets."""
import asyncio
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

# Reuse safe runtime initialization, not imported TestCase classes.
import test_app
from starlette.websockets import WebSocket
from opikvm.api import access, control, runtime
from opikvm.hid import HIDController, HIDUnavailable
from opikvm.sessions import COOKIE_NAME, SessionStore
from opikvm.state import ApplianceStateStore


class SocketFixture:
    """In-memory ASGI transport around Starlette's actual WebSocket state machine."""

    def __init__(self, token, *, origin='https://testserver', accept_error=False):
        self.incoming = asyncio.Queue()
        self.outgoing = asyncio.Queue()
        self.accept_error = accept_error
        self.incoming.put_nowait({'type': 'websocket.connect'})
        headers = [(b'host', b'testserver'),
                   (b'cookie', (COOKIE_NAME + '=' + token).encode())]
        if origin is not None:
            headers.append((b'origin', origin.encode()))
        self.socket = WebSocket({
            'type': 'websocket', 'scheme': 'wss', 'path': '/ws/input',
            'query_string': b'', 'headers': headers,
            'client': ('192.0.2.20', 12345), 'server': ('testserver', 443),
        }, self.incoming.get, self.send)
        self.task = asyncio.create_task(control.input_socket(self.socket))

    async def send(self, message):
        if self.accept_error and message['type'] == 'websocket.accept':
            raise RuntimeError('fixture accept failed')
        await self.outgoing.put(message)

    async def next(self):
        return await asyncio.wait_for(self.outgoing.get(), 4)

    async def text(self, value):
        await self.incoming.put({'type': 'websocket.receive', 'text': value})

    async def event(self, value):
        await self.text(json.dumps(value))
        message = await self.next()
        if message['type'] != 'websocket.send':
            raise AssertionError(message)
        return json.loads(message['text'])

    async def disconnect(self):
        if not self.task.done():
            await self.incoming.put({'type': 'websocket.disconnect', 'code': 1000})
        await asyncio.wait_for(self.task, 4)


class ControllerFSMTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.state_dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.state_dir.cleanup)
        cls.store = ApplianceStateStore(Path(cls.state_dir.name) / 'state.json')
        # One real production-cost credential fixture; no verifier patches.
        cls.store.complete_onboarding('controller-test', 'controller-fixture-password', 'test-kvm')
        cls.initial_state = cls.store.load()

    async def asyncSetUp(self):
        self.store.save(self.initial_state)
        self.hid = HIDController('fixture-keyboard-never-opened', 'fixture-mouse-never-opened')
        # Replace writers, not event/release logic; no device path is ever opened.
        self.hid.keyboard.writer = Mock(spec=['write'])
        self.hid.mouse.writer = Mock(spec=['write'])
        self.sessions = SessionStore()
        self.sockets = []
        for name, value in (
                ('state_store', self.store), ('sessions', self.sessions),
                ('verified_generation', access._generation(self.initial_state)),
                ('hid', self.hid), ('input_session_lock', asyncio.Lock()),
                ('input_session_active', False)):
            patcher = patch.object(runtime, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.token = self.new_token()

    async def asyncTearDown(self):
        tasks = [socket.task for socket in self.sockets]
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.assertTrue(all(task.done() for task in tasks))
        self.assertFalse(runtime.input_session_active)
        self.assertFalse(runtime.input_session_lock.locked())

    def new_token(self):
        token, _ = self.sessions.create(self.initial_state.username,
                                        access._generation(self.store.load()), False, 'https')
        return token

    def start(self, **kwargs):
        socket = SocketFixture(kwargs.pop('token', self.token), **kwargs)
        self.sockets.append(socket)
        return socket

    async def accepted(self, **kwargs):
        socket = self.start(**kwargs)
        self.assertEqual((await socket.next())['type'], 'websocket.accept')
        self.assertTrue(runtime.input_session_active)
        return socket

    async def reclaimed(self, **kwargs):
        self.assertFalse(runtime.input_session_active)
        socket = await self.accepted(**kwargs)
        self.assertEqual(await socket.event({'type': 'release'}), {'ok': True})
        await socket.disconnect()
        self.assertFalse(runtime.input_session_active)

    async def assert_closed(self, socket, code):
        message = await socket.next()
        self.assertEqual(message['type'], 'websocket.close')
        self.assertEqual(message['code'], code)
        await asyncio.wait_for(socket.task, 4)

    async def test_two_authorized_contenders_cannot_displace_owner_then_reclaim(self):
        owner = await self.accepted()
        other_token = self.new_token()
        for _ in range(2):
            contender = self.start(token=other_token)
            await self.assert_closed(contender, 4429)
            self.assertTrue(runtime.input_session_active)
        self.assertEqual(await owner.event({'type': 'key', 'code': 'KeyA', 'down': True}), {'ok': True})
        self.assertNotEqual(self.hid.keyboard.report(), bytes(8))
        await owner.disconnect()
        self.assertEqual(self.hid.keyboard.report(), bytes(8))
        self.hid.mouse.writer.write.assert_called_with(bytes(4))
        await self.reclaimed(token=other_token)

    async def test_idle_credential_generation_change_revokes_without_next_input(self):
        socket = await self.accepted()
        # A real persisted generation change, without another expensive derivation.
        self.store.save(replace(self.initial_state, username='rotated-controller'))
        await self.assert_closed(socket, 4403)  # real one-second wait_for timeout
        self.hid.keyboard.writer.write.assert_called_once_with(bytes(8))
        self.hid.mouse.writer.write.assert_called_once_with(bytes(4))
        self.assertFalse(runtime.input_session_active)

    async def test_idle_session_revocation_releases_then_fresh_session_reclaims(self):
        socket = await self.accepted()
        self.sessions.revoke(self.token)
        await self.assert_closed(socket, 4403)
        self.hid.keyboard.writer.write.assert_called_once_with(bytes(8))
        await self.reclaimed(token=self.new_token())

    async def test_idle_session_expiry_revokes_without_next_input(self):
        socket = await self.accepted()
        self.sessions.clock = lambda: float('inf')
        await self.assert_closed(socket, 4403)
        self.hid.keyboard.writer.write.assert_called_once_with(bytes(8))
        self.hid.mouse.writer.write.assert_called_once_with(bytes(4))

    async def test_malformed_json_terminates_and_releases_then_reclaims(self):
        socket = await self.accepted()
        await socket.text('{malformed')
        await asyncio.wait_for(socket.task, 4)
        # Existing JSONDecodeError contract returns, without an explicit close frame.
        self.assertTrue(socket.outgoing.empty())
        self.hid.keyboard.writer.write.assert_called_once_with(bytes(8))
        self.hid.mouse.writer.write.assert_called_once_with(bytes(4))
        await self.reclaimed()

    async def test_non_object_json_closes_4400_and_reclaims(self):
        for value in ([], None, 'text', 1, True):
            with self.subTest(value=value):
                socket = await self.accepted()
                await socket.text(json.dumps(value))
                await self.assert_closed(socket, 4400)
                self.assertFalse(runtime.input_session_active)
        await self.reclaimed()

    async def test_unknown_event_negative_ack_keeps_owner_and_next_event_works(self):
        socket = await self.accepted()
        for message in ({}, {'type': 'unknown'}, {'type': None}):
            with self.subTest(message=message):
                self.assertEqual(await socket.event(message), {'ok': False, 'error': 'Unknown input event'})
                self.assertTrue(runtime.input_session_active)
        self.hid.keyboard.writer.write.assert_not_called()
        self.hid.mouse.writer.write.assert_not_called()
        self.assertEqual(await socket.event({'type': 'key', 'code': 'KeyA', 'down': True}), {'ok': True})
        await socket.disconnect()

    async def test_mouse_non_integer_fields_negative_ack_then_valid_message(self):
        socket = await self.accepted()
        for field in ('dx', 'dy', 'wheel', 'buttons'):
            for value in ('1', 1.5, True, None, [], {}):
                with self.subTest(field=field, value=value):
                    reply = await socket.event({'type': 'mouse', field: value})
                    self.assertEqual(reply, {'ok': False, 'error': 'Input value must be an integer'})
                    self.assertTrue(runtime.input_session_active)
        self.hid.mouse.writer.write.assert_not_called()
        self.assertEqual(await socket.event({'type': 'mouse', 'dx': 1}), {'ok': True})
        self.hid.mouse.writer.write.assert_called_once_with(bytes([0, 1, 0, 0]))
        await socket.disconnect()

    async def test_keyboard_unavailable_negative_ack_then_same_connection_recovers(self):
        socket = await self.accepted()
        self.hid.keyboard.writer.write.side_effect = HIDUnavailable('fixture keyboard unavailable')
        self.assertEqual(await socket.event({'type': 'key', 'code': 'KeyA', 'down': True}),
                         {'ok': False, 'error': 'fixture keyboard unavailable'})
        self.assertTrue(runtime.input_session_active)
        self.hid.keyboard.writer.write.side_effect = None
        self.assertEqual(await socket.event({'type': 'key', 'code': 'KeyA', 'down': False}), {'ok': True})
        self.assertEqual(self.hid.keyboard.report(), bytes(8))
        await socket.disconnect()

    async def test_mouse_unavailable_negative_ack_then_same_connection_recovers(self):
        socket = await self.accepted()
        self.hid.mouse.writer.write.side_effect = HIDUnavailable('fixture mouse unavailable')
        self.assertEqual(await socket.event({'type': 'mouse', 'dx': 1}),
                         {'ok': False, 'error': 'fixture mouse unavailable'})
        self.assertTrue(runtime.input_session_active)
        self.hid.mouse.writer.write.side_effect = None
        self.assertEqual(await socket.event({'type': 'mouse', 'dx': 1}), {'ok': True})
        await socket.disconnect()

    async def test_release_unavailable_negative_ack_then_same_connection_recovers(self):
        socket = await self.accepted()
        self.hid.keyboard.writer.write.side_effect = HIDUnavailable('fixture keyboard unavailable')
        self.hid.mouse.writer.write.side_effect = HIDUnavailable('fixture mouse unavailable')
        self.assertEqual(await socket.event({'type': 'release'}),
                         {'ok': False, 'error': 'Both HID devices failed to release'})
        self.assertTrue(runtime.input_session_active)
        self.hid.keyboard.writer.write.side_effect = None
        self.hid.mouse.writer.write.side_effect = None
        self.assertEqual(await socket.event({'type': 'release'}), {'ok': True})
        await socket.disconnect()

    async def test_disconnect_with_both_release_writers_unavailable_still_reclaims(self):
        socket = await self.accepted()
        self.hid.keyboard.writer.write.side_effect = HIDUnavailable('fixture keyboard unavailable')
        self.hid.mouse.writer.write.side_effect = HIDUnavailable('fixture mouse unavailable')
        await socket.disconnect()
        self.hid.keyboard.writer.write.assert_called_once_with(bytes(8))
        self.hid.mouse.writer.write.assert_called_once_with(bytes(4))
        self.hid.keyboard.writer.write.side_effect = None
        self.hid.mouse.writer.write.side_effect = None
        await self.reclaimed()

    async def test_accept_failure_clears_ownership_then_reclaims(self):
        socket = self.start(accept_error=True)
        with self.assertRaisesRegex(RuntimeError, 'fixture accept failed'):
            await asyncio.wait_for(socket.task, 4)
        self.hid.keyboard.writer.write.assert_called_once_with(bytes(8))
        self.hid.mouse.writer.write.assert_called_once_with(bytes(4))
        await self.reclaimed()

    async def test_accept_failure_plus_release_unavailable_still_reclaims(self):
        self.hid.keyboard.writer.write.side_effect = HIDUnavailable('fixture keyboard unavailable')
        self.hid.mouse.writer.write.side_effect = HIDUnavailable('fixture mouse unavailable')
        socket = self.start(accept_error=True)
        with self.assertRaisesRegex(RuntimeError, 'fixture accept failed'):
            await asyncio.wait_for(socket.task, 4)
        self.hid.keyboard.writer.write.assert_called_once_with(bytes(8))
        self.hid.mouse.writer.write.assert_called_once_with(bytes(4))
        self.hid.keyboard.writer.write.side_effect = None
        self.hid.mouse.writer.write.side_effect = None
        await self.reclaimed()

    async def test_denied_admission_never_accepts_claims_or_writes_hid(self):
        for kwargs, expected in (({'origin': None}, 4403),
                                 ({'origin': 'https://foreign.invalid'}, 4403),
                                 ({'token': 'invalid-fixture-token'}, 4401)):
            with self.subTest(kwargs=kwargs):
                await self.assert_closed(self.start(**kwargs), expected)
                self.assertFalse(runtime.input_session_active)
        runtime.verified_generation = None
        await self.assert_closed(self.start(), 4403)
        self.assertFalse(runtime.input_session_active)
        self.hid.keyboard.writer.write.assert_not_called()
        self.hid.mouse.writer.write.assert_not_called()


if __name__ == '__main__':
    unittest.main()
