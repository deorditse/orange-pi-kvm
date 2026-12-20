"""Disposable native TLS fixtures: never issue or touch installed services."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

DOMAIN = "orangepizero2w.taila06ad9.ts.net"

class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def engine(self):
        from opikvm.tls_lifecycle import Lifecycle
        root = self.root
        class Fixture(Lifecycle):
            def trusted(self, path, private=False):
                # Disposable root replaces ownership boundary, never production UID.
                path = Path(path)
                if path == root or root in path.parents:
                    for p in (path, *path.parents):
                        if p == root.parent:
                            break
                        s = p.lstat()
                        if p.is_symlink() or s.st_mode & 0o022 or (private and p == path and s.st_mode & 0o077):
                            raise ValueError("unsafe_path")
                    return
                return super().trusted(path, private)
            def daemon(self):
                return self.identity
            def boot_id(self):
                return "00000000-0000-0000-0000-000000000001"
        e = Fixture()
        e.base = root / "etc"
        e.state = root / "state"
        e.update = root / "update"
        e.lock = root / "tls.lock"
        for p in (e.base, e.state, e.update):
            p.mkdir(exist_ok=True, mode=0o755)
        e.identity = {"BackendState":"Running", "Self":{"DNSName":DOMAIN+"."}, "CertDomains":[DOMAIN]}
        return e

    def test_missing_consent_waits_without_daemon_or_issuance(self):
        e = self.engine()
        e.daemon = lambda: self.fail("no daemon call before consent")
        self.assertEqual(e.run(), "waiting")
        s = json.loads((e.state / "status.json").read_text())
        self.assertEqual(s["error"], "consent_required")
        self.assertEqual(s["version"], 1)
        self.assertNotIn("fingerprint", s)

    def consent(self, e, **changes):
        data = dict(version=1, domain=DOMAIN, consent=True)
        data.update(changes)
        (e.base / "config.json").write_text(json.dumps(data))
        (e.base / "config.json").chmod(0o600)

    def test_exact_consent_and_fresh_own_identity_fail_closed(self):
        for changes in ({"domain":"foreign.ts.net"}, {"consent":False}, {"version":True}, {"extra":1}):
            e = self.engine()
            self.consent(e, **changes)
            self.assertEqual(e.run(), "waiting")
            self.assertEqual(json.loads((e.state / "status.json").read_text())["error"], "consent_required")
        e = self.engine()
        self.consent(e)
        e.identity["Self"]["DNSName"] = "foreign.ts.net."
        self.assertEqual(e.run(), "waiting")
        self.assertEqual(json.loads((e.state / "status.json").read_text())["error"], "identity_mismatch")
        e.identity["Self"]["DNSName"] = DOMAIN+"."
        e.identity["CertDomains"] = ["foreign.ts.net"]
        self.assertEqual(e.run(), "waiting")
        self.assertEqual(json.loads((e.state / "status.json").read_text())["error"], "identity_mismatch")
        e.identity["CertDomains"] = [DOMAIN]
        e.identity["BackendState"] = "NeedsLogin"
        self.assertEqual(e.run(), "waiting")
        self.assertEqual(json.loads((e.state / "status.json").read_text())["error"], "daemon_unavailable")

    def test_root_boundary_never_accepts_user_owned_config(self):
        from opikvm.tls_lifecycle import Lifecycle
        e = Lifecycle()
        with self.assertRaisesRegex(ValueError, "unsafe_path"):
            e.trusted(self.root)

    def test_command_is_sanitized_bounded_and_kills_descendants(self):
        import sys
        import time
        from opikvm.tls_lifecycle import Lifecycle
        e = self.engine()
        os.environ["TLS_UNTRUSTED"] = "secret"
        self.addCleanup(os.environ.pop, "TLS_UNTRUSTED", None)
        result = e.command([sys.executable, "-c", "import os;print(os.getcwd());print(os.environ.get('TLS_UNTRUSTED','absent'))"])
        self.assertEqual(result.strip(), b"/\nabsent")
        marker = self.root / "orphan"
        child = "import time,pathlib;time.sleep(.4);pathlib.Path(%r).write_text('bad')" % str(marker)
        parent = "import subprocess,sys,time;subprocess.Popen([sys.executable,'-c',%r]);time.sleep(10)" % child
        started = time.monotonic()
        with self.assertRaisesRegex(ValueError, "command_timeout"):
            e.command([sys.executable, "-c", parent], timeout=.08)
        self.assertLess(time.monotonic()-started, .6)
        time.sleep(.5)
        self.assertFalse(marker.exists())
        with self.assertRaisesRegex(ValueError, "command_failed"):
            e.command([sys.executable, "-c", "import sys;print('secret');sys.exit(2)"])
        self.assertEqual(Lifecycle.total_timeout, 180)

    def test_daemon_and_issuance_use_fixed_absolute_argv(self):
        from opikvm.tls_lifecycle import Lifecycle
        e = self.engine()
        calls = []
        e.command = lambda argv, **kw: calls.append((argv,kw)) or b'{"BackendState":"Running"}'
        self.assertEqual(Lifecycle.daemon(e), {"BackendState":"Running"})
        e.issue(self.root)
        self.assertEqual(calls[0][0], ["/usr/bin/tailscale", "status", "--json"])
        self.assertEqual(calls[1][0], ["/usr/bin/tailscale", "cert", "--cert-file", str(self.root / "certificate.pem"), "--key-file", str(self.root / "key.pem"), DOMAIN])

    def certificates(self):
        import shutil
        d = self.root / "fixtures"
        d.mkdir(exist_ok=True, mode=0o700)
        if (d / "ca.pem").exists():
            return d
        def openssl(*args):
            subprocess.run(["/usr/bin/openssl", *map(str,args)], cwd=str(d), check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-subj", "/CN=Disposable Fixture CA", "-days", "90")
        for name, san, days in (("good", DOMAIN, "60"), ("renew", DOMAIN, "2"), ("wrong", "foreign.ts.net", "60")):
            openssl("req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", name+".key", "-out", name+".csr", "-subj", "/CN="+san)
            (d / "extensions").write_text("subjectAltName=DNS:"+san+"\nbasicConstraints=CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n")
            openssl("x509", "-req", "-in", name+".csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-out", name+".pem", "-days", days, "-extfile", "extensions")
        return d

    def pair(self, e, name="good"):
        d = self.certificates()
        e.ca_file = d / "ca.pem"
        target = self.root / ("pair-"+name)
        target.mkdir(exist_ok=True, mode=0o700)
        (target / "certificate.pem").write_bytes((d / (name+".pem")).read_bytes())
        (target / "key.pem").write_bytes((d / (name+".key")).read_bytes())
        (target / "key.pem").chmod(0o600)
        return target

    def test_real_chain_exact_SAN_key_validity_fingerprint_and_permissions(self):
        import time
        e = self.engine()
        p = self.pair(e)
        result = e.validate_pair(p)
        der = subprocess.check_output(["/usr/bin/openssl", "x509", "-in", str(p / "certificate.pem"), "-outform", "DER"])
        self.assertEqual(result["fingerprint"], hashlib.sha256(der).hexdigest())
        self.assertGreater(result["not_after"], time.time()+50*86400)
        with self.assertRaises(ValueError):
            e.validate_pair(self.pair(e, "wrong"))
        (p / "key.pem").write_bytes((self.certificates() / "wrong.key").read_bytes())
        with self.assertRaises(ValueError):
            e.validate_pair(p)
        (p / "key.pem").write_bytes((self.certificates() / "good.key").read_bytes())
        (p / "key.pem").chmod(0o644)
        with self.assertRaisesRegex(ValueError, "unsafe_path"):
            e.validate_pair(p)
        (p / "key.pem").chmod(0o600)
        e.ca_file = Path("/etc/ssl/certs/ca-certificates.crt")
        with self.assertRaises(ValueError):
            e.validate_pair(p)
        e.ca_file = self.certificates() / "ca.pem"
        e.now = lambda: time.time()+100*86400
        with self.assertRaises(ValueError):
            e.validate_pair(p)

    def test_outer_update_lock_precedes_tls_and_pending_journals_deny(self):
        import fcntl
        e = self.engine()
        self.consent(e)
        # A contended outer lock must not even create the inner lock.
        with (e.update / "update.lock").open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(e.run(), "busy")
            self.assertFalse(e.lock.exists())
        for name in ("transaction.json", "installer-transaction.json"):
            journal = e.update / name
            journal.write_text("{}")
            self.assertEqual(e.run(), "waiting")
            self.assertEqual(json.loads((e.state / "status.json").read_text())["error"], "update_pending")
            journal.unlink()
        with e.lock.open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(e.run(), "busy")
        (e.update / "update.lock").unlink()
        (e.update / "update.lock").symlink_to(self.root / "victim")
        with self.assertRaisesRegex(ValueError, "unsafe_path"):
            e.run()

    def adapter(self, e, name="good"):
        import shutil
        d = self.certificates()
        e.ca_file = d / "ca.pem"
        e.issued = []
        e.events = []
        def issue(target):
            e.issued.append(target)
            shutil.copyfile(d / (name+".pem"), target / "certificate.pem")
            shutil.copyfile(d / (name+".key"), target / "key.pem")
            (target / "key.pem").chmod(0o600)
        e.issue = issue
        e.nginx_test = lambda: e.events.append("test")
        e.reload = lambda: e.events.append("reload")
        def readback(expected):
            e.events.append("readback")
            self.assertEqual(e.active().parent.name, e.issued[-1].name)
            self.assertEqual(expected, e.validate_pair(e.active().parent)["fingerprint"])
        e.readback = readback
        e.default_readback = lambda expected=None: "d"*64

    def test_complete_pair_activation_publishes_only_after_exact_readback(self):
        e = self.engine()
        self.consent(e)
        self.adapter(e)
        self.assertEqual(e.run(), "ready")
        self.assertEqual(e.events, ["test", "reload", "readback"])
        active = e.active()
        self.assertEqual(active.name, "server.conf")
        self.assertEqual(active.parent.parent, e.base / "versions")
        self.assertEqual((active.parent / "key.pem").stat().st_mode & 0o777, 0o600)
        conf = active.read_text()
        self.assertIn("server_name "+DOMAIN+";", conf)
        self.assertIn("ssl_certificate "+str(active.parent / "certificate.pem")+";", conf)
        self.assertIn("proxy_set_header X-Forwarded-Proto https;", conf)
        self.assertIn("proxy_set_header X-Real-IP $remote_addr;", conf)
        self.assertNotIn("default_server", conf)
        self.assertNotIn("/etc/opikvm/tls.", conf)
        s = json.loads((e.state / "status.json").read_text())
        self.assertEqual(s["phase"], "ready")
        self.assertEqual(s["boot_id"], e.boot_id())
        self.assertEqual(len(s["fingerprint"]), 64)
        self.assertEqual((e.state / "status.json").stat().st_mode & 0o777, 0o644)
        self.assertFalse((e.state / "transaction.json").exists())

    def test_candidate_failure_restores_exact_old_selection_and_retained_health(self):
        for boundary in ("nginx_test", "reload", "readback"):
            with self.subTest(boundary=boundary):
                e = self.engine()
                self.consent(e)
                self.adapter(e, "renew")
                self.assertEqual(e.run(), "ready")
                previous = e.active()
                old_pair = e.validate_pair(previous.parent)
                attempts = []
                original = getattr(e, boundary)
                def fail_once(*args):
                    if boundary == "readback" and e.active() == previous and not attempts:
                        return None  # The initial retained-leaf reconciliation is healthy.
                    attempts.append(1)
                    if len(attempts) == 1:
                        raise ValueError("injected_secret_message")
                    if boundary != "readback":
                        return original(*args)
                setattr(e, boundary, fail_once)
                if boundary != "readback":
                    e.readback = lambda fp: self.assertEqual(fp, old_pair["fingerprint"])
                self.assertEqual(e.run(), "ready")
                self.assertEqual(e.active(), previous)
                s = json.loads((e.state / "status.json").read_text())
                self.assertEqual(s["fingerprint"], old_pair["fingerprint"])
                self.assertEqual(s["error"], "activation_failed")
                self.assertNotIn("injected_secret", json.dumps(s))
                self.assertFalse((e.state / "transaction.json").exists())
                # Clear fixture state for next independent scenario.
                import shutil
                for p in (e.base, e.state, e.update):
                    shutil.rmtree(p)

    def test_failed_first_activation_restores_absent_include_and_default_identity(self):
        e = self.engine()
        self.consent(e)
        self.adapter(e)
        observed = []
        e.default_readback = lambda expected=None: observed.append(expected) or "d"*64
        e.readback = lambda fp: (_ for _ in ()).throw(ValueError("bad_leaf"))
        self.assertEqual(e.run(), "failed")
        self.assertIsNone(e.active())
        self.assertEqual(observed, [None, "d"*64])
        self.assertEqual(json.loads((e.state / "status.json").read_text())["error"], "activation_failed")

    def test_existing_long_lived_pair_reconciles_boot_without_issuance(self):
        e = self.engine()
        self.consent(e)
        self.adapter(e)
        self.assertEqual(e.run(), "ready")
        current = e.active()
        pair = e.validate_pair(current.parent)
        e.issue = lambda p: self.fail("long lived pair must not renew")
        e.readback = lambda fp: self.assertEqual(fp, pair["fingerprint"])
        e.boot_id = lambda: "00000000-0000-0000-0000-000000000002"
        self.assertEqual(e.run(), "ready")
        self.assertEqual(e.active(), current)
        self.assertEqual(json.loads((e.state / "status.json").read_text())["boot_id"], e.boot_id())
        e.readback = lambda fp: (_ for _ in ()).throw(ValueError("not_served"))
        self.assertEqual(e.run(), "failed")
        self.assertNotEqual(json.loads((e.state / "status.json").read_text())["phase"], "ready")

    def test_renewal_failure_retains_valid_pair_and_hour_cooldown(self):
        import time
        e = self.engine()
        self.consent(e)
        self.adapter(e, "renew")
        self.assertEqual(e.run(), "ready")
        previous = e.active()
        pair = e.validate_pair(previous.parent)
        e.readback = lambda fp: self.assertEqual(fp, pair["fingerprint"])
        calls = []
        def fail(target):
            calls.append(target)
            raise ValueError("secret_network_output")
        e.issue = fail
        self.assertEqual(e.run(), "ready")
        s = json.loads((e.state / "status.json").read_text())
        self.assertEqual(s["error"], "issuance_failed")
        self.assertGreaterEqual(s["retry_at"], int(time.time())+3599)
        self.assertEqual(e.active(), previous)
        self.assertEqual(e.run(), "ready")
        self.assertEqual(len(calls), 1)

    def test_post_switch_io_failure_never_republishes_unserved_old_pair(self):
        import shutil
        for boundary in ('journal_unlink', 'state_fsync', 'retry_commit'):
            with self.subTest(boundary=boundary):
                for directory in (self.root / 'etc', self.root / 'state', self.root / 'update'):
                    if directory.exists():
                        shutil.rmtree(directory)
                e = self.engine()
                self.consent(e)
                self.adapter(e, 'renew')
                self.assertEqual(e.run(), 'ready')
                previous = e.active()
                served = [e.validate_pair(previous.parent)['fingerprint']]
                self.adapter(e, 'good')
                e.reload = lambda: served.__setitem__(0, e.validate_pair(e.active().parent)['fingerprint'])
                e.readback = lambda expected: self.assertEqual(expected, served[0])
                journal = e.state / 'transaction.json'
                injected = []
                original_unlink, original_sync, original_retry = Path.unlink, e.sync, e.set_retry
                def unlink(path, *args, **kwargs):
                    if boundary == 'journal_unlink' and path == journal and not injected:
                        injected.append(True)
                        raise OSError('injected final journal unlink')
                    return original_unlink(path, *args, **kwargs)
                def sync(path):
                    if (boundary == 'state_fsync' and path == e.state and not journal.exists()
                            and e.active() != previous and not injected):
                        injected.append(True)
                        raise OSError('injected final directory sync')
                    return original_sync(path)
                def retry(value):
                    if boundary == 'retry_commit' and value == 0 and not injected:
                        injected.append(True)
                        raise OSError('injected cooldown finalization')
                    return original_retry(value)
                e.sync, e.set_retry = sync, retry
                with patch.object(Path, 'unlink', unlink):
                    e.run()
                status = json.loads((e.state / 'status.json').read_text())
                self.assertEqual(injected, [True])
                self.assertNotEqual(e.active(), previous)
                self.assertTrue(status['phase'] != 'ready' or status['fingerprint'] == served[0],
                                'Metadata must identify the served leaf or remain unready')
                if boundary in ('journal_unlink', 'state_fsync'):
                    self.assertNotEqual(status['phase'], 'ready')
                    self.assertTrue(journal.exists(), 'Uncertain activation needs recovery evidence')
                    e.daemon = lambda: self.fail('Recovery must not consult the daemon')
                    self.assertEqual(e.run(), 'ready')
                    self.assertEqual(e.active(), previous)
                    recovered = json.loads((e.state / 'status.json').read_text())
                    self.assertEqual(recovered['fingerprint'], served[0])
                    self.assertFalse(journal.exists())
                for directory in (e.base, e.state, e.update):
                    shutil.rmtree(directory)

    def test_first_issuance_failure_cooldown_survives_worker_restart(self):
        e = self.engine()
        self.consent(e)
        self.adapter(e)
        e.issue = lambda target: (_ for _ in ()).throw(ValueError("secret"))
        self.assertEqual(e.run(), "failed")
        retry = json.loads((e.state / "status.json").read_text())["retry_at"]
        again = self.engine()
        self.adapter(again)
        again.issue = lambda p: self.fail("persisted cooldown must block")
        self.assertEqual(again.run(), "failed")
        self.assertEqual(json.loads((again.state / "status.json").read_text())["retry_at"], retry)

    def test_interrupted_activation_reconciles_old_pair_before_any_new_work(self):
        e = self.engine()
        self.consent(e)
        self.adapter(e, "renew")
        self.assertEqual(e.run(), "ready")
        previous = e.active()
        class PowerLoss(BaseException):
            pass
        def interrupted():
            raise PowerLoss()
        e.reload = interrupted
        with self.assertRaises(PowerLoss):
            e.run()
        self.assertNotEqual(e.active(), previous)
        self.assertTrue((e.state / "transaction.json").exists())
        # Recovery is offline and must not consult consent/daemon/network issuance.
        e.daemon = lambda: self.fail("recovery should precede daemon observation")
        e.issue = lambda p: self.fail("recovery should not issue")
        e.reload = lambda: None
        old_pair = e.validate_pair(previous.parent)
        e.readback = lambda fp: self.assertEqual(fp, old_pair["fingerprint"])
        self.assertEqual(e.run(), "ready")
        self.assertEqual(e.active(), previous)
        self.assertFalse((e.state / "transaction.json").exists())

    def test_failed_rollback_keeps_journal_and_never_reports_ready(self):
        e = self.engine()
        self.consent(e)
        self.adapter(e)
        e.reload = lambda: (_ for _ in ()).throw(ValueError("failure"))
        self.assertEqual(e.run(), "failed")
        self.assertTrue((e.state / "transaction.json").exists())
        self.assertEqual(json.loads((e.state / "status.json").read_text())["error"], "rollback_failed")

    def test_malformed_recovery_journal_cannot_select_an_arbitrary_path(self):
        e = self.engine()
        self.consent(e)
        self.adapter(e)
        (e.state / "transaction.json").write_text(json.dumps({"version":1,"previous":"/tmp/evil/server.conf","candidate":"/tmp/evil/server.conf","default":None}))
        (e.state / "transaction.json").chmod(0o600)
        e.issue = lambda p: self.fail("invalid journal must block issuance")
        self.assertEqual(e.run(), "failed")
        self.assertEqual(json.loads((e.state / "status.json").read_text())["error"], "state_invalid")

    def test_installed_entrypoint_units_are_fixed_and_bounded(self):
        repo = Path(__file__).resolve().parents[1]
        wrapper = repo / "scripts/opikvm-tls"
        self.assertTrue(wrapper.stat().st_mode & 0o111)
        text = wrapper.read_text()
        self.assertIn("/usr/bin/python3 -I /usr/local/lib/opikvm-tls/tls_lifecycle.py", text)
        self.assertNotIn('"$@"', text)
        service = (repo / "systemd/opikvm-tls.service").read_text()
        self.assertIn("User=root", service)
        self.assertIn("TimeoutStartSec=180s", service)
        self.assertIn("KillMode=control-group", service)
        self.assertIn("ExecStart=/usr/local/sbin/opikvm-tls", service)
        self.assertIn("ReadWritePaths=/etc/opikvm/tailnet-tls /var/lib/opikvm-tls /var/lib/opikvm-update /run", service)
        timer = (repo / "systemd/opikvm-tls.timer").read_text()
        self.assertIn("OnUnitInactiveSec=60s", timer)
        self.assertIn("RandomizedDelaySec=15s", timer)
        self.assertIn("OnBootSec=15s", timer)
        result = subprocess.run(["/usr/bin/python3", "-I", str(repo / "src/opikvm/tls_lifecycle.py"), "--domain", "foreign.ts.net"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)

    def test_readback_uses_real_tls_exact_sni_trusted_chain_and_leaf(self):
        import socket
        import ssl
        import threading
        from opikvm.tls_lifecycle import Lifecycle
        e = self.engine()
        p = self.pair(e)
        fingerprint = e.validate_pair(p)["fingerprint"]
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(p / "certificate.pem"), str(p / "key.pem"))
        observed = []
        context.set_servername_callback(lambda sock, name, ctx: observed.append(name))
        listener = socket.socket()
        self.addCleanup(listener.close)
        listener.bind(("127.0.0.1", 0))
        listener.listen(3)
        listener.settimeout(3)
        self.assertTrue(hasattr(e, "loopback_address"), "missing injectable loopback endpoint")
        e.loopback_address = listener.getsockname()
        errors = []
        def serve():
            try:
                for _ in range(2):
                    raw, _ = listener.accept()
                    with context.wrap_socket(raw, server_side=True):
                        pass
            except Exception as exc:
                errors.append(str(exc))
        thread = threading.Thread(target=serve)
        thread.start()
        try:
            Lifecycle.readback(e, fingerprint)
            with self.assertRaisesRegex(ValueError, "readback_failed"):
                Lifecycle.readback(e, "0"*64)
        finally:
            thread.join(5)
            listener.close()
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(observed, [DOMAIN, DOMAIN])

    def test_nginx_accepts_real_version_config_without_default_mutation(self):
        e = self.engine()
        p = self.pair(e)
        server = self.root / "server.conf"
        import socket
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            port = reserve.getsockname()[1]
        # nginx -t itself binds listeners: disposable high loopback port only.
        text = e.server_config(p).decode().replace("listen 443 ssl;", "listen 127.0.0.1:%s ssl;" % port).replace("    listen [::]:443 ssl;\n", "")
        server.write_text(text)
        config = self.root / "nginx.conf"
        config.write_text('pid '+str(self.root / "nginx.pid")+';\nerror_log '+str(self.root / "error.log")+';\nevents {}\nhttp { access_log off; include '+str(server)+'; }\n')
        result = subprocess.run(["/usr/sbin/nginx", "-t", "-c", str(config), "-p", str(self.root)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_nonsecret_root_config_can_be_readonly_public_but_not_fifo(self):
        e = self.engine()
        self.consent(e)
        (e.base / "config.json").chmod(0o644)
        self.assertTrue(e.consent())
        (e.base / "config.json").unlink()
        os.mkfifo(str(e.base / "config.json"), mode=0o600)
        self.assertFalse(e.consent())
