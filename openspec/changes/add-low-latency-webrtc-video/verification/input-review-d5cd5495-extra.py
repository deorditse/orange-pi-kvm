"""Independent admission variants; all operational helpers are mocked."""
import asyncio
import unittest
from dataclasses import replace
from unittest.mock import patch
from fastapi import HTTPException
from opikvm.api import access, runtime
from test_control_worker_authority import ControlWorkerAuthorityTests as Base


class AdditionalAdmissionTests(Base):
    async def probe(self, name, endpoint, payload, path, submissions, variant):
        self.store.save(self.initial_state)
        runtime.verified_generation = access._generation(self.initial_state)
        self.token = self.new_token()
        request = self.request(path, 'POST')
        self.executor.arm(submissions)
        with patch.object(runtime.helper, name, return_value={'ok': True}) as helper, \
                patch.object(self.store, 'authenticate', return_value=True), \
                patch.object(self.store, 'prepare_onboarding', return_value=self.initial_state):
            task = asyncio.create_task(endpoint(payload, request))
            try:
                await asyncio.wait_for(self.executor.queued.wait(), 2)
                for _ in range(1000):
                    if self.executor.entered.is_set(): break
                    await asyncio.sleep(.001)
                self.assertTrue(self.executor.entered.is_set())
                helper.assert_not_called()
                if variant == 'onboarding':
                    self.store.save(replace(self.initial_state, onboarding_complete=False))
                else:
                    self.sessions.revoke_all()
                    for _ in range(20):
                        task.cancel()
                        await asyncio.sleep(0)
            finally:
                self.executor.proceed.set()
                if self.executor.blocker is not None:
                    await asyncio.wrap_future(self.executor.blocker)
                result = await asyncio.gather(task, return_exceptions=True)
                await asyncio.to_thread(lambda: None)
            helper.assert_not_called()
            self.assertIsInstance(result[0], HTTPException if variant == 'onboarding' else asyncio.CancelledError)

    def cases(self):
        for name, endpoint, payload, path in self.operational_cases():
            yield name, endpoint, payload, path, 1
        for endpoint, payload, path, submissions in self.provision_cases():
            yield 'provision', endpoint, payload, path, submissions

    async def test_onboarding_revoked_while_queued_denies_all_mutations(self):
        for case in self.cases():
            with self.subTest(endpoint=case[1].__name__, submissions=case[-1]):
                await self.probe(*case, variant='onboarding')

    async def test_repeated_cancel_plus_revoke_all_never_runs_queued_mutations(self):
        for case in self.cases():
            with self.subTest(endpoint=case[1].__name__, submissions=case[-1]):
                await self.probe(*case, variant='cancel')


if __name__ == '__main__':
    unittest.main(verbosity=2)
