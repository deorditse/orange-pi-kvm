"""Private persistence faults and fresh-interpreter authentication lifecycle.

No server is bound. Children use the existing in-memory ASGI adapter pattern,
explicit private Settings paths and fail-closed external-command adapters.
"""
import errno
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from opikvm.state import ApplianceStateStore


# Fixed trusted fixture code; neither command text nor credentials come from argv.
# Runtime constructors only retain paths/objects (no device opens or commands).
_PROCESS_PROBE = r'''
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock, patch

repo, private, phase = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
sys.path.insert(0, str(repo / 'src'))

def forbidden(*args, **kwargs):
    raise AssertionError('external command forbidden in persistence fixture')

with patch.object(subprocess, 'run', side_effect=forbidden):
    from fastapi.testclient import TestClient
    from opikvm import app as composition
    from opikvm.api import access, runtime
    from opikvm.sessions import COOKIE_NAME

    assert runtime.settings.host == '127.0.0.1'
    assert Path(runtime.settings.state_path) == private / 'state.json'
    assert runtime.verified_generation is None
    assert not runtime.sessions.entries
    for path in (runtime.settings.keyboard_device, runtime.settings.mouse_device,
                 runtime.settings.video_device, runtime.settings.helper_path):
        assert Path(path).parent == private
    assert not (private / 'runtime.env').exists()

    async def wrapped(scope, receive, send):
        scope['client'] = ('192.168.0.20', 12345)
        await composition.app(scope, receive, send)

    client = TestClient(wrapped, base_url='https://testserver')
    update = dict(job_id='a' * 32, phase='unchanged', installed_sha='b' * 40,
                  available_sha='b' * 40, resolved=True, can_continue=False,
                  acknowledged=False, error=None)
    running = dict(state='Running', connected=True, own_ips=['100.99.0.40'],
                   tls={'ready': True})
    origin = {'Origin': 'https://testserver'}

    def login(password='LOCAL-persistence-password'):
        response = client.post('/api/auth/login', headers=origin,
                               json={'username': 'owner', 'password': password})
        assert response.status_code == 200
        return dict(origin, **{'X-CSRF-Token': response.json()['csrf_token']})

    def setup():
        response = client.get('/api/setup/status')
        assert response.status_code == 200
        assert response.json()['onboarding_complete'] is True
        return response.json()['setup']['complete']

    with patch.object(runtime.network, 'status', return_value={'mode': 'other', 'state': 'connected'}), \
         patch.object(runtime.network, 'lan_ready', return_value=True), \
         patch.object(runtime.tailscale, 'status', return_value=running), \
         patch.object(access, '_setup_update_state', return_value=update), \
         patch.object(runtime, 'hid', Mock()), patch.object(runtime, 'helper', Mock()) as helper:
        if phase in ('start', 'rotate'):
            runtime.state_store.complete_onboarding('owner', 'LOCAL-persistence-password', 'test-kvm')
            headers = login()
            assert setup() is False
            assert client.get('/api/settings').status_code == 403
            before = runtime.state_store.path.read_bytes()
            assert client.post('/api/setup/verify', headers=headers).status_code == 200
            assert runtime.state_store.path.read_bytes() == before
            assert setup() is True
            assert client.get('/api/settings').status_code == 200
            token = client.cookies.get(COOKIE_NAME)
            if phase == 'start':
                # Cookie is transported only in a private fixture, never stdout.
                cookie = private / 'cookie.json'
                cookie.touch(mode=0o600)
                cookie.write_text(json.dumps({'token': token}))
            else:
                generation = runtime.verified_generation
                assert client.post('/api/auth/logout', headers=headers).status_code == 200
                assert runtime.verified_generation == generation
                headers = login()
                assert setup() is True
                assert client.get('/api/settings').status_code == 200
                stale = client.cookies.get(COOKIE_NAME)
                runtime.state_store.complete_onboarding('owner', 'LOCAL-rotated-password', 'test-kvm')
                assert client.get('/api/setup/status').status_code == 401
                assert client.get('/api/settings').status_code == 401
                assert client.post('/api/setup/verify', headers=headers).status_code == 401
                headers = login('LOCAL-rotated-password')
                assert setup() is False
                assert client.get('/api/settings').status_code == 403
                assert client.post('/api/setup/verify', headers=headers).status_code == 200
                assert client.get('/api/settings').status_code == 200
                client.cookies.set(COOKIE_NAME, stale, domain='testserver.local', path='/')
                assert client.get('/api/settings').status_code == 401
        elif phase == 'restart':
            before = runtime.state_store.path.read_bytes()
            assert runtime.state_store.load().onboarding_complete is True
            assert runtime.state_store.authenticate('owner', 'LOCAL-persistence-password')
            assert not runtime.state_store.authenticate('admin', '12345678')
            token = json.loads((private / 'cookie.json').read_text())['token']
            client.cookies.set(COOKIE_NAME, token, domain='testserver.local', path='/')
            assert client.get('/api/auth/session').json()['authenticated'] is False
            assert client.get('/api/settings').status_code == 401
            assert client.post('/api/setup/verify', headers=origin).status_code == 401
            headers = login()
            assert setup() is False
            assert client.get('/api/settings').status_code == 403
            assert client.post('/api/setup/verify', headers=headers).status_code == 200
            assert setup() is True
            assert client.get('/api/settings').status_code == 200
            assert runtime.state_store.path.read_bytes() == before
        else:
            raise AssertionError('unknown fixed fixture phase')
        helper.assert_not_called()
        assert not helper.mock_calls
print(json.dumps({'phase': phase, 'passed': True}))
'''


