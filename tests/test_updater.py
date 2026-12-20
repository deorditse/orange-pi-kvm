"""Disposable repositories; no Internet, root, systemd or installed files required."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True, stderr=subprocess.PIPE).strip()


def make_appliance(tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    source = tmp_path / "author"
    subprocess.run(["git", "clone", str(remote), str(source)], check=True, capture_output=True)
    git(source, "config", "user.name", "Fixture")
    git(source, "config", "user.email", "fixture@example.invalid")
    git(source, "checkout", "-b", "main")
    (source / "src/opikvm").mkdir(parents=True)
    (source / "src/opikvm/app.py").write_text("VERSION = 1\n")
    for name in ('__init__.py', 'state.py'):
        shutil.copy2(Path(__file__).resolve().parents[1] / 'src/opikvm' / name,
                     source / 'src/opikvm' / name)
    (source / "systemd").mkdir()
    for name in ("opikvm", "opikvm-video"):
        (source / ("systemd/" + name + ".service")).write_text("[Service]\nExecStart=/bin/true\n")
    (source / "requirements.txt").write_text("")
    (source / "scripts").mkdir()
    (source / "scripts/update-policy.json").write_text('{"schema":1,"state_schema":1}\n')
    git(source, "add", ".")
    git(source, "commit", "-m", "initial")
    git(source, "push", "origin", "main")
    initial = git(source, "rev-parse", "HEAD")
    releases = tmp_path / "releases"
    releases.mkdir()
    old = releases / initial
    subprocess.run(["git", "clone", str(remote), str(old)], check=True, capture_output=True)
    git(old, "checkout", initial)
    current = tmp_path / "current"
    current.symlink_to(old, target_is_directory=True)
    platform = tmp_path / "platform"
    platform.mkdir()
    for name in ("opikvm", "opikvm-video"):
        (platform / (name + ".service")).write_bytes((source / ("systemd/" + name + ".service")).read_bytes())
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    (state_dir / "last-good.json").write_text(json.dumps({"sha": initial, "previous": None}))
    return {"root": tmp_path, "remote": remote, "source": source, "initial": initial,
            "releases": releases, "current": current, "platform": platform}


def commit(appliance, text="VERSION = 2\n", filename="src/opikvm/app.py"):
    source = appliance["source"]
    (source / filename).write_text(text)
    git(source, "add", ".")
    git(source, "commit", "-m", "candidate")
    git(source, "push", "origin", "main")
    return git(source, "rev-parse", "HEAD")


def engine(a):
    from opikvm.updater import Config, Updater

    class FixtureUpdater(Updater):
        def setup_epoch(self):
            return 'fixture-boot-network'

        def setup_service_active(self):
            return False

        def command(self, args, timeout=None):
            if str(args[0]).endswith('/.venv/bin/python'):
                from test_rollback_previous_credentials import fixture_migration_command
                args = fixture_migration_command(args, a['root'])
            return super().command(args, timeout=timeout)

        def git(self, *args, **kwargs):
            kwargs["transport_options"] = ["-c", "url.%s.insteadOf=%s" % (a["remote"], self.config.repository),
                                           "-c", "protocol.file.allow=always"]
            return super().git(*args, **kwargs)

        def prepare(self, release):
            self.prepared.append(release.name)
            if self.fail_prepare:
                raise RuntimeError("fixture preparation failure")
            super().validate_source(release)
            executable = release / '.venv/bin/python'
            executable.parent.mkdir(parents=True)
            executable.symlink_to(sys.executable)

        def validate_platform(self, release):
            pass  # Linux systemd-analyze is exercised on the deployment host.

        def daemon_reload(self):
            pass

        def restart(self, units):
            self.restarts.append(list(units))

        def web_state(self) -> str:
            return 'active'

        def stop_web(self):
            pass  # Disposable fixture: never call the host systemd.

        def health(self):
            if self.fail_health:
                raise RuntimeError("fixture unhealthy application")

    updater = FixtureUpdater(Config(repository="https://github.com/deorditse/orange-pi-kvm.git",
                                     checkout=a["root"] / "checkout", releases=a["releases"],
                                     current=a["current"], state_dir=a["root"] / "state",
                                     platform_dir=a["platform"], expected_uid=os.getuid()))
    updater.prepared = []
    updater.config.appliance_state = a['root'] / 'etc/opikvm/state.json'
    updater.config.credential_helper = a['root'] / 'usr/local/sbin/opikvm-helper'
    updater.restarts = []
    updater.fail_prepare = False
    updater.fail_health = False
    return updater


def state(updater):
    return json.loads((updater.config.state_dir / "status.json").read_text())


class UpdaterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.a = make_appliance(Path(self.temp.name))

    def test_candidate_state_migration_precedes_restart_and_preserves_custom_credentials(self):
        from opikvm.state import ApplianceStateStore
        updater = engine(self.a)
        store = ApplianceStateStore(updater.config.appliance_state)
        saved = store.complete_onboarding('custom-admin', 'custom-password', 'custom-host')
        store.path.chmod(0o600)
        commit(self.a)
        observed = []
        restart = updater.restart
        def capture_restart(units):
            observed.append((store.load().password_hash, store.path.stat().st_mode & 0o777))
            restart(units)
        updater.restart = capture_restart
        self.assertEqual(updater.run(), 'updated')
        self.assertEqual(observed, [(saved.password_hash, 0o640)])
        self.assertEqual(store.load().username, 'custom-admin')

    def test_real_git_fast_forward_stages_switches_and_commits(self):
        appliance = self.a
        candidate = commit(appliance)
        updater = engine(appliance)
        self.assertEqual(updater.run(), "updated")
        self.assertEqual(appliance["current"].resolve().name, candidate)
        self.assertTrue((appliance["releases"] / appliance["initial"]).exists())
        self.assertEqual(state(updater)["installed_sha"], candidate)
        self.assertEqual(state(updater)["available_sha"], candidate)
        self.assertEqual(updater.restarts, [["opikvm.service"]])
        self.assertFalse((updater.config.state_dir / "transaction.json").exists())

    def test_noop_does_not_prepare_or_restart(self):
        updater = engine(self.a)
        self.assertEqual(updater.run(), "unchanged")
        self.assertEqual(updater.restarts, [])
        self.assertEqual(updater.prepared, [])

    def test_untrusted_or_changed_source_rejected_without_activation(self):
        for violation in ("origin", "dirty", "divergence", "submodule", "hook", "writable"):
            with self.subTest(violation=violation), tempfile.TemporaryDirectory() as root:
                a = make_appliance(Path(root))
                updater = engine(a)
                self.assertEqual(updater.run(), "unchanged")
                if violation == "origin":
                    git(updater.config.checkout, "remote", "set-url", "origin", "https://evil.invalid/x.git")
                elif violation == "dirty":
                    (updater.config.checkout / "untracked").write_text("dirty")
                elif violation == "divergence":
                    git(a["source"], "checkout", "--orphan", "unrelated")
                    commit(a, "VERSION = 9\n")
                    git(a["source"], "push", "--force", "origin", "HEAD:main")
                elif violation == "submodule":
                    commit(a, "[submodule \"bad\"]\npath = bad\nurl = file:///bad\n", ".gitmodules")
                elif violation == "hook":
                    (updater.config.checkout / ".git/hooks/post-checkout").write_text("#!/bin/sh\nexit 0\n")
                else:
                    updater.config.checkout.chmod(0o777)
                self.assertEqual(updater.run(), "rejected")
                self.assertEqual(a["current"].resolve().name, a["initial"])
                self.assertEqual(updater.restarts, [])

    def test_overlapping_events_coalesce_under_real_flock(self):
        commit(self.a)
        first = engine(self.a)
        entered, finish = threading.Event(), threading.Event()
        original = first.prepare
        def slow_prepare(release):
            entered.set()
            if not finish.wait(10):
                raise RuntimeError("fixture timed out")
            original(release)
        first.prepare = slow_prepare
        result = []
        thread = threading.Thread(target=lambda: result.append(first.run()))
        thread.start()
        try:
            self.assertTrue(entered.wait(10))
            duplicate = engine(self.a)
            self.assertEqual(duplicate.run(), "busy")
            self.assertEqual(duplicate.restarts, [])
        finally:
            finish.set()
            thread.join(15)
        self.assertEqual(result, ["updated"])
        self.assertEqual(engine(self.a).run(), "unchanged")

    def test_health_is_loopback_bounded_and_independent_of_missing_devices(self):
        from opikvm.updater import Updater
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"status":"ok","video":"missing","tailscale":"offline"}')
            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        updater = engine(self.a)
        updater.HEALTH_URL = "http://127.0.0.1:%s/healthz" % server.server_port
        calls = []
        updater.command = lambda args, **kw: calls.append(args) or "active"
        Updater.health(updater)
        self.assertEqual(calls, [["systemctl", "is-active", "--quiet", "opikvm.service"],
                                 ["systemctl", "is-active", "--quiet", "opikvm-video.service"]])
        self.assertFalse(any("tailscale" in str(args) or "gadget" in str(args) for args in calls))

    def test_health_rejects_slow_drip_success_at_absolute_deadline(self):
        from opikvm.updater import Updater
        import time
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'{"status":"ok"}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    for byte in body:
                        self.wfile.write(bytes([byte]))
                        self.wfile.flush()
                        time.sleep(0.03)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        updater = engine(self.a)
        updater.config.health_timeout = 0.1
        updater.HEALTH_URL = "http://127.0.0.1:%s/healthz" % server.server_port
        updater.command = lambda *args, **kwargs: "active"
        started = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, "health deadline exceeded"):
            Updater.health(updater)
        self.assertLess(time.monotonic() - started, 0.25)

    def test_health_deadline_covers_slow_drip_status_line_and_headers(self):
        from opikvm.updater import Updater
        import time
        for phase in ("status", "headers"):
            with self.subTest(phase=phase):
                class Handler(BaseHTTPRequestHandler):
                    def do_GET(self):
                        status = b"HTTP/1.0 200 OK\r\n"
                        headers = b"Content-Length: 15\r\n\r\n"
                        try:
                            if phase == "headers":
                                self.wfile.write(status)
                                self.wfile.flush()
                            for byte in status if phase == "status" else headers:
                                self.wfile.write(bytes([byte]))
                                self.wfile.flush()
                                time.sleep(0.02)
                            if phase == "status":
                                self.wfile.write(headers)
                            self.wfile.write(b'{"status":"ok"}')
                            self.wfile.flush()
                        except (BrokenPipeError, ConnectionResetError):
                            pass
                    def log_message(self, *args):
                        pass
                server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                updater = engine(self.a)
                updater.config.health_timeout = 0.1
                updater.HEALTH_URL = "http://127.0.0.1:%s/healthz" % server.server_port
                updater.command = lambda *args, **kwargs: "active"
                started = time.monotonic()
                try:
                    with self.assertRaisesRegex(RuntimeError, "health deadline exceeded"):
                        Updater.health(updater)
                    self.assertLess(time.monotonic() - started, 0.25)
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join()

    def test_cli_has_isolated_runner_arguments_and_strict_config(self):
        from opikvm.updater import load_config
        config = self.a["root"] / "config.json"
        config.write_text('{"repository":"https://github.com/deorditse/orange-pi-kvm.git"}')
        loaded = load_config(config, expected_uid=os.getuid(), status_gid=os.getgid())
        self.assertEqual(loaded.repository, "https://github.com/deorditse/orange-pi-kvm.git")
        config.write_text('{"repository":"https://github.com/deorditse/orange-pi-kvm.git","checkout":"/home/user/repo"}')
        with self.assertRaises(ValueError):
            load_config(config, expected_uid=os.getuid(), status_gid=os.getgid())
        result = subprocess.run([sys.executable, "-I", str(Path(__file__).resolve().parents[1] / "src/opikvm/updater.py"), "--help"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn("--finalize-bootstrap", result.stdout)
        self.assertIn("--recover", result.stdout)

    def test_command_deadline_kills_descendant_processes_not_only_parent(self):
        import time
        updater = engine(self.a)
        marker = self.a["root"] / "orphan-executed"
        child = "import time,pathlib; time.sleep(0.5); pathlib.Path(%r).write_text('orphan')" % str(marker)
        parent = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',%r]); time.sleep(10)" % child
        with self.assertRaises(subprocess.TimeoutExpired):
            updater.command([sys.executable, "-c", parent], timeout=0.1)
        time.sleep(0.7)
        self.assertFalse(marker.exists())

    def test_restart_never_pulls_in_network_or_gadget_dependencies(self):
        from opikvm.updater import Updater
        updater = engine(self.a)
        calls = []
        updater.command = lambda *args, **kwargs: calls.append(args[0]) or ""
        Updater.restart(updater, ["opikvm.service"])
        self.assertIn("--job-mode=ignore-dependencies", calls[0])

    def test_foreign_git_configuration_is_rejected_before_it_executes(self):
        updater = engine(self.a)
        updater.run()
        marker = self.a["root"] / "executed"
        hook = self.a["root"] / "fsmonitor"
        hook.write_text("#!/bin/sh\ntouch '%s'\n" % marker)
        hook.chmod(0o755)
        git(updater.config.checkout, "config", "core.fsmonitor", str(hook))
        self.assertEqual(updater.run(), "rejected")
        self.assertFalse(marker.exists())

    def test_video_hardware_dependency_change_restarts_video_only_alongside_web(self):
        commit(self.a, "DEVICE = None\n", "src/opikvm/hardware.py")
        updater = engine(self.a)
        self.assertEqual(updater.run(), "updated")
        self.assertEqual(updater.restarts, [["opikvm.service", "opikvm-video.service"]])

    def test_health_failure_is_bounded_even_when_loopback_unavailable(self):
        from opikvm.updater import Updater
        import time
        updater = engine(self.a)
        updater.config.health_timeout = 0.1
        updater.HEALTH_URL = "http://127.0.0.1:1/healthz"
        updater.command = lambda *args, **kwargs: "active"
        started = time.monotonic()
        with self.assertRaises(RuntimeError):
            Updater.health(updater)
        self.assertLess(time.monotonic() - started, 1)

    def test_subprocess_environment_cannot_inherit_user_code_or_transport_overrides(self):
        from unittest.mock import patch
        updater = engine(self.a)
        with patch.dict(os.environ, {"PATH":"/user/writable/bin", "PYTHONPATH":"/user/code", "GIT_SSL_NO_VERIFY":"1"}):
            value = updater.command([sys.executable, "-c", "import os,json; print(json.dumps(dict(os.environ)))"])
        env = json.loads(value)
        self.assertEqual(env["PATH"], "/usr/sbin:/usr/bin:/sbin:/bin")
        self.assertNotIn("PYTHONPATH", env)
        self.assertNotIn("GIT_SSL_NO_VERIFY", env)

    def test_platform_outside_allowlist_requires_explicit_installer(self):
        commit(self.a, "#!/bin/sh\nexit 0\n", "scripts/install.sh")
        updater = engine(self.a)
        self.assertEqual(updater.run(), "rejected")
        self.assertEqual(updater.prepared, [])
        self.assertIn("installer", state(updater)["error"])

    def test_restrictive_umask_still_makes_release_readable_to_runtime_user(self):
        commit(self.a)
        updater = engine(self.a)
        previous = os.umask(0o077)
        try:
            self.assertEqual(updater.run(), "updated")
        finally:
            os.umask(previous)
        release = self.a["current"].resolve()
        self.assertEqual((release / "src/opikvm").stat().st_mode & 0o777, 0o555)
        self.assertEqual((release / "src/opikvm/app.py").stat().st_mode & 0o777, 0o444)

    def test_missing_bootstrap_commit_refuses_routine_update(self):
        (self.a["root"] / "state/last-good.json").unlink()
        commit(self.a)
        updater = engine(self.a)
        self.assertEqual(updater.run(), "rejected")
        self.assertEqual(updater.prepared, [])

    def test_syntax_error_fails_real_preparation_without_switch(self):
        commit(self.a, "def broken(:\n")
        updater = engine(self.a)
        self.assertEqual(updater.run(), "failed")
        self.assertEqual(self.a["current"].resolve().name, self.a["initial"])
        self.assertEqual(updater.restarts, [])

    def test_boot_recovery_does_not_restart_or_fetch(self):
        candidate = commit(self.a, "[Service]\nExecStart=/bin/false\n", "systemd/opikvm.service")
        updater = engine(self.a)
        original = updater.write_platform
        def interrupted_platform(name, data, mode=0o644):
            original(name, data, mode)
            raise KeyboardInterrupt("power loss before pointer switch")
        updater.write_platform = interrupted_platform
        with self.assertRaises(KeyboardInterrupt):
            updater.run()
        self.assertEqual(self.a["current"].resolve().name, self.a["initial"])
        self.a["remote"].rename(self.a["root"] / "offline.git")
        restarted = engine(self.a)
        restarted.fail_health = True  # Boot recovery must not probe unstarted services.
        self.assertEqual(restarted.run("recover"), "recovered")
        self.assertEqual(restarted.restarts, [])
        self.assertEqual(state(restarted)["failed_sha"], candidate)
        self.assertEqual((self.a["platform"] / "opikvm.service").read_text(), "[Service]\nExecStart=/bin/true\n")

    def test_power_loss_after_commit_does_not_roll_back_healthy_candidate(self):
        candidate = commit(self.a)
        updater = engine(self.a)
        def interrupted_clear():
            raise KeyboardInterrupt("power loss after healthy commit")
        updater.clear_transaction = interrupted_clear
        with self.assertRaises(KeyboardInterrupt):
            updater.run()
        restarted = engine(self.a)
        self.assertEqual(restarted.run("recover"), "updated")
        self.assertEqual(self.a["current"].resolve().name, candidate)
        self.assertEqual(restarted.restarts, [])

    def test_boot_recovery_does_not_depend_on_mutable_source_checkout(self):
        commit(self.a)
        updater = engine(self.a)
        def power_loss():
            raise KeyboardInterrupt()
        updater.health = power_loss
        with self.assertRaises(KeyboardInterrupt):
            updater.run()
        (updater.config.checkout / ".git/HEAD").unlink()
        restarted = engine(self.a)
        self.assertEqual(restarted.run("recover"), "recovered")
        self.assertEqual(self.a["current"].resolve().name, self.a["initial"])

    def test_startup_restore_failure_is_visible_and_retains_transaction(self):
        commit(self.a, "[Service]\nExecStart=/bin/false\n", "systemd/opikvm.service")
        updater = engine(self.a)
        def power_loss():
            raise KeyboardInterrupt()
        updater.health = power_loss
        with self.assertRaises(KeyboardInterrupt):
            updater.run()
        restarted = engine(self.a)
        def fail_restore(*args, **kwargs):
            raise OSError("fixture read-only platform")
        restarted.write_platform = fail_restore
        self.assertEqual(restarted.run("recover"), "rollback_failed")
        self.assertTrue(state(restarted)["rollback_error"])
        self.assertEqual(state(restarted)["installed_sha"], self.a["initial"])
        self.assertTrue((restarted.config.state_dir / "transaction.json").exists())

    def test_commands_ignore_writable_caller_directory(self):
        updater = engine(self.a)
        caller = self.a["root"] / "writable-caller"
        caller.mkdir()
        previous = Path.cwd()
        try:
            os.chdir(caller)
            actual = updater.command([sys.executable, "-I", "-c", "import os; print(os.getcwd())"])
        finally:
            os.chdir(previous)
        self.assertEqual(actual, "/")

    def test_real_preparation_cannot_import_caller_venv_or_pip_modules(self):
        from opikvm.updater import Updater
        for module in ("venv", "pip"):
            with self.subTest(module=module), tempfile.TemporaryDirectory() as root:
                root = Path(root)
                release = root / "release"
                (release / "src/opikvm").mkdir(parents=True)
                (release / "src/opikvm/app.py").write_text("VERSION = 1\n")
                (release / "requirements.txt").write_text("")
                caller = root / "writable-caller"
                caller.mkdir()
                marker = root / "CWD_HIJACK"
                (caller / (module + ".py")).write_text(
                    "from pathlib import Path\nPath(%r).write_text('executed')\n" % str(marker))
                updater = engine(self.a)
                calls = []
                command = updater.command
                def record(args, **kwargs):
                    calls.append([str(arg) for arg in args])
                    return command(args, **kwargs)
                updater.command = record
                previous = Path.cwd()
                error = None
                try:
                    os.chdir(caller)
                    Updater.prepare(updater, release)
                except (RuntimeError, OSError) as exc:
                    error = exc
                finally:
                    os.chdir(previous)
                self.assertFalse(marker.exists(), module + " imported from writable caller directory")
                self.assertIsNone(error)
                self.assertEqual(calls[0][1:4], ["-I", "-m", "venv"])
                self.assertEqual(calls[1][1:4], ["-I", "-m", "pip"])

    def test_real_system_python_venv_preparation_runs_without_network_dependencies(self):
        from opikvm.updater import Updater
        commit(self.a)
        updater = engine(self.a)
        updater.prepare = lambda release: Updater.prepare(updater, release)
        self.assertEqual(updater.run(), "updated")
        python = self.a["current"].resolve() / ".venv/bin/python"
        result = subprocess.run([str(python), "-I", "-c", "import sys; print(sys.prefix)"], capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), str(self.a["current"].resolve() / ".venv"))

    def test_bootstrap_refuses_user_writable_release_source(self):
        updater = engine(self.a)
        (self.a["current"].resolve() / "src/opikvm/app.py").chmod(0o666)
        with self.assertRaises(RuntimeError):
            updater.finalize_bootstrap()

    def test_bootstrap_requires_health_and_sets_private_status_permissions(self):
        updater = engine(self.a)
        (updater.config.state_dir / "last-good.json").unlink()
        updater.fail_health = True
        with self.assertRaises(RuntimeError):
            updater.finalize_bootstrap()
        self.assertFalse((updater.config.state_dir / "last-good.json").exists())
        updater.fail_health = False
        self.assertEqual(updater.finalize_bootstrap(), "bootstrapped")
        self.assertEqual(state(updater)["installed_sha"], self.a["initial"])
        self.assertEqual((updater.config.state_dir / "status.json").stat().st_mode & 0o777, 0o640)

    def test_incompatible_state_schema_rejected_before_preparation(self):
        commit(self.a, '{"schema":1,"state_schema":99}', "scripts/update-policy.json")
        updater = engine(self.a)
        self.assertEqual(updater.run(), "rejected")
        self.assertEqual(updater.prepared, [])
        self.assertEqual(self.a["current"].resolve().name, self.a["initial"])

    def test_successful_releases_are_readonly_and_keep_one_previous(self):
        updater = engine(self.a)
        one = commit(self.a)
        self.assertEqual(updater.run(), "updated")
        two = commit(self.a, "VERSION = 3\n")
        self.assertEqual(updater.run(), "updated")
        self.assertFalse((self.a["releases"] / self.a["initial"]).exists())
        self.assertTrue((self.a["releases"] / one).is_dir())
        self.assertEqual((self.a["releases"] / two / "src/opikvm/app.py").stat().st_mode & 0o222, 0)

    def test_prepare_failure_never_changes_current_and_can_retry(self):
        candidate = commit(self.a)
        updater = engine(self.a)
        updater.fail_prepare = True
        self.assertEqual(updater.run(), "failed")
        self.assertEqual(self.a["current"].resolve().name, self.a["initial"])
        self.assertEqual(updater.restarts, [])
        updater.fail_prepare = False
        self.assertEqual(updater.run(), "updated")
        self.assertEqual(self.a["current"].resolve().name, candidate)

    def test_health_failure_restores_pointer_and_exact_platform_bytes(self):
        old = (self.a["platform"] / "opikvm.service").read_bytes()
        candidate = commit(self.a, "[Service]\nExecStart=/bin/false\n", "systemd/opikvm.service")
        updater = engine(self.a)
        checked = []
        def candidate_unhealthy():
            checked.append(self.a["current"].resolve().name)
            self.assertTrue((updater.config.state_dir / "transaction.json").exists())
            if checked[-1] == candidate:
                raise RuntimeError("candidate unhealthy")
        updater.health = candidate_unhealthy
        self.assertEqual(updater.run(), "rolled_back")
        self.assertEqual(checked, [candidate, self.a["initial"]])
        self.assertEqual(self.a["current"].resolve().name, self.a["initial"])
        self.assertEqual((self.a["platform"] / "opikvm.service").read_bytes(), old)
        self.assertEqual(state(updater)["failed_sha"], candidate)
        self.assertEqual(updater.restarts, [["opikvm.service"], ["opikvm.service"]])
        self.assertFalse((updater.config.state_dir / "transaction.json").exists())

    def test_unhealthy_restored_release_retains_journal_and_reports_rollback_failure(self):
        candidate = commit(self.a)
        updater = engine(self.a)
        updater.fail_health = True
        self.assertEqual(updater.run(), "rollback_failed")
        self.assertEqual(self.a["current"].resolve().name, self.a["initial"])
        self.assertEqual(state(updater)["failed_sha"], candidate)
        self.assertTrue(state(updater)["rollback_error"])
        self.assertTrue((updater.config.state_dir / "transaction.json").exists())

    def test_interrupted_activation_recovers_before_fetch(self):
        candidate = commit(self.a, "[Service]\nExecStart=/bin/false\n", "systemd/opikvm.service")
        updater = engine(self.a)
        def power_loss():
            raise KeyboardInterrupt("simulated power loss after switch")
        updater.health = power_loss
        with self.assertRaises(KeyboardInterrupt):
            updater.run()
        self.assertEqual(self.a["current"].resolve().name, candidate)
        restarted = engine(self.a)
        self.assertEqual(restarted.recover(), "recovered")
        self.assertEqual(self.a["current"].resolve().name, self.a["initial"])
        self.assertEqual((self.a["platform"] / "opikvm.service").read_text(), "[Service]\nExecStart=/bin/true\n")
        self.assertEqual(state(restarted)["installed_sha"], self.a["initial"])

    def test_offline_is_distinct_nonfatal_and_preserves_current(self):
        updater = engine(self.a)
        updater.run()
        self.a["remote"].rename(self.a["root"] / "offline.git")
        self.assertEqual(updater.run(), "offline")
        self.assertEqual(state(updater)["last_check"], "offline")
        self.assertEqual(self.a["current"].resolve().name, self.a["initial"])
