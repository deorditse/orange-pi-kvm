import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))


class SessionTests(unittest.TestCase):
    def test_failed_login_rate_windows_per_client_global_and_table_bound(self):
        from opikvm.sessions import LoginLimiter
        now = [0]
        limiter = LoginLimiter(clock=lambda: now[0], capacity=8)
        for _ in range(5):
            self.assertEqual(limiter.retry_after('a'), 0)
            limiter.failure('a')
        self.assertEqual(limiter.retry_after('a'), 60)
        self.assertEqual(limiter.retry_after('b'), 0)
        for i in range(25):
            limiter.failure('client' + str(i))
        self.assertEqual(limiter.retry_after('new'), 60)
        self.assertLessEqual(len(limiter.clients), 8)
        now[0] = 60
        self.assertEqual(limiter.retry_after('a'), 0)

    def test_digest_only_expiry_generation_scope_and_bounded_sessions(self):
        from opikvm.sessions import SessionStore
        now = [100.0]
        store = SessionStore(clock=lambda: now[0], capacity=2)
        token, entry = store.create('admin', 'generation', True, 'ap:192.168.4.20')
        self.assertNotIn(token, repr(store.__dict__))
        self.assertIs(store.get(token, 'generation', 'ap:192.168.4.20'), entry)
        self.assertIsNone(store.get(token, 'generation', 'https'))
        self.assertIsNone(store.get(token, 'other', 'ap:192.168.4.20'))
        token, entry = store.create('admin', 'generation', True, 'https')
        self.assertEqual(entry.expires_at, 700)
        now[0] = 700
        self.assertIsNone(store.get(token, 'generation', 'https'))
        token, entry = store.create('admin', 'generation', False, 'https')
        self.assertEqual(entry.expires_at, 29500)
        store.create('admin', 'generation', False, 'https')
        store.create('admin', 'generation', False, 'https')
        self.assertLessEqual(len(store.entries), 2)
        self.assertIsNone(store.get(token, 'generation', 'https'))
        token, _ = store.create('admin', 'generation', False, 'https')
        store.revoke(token)
        self.assertIsNone(store.get(token, 'generation', 'https'))
        token, _ = store.create('admin', 'generation', False, 'https')
        store.revoke_all()
        self.assertIsNone(store.get(token, 'generation', 'https'))