class CredentialAtomicWriteTests(unittest.TestCase):
    def check_boundary(self, boundary, committed=False):
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            old = store.complete_onboarding('owner', 'LOCAL-old-password', 'test-kvm')
            new = store.prepare_onboarding('owner', 'LOCAL-new-password', 'test-kvm')
            old_bytes = store.path.read_bytes()
            old_metadata = store.path.stat()
            real_open, real_fsync, real_replace = os.open, os.fsync, os.replace
            events = []
            fault = OSError(errno.EIO, 'private fixture write fault')

            def opened(path, flags, *args, **kwargs):
                path = Path(path)
                if path != store.path.parent:
                    self.assertEqual(path.parent, store.path.parent)
                    self.assertTrue(path.name.startswith('.state.json.'))
                    self.assertTrue(flags & os.O_EXCL)
                    self.assertTrue(flags & os.O_CREAT)
                    events.append('temp')
                return real_open(path, flags, *args, **kwargs)

            def synced(fd):
                kind = 'directory' if stat.S_ISDIR(os.fstat(fd).st_mode) else 'file'
                events.append(kind)
                if boundary == kind:
                    raise fault
                return real_fsync(fd)

            def replaced(source, target):
                self.assertEqual(Path(source).parent, store.path.parent)
                self.assertEqual(Path(target), store.path)
                events.append('replace')
                self.assertEqual(store.path.read_bytes(), old_bytes)
                if boundary == 'before_replace':
                    raise fault
                real_replace(source, target)
                if boundary == 'after_replace':
                    raise fault

            def partial_dump(data, handle, **kwargs):
                # Real bytes reach the same-directory temporary file, not target.
                handle.write('{"username":')
                handle.flush()
                events.append('partial')
                raise fault

            with ExitStack() as stack:
                stack.enter_context(patch('opikvm.state.os.open', side_effect=opened))
                stack.enter_context(patch('opikvm.state.os.fsync', side_effect=synced))
                stack.enter_context(patch('opikvm.state.os.replace', side_effect=replaced))
                if boundary == 'partial':
                    stack.enter_context(patch('opikvm.state.json.dump', side_effect=partial_dump))
                with self.assertRaises(OSError) as raised:
                    store.save(new)
                self.assertIs(raised.exception, fault)
            expected_events = {
                'partial': ['temp', 'partial'],
                'file': ['temp', 'file'],
                'before_replace': ['temp', 'file', 'replace'],
                'after_replace': ['temp', 'file', 'replace'],
                'directory': ['temp', 'file', 'replace', 'directory'],
            }
            self.assertEqual(events, expected_events[boundary])
            self.assertEqual(store.load(), new if committed else old)
            if not committed:
                self.assertEqual(store.path.read_bytes(), old_bytes)
            self.assertEqual(set(json.loads(store.path.read_text())),
                             {'username', 'password_hash', 'password_salt',
                              'onboarding_complete', 'hostname', 'schema_version'})
            self.assertEqual(list(store.path.parent.glob('.state.json.*.tmp')), [])
            metadata = store.path.stat()
            self.assertEqual(stat.S_IMODE(metadata.st_mode), 0o600)
            self.assertEqual((metadata.st_uid, metadata.st_gid),
                             (old_metadata.st_uid, old_metadata.st_gid))
            # Both recovery paths must remain usable after the injected failure.
            store.save(new)
            self.assertEqual(store.load(), new)

    def test_partial_temp_write_keeps_complete_previous_credentials(self):
        self.check_boundary('partial')

    def test_temp_file_fsync_failure_keeps_previous_credentials(self):
        self.check_boundary('file')

    def test_failed_replace_before_commit_keeps_previous_credentials(self):
        self.check_boundary('before_replace')

    def test_replace_error_after_commit_leaves_complete_new_credentials(self):
        self.check_boundary('after_replace', committed=True)

    def test_directory_fsync_failure_leaves_complete_new_credentials(self):
        # Visible atomic commit is not a claim of crash/power-loss durability.
        self.check_boundary('directory', committed=True)


class AuthenticationProcessLifecycleTests(unittest.TestCase):
    def run_phase(self, private, phase):
        repo = Path(__file__).resolve().parents[1]
        # Do not inherit KVM settings, credential stores or live environment files.
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(private), 'TMPDIR': str(private),
               'KVM_HOST': '127.0.0.1', 'KVM_STATE_PATH': str(private / 'state.json'),
               'KVM_KEYBOARD_DEVICE': str(private / 'keyboard-absent'),
               'KVM_MOUSE_DEVICE': str(private / 'mouse-absent'),
               'KVM_VIDEO_DEVICE': str(private / 'video-absent'),
               'KVM_HELPER_PATH': str(private / 'helper-absent')}
        result = subprocess.run([sys.executable, '-I', '-c', _PROCESS_PROBE,
                                 str(repo), str(private), phase], env=env,
                                cwd=str(private), capture_output=True, text=True, timeout=30)
        # No fixture cookie, password or account bytes are returned to the runner.
        self.assertEqual(result.returncode, 0, 'private lifecycle probe failed: ' + result.stderr)
        self.assertEqual(result.stderr, '')
        self.assertEqual(json.loads(result.stdout), {'phase': phase, 'passed': True})

    def test_actual_process_restart_preserves_enrollment_not_cookie_or_setup_latch(self):
        with tempfile.TemporaryDirectory() as tmp:
            private = Path(tmp)
            self.run_phase(private, 'start')
            before = (private / 'state.json').read_bytes()
            self.run_phase(private, 'restart')
            self.assertEqual((private / 'state.json').read_bytes(), before)

    def test_logout_keeps_latch_but_rotation_never_upgrades_stale_cookie(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.run_phase(Path(tmp), 'rotate')


if __name__ == '__main__':
    unittest.main()
