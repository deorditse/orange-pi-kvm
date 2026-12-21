"""Disposable native TLS fixtures: never issue or touch installed services."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from contextlib import contextmanager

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
        (d / "ca-extensions").write_text("basicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\n")
        openssl("req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.csr", "-subj", "/CN=Disposable Fixture CA")
        openssl("x509", "-req", "-in", "ca.csr", "-signkey", "ca.key", "-out", "ca.pem", "-days", "90", "-extfile", "ca-extensions")
        for name, san, days in (("good", DOMAIN, "60"), ("renew", DOMAIN, "2"), ("wrong", "foreign.ts.net", "60")):
            openssl("req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", name+".key", "-out", name+".csr", "-subj", "/CN="+san)
            (d / "extensions").write_text("subjectAltName=DNS:"+san+"\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n")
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

    def test_cooldown_preserves_activation_failure_without_new_attempt(self):
        e = self.engine()
        self.consent(e)
        self.adapter(e)
        # Isolate classification from platform-specific OpenSSL validation.
        e.validate_pair = lambda p: dict(fingerprint="a"*64, not_after=int(e.now())+86400)
        calls = []
        def fail_once():
            calls.append("test")
            if len(calls) == 1:
                raise ValueError("secret stage output")
        e.nginx_test = fail_once
        self.assertEqual(e.run(), "failed")
        self.assertEqual(json.loads((e.state / "status.json").read_text())["error"], "activation_failed")
        self.assertFalse((e.state / "transaction.json").exists())
        retry = e.retry_record()
        again = self.engine()
        self.adapter(again)
        again.issue = lambda p: self.fail("cooldown must not issue")
        again.nginx_test = lambda: self.fail("cooldown must not activate")
        self.assertEqual(again.run(), "failed")
        status = json.loads((e.state / "status.json").read_text())
        self.assertEqual(status["error"], "activation_failed")
        self.assertEqual(status["retry_at"], retry)
        self.assertEqual(calls, ["test", "test"])
        self.assertEqual(len(e.issued), 1)

    def diagnostic_engine(self):
        e = self.engine()
        self.consent(e)
        self.adapter(e)
        # These tests inject stage faults; chain/key validation has its own real fixtures.
        e.validate_pair = lambda p: dict(fingerprint="a"*64, not_after=int(e.now())+86400)
        return e

    def test_failure_diagnostic_correlates_attempt_stage_without_exception_text(self):
        import errno
        e = self.diagnostic_engine()
        calls = []
        def fail_once():
            calls.append(1)
            if len(calls) == 1:
                raise OSError(errno.EACCES, "SECRET-SENTINEL config key environment stderr")
        e.nginx_test = fail_once
        self.assertEqual(e.run(), "failed")
        path = e.state / "last-failure.json"
        raw = path.read_text()
        record = json.loads(raw)
        self.assertEqual(set(record), {"version", "attempt_id", "started_at", "failed_at", "retry_at",
                                       "error", "stage", "category", "errno", "returncode"})
        self.assertEqual(record["stage"], "nginx_test")
        self.assertEqual(record["category"], "os_error")
        self.assertEqual(record["errno"], errno.EACCES)
        self.assertIsNone(record["returncode"])
        self.assertRegex(record["attempt_id"], r"^[0-9a-f]{32}$")
        self.assertLessEqual(record["started_at"], record["failed_at"])
        self.assertLessEqual(record["failed_at"], record["retry_at"])
        self.assertEqual(record["retry_at"], e.retry_record())
        self.assertEqual(path.stat().st_mode & 0o777, 0o644)
        self.assertNotIn("SECRET-SENTINEL", raw)
        self.assertEqual(e.run(), "failed")
        self.assertEqual(path.read_text(), raw, "cooldown is not a new attempt")
        self.assertEqual(calls, [1, 1])

    def test_attempt_stage_faults_publish_bounded_nonsecret_evidence(self):
        import errno
        import shutil
        stages = ("prepare", "issue", "validate_pair", "write_config", "sync_pair",
                  "previous_selection", "default_readback", "write_journal", "check_update",
                  "select", "nginx_test", "reload", "readback", "finalize", "publish_ready", "retry_commit")
        for stage in stages:
            with self.subTest(stage=stage):
                for directory in (self.root / "etc", self.root / "state", self.root / "update"):
                    if directory.exists():
                        shutil.rmtree(directory)
                e = self.diagnostic_engine()
                injected = []
                def fail():
                    injected.append(True)
                    raise OSError(errno.EIO, "SECRET-SENTINEL private key config env stdout stderr")
                method = {"prepare": "directory", "write_config": "write", "sync_pair": "sync",
                          "previous_selection": "active", "write_journal": "write", "check_update": "pending",
                          "publish_ready": "publish", "retry_commit": "set_retry"}.get(stage, stage)
                original_unlink = Path.unlink
                if stage == "finalize":
                    def unlink(path, *args, **kwargs):
                        if path == e.state / "transaction.json" and not injected:
                            fail()
                        return original_unlink(path, *args, **kwargs)
                else:
                    original = getattr(e, method)
                    def boundary(*args, **kwargs):
                        selected = (
                            (stage == "prepare" and args[0] == e.base / "versions")
                            or (stage == "write_config" and args[0].name == "server.conf")
                            or (stage == "sync_pair" and args[0].name == "certificate.pem")
                            or (stage == "write_journal" and args[0].name == "transaction.json")
                            or (stage == "publish_ready" and args[0] == "ready")
                            or (stage == "retry_commit" and args[0] == 0)
                            or (stage == "check_update" and hasattr(e, "attempt"))
                            or stage in ("issue", "validate_pair", "previous_selection", "default_readback",
                                         "select", "nginx_test", "reload", "readback"))
                        if selected and not injected:
                            fail()
                        return original(*args, **kwargs)
                    setattr(e, method, boundary)
                    unlink = original_unlink
                with patch.object(Path, "unlink", unlink):
                    self.assertEqual(e.run(), "failed")
                self.assertEqual(injected, [True])
                path = e.state / "last-failure.json"
                self.assertTrue(path.exists(), stage)
                raw = path.read_text()
                record = json.loads(raw)
                self.assertEqual(record["stage"], stage)
                self.assertEqual(record["category"], "os_error")
                self.assertEqual(record["errno"], errno.EIO)
                self.assertIsNone(record["returncode"])
                self.assertNotIn("SECRET-SENTINEL", raw)
                self.assertLess(len(raw), 1024)
                self.assertEqual(record["retry_at"], e.retry_record())
                status = json.loads((e.state / "status.json").read_text())
                self.assertEqual(status["phase"], "failed")
                self.assertNotIn("stage", status, "public schema must not expand")
                self.assertNotIn("attempt_id", status)
                self.assertEqual(set(json.loads((e.state / "retry.json").read_text())), {"version", "retry_at"})
                for directory in (e.base, e.state, e.update):
                    shutil.rmtree(directory)

    def test_command_diagnostics_expose_only_controlled_returncode(self):
        import sys
        e = self.diagnostic_engine()
        original_trusted = e.trusted
        executable = Path(sys.executable).resolve()
        e.trusted = lambda path, private=False: None if Path(path) == executable else original_trusted(path, private)
        def issue(target):
            e.command([str(executable), "-c", "import sys;print('SECRET-SENTINEL');print('SECRET-SENTINEL',file=sys.stderr);sys.exit(7)"])
        e.issue = issue
        self.assertEqual(e.run(), "failed")
        raw = (e.state / "last-failure.json").read_text()
        record = json.loads(raw)
        self.assertEqual(record["stage"], "issue")
        self.assertEqual(record["category"], "command_failed")
        self.assertEqual(record["returncode"], 7)
        self.assertIsNone(record["errno"])
        self.assertNotIn("SECRET-SENTINEL", raw)
        with self.assertRaisesRegex(ValueError, "^command_failed$") as failure:
            e.command([str(executable), "-c", "raise SystemExit(9)"])
        self.assertEqual(failure.exception.returncode, 9)
        with self.assertRaisesRegex(ValueError, "^command_output_limit$") as failure:
            e.command([str(executable), "-c", "print('SECRET-SENTINEL' * 100000)"])
        self.assertEqual(failure.exception.category, "command_output_limit")
        self.assertIsNone(failure.exception.returncode)
        marker = self.root / "diagnostic-command-orphan"
        child = "import time,pathlib;time.sleep(.4);pathlib.Path(%r).write_text('bad')" % str(marker)
        parent = "import subprocess,sys,time;subprocess.Popen([sys.executable,'-c',%r]);time.sleep(10)" % child
        with self.assertRaisesRegex(ValueError, "^command_timeout$") as failure:
            e.command([str(executable), "-c", parent], timeout=.08)
        self.assertEqual(failure.exception.category, "command_timeout")
        self.assertIsNone(failure.exception.returncode)
        import time
        time.sleep(.5)
        self.assertFalse(marker.exists(), "timed-out command descendants must be reaped")

    def test_invalid_or_unsafe_diagnostics_never_create_readiness_or_new_attempt(self):
        e = self.diagnostic_engine()
        calls = []
        def fail_once():
            calls.append(1)
            if len(calls) == 1:
                raise ValueError("SECRET-SENTINEL")
        e.nginx_test = fail_once
        self.assertEqual(e.run(), "failed")
        path = e.state / "last-failure.json"
        good = json.loads(path.read_text())
        retry = e.retry_record()
        mutations = [{"version": True}, {"extra": 1}, {"retry_at": retry-1}, {"attempt_id": "bad"},
                     {"started_at": True}, {"failed_at": retry+1}, {"stage": "SECRET-SENTINEL"},
                     {"category": "SECRET-SENTINEL"}, {"errno": True}, {"errno": 999999},
                     {"category": "validation_error", "errno": 13}, {"returncode": True},
                     {"returncode": "SECRET-SENTINEL"}, {"returncode": 7}, {"error": "ready"}]
        variants = [json.dumps(dict(good, **change)) for change in mutations]
        variants += ["{broken", "[]", json.dumps(good)+" "+"x"*4096,
                     "["*1200+"0"+"]"*1200,
                     json.dumps(good)[:-1]+', "error": "activation_failed"}']
        e.issue = lambda p: self.fail("diagnostics must not bypass cooldown")
        # Python 3.9/3.11's decoder can reject deep bounded JSON this way.
        with patch("opikvm.tls_lifecycle.json.loads", side_effect=RecursionError("SECRET-SENTINEL")):
            self.assertEqual(e.cooldown_error(retry), "issuance_failed")
        for raw in variants:
            with self.subTest(record=raw[:80]):
                path.write_text(raw)
                path.chmod(0o644)
                # Old public ready is never evidence of a served certificate.
                (e.state / "status.json").write_text(json.dumps(dict(phase="ready", error="activation_failed")))
                self.assertEqual(e.run(), "failed")
                status = json.loads((e.state / "status.json").read_text())
                self.assertEqual(status["error"], "issuance_failed")
                self.assertEqual(status["retry_at"], retry)
                self.assertEqual(path.read_text(), raw)
        for unsafe in ("missing", "symlink", "fifo", "directory", "hardlink", "writable"):
            with self.subTest(unsafe=unsafe):
                if path.exists() or path.is_symlink():
                    path.unlink()
                victim = self.root / "diagnostic-victim"
                victim.write_text(json.dumps(good))
                if unsafe == "symlink":
                    path.symlink_to(victim)
                elif unsafe == "fifo":
                    os.mkfifo(path, 0o644)
                elif unsafe == "directory":
                    path.mkdir()
                elif unsafe == "hardlink":
                    os.link(victim, path)
                elif unsafe == "writable":
                    path.write_text(json.dumps(good))
                    path.chmod(0o666)
                self.assertEqual(e.run(), "failed")
                self.assertEqual(json.loads((e.state / "status.json").read_text())["error"], "issuance_failed")
                self.assertEqual(e.retry_record(), retry)
                self.assertEqual(victim.read_text(), json.dumps(good))
                if unsafe == "directory":
                    path.rmdir()
                elif path.exists() or path.is_symlink():
                    path.unlink()
        self.assertEqual(len(e.issued), 1)
        self.assertEqual(calls, [1, 1])

    def test_failed_diagnostic_publication_preserves_primary_failure_and_rollback(self):
        e = self.diagnostic_engine()
        original_write = e.write
        def write(path, value, mode=0o600):
            if path.name == "last-failure.json":
                raise OSError("SECRET-SENTINEL logging unavailable")
            return original_write(path, value, mode)
        e.write = write
        calls = []
        def fail_once():
            calls.append(1)
            if len(calls) == 1:
                raise ValueError("SECRET-SENTINEL primary")
        e.nginx_test = fail_once
        self.assertEqual(e.run(), "failed")
        self.assertEqual(json.loads((e.state / "status.json").read_text())["error"], "activation_failed")
        self.assertIsNone(e.active())
        self.assertFalse((e.state / "transaction.json").exists())
        self.assertFalse((e.state / "last-failure.json").exists())
        self.assertEqual(e.retry_record(), e.attempt["retry_at"])
        self.assertEqual(calls, [1, 1])
        e.issue = lambda p: self.fail("missing diagnostics cannot defeat cooldown")
        self.assertEqual(e.run(), "failed")

    def test_cooldown_retained_pair_requires_fresh_readback_and_preserves_error(self):
        e = self.diagnostic_engine()
        self.assertEqual(e.run(), "ready")
        previous = e.active()
        probes = []
        e.readback = lambda fp: probes.append(fp)
        tests = []
        def fail_once():
            tests.append(1)
            if len(tests) == 1:
                raise ValueError("SECRET-SENTINEL")
        e.nginx_test = fail_once
        self.assertEqual(e.run(), "ready")
        self.assertEqual(e.active(), previous)
        self.assertEqual(json.loads((e.state / "status.json").read_text())["error"], "activation_failed")
        self.assertEqual(len(probes), 2)
        e.issue = lambda p: self.fail("cooldown cannot issue")
        e.nginx_test = lambda: self.fail("cooldown cannot activate")
        self.assertEqual(e.run(), "ready")
        self.assertEqual(len(probes), 3)
        self.assertEqual(json.loads((e.state / "status.json").read_text())["error"], "activation_failed")
        e.readback = lambda fp: (_ for _ in ()).throw(ValueError("SECRET-SENTINEL"))
        self.assertEqual(e.run(), "failed")
        self.assertEqual(json.loads((e.state / "status.json").read_text())["error"], "readback_failed")

    def test_delayed_reload_waits_for_exact_trusted_leaf_before_ready(self):
        import socket
        import ssl
        import threading
        import time
        from opikvm.tls_lifecycle import Lifecycle
        e = self.diagnostic_engine()
        fixtures = self.certificates()
        fingerprint = hashlib.sha256(subprocess.check_output([
            "/usr/bin/openssl", "x509", "-in", str(fixtures / "good.pem"), "-outform", "DER"])).hexdigest()
        e.validate_pair = lambda p: dict(fingerprint=fingerprint, not_after=int(e.now())+86400)
        contexts = []
        for name in ("renew", "good"):
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(str(fixtures / (name+".pem")), str(fixtures / (name+".key")))
            contexts.append(context)
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(8)
        listener.settimeout(.1)
        e.loopback_address = listener.getsockname()
        stop, reloaded = threading.Event(), threading.Event()
        observations, errors = [], []
        def serve():
            reloaded.wait(2)
            ready_at = None
            while not stop.is_set():
                try:
                    raw, _ = listener.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                try:
                    raw.settimeout(1)
                    index = int(ready_at is not None and time.monotonic() >= ready_at)
                    with contexts[index].wrap_socket(raw, server_side=True):
                        observations.append(index)
                    if ready_at is None:
                        # A reload signal returned, but the new leaf is not available yet.
                        ready_at = time.monotonic()+.08
                except Exception as exc:
                    errors.append(type(exc).__name__)
        thread = threading.Thread(target=serve)
        thread.start()
        e.readback = lambda expected: Lifecycle.readback(e, expected)
        e.reload = lambda: reloaded.set()
        try:
            result = e.run()
            if result != "ready":
                evidence = json.loads((e.state / "last-failure.json").read_text())
                self.assertEqual(evidence["stage"], "readback")
                self.assertEqual(evidence["category"], "validation_error", "must reproduce a validated old leaf, not a CA failure")
                self.assertEqual(observations, [0])
            self.assertEqual(result, "ready")
            status = json.loads((e.state / "status.json").read_text())
            self.assertNotIn("error", status)
            self.assertEqual(status["fingerprint"], fingerprint)
            self.assertGreaterEqual(len(observations), 2)
            self.assertEqual(observations[0], 0)
            self.assertEqual(observations[-1], 1)
            self.assertEqual(len(e.issued), 1)
            self.assertFalse((e.state / "transaction.json").exists())
        finally:
            stop.set()
            listener.close()
            thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])

    @contextmanager
    def selfsigned_transition(self, e, *, after="good", immediate=False, rollback_delay=False):
        """Owned loopback fixture; strict and identity probes remain distinct."""
        import socket
        import ssl
        import threading
        import time
        from opikvm.tls_lifecycle import Lifecycle
        fixtures = self.certificates()
        for name in ("default", "stranger"):
            if not (fixtures / (name+".pem")).exists():
                subprocess.run(["/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                                "-keyout", str(fixtures / (name+".key")), "-out", str(fixtures / (name+".pem")),
                                "-subj", "/CN=Disposable-"+name, "-days", "2"], check=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        def fingerprint(name):
            return hashlib.sha256(subprocess.check_output([
                "/usr/bin/openssl", "x509", "-in", str(fixtures / (name+".pem")), "-outform", "DER"])).hexdigest()
        contexts = {}
        state = dict(mode="initial", changed_at=None, connections=[], strict_success=False,
                     strict_rejections=0, identity=[], published=[], errors=[],
                     default=fingerprint("default"), expected=fingerprint("good"), forced=None)
        for name in ("default", "stranger", "wrong", "good"):
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(str(fixtures / (name+".pem")), str(fixtures / (name+".key")))
            context.set_servername_callback(lambda sock, name, ctx: state["connections"][-1].__setitem__("sni", name))
            contexts[name] = context
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(16)
        listener.settimeout(.1)
        e.loopback_address = listener.getsockname()
        stop = threading.Event()
        def serve():
            while not stop.is_set():
                try:
                    raw, _ = listener.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                mode, changed = state["mode"], state["changed_at"]
                if mode == "initial":
                    name = "default"
                elif mode == "rollback":
                    name = "good" if rollback_delay and (changed is None or time.monotonic() < changed) else "default"
                else:
                    name = "default" if changed is None or time.monotonic() < changed else after
                if mode == "activation" and state["forced"] is not None:
                    name = state["forced"]
                event = dict(name=name, sni=None)
                state["connections"].append(event)
                try:
                    raw.settimeout(1)
                    with contexts[name].wrap_socket(raw, server_side=True):
                        pass
                except ssl.SSLError:
                    pass  # The strict client must reject the old self-signed leaf.
                except Exception as exc:
                    state["errors"].append(type(exc).__name__)
                finally:
                    raw.close()
                    if mode == "activation" and state["changed_at"] is None:
                        state["changed_at"] = time.monotonic()+(0 if immediate else .08)
                    elif mode == "rollback" and state["changed_at"] is None:
                        state["changed_at"] = time.monotonic()+.08
        original_publish = e.publish
        def publish(phase, *args, **kwargs):
            state["published"].append(phase)
            if phase == "ready":
                self.assertTrue(state["strict_success"], "identity-only evidence can never authorize ready")
            return original_publish(phase, *args, **kwargs)
        def strict(expected):
            try:
                Lifecycle.readback(e, expected)
            except ssl.SSLCertVerificationError:
                state["strict_rejections"] += 1
                raise
            state["strict_success"] = True
        def identity(expected=None, **kwargs):
            result = Lifecycle.default_readback(e, expected, **kwargs)
            state["identity"].append((kwargs.get("server_hostname"), result))
            return result
        def reload():
            state["mode"] = "activation" if e.active() is not None else "rollback"
            state["changed_at"] = None
        e.ca_file = fixtures / "ca.pem"
        e.validate_pair = lambda p: dict(fingerprint=state["expected"], not_after=int(e.now())+86400)
        e.readback, e.default_readback, e.reload, e.publish = strict, identity, reload, publish
        thread = threading.Thread(target=serve)
        thread.start()
        try:
            yield state
        finally:
            stop.set()
            listener.close()
            thread.join(3)
            self.assertFalse(thread.is_alive())
            self.assertEqual(state["errors"], [])

    def test_first_activation_selfsigned_default_converges_only_after_fresh_strict_success(self):
        e = self.diagnostic_engine()
        with self.selfsigned_transition(e) as state:
            result = e.run()
            self.assertGreater(state["strict_rejections"], 0, "must reach the real self-signed transition")
            self.assertEqual(result, "ready")
            self.assertTrue(state["strict_success"])
            self.assertIn((DOMAIN, state["default"]), state["identity"])
            self.assertEqual(json.loads((e.state / "status.json").read_text())["fingerprint"], state["expected"])
            self.assertFalse((e.state / "transaction.json").exists())
            self.assertEqual(len(e.issued), 1)
            self.assertFalse(hasattr(e, "readback_deadline"))

    def test_default_to_expected_identity_race_still_requires_a_new_strict_probe(self):
        e = self.diagnostic_engine()
        with self.selfsigned_transition(e, immediate=True) as state:
            self.assertEqual(e.run(), "ready")
            self.assertGreater(state["strict_rejections"], 0)
            self.assertIn((DOMAIN, state["expected"]), state["identity"])
            self.assertTrue(state["strict_success"])
            self.assertFalse((e.state / "transaction.json").exists())

    def test_expected_identity_observation_alone_cannot_authorize_ready(self):
        e = self.diagnostic_engine()
        with self.selfsigned_transition(e, immediate=True) as state:
            original = e.default_readback
            def identity(expected=None, **kwargs):
                result = original(expected, **kwargs)
                if kwargs.get("server_hostname") == DOMAIN and result == state["expected"]:
                    state["forced"] = "wrong"  # Fresh strict probe must reject the next leaf.
                return result
            e.default_readback = identity
            self.assertEqual(e.run(), "failed")
            self.assertIn((DOMAIN, state["expected"]), state["identity"])
            self.assertGreaterEqual(state["strict_rejections"], 2)
            self.assertFalse(state["strict_success"])
            self.assertNotIn("ready", state["published"])
            self.assertIsNone(e.active())
            self.assertFalse((e.state / "transaction.json").exists())

    def test_unknown_selfsigned_or_wrong_hostname_identity_cannot_authorize_ready(self):
        import shutil
        for after in ("stranger", "wrong"):
            with self.subTest(after=after):
                for directory in (self.root / "etc", self.root / "state", self.root / "update"):
                    if directory.exists():
                        shutil.rmtree(directory)
                e = self.diagnostic_engine()
                with self.selfsigned_transition(e, after=after, immediate=True) as state:
                    self.assertEqual(e.run(), "failed")
                    self.assertFalse(state["strict_success"])
                    self.assertNotIn("ready", state["published"])
                    self.assertEqual(state["strict_rejections"], 1, "unknown identity must abort rather than retry")
                    self.assertEqual(len([sni for sni, fp in state["identity"] if sni == DOMAIN]), 1)
                    self.assertIsNone(e.active())
                    self.assertFalse((e.state / "transaction.json").exists())
                    record = json.loads((e.state / "last-failure.json").read_text())
                    self.assertEqual(record["stage"], "readback")
                    self.assertEqual(record["category"], "tls_verification")
                    before = len(state["connections"])
                    self.assertEqual(e.run(), "failed")
                    self.assertEqual(len(state["connections"]), before, "cooldown is not a new TLS attempt")
                    self.assertEqual(len(e.issued), 1)

    def test_default_rollback_converges_only_to_exact_saved_identity_never_public_ready(self):
        e = self.diagnostic_engine()
        e.directory(e.base / "enabled")
        journal = e.state / "transaction.json"
        journal.write_text("{}")
        journal.chmod(0o600)
        with self.selfsigned_transition(e, rollback_delay=True) as state:
            self.assertEqual(e.rollback(None, state["default"]), "failed")
            status = json.loads((e.state / "status.json").read_text())
            self.assertEqual(status["error"], "activation_failed")
            self.assertNotIn("ready", state["published"])
            self.assertFalse(state["strict_success"])
            self.assertEqual(state["identity"][-1], (None, state["default"]))
            self.assertFalse(journal.exists(), "retire journal only after the saved default identity is observed")
            self.assertGreater(len(state["connections"]), 1)
            self.assertFalse(hasattr(e, "readback_deadline"))

    def test_default_rollback_timeout_retains_journal_and_never_reports_ready(self):
        e = self.diagnostic_engine()
        e.directory(e.base / "enabled")
        e.readback_wait = .03
        journal = e.state / "transaction.json"
        journal.write_text("{}")
        journal.chmod(0o600)
        with self.selfsigned_transition(e, rollback_delay=True) as state:
            self.assertEqual(e.rollback(None, state["default"]), "failed")
            self.assertEqual(json.loads((e.state / "status.json").read_text())["error"], "rollback_failed")
            self.assertTrue(journal.exists())
            self.assertNotIn("ready", state["published"])
            self.assertFalse(state["strict_success"])
            self.assertFalse(hasattr(e, "readback_deadline"))

    def test_default_identity_wait_caps_mismatches_and_rejects_late_success(self):
        from opikvm.tls_lifecycle import DefaultReadbackMismatch
        for late in (False, True):
            for total, wait in ((.07, 2), (10, .12)):
                with self.subTest(late=late, total=total, wait=wait):
                    e = self.engine()
                    clock, probes = [100.0], []
                    e.deadline, e.readback_wait = 100+total, wait
                    def identity(expected):
                        probes.append(e.readback_timeout())
                        if late:
                            clock[0] += 3
                            return expected
                        self.assertLess(len(probes), 10)
                        raise DefaultReadbackMismatch()
                    e.default_readback = identity
                    with patch("opikvm.tls_lifecycle.time.monotonic", side_effect=lambda: clock[0]), patch(
                            "opikvm.tls_lifecycle.time.sleep", side_effect=lambda seconds: clock.__setitem__(0, clock[0]+seconds)):
                        with self.assertRaises(ValueError):
                            e.wait_default_readback("d"*64)
                    if not late:
                        self.assertAlmostEqual(clock[0]-100, min(total, wait))
                    self.assertTrue(all(0 < limit <= min(total, wait)+1e-8 for limit in probes))
                    self.assertFalse(hasattr(e, "readback_deadline"))

    def test_pinned_default_convergence_preserves_per_probe_and_total_deadlines(self):
        import ssl
        for total, wait in ((.07, 2), (10, .12)):
            with self.subTest(total=total, wait=wait):
                e = self.engine()
                clock, probes, identities = [100.0], [], []
                e.deadline, e.readback_wait = 100+total, wait
                def strict(fp):
                    probes.append(e.readback_timeout())
                    raise ssl.SSLCertVerificationError(1, "SECRET-SENTINEL")
                def identity(**kwargs):
                    identities.append((kwargs, e.readback_timeout()))
                    return "d"*64
                e.readback, e.default_readback = strict, identity
                with patch("opikvm.tls_lifecycle.time.monotonic", side_effect=lambda: clock[0]), patch(
                        "opikvm.tls_lifecycle.time.sleep", side_effect=lambda seconds: clock.__setitem__(0, clock[0]+seconds)):
                    with self.assertRaises(ValueError):
                        e.wait_readback("a"*64, default="d"*64)
                self.assertAlmostEqual(clock[0]-100, min(total, wait))
                self.assertTrue(identities)
                self.assertTrue(all(kwargs == dict(server_hostname=DOMAIN) for kwargs, limit in identities))
                self.assertTrue(all(0 < limit <= min(total, wait)+1e-8 for limit in probes))
                self.assertTrue(all(0 < limit <= min(total, wait)+1e-8 for kwargs, limit in identities))
                self.assertFalse(hasattr(e, "readback_deadline"))

    def test_readiness_wait_rejects_success_after_its_or_total_deadline(self):
        from opikvm.tls_lifecycle import Lifecycle
        for total, wait in ((1, 2), (10, 1)):
            with self.subTest(total=total, wait=wait):
                e = self.engine()
                clock = [100.0]
                e.deadline, e.readback_wait = 100+total, wait
                e.readback = lambda fp: clock.__setitem__(0, 102.0)
                with patch("opikvm.tls_lifecycle.time.monotonic", side_effect=lambda: clock[0]):
                    with self.assertRaises(ValueError):
                        Lifecycle.wait_readback(e, "a"*64)
                self.assertFalse(hasattr(e, "readback_deadline"))

    def test_readiness_wait_bounds_mismatch_probes_and_never_blind_retries(self):
        import ssl
        from opikvm.tls_lifecycle import ReadbackMismatch
        for total, wait in ((.07, 2), (10, .12)):
            with self.subTest(total=total, wait=wait):
                e = self.engine()
                clock, probes = [100.0], []
                e.deadline, e.readback_wait = 100+total, wait
                def mismatch(fp):
                    self.assertLess(len(probes), 10, "retry loop must be bounded")
                    probes.append(e.readback_timeout())
                    raise ReadbackMismatch()
                e.readback = mismatch
                with patch("opikvm.tls_lifecycle.time.monotonic", side_effect=lambda: clock[0]), patch(
                        "opikvm.tls_lifecycle.time.sleep", side_effect=lambda seconds: clock.__setitem__(0, clock[0]+seconds)):
                    with self.assertRaises(ValueError):
                        e.wait_readback("a"*64)
                self.assertAlmostEqual(clock[0]-100, min(total, wait))
                self.assertTrue(all(0 < value <= min(total, wait)+1e-8 for value in probes))
                self.assertFalse(hasattr(e, "readback_deadline"))
        for failure in (ssl.SSLCertVerificationError("SECRET-SENTINEL"), OSError("SECRET-SENTINEL"),
                        ValueError("readback_failed"), RuntimeError("SECRET-SENTINEL")):
            with self.subTest(failure=type(failure).__name__):
                e = self.engine()
                calls = []
                def fail(fp):
                    calls.append(fp)
                    raise failure
                e.readback = fail
                with patch("opikvm.tls_lifecycle.time.sleep") as sleep:
                    with self.assertRaises(type(failure)):
                        e.wait_readback("a"*64)
                sleep.assert_not_called()
                self.assertEqual(len(calls), 1)
                self.assertFalse(hasattr(e, "readback_deadline"))

    def test_failure_categories_are_controlled_and_never_serialize_exception_messages(self):
        import errno
        import shutil
        import ssl
        from opikvm.tls_lifecycle import CommandFailure
        failures = ((ssl.SSLCertVerificationError(1, "SECRET-SENTINEL"), "tls_verification", 1),
                    (ssl.SSLError(1, "SECRET-SENTINEL"), "tls_error", 1),
                    (TimeoutError(errno.ETIMEDOUT, "SECRET-SENTINEL"), "timeout", errno.ETIMEDOUT),
                    (RuntimeError("SECRET-SENTINEL"), "unexpected_error", None),
                    (CommandFailure("command_timeout"), "command_timeout", None),
                    (CommandFailure("command_output_limit"), "command_output_limit", None))
        for failure, category, number in failures:
            with self.subTest(category=category):
                for directory in (self.root / "etc", self.root / "state", self.root / "update"):
                    if directory.exists():
                        shutil.rmtree(directory)
                e = self.diagnostic_engine()
                e.readback = lambda fp: (_ for _ in ()).throw(failure)
                self.assertEqual(e.run(), "failed")
                raw = (e.state / "last-failure.json").read_text()
                record = json.loads(raw)
                self.assertEqual(record["stage"], "readback")
                self.assertEqual(record["category"], category)
                self.assertEqual(record["errno"], number)
                self.assertIsNone(record["returncode"])
                self.assertEqual(e.cooldown_error(e.retry_record()), "activation_failed")
                self.assertNotIn("SECRET-SENTINEL", raw)
                for directory in (e.base, e.state, e.update):
                    shutil.rmtree(directory)

    def test_readiness_wait_keeps_real_ca_hostname_and_exact_leaf_checks(self):
        import socket
        import ssl
        import threading
        from opikvm.tls_lifecycle import ReadbackMismatch
        fixtures = self.certificates()
        for name, ca, failure in (("wrong", "ca.pem", ssl.SSLCertVerificationError),
                                  ("good", "wrong.pem", ssl.SSLCertVerificationError),
                                  ("good", "ca.pem", ReadbackMismatch)):
            with self.subTest(server=name, ca=ca):
                e = self.engine()
                e.ca_file, e.readback_wait = fixtures / ca, .12
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.load_cert_chain(str(fixtures / (name+".pem")), str(fixtures / (name+".key")))
                names, connections = [], []
                context.set_servername_callback(lambda sock, name, ctx: names.append(name))
                listener = socket.socket()
                listener.bind(("127.0.0.1", 0))
                listener.listen(8)
                listener.settimeout(.1)
                e.loopback_address = listener.getsockname()
                stop = threading.Event()
                def serve():
                    while not stop.is_set():
                        try:
                            raw, _ = listener.accept()
                        except socket.timeout:
                            continue
                        except OSError:
                            break
                        try:
                            connections.append(1)
                            raw.settimeout(.5)
                            with context.wrap_socket(raw, server_side=True):
                                pass
                        except ssl.SSLError:
                            pass  # Expected peer rejection for wrong hostname/CA.
                        finally:
                            raw.close()
                thread = threading.Thread(target=serve)
                thread.start()
                try:
                    with self.assertRaises(failure):
                        e.wait_readback("0"*64)
                finally:
                    stop.set()
                    listener.close()
                    thread.join(2)
                self.assertFalse(thread.is_alive())
                self.assertTrue(names)
                self.assertTrue(all(name == DOMAIN for name in names))
                if failure is ssl.SSLCertVerificationError:
                    self.assertEqual(len(connections), 1, "trust failures must not retry")
                else:
                    self.assertGreater(len(connections), 1, "only validated wrong-leaf convergence retries")
                self.assertFalse(hasattr(e, "readback_deadline"))
                self.assertFalse((e.state / "status.json").exists())

    def test_delayed_rollback_readback_retains_primary_failure_and_verified_old_pair(self):
        from opikvm.tls_lifecycle import ReadbackMismatch
        e = self.diagnostic_engine()
        self.assertEqual(e.run(), "ready")
        previous = e.active()
        probes, tests = [], []
        def fail_once():
            tests.append(1)
            if len(tests) == 1:
                raise ValueError("SECRET-SENTINEL primary")
        def delayed(fp):
            probes.append(fp)
            if len(probes) == 2:
                # Initial reconciliation succeeded; rollback reload is converging.
                raise ReadbackMismatch()
        e.nginx_test, e.readback = fail_once, delayed
        self.assertEqual(e.run(), "ready")
        self.assertEqual(e.active(), previous)
        status = json.loads((e.state / "status.json").read_text())
        self.assertEqual(status["error"], "activation_failed")
        record = json.loads((e.state / "last-failure.json").read_text())
        self.assertEqual(record["stage"], "nginx_test", "secondary convergence cannot replace primary evidence")
        self.assertEqual(len(probes), 3)
        self.assertEqual(len(e.issued), 2)
        self.assertFalse((e.state / "transaction.json").exists())
        self.assertFalse(hasattr(e, "readback_deadline"))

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
