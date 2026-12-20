"""Status observation must not pause the application event loop."""
import asyncio
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from opikvm.api import access, common, onboarding, runtime


class StatusResponsivenessTests(unittest.IsolatedAsyncioTestCase):
    async def test_observers_run_off_loop_for_every_status_entrypoint(self):
        loop_thread = threading.get_ident()
        for endpoint in (common.status, onboarding.setup_status, onboarding.verify_connection):
            with self.subTest(endpoint=endpoint.__name__):
                entered = threading.Event()
                release = threading.Event()
                observed_threads = []

                def observe(generation):
                    observed_threads.append(threading.get_ident())
                    entered.set()
                    release.wait(1)
                    return {'setup': {'complete': False, 'wifi_ready': True,
                                      'tailscale_ready': True, 'tls_ready': True,
                                      'update': {'resolved': True}}}

                state = SimpleNamespace(password_change_required=False)
                with patch.object(access, 'require', return_value='generation'), \
                        patch.object(access, '_connection_status', side_effect=observe), \
                        patch.object(access, '_generation', return_value='generation'), \
                        patch.object(runtime, 'state_store') as store, \
                        patch.object(runtime, 'verified_generation', None):
                    store.load.return_value = state
                    task = asyncio.create_task(endpoint(SimpleNamespace()))
                    try:
                        # Give the endpoint a turn, then require our loop to run
                        # while the synchronous observation remains blocked.
                        await asyncio.sleep(.02)
                        self.assertTrue(entered.is_set())
                        self.assertNotEqual(observed_threads, [loop_thread],
                                            'status observation blocked the application event loop')
                        self.assertFalse(task.done(), 'observer completed before the loop resumed')
                    finally:
                        release.set()
                        await asyncio.gather(task, return_exceptions=True)
                    self.assertEqual(task.result().status_code, 200)

    async def test_status_rechecks_authorization_after_observation(self):
        for endpoint in (common.status, onboarding.setup_status, onboarding.verify_connection):
            with self.subTest(endpoint=endpoint.__name__):
                with patch.object(access, 'require', side_effect=['old-generation', 'new-generation']), \
                        patch.object(access, '_connection_status', return_value={'setup': {
                            'complete': False, 'wifi_ready': True, 'tailscale_ready': True,
                            'tls_ready': True, 'update': {'resolved': True}}}), \
                        patch.object(runtime, 'state_store') as store, \
                        patch.object(access, '_generation', return_value='old-generation'), \
                        patch.object(runtime, 'verified_generation', None):
                    store.load.return_value = SimpleNamespace(password_change_required=False)
                    with self.assertRaises(HTTPException) as failure:
                        await endpoint(SimpleNamespace())
                    self.assertEqual(failure.exception.status_code, 409)
