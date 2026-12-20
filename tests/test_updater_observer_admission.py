"""Deterministic observer-held kernel flock versus real disposable worker."""
import fcntl
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from test_updater import make_appliance, engine


class ObserverAdmissionTests(unittest.TestCase):
    def test_post_enqueue_observer_cannot_discard_the_accepted_worker(self):
        with tempfile.TemporaryDirectory() as folder:
            appliance = make_appliance(Path(folder))
            observer = engine(appliance)
            worker = engine(appliance)
            observer.setup_epoch = worker.setup_epoch = lambda: 'fixture-boot-network'
            submitted = [False]
            launched = [False]
            blocked_on_observer = threading.Event()
            results = []
            errors = []
            original_flock = fcntl.flock
            lock_path = observer.config.state_dir / 'update.lock'

            def trace_lock(fd, operation):
                try:
                    return original_flock(fd, operation)
                except BlockingIOError:
                    if (threading.current_thread().name == 'fixture-update-worker'
                            and os.fstat(fd).st_ino == lock_path.stat().st_ino):
                        blocked_on_observer.set()
                    raise

            def update():
                try:
                    results.append(worker.run())
                except BaseException as exc:
                    errors.append(type(exc).__name__)

            thread = threading.Thread(target=update, name='fixture-update-worker')
            def service_observation():
                if submitted[0] and not launched[0]:
                    launched[0] = True
                    thread.start()
                    self.assertTrue(blocked_on_observer.wait(3), 'worker never reached the observer-held flock')
                    # A second trigger must still coalesce while the first worker
                    # waits for the observer; it must not wait behind that worker.
                    self.assertEqual(engine(appliance).run(), 'busy')
                return submitted[0]

            observer.setup_service_active = service_observation
            observer.enqueue_setup = lambda: submitted.__setitem__(0, True)
            try:
                with patch.object(fcntl, 'flock', side_effect=trace_lock):
                    queued = observer.setup_check()
                    thread.join(35)
                    self.assertFalse(thread.is_alive(), 'fixture worker did not finish')
                self.assertEqual(errors, [])
                self.assertEqual(results, ['unchanged'])
                submitted[0] = False
                completed = observer.setup_status()
                self.assertEqual(completed['job_id'], queued['job_id'])
                self.assertTrue(completed['resolved'])
            finally:
                if launched[0]:
                    thread.join(35)
