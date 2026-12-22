import asyncio
import os
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from opikvm.config import Settings
from opikvm.video_worker import VideoWorker


def _fixture_process_running(pid):
    """Observe the disposable Linux descendant, retaining the non-zombie contract."""
    try:
        return Path('/proc/%s/stat' % pid).read_text().split(') ',1)[1].split()[0] != 'Z'
    except (FileNotFoundError, ProcessLookupError):
        # Linux can lose the PID after opening stat but before reading it.
        return False


class ProcessLivenessFixtureTests(unittest.TestCase):
    def test_disappearance_during_stat_read_is_not_running(self):
        import errno
        with patch.object(Path, 'read_text', side_effect=ProcessLookupError(errno.ESRCH, 'No such process')):
            try:
                running = _fixture_process_running(123)
            except ProcessLookupError:
                self.fail('A disappearing disposable descendant must not break its liveness observer')
            self.assertFalse(running)

    def test_permission_denial_is_not_process_absence(self):
        with patch.object(Path, 'read_text', side_effect=PermissionError('denied')):
            with self.assertRaises(PermissionError):
                _fixture_process_running(123)

    def test_missing_stat_is_not_running(self):
        with patch.object(Path, 'read_text', side_effect=FileNotFoundError('gone')):
            self.assertFalse(_fixture_process_running(123))

    def test_live_and_zombie_states_retain_original_contract(self):
        for state, expected in [('R', True), ('S', True), ('Z', False)]:
            with self.subTest(state=state), patch.object(Path, 'read_text', return_value='123 (fixture child) ' + state + ' 1 2'):
                self.assertIs(_fixture_process_running(123), expected)

    def test_unknown_read_error_propagates(self):
        with patch.object(Path, 'read_text', side_effect=OSError('unknown read failure')):
            with self.assertRaises(OSError):
                _fixture_process_running(123)


