"""Real executor admission regressions; privileged helpers are always fake."""
import asyncio
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest.mock import patch

import test_control_fsm as fixture
import test_input_responsiveness as request_fixture
from fastapi import HTTPException
from opikvm.api import access, control, runtime


class GatedExecutor(ThreadPoolExecutor):
    """Occupy the sole worker immediately before a selected real submission."""

    def __init__(self):
        super().__init__(max_workers=1)
        self.submissions = 0
        self.target = None

    def arm(self, submissions):
        self.target = self.submissions + submissions
        self.entered = threading.Event()
        self.proceed = threading.Event()
        self.queued = asyncio.Event()
        self.blocker = None

    def occupy(self):
        self.entered.set()
        if not self.proceed.wait(5):
            raise AssertionError('fixture worker admission deadline')

    def submit(self, operation, *args, **kwargs):
        self.submissions += 1
        gated = self.submissions == self.target
        if gated:
            self.blocker = super().submit(self.occupy)
        result = super().submit(operation, *args, **kwargs)
        if gated:
            self.queued.set()
        return result


class ControlWorkerAuthorityTests(unittest.IsolatedAsyncioTestCase):
    setUpClass = classmethod(fixture.ControllerFSMTests.setUpClass.__func__)
    asyncTearDown = fixture.ControllerFSMTests.asyncTearDown
    new_token = fixture.ControllerFSMTests.new_token
    request = request_fixture.InputResponsivenessTests.request
    _cookie_request = request_fixture.InputResponsivenessTests._cookie_request

    async def asyncSetUp(self):
        await fixture.ControllerFSMTests.asyncSetUp(self)
        self.executor = GatedExecutor()
        asyncio.get_running_loop().set_default_executor(self.executor)

    def operational_cases(self):
        return (
            ('apply_video', control.update_video,
             control.VideoSettingsRequest(size='640x480', fps=15, quality=50), '/api/video/settings'),
            ('restart', control.restart_service,
             control.RestartRequest(service='opikvm-video', confirm=True), '/api/system/restart'),
            ('reboot', control.reboot, control.RebootRequest(confirm=True), '/api/system/reboot'),
        )

    async def queued_action(self, name, endpoint, payload, path, *, submissions=1,
                            cancel=False, authority='cookie'):
        self.store.save(self.initial_state)
        runtime.verified_generation = access._generation(self.initial_state)
        self.token = self.new_token()
        request = self.request(path, 'POST')
        self.executor.arm(submissions)
        with patch.object(runtime.helper, name, return_value={'ok': True}) as helper:
            task = asyncio.create_task(endpoint(payload, request))
            try:
                await asyncio.wait_for(self.executor.queued.wait(), 2)
                for _ in range(1000):
                    if self.executor.entered.is_set():
                        break
                    await asyncio.sleep(.001)
                self.assertTrue(self.executor.entered.is_set())
                self.assertFalse(task.done())
                helper.assert_not_called()
                if cancel:
                    task.cancel()
                    await asyncio.sleep(0)
                elif authority == 'cookie':
                    self.sessions.revoke(self.token)
                elif authority == 'generation':
                    self.store.save(replace(self.initial_state, username='rotated-controller'))
                elif authority == 'verified':
                    runtime.verified_generation = None
            finally:
                self.executor.proceed.set()
                if self.executor.blocker is not None:
                    await asyncio.wrap_future(self.executor.blocker)
                result = await asyncio.gather(task, return_exceptions=True)
                # Observe queue drainage, not merely cancellation of the awaiter.
                await asyncio.to_thread(lambda: None)
            if not cancel and authority is None:
                self.assertEqual(result[0].status_code, 200)
                helper.assert_called_once()
                return
            helper.assert_not_called()
            if cancel:
                self.assertIsInstance(result[0], asyncio.CancelledError)
            else:
                self.assertIsInstance(result[0], HTTPException)
                self.assertEqual(result[0].status_code,
                                 {'cookie': 401, 'generation': 409, 'verified': 403}[authority])

    async def test_revoked_queued_operational_actions_do_not_execute(self):
        for case in self.operational_cases():
            with self.subTest(helper=case[0]):
                await self.queued_action(*case)

    def provision_cases(self):
        return (
            (control.panel_settings,
             control.PanelSettingsRequest(current_password='fixture', hostname='fixture-kvm'),
             '/api/settings', 2),
            (control.panel_settings,
             control.PanelSettingsRequest(current_password='fixture', username='new-user', password='new-fixture-password'),
             '/api/settings', 3),
            (control.complete_setup,
             control.SetupRequest(username='new-user', password='new-fixture-password',
                                  hostname='fixture-kvm', current_password='fixture'),
             '/api/setup/complete', 3),
        )

    async def test_revoked_queued_provision_does_not_execute(self):
        for endpoint, payload, path, submissions in self.provision_cases():
            with self.subTest(endpoint=endpoint.__name__, credentials=payload.username), \
                    patch.object(self.store, 'authenticate', return_value=True), \
                    patch.object(self.store, 'prepare_onboarding', return_value=self.initial_state):
                await self.queued_action('provision', endpoint, payload, path, submissions=submissions)

    async def test_cancelled_queued_operational_actions_do_not_execute(self):
        for case in self.operational_cases():
            with self.subTest(helper=case[0]):
                await self.queued_action(*case, cancel=True)

    async def test_cancelled_queued_provision_does_not_execute(self):
        for endpoint, payload, path, submissions in self.provision_cases():
            with self.subTest(endpoint=endpoint.__name__, credentials=payload.username), \
                    patch.object(self.store, 'authenticate', return_value=True), \
                    patch.object(self.store, 'prepare_onboarding', return_value=self.initial_state):
                await self.queued_action('provision', endpoint, payload, path,
                                         submissions=submissions, cancel=True)

    async def test_queued_operational_actions_recheck_generation_and_verified_gate(self):
        for authority in ('generation', 'verified'):
            for case in self.operational_cases():
                with self.subTest(helper=case[0], authority=authority):
                    await self.queued_action(*case, authority=authority)

    async def test_queued_provision_rechecks_generation_and_verified_gate(self):
        for authority in ('generation', 'verified'):
            for endpoint, payload, path, submissions in self.provision_cases():
                with self.subTest(endpoint=endpoint.__name__, credentials=payload.username,
                                  authority=authority), \
                        patch.object(self.store, 'authenticate', return_value=True), \
                        patch.object(self.store, 'prepare_onboarding', return_value=self.initial_state):
                    await self.queued_action('provision', endpoint, payload, path,
                                             submissions=submissions, authority=authority)

    async def test_authorized_queued_operational_actions_execute_once(self):
        for case in self.operational_cases():
            with self.subTest(helper=case[0]):
                await self.queued_action(*case, authority=None)

    async def test_authorized_queued_provision_executes_once(self):
        for endpoint, payload, path, submissions in self.provision_cases():
            with self.subTest(endpoint=endpoint.__name__, credentials=payload.username), \
                    patch.object(self.store, 'authenticate', return_value=True), \
                    patch.object(self.store, 'prepare_onboarding', return_value=self.initial_state):
                await self.queued_action('provision', endpoint, payload, path,
                                         submissions=submissions, authority=None)

    async def test_successful_credential_commit_may_replace_callers_authority(self):
        for endpoint, payload, path, _ in self.provision_cases()[1:]:
            with self.subTest(endpoint=endpoint.__name__):
                self.store.save(self.initial_state)
                runtime.verified_generation = access._generation(self.initial_state)
                self.token = self.new_token()
                request = self.request(path, 'POST')
                def provision(data):
                    self.store.save(replace(self.initial_state, username=data['username']))
                    return {'ok': True}
                with patch.object(self.store, 'authenticate', return_value=True), \
                        patch.object(self.store, 'prepare_onboarding', return_value=self.initial_state), \
                        patch.object(runtime.helper, 'provision', side_effect=provision) as helper:
                    response = await endpoint(payload, request)
                self.assertEqual(response.status_code, 200)
                helper.assert_called_once()
                self.assertEqual(self.store.load().username, payload.username)
                self.assertIsNone(access._cookie_session(request))


if __name__ == '__main__':
    unittest.main()