class VideoWorkerTests(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(sys.platform == 'linux', 'Ownership observation requires Linux /proc/net/unix')
    async def test_live_listener_without_cooperative_lock_is_preserved(self):
        import socket
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'video.sock'
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            listener.bind(str(path))
            listener.listen(1)
            listener.setblocking(False)
            original = path.lstat()
            task = asyncio.create_task(VideoWorker(Settings(), str(path)).run())
            try:
                await asyncio.sleep(.08)
                self.assertTrue(task.done(), 'An unlocked live listener must not be stolen')
                self.assertIsInstance(task.exception(), RuntimeError)
                current = path.lstat()
                self.assertEqual((current.st_dev, current.st_ino), (original.st_dev, original.st_ino))
                with self.assertRaises(BlockingIOError):
                    listener.accept()  # Ownership observation must not open the feed.
                client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                client.settimeout(.5)
                try:
                    client.connect(str(path))
                    accepted, _ = listener.accept()
                    accepted.close()
                finally:
                    client.close()
            finally:
                task.cancel()
                await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 3)
                listener.close()

    async def test_genuine_stale_socket_is_recovered(self):
        import socket
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'video.sock'
            stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            stale.bind(str(path))
            stale.close()
            worker = VideoWorker(Settings(), str(path))
            task = asyncio.create_task(worker.run())
            writer = None
            try:
                await asyncio.sleep(.08)
                self.assertFalse(task.done(), 'A closed stale socket must still recover')
                reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(str(path)), 1)
                for _ in range(50):
                    if worker.clients:
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(len(worker.clients), 1)
            finally:
                if writer is not None:
                    writer.close()
                    await asyncio.wait_for(writer.wait_closed(), 2)
                task.cancel()
                await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 3)
            self.assertFalse(path.exists())
            self.assertFalse(worker.clients)

    async def test_listener_refuses_to_delete_a_non_socket_path(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'video.sock'
            path.write_bytes(b'preserve fixture file')
            task = asyncio.create_task(VideoWorker(Settings(), str(path)).run())
            try:
                await asyncio.sleep(.1)
                self.assertTrue(task.done(), 'Unexpected files must be refused, not unlinked')
                self.assertIsInstance(task.exception(), RuntimeError)
                self.assertEqual(path.read_bytes(), b'preserve fixture file')
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def test_second_worker_cannot_replace_the_active_listener(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'video.sock'
            first = VideoWorker(Settings(), str(path))
            second = VideoWorker(Settings(), str(path))
            tasks = [asyncio.create_task(first.run())]
            try:
                for _ in range(50):
                    if path.exists():
                        break
                    await asyncio.sleep(.01)
                original = path.lstat()
                tasks.append(asyncio.create_task(second.run()))
                await asyncio.sleep(.1)
                self.assertTrue(tasks[1].done(), 'A second worker must fail instead of stealing the listener')
                self.assertIsInstance(tasks[1].exception(), BlockingIOError)
                current = path.lstat()
                self.assertEqual((current.st_dev,current.st_ino), (original.st_dev,original.st_ino))
                self.assertFalse(tasks[0].done())
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    async def test_worker_shutdown_closes_subscriber_socket(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'video.sock'
            worker = VideoWorker(Settings(), str(path))
            writer = None
            with patch('opikvm.video_worker.resolve_video_device', return_value=None):
                task = asyncio.create_task(worker.run())
                try:
                    for _ in range(50):
                        if path.exists():
                            break
                        await asyncio.sleep(.01)
                    reader, writer = await asyncio.open_unix_connection(str(path))
                    for _ in range(50):
                        if worker.clients:
                            break
                        await asyncio.sleep(.01)
                    self.assertEqual(len(worker.clients), 1)
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    try:
                        eof = await asyncio.wait_for(reader.read(1), .3)
                    except asyncio.TimeoutError:
                        self.fail('Stopped worker retains an open consumer socket')
                    self.assertEqual(eof, b'')
                    self.assertFalse(worker.clients)
                    self.assertFalse(path.exists(), 'Owned listener path must be removed after shutdown')
                finally:
                    if writer is not None:
                        writer.close()
                        await writer.wait_closed()
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    await asyncio.sleep(.01)

    async def test_late_accepted_callback_after_shutdown_cannot_claim_demand(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'video.sock'
            worker = VideoWorker(Settings(), str(path))
            accepted, release = asyncio.Event(), asyncio.Event()
            handlers = []
            original = worker.client_connected
            async def delayed(reader, writer):
                accepted.set()
                await release.wait()
                await original(reader, writer)
            def callback(reader, writer):
                handlers.append(asyncio.create_task(delayed(reader, writer)))
            worker.client_connected = callback
            writer = None
            task = asyncio.create_task(worker.run())
            try:
                for _ in range(100):
                    if path.exists():
                        break
                    await asyncio.sleep(.01)
                reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(str(path)), 2)
                await asyncio.wait_for(accepted.wait(), 2)
                task.cancel()
                await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 3)
                release.set()
                await asyncio.sleep(.03)
                self.assertFalse(worker.clients, 'A late callback must not create unowned demand')
                self.assertFalse(worker._handlers)
                self.assertEqual(await asyncio.wait_for(reader.read(1), 1), b'')
                await asyncio.wait_for(asyncio.gather(*handlers), 1)
                self.assertFalse(path.exists())
            finally:
                release.set()
                if writer is not None:
                    writer.close()
                    await asyncio.wait_for(writer.wait_closed(), 2)
                for handler in handlers:
                    handler.cancel()
                await asyncio.wait_for(asyncio.gather(*handlers, return_exceptions=True), 2)
                task.cancel()
                await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 3)

    async def test_repeated_run_cancel_keeps_lock_until_all_resources_close(self):
        import fcntl
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'video.sock'
            worker = VideoWorker(Settings(), str(path))
            real_create = asyncio.create_subprocess_exec
            started, release = asyncio.Event(), asyncio.Event()
            processes = []
            writer = None
            async def delayed_create(*args, **kwargs):
                process = await real_create(*args, **kwargs)
                processes.append(process)
                started.set()
                await release.wait()
                return process
            with patch('opikvm.video_worker.resolve_video_device', return_value='/fixture-only'), \
                 patch('opikvm.video_worker.ffmpeg_command', return_value=[sys.executable, '-c', 'import time; time.sleep(30)']), \
                 patch('opikvm.video_worker.asyncio.create_subprocess_exec', side_effect=delayed_create):
                task = asyncio.create_task(worker.run())
                try:
                    for _ in range(100):
                        if path.exists():
                            break
                        await asyncio.sleep(.01)
                    reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(str(path)), 2)
                    await asyncio.wait_for(started.wait(), 2)
                    task.cancel()
                    await asyncio.sleep(.03)
                    task.cancel()
                    await asyncio.sleep(.03)
                    self.assertFalse(task.done(), 'Shutdown must retain ownership while spawn cleanup is pending')
                    with open(str(path) + '.lock', 'rb') as lock:
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    release.set()
                    with self.assertRaises(asyncio.CancelledError):
                        await asyncio.wait_for(asyncio.shield(task), 3)
                    self.assertFalse(path.exists(), 'Shutdown must remove its listener before releasing the lock')
                    self.assertFalse(worker.clients, 'Shutdown must close all consumers')
                    self.assertFalse(worker._handlers, 'Shutdown must finish consumer handlers')
                    self.assertEqual(await asyncio.wait_for(reader.read(1), 1), b'')
                    self.assertIsNotNone(processes[0].returncode)
                    self.assertFalse(Path('/proc/%s' % processes[0].pid).exists())
                    with open(str(path) + '.lock', 'rb') as lock:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    release.set()
                    for process in processes:
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        await asyncio.wait_for(process.wait(), 2)
                        process._transport.close()
                    if writer is not None:
                        writer.close()
                        await asyncio.wait_for(writer.wait_closed(), 2)
                    task.cancel()
                    await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 3)
                    handlers = tuple(worker._handlers)
                    for handler in handlers:
                        handler.cancel()
                    await asyncio.wait_for(asyncio.gather(*handlers, return_exceptions=True), 2)
                    if path.exists():
                        path.unlink()

    async def test_repeated_cancel_during_spawn_reaps_before_return(self):
        worker = VideoWorker(Settings())
        real_create = asyncio.create_subprocess_exec
        started, release = asyncio.Event(), asyncio.Event()
        processes = []
        async def delayed_create(*args, **kwargs):
            process = await real_create(*args, **kwargs)
            processes.append(process)
            started.set()
            await release.wait()
            return process
        command = [sys.executable, '-c', 'import time; time.sleep(30)']
        with patch('opikvm.video_worker.resolve_video_device', return_value='/fixture-only'), \
             patch('opikvm.video_worker.ffmpeg_command', return_value=command), \
             patch('opikvm.video_worker.asyncio.create_subprocess_exec', side_effect=delayed_create):
            task = asyncio.create_task(worker.capture_once())
            try:
                await asyncio.wait_for(started.wait(), 2)
                task.cancel()
                await asyncio.sleep(.03)
                task.cancel()
                await asyncio.sleep(.03)
                release.set()
                with self.assertRaises(asyncio.CancelledError):
                    await asyncio.wait_for(asyncio.shield(task), 3)
                self.assertIsNotNone(processes[0].returncode,
                                     'Repeated cancellation must not abandon the created child')
                self.assertFalse(Path('/proc/%s' % processes[0].pid).exists(),
                                 'The owned child must be reaped, not left as a zombie')
            finally:
                release.set()
                for process in processes:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    await asyncio.wait_for(process.wait(), 2)
                    process._transport.close()
                task.cancel()
                await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 3)

    async def test_cancel_during_spawn_still_reaps_the_created_process(self):
        worker = VideoWorker(Settings())
        real_create = asyncio.create_subprocess_exec
        started, release = asyncio.Event(), asyncio.Event()
        processes = []
        async def delayed_create(*args, **kwargs):
            process = await real_create(*args, **kwargs)
            processes.append(process)
            started.set()
            await release.wait()
            return process
        command = [sys.executable, '-c', 'import time; time.sleep(30)']
        with patch('opikvm.video_worker.resolve_video_device', return_value='/fixture-only'), \
             patch('opikvm.video_worker.ffmpeg_command', return_value=command), \
             patch('opikvm.video_worker.asyncio.create_subprocess_exec', side_effect=delayed_create):
            task = asyncio.create_task(worker.capture_once())
            try:
                await asyncio.wait_for(started.wait(), 1)
                task.cancel()
                release.set()
                with self.assertRaises(asyncio.CancelledError):
                    await asyncio.wait_for(task, 2)
                self.assertIsNotNone(processes[0].returncode, 'Cancellation during subprocess startup must not leak its process')
            finally:
                release.set()
                for process in processes:
                    if process.returncode is None:
                        os.killpg(process.pid, signal.SIGKILL)
                    await process.wait()
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    @unittest.skipUnless(sys.platform == 'linux' and hasattr(os, 'fork'), 'Native process-group probe requires Linux /proc')
    async def test_capture_cleanup_kills_a_term_resistant_descendant(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / 'child.pid'
            code = '''import os,pathlib,signal,sys,time
child = os.fork()
if child == 0:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    os.close(1)
    os.close(2)
    pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))
while True:
    time.sleep(30)
'''
            worker = VideoWorker(Settings())
            child = None
            running = _fixture_process_running
            with patch('opikvm.video_worker.resolve_video_device', return_value='/fixture-only'), \
                 patch('opikvm.video_worker.ffmpeg_command', return_value=[sys.executable,'-c',code,str(marker)]):
                task = asyncio.create_task(worker.capture_once())
                try:
                    for _ in range(100):
                        if marker.exists() and marker.read_text().strip():
                            break
                        await asyncio.sleep(.01)
                    self.assertTrue(marker.exists() and marker.read_text().strip(), 'Fixture child must actually start')
                    child = int(marker.read_text())
                    self.assertTrue(running(child))
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await asyncio.wait_for(task, 3)
                    for _ in range(50):
                        if not running(child):
                            break
                        await asyncio.sleep(.01)
                    self.assertFalse(running(child), 'Stopping only the capture leader leaks its descendant')
                finally:
                    if child is not None and running(child):
                        os.kill(child, signal.SIGKILL)
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    async def test_last_viewer_stops_blocked_capture_before_fresh_reconnect(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / 'capture.pids'
            socket_path = Path(directory) / 'video.sock'
            worker = VideoWorker(Settings(), str(socket_path))
            code = 'import os,pathlib,sys,time; p=pathlib.Path(sys.argv[1]); f=p.open("a"); f.write(str(os.getpid())+"\\n"); f.close(); time.sleep(30)'
            command = [sys.executable, '-c', code, str(marker)]
            writers = []
            def alive(pid):
                try:
                    os.kill(pid, 0)
                    return True
                except ProcessLookupError:
                    return False
            async def until(predicate):
                for _ in range(150):
                    if predicate():
                        return True
                    await asyncio.sleep(.01)
                return False
            with patch('opikvm.video_worker.resolve_video_device', return_value='/fixture-only'), \
                 patch('opikvm.video_worker.ffmpeg_command', return_value=command):
                task = asyncio.create_task(worker.run())
                try:
                    self.assertTrue(await until(socket_path.exists))
                    for _ in range(2):
                        _, writer = await asyncio.open_unix_connection(str(socket_path))
                        writers.append(writer)
                    self.assertTrue(await until(lambda: marker.exists() and bool(marker.read_text().strip())))
                    first = int(marker.read_text().strip())
                    self.assertEqual(len(worker.clients), 2)
                    writers[0].close(); await writers[0].wait_closed()
                    self.assertTrue(await until(lambda: len(worker.clients) == 1))
                    self.assertTrue(alive(first), 'The remaining viewer still needs capture')
                    writers[1].close(); await writers[1].wait_closed()
                    self.assertTrue(await until(lambda: not worker.clients))
                    self.assertTrue(await until(lambda: not alive(first)), 'Last viewer must stop a capture blocked on stdout')
                    _, writer = await asyncio.open_unix_connection(str(socket_path))
                    writers.append(writer)
                    self.assertTrue(await until(lambda: len(marker.read_text().splitlines()) == 2))
                    second = int(marker.read_text().splitlines()[1])
                    self.assertNotEqual(first, second)
                    self.assertTrue(alive(second))
                    self.assertFalse(alive(first), 'Reconnect must not create parallel producers')
                finally:
                    for writer in writers:
                        writer.close()
                    await asyncio.gather(*(w.wait_closed() for w in writers), return_exceptions=True)
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    await asyncio.sleep(.01)

    async def test_idle_listener_does_not_launch_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / 'capture.pid'
            socket_path = Path(directory) / 'video.sock'
            worker = VideoWorker(Settings(), str(socket_path))
            command = [sys.executable, '-c',
                       'import os,pathlib,sys,time; pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(30)',
                       str(marker)]
            with patch('opikvm.video_worker.resolve_video_device', return_value='/fixture-only'), \
                 patch('opikvm.video_worker.ffmpeg_command', return_value=command):
                task = asyncio.create_task(worker.run())
                try:
                    for _ in range(50):
                        if socket_path.exists():
                            break
                        await asyncio.sleep(.01)
                    self.assertTrue(socket_path.exists(), 'Lightweight listener must stay available')
                    await asyncio.sleep(.25)
                    self.assertFalse(marker.exists(), 'No viewer must mean no capture process')
                finally:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    async def test_unplugged_or_exited_capture_is_rate_limited(self):
        worker = VideoWorker(Settings())
        # Backoff matters only while a consumer actually requests capture.
        worker.clients.add(object())
        delays = []
        async def exited():
            pass
        async def stop_after_delay(delay):
            delays.append(delay)
            raise asyncio.CancelledError()
        worker.capture_once = exited
        # A bounded second call cancels the old tight loop too.
        calls = 0
        async def bounded_exited():
            nonlocal calls
            calls += 1
            if calls == 2:
                raise asyncio.CancelledError()
        worker.capture_once = bounded_exited
        with patch('opikvm.video_worker.asyncio.sleep', side_effect=stop_after_delay):
            with self.assertRaises(asyncio.CancelledError):
                await worker.capture_loop()
        self.assertTrue(delays, 'ffmpeg EOF immediately respawns without backoff')

    async def test_disconnected_viewer_is_removed(self):
        worker = VideoWorker(Settings())
        async def on_connect(reader, writer):
            await worker.client_connected(reader, writer)
        # Relative Unix paths avoid macOS sockaddr_un limits with long TMPDIR.
        with tempfile.TemporaryDirectory() as directory:
            old = os.getcwd()
            os.chdir(directory)
            server = None
            writer = None
            try:
                server = await asyncio.start_unix_server(on_connect, path='video.sock')
                reader, writer = await asyncio.open_unix_connection('video.sock')
                for _ in range(10):
                    if worker.clients:
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(len(worker.clients), 1)
                writer.close()
                await writer.wait_closed()
                for _ in range(20):
                    if not worker.clients:
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(len(worker.clients), 0, 'disconnected browser leaks a worker client')
            finally:
                if writer:
                    writer.close()
                if server:
                    server.close()
                    await server.wait_closed()
                for client in tuple(worker.clients):
                    client.close()
                await asyncio.sleep(.01)
                os.chdir(old)


if __name__ == '__main__':
    unittest.main()
