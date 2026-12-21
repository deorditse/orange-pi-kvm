"""Bounded root TLS lifecycle. Installed standalone; stdlib / Python 3.9 only."""
import json
import os
from pathlib import Path
import stat
import subprocess
import signal
import selectors
import time
import hashlib
import ssl
import socket
import uuid
import re
import fcntl
from contextlib import contextmanager
import tempfile

DOMAIN = "orangepizero2w.taila06ad9.ts.net"

class CommandFailure(ValueError):
    """Fixed command category and numeric exit status, never command output."""

    def __init__(self, category, returncode=None):
        if category not in ("command_failed", "command_timeout", "command_output_limit"):
            raise ValueError("state_invalid")
        self.category = category
        self.returncode = (returncode if type(returncode) is int and -255 <= returncode <= 255
                           and returncode != 0 and category == "command_failed" else None)
        super().__init__(category)

class ReadbackMismatch(ValueError):
    def __init__(self):
        super().__init__("readback_failed")


class DefaultReadbackMismatch(ValueError):
    def __init__(self):
        super().__init__("rollback_failed")


class Lifecycle:
    base = Path("/etc/opikvm/tailnet-tls")
    state = Path("/var/lib/opikvm-tls")
    update = Path("/var/lib/opikvm-update")
    lock = Path("/run/opikvm-tls.lock")

    def trusted(self, path, private=False):
        path = Path(path)
        for p in (path, *path.parents):
            s = p.lstat()
            if stat.S_ISLNK(s.st_mode) or s.st_uid != 0 or s.st_mode & 0o022:
                raise ValueError("unsafe_path")
            if p == path and private and s.st_mode & 0o077:
                raise ValueError("unsafe_path")

    @staticmethod
    def sync(path):
        fd = os.open(str(path), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def write(self, path, value, mode=0o600):
        self.trusted(path.parent)
        if path.exists() or path.is_symlink():
            self.trusted(path)
        fd, tmp = tempfile.mkstemp(prefix=".tls-", dir=str(path.parent))
        try:
            with os.fdopen(fd, "wb") as stream:
                os.fchmod(stream.fileno(), mode)
                stream.write(value)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, str(path))
            self.sync(path.parent)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def publish(self, phase, error=None, **fields):
        record = dict(version=1, phase=phase, domain=DOMAIN, **fields)
        if error:
            record["error"] = error
        self.write(self.state / "status.json", json.dumps(record, sort_keys=True).encode()+b"\n", 0o644)
        return phase

    total_timeout = 180

    def remaining(self):
        left = getattr(self, "deadline", time.monotonic()+self.total_timeout) - time.monotonic()
        if left <= 0:
            raise CommandFailure("command_timeout")
        return left

    def command(self, args, timeout=30):
        executable = Path(args[0])
        if not executable.is_absolute():
            raise ValueError("unsafe_path")
        self.trusted(executable.resolve(strict=True))
        limit = min(timeout, self.remaining())
        process = subprocess.Popen([str(a) for a in args], cwd="/", start_new_session=True,
                                   env=dict(PATH="/usr/sbin:/usr/bin:/sbin:/bin", HOME="/", LANG="C", LC_ALL="C"),
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        output = bytearray()
        selector = selectors.DefaultSelector()
        selector.register(process.stdout, selectors.EVENT_READ)
        end = time.monotonic()+limit
        try:
            while selector.get_map():
                left = end-time.monotonic()
                if left <= 0:
                    raise CommandFailure("command_timeout")
                for key, _ in selector.select(left):
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        selector.unregister(key.fileobj)
                    else:
                        output.extend(chunk)
                        if len(output) > 1024*1024:
                            raise CommandFailure("command_output_limit")
            try:
                process.wait(timeout=max(.001, end-time.monotonic()))
            except subprocess.TimeoutExpired:
                raise CommandFailure("command_timeout") from None
            if process.returncode:
                raise CommandFailure("command_failed", process.returncode)
            return bytes(output)
        finally:
            selector.close()
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            process.stdout.close()

    def daemon(self):
        return json.loads(self.command(["/usr/bin/tailscale", "status", "--json"], timeout=5))

    def issue(self, directory):
        self.command(["/usr/bin/tailscale", "cert", "--cert-file", str(directory / "certificate.pem"),
                      "--key-file", str(directory / "key.pem"), DOMAIN], timeout=90)

    ca_file = Path("/etc/ssl/certs/ca-certificates.crt")
    now = staticmethod(time.time)

    def regular(self, path, private=False, limit=131072):
        self.trusted(path, private=private)
        s = path.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or s.st_size > limit:
            raise ValueError("unsafe_path")

    def validate_pair(self, directory):
        self.trusted(directory, private=True)
        cert, key = directory / "certificate.pem", directory / "key.pem"
        self.regular(cert)
        self.regular(key, private=True, limit=32768)
        self.trusted(self.ca_file)
        x509 = ["/usr/bin/openssl", "x509", "-in", str(cert)]
        san = self.command(x509+["-noout", "-ext", "subjectAltName"]).decode("ascii").splitlines()
        if len(san) != 2 or san[1].strip() != "DNS:"+DOMAIN:
            raise ValueError("invalid_pair")
        self.command(["/usr/bin/openssl", "verify", "-purpose", "sslserver", "-verify_hostname", DOMAIN,
                      "-CAfile", str(self.ca_file), "-untrusted", str(cert), str(cert)])
        dates = dict(line.split("=", 1) for line in self.command(x509+["-noout", "-startdate", "-enddate"]).decode("ascii").splitlines())
        before = ssl.cert_time_to_seconds(dates["notBefore"])
        after = ssl.cert_time_to_seconds(dates["notAfter"])
        if not before <= self.now() < after:
            raise ValueError("invalid_pair")
        public = self.command(x509+["-pubkey", "-noout"])
        key_public = self.command(["/usr/bin/openssl", "pkey", "-in", str(key), "-pubout"])
        if public != key_public:
            raise ValueError("invalid_pair")
        der = self.command(x509+["-outform", "DER"])
        return dict(fingerprint=hashlib.sha256(der).hexdigest(), not_after=int(after))

    def directory(self, path, mode=0o755):
        if not path.exists() and not path.is_symlink():
            self.trusted(path.parent)
            path.mkdir(mode=mode)
            self.sync(path.parent)
        self.trusted(path)
        if not path.is_dir():
            raise ValueError("unsafe_path")

    @contextmanager
    def locked(self, path):
        self.trusted(path.parent)
        if path.exists() or path.is_symlink():
            self.regular(path)
        fd = os.open(str(path), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        acquired = False
        try:
            self.regular(path)
            if os.fstat(fd).st_ino != path.stat().st_ino:
                raise ValueError("unsafe_path")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except BlockingIOError:
                pass
            yield acquired
        finally:
            os.close(fd)

    def pending(self):
        return any((self.update / name).exists() or (self.update / name).is_symlink()
                   for name in ("transaction.json", "installer-transaction.json"))

    def run(self):
        self.deadline = time.monotonic()+self.total_timeout
        self.directory(self.update)
        with self.locked(self.update / "update.lock") as outer:
            if not outer:
                return "busy"
            with self.locked(self.lock) as inner:
                if not inner:
                    return "busy"
                self.directory(self.state)
                if self.pending():
                    return self.publish("waiting", "update_pending")
                journal = self.state / "transaction.json"
                if journal.exists() or journal.is_symlink():
                    return self.recover()
                return self.work()

    def boot_id(self):
        value = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        if str(uuid.UUID(value)) != value:
            raise ValueError("boot_unavailable")
        return value

    def nginx_test(self):
        self.command(["/usr/sbin/nginx", "-t"], timeout=10)

    def reload(self):
        self.command(["/usr/bin/systemctl", "--job-mode=ignore-dependencies", "reload", "nginx.service"], timeout=10)

    def default_readback(self, expected=None, *, server_hostname=None):
        # Identity only, never public-CA trust or readiness. During first activation
        # an own-SNI probe may identify the exact pre-selection default leaf.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with socket.create_connection(self.loopback_address, timeout=self.readback_timeout()) as raw:
            raw.settimeout(self.readback_timeout())
            with context.wrap_socket(raw, server_hostname=server_hostname) as peer:
                observed = hashlib.sha256(peer.getpeercert(binary_form=True)).hexdigest()
        if expected is not None and observed != expected:
            raise DefaultReadbackMismatch()
        return observed

    loopback_address = ("127.0.0.1", 443)

    def readback_timeout(self):
        left = min(self.remaining(), getattr(self, "readback_deadline", float("inf"))-time.monotonic())
        if left <= 0:
            raise ReadbackMismatch()
        return min(5, left)

    def readback(self, expected):
        context = ssl.create_default_context(cafile=str(self.ca_file))
        with socket.create_connection(self.loopback_address, timeout=self.readback_timeout()) as raw:
            raw.settimeout(self.readback_timeout())
            with context.wrap_socket(raw, server_hostname=DOMAIN) as peer:
                observed = hashlib.sha256(peer.getpeercert(binary_form=True)).hexdigest()
        if observed != expected:
            raise ReadbackMismatch()

    readback_wait = 2

    def wait_readback(self, expected, default=None):
        # A reload signal may return before workers expose the selected leaf.
        # A trust failure is retryable ONLY on first activation, when an own-SNI
        # identity-only probe sees the saved default pin (or the expected new pin
        # after a transition race). Neither identity can authorize ready: every
        # acceptance still requires a NEW CA/hostname/exact-leaf strict probe.
        # Unknown identities and arbitrary adapter failures are not blind-retried.
        previous = getattr(self, "readback_deadline", None)
        self.readback_deadline = time.monotonic()+min(self.readback_wait, self.remaining())
        try:
            while True:
                try:
                    self.readback(expected)
                    self.readback_timeout()  # A late successful probe cannot authorize ready.
                    return
                except (ReadbackMismatch, ssl.SSLCertVerificationError) as exc:
                    if isinstance(exc, ssl.SSLCertVerificationError):
                        if default is None:
                            raise
                        try:
                            observed = self.default_readback(server_hostname=DOMAIN)
                        except Exception:
                            raise exc from None
                        if observed not in (default, expected):
                            raise
                    left = min(self.readback_deadline-time.monotonic(), self.remaining())
                    if left <= 0:
                        raise
                    time.sleep(min(.05, left))
        finally:
            if previous is None:
                del self.readback_deadline
            else:
                self.readback_deadline = previous

    def wait_default_readback(self, expected):
        # Recovery only: pin the original no-SNI default identity after reload.
        # This never claims public-CA trust and cannot publish ready.
        previous = getattr(self, "readback_deadline", None)
        self.readback_deadline = time.monotonic()+min(self.readback_wait, self.remaining())
        try:
            while True:
                try:
                    self.default_readback(expected)
                    self.readback_timeout()
                    return
                except DefaultReadbackMismatch:
                    left = min(self.readback_deadline-time.monotonic(), self.remaining())
                    if left <= 0:
                        raise
                    time.sleep(min(.05, left))
        finally:
            if previous is None:
                del self.readback_deadline
            else:
                self.readback_deadline = previous

    def active(self):
        pointer = self.base / "enabled/current.conf"
        self.trusted(pointer.parent)
        if not pointer.exists() and not pointer.is_symlink():
            return None
        if not pointer.is_symlink() or pointer.lstat().st_uid != self.base.stat().st_uid:
            raise ValueError("unsafe_path")
        target = Path(os.readlink(str(pointer)))
        if (not target.is_absolute() or target.name != "server.conf"
                or target.parent.parent != self.base / "versions"
                or not re.fullmatch(r"[0-9a-f]{32}", target.parent.name)):
            raise ValueError("unsafe_path")
        self.regular(target)
        return target

    def select(self, target):
        parent = self.base / "enabled"
        self.trusted(parent)
        pointer = parent / "current.conf"
        self.active()  # Validate existing selection before replacement.
        if target is None:
            pointer.unlink(missing_ok=True)
        else:
            temporary = parent / (".select-"+uuid.uuid4().hex)
            try:
                temporary.symlink_to(target)
                os.replace(str(temporary), str(pointer))
            finally:
                temporary.unlink(missing_ok=True)
        self.sync(parent)

    def server_config(self, directory):
        return ("server {\n"
                "    listen 443 ssl;\n    listen [::]:443 ssl;\n"
                "    server_name "+DOMAIN+";\n"
                "    ssl_certificate "+str(directory / "certificate.pem")+";\n"
                "    ssl_certificate_key "+str(directory / "key.pem")+";\n"
                "    ssl_protocols TLSv1.2 TLSv1.3;\n    client_max_body_size 32k;\n"
                "    if ($ssl_server_name != "+DOMAIN+") { return 421; }\n"
                "    if ($host != "+DOMAIN+") { return 421; }\n"
                "    location / {\n        proxy_pass http://127.0.0.1:8000;\n"
                "        proxy_http_version 1.1;\n        proxy_set_header Host $host;\n"
                "        proxy_set_header X-Real-IP $remote_addr;\n"
                "        proxy_set_header X-Forwarded-For $remote_addr;\n"
                "        proxy_set_header X-Forwarded-Proto https;\n"
                '        proxy_set_header Upgrade $http_upgrade;\n        proxy_set_header Connection "upgrade";\n'
                "        proxy_buffering off;\n        proxy_read_timeout 3600s;\n    }\n}\n").encode()

    def ready(self, pair, error=None, **extra):
        return self.publish("ready", error, **pair, activated_at=int(self.now()), boot_id=self.boot_id(), **extra)

    def activate_new(self):
        self.directory(self.base / "versions", 0o700)
        self.directory(self.base / "enabled")
        directory = self.base / "versions" / uuid.uuid4().hex
        directory.mkdir(mode=0o700)
        self.sync(directory.parent)
        self.attempt_stage = "issue"
        self.issue(directory)
        self.attempt_stage = "validate_pair"
        pair = self.validate_pair(directory)
        self.attempt_stage = "write_config"
        self.write(directory / "server.conf", self.server_config(directory))
        self.attempt_stage = "sync_pair"
        for path in directory.iterdir():
            self.sync(path)
        self.sync(directory)
        self.attempt_stage = "previous_selection"
        previous = self.active()
        candidate = directory / "server.conf"
        journal = self.state / "transaction.json"
        self.attempt_stage = "default_readback"
        default = self.default_readback() if previous is None else None
        record = json.dumps(dict(version=1, previous=str(previous) if previous else None,
                                 candidate=str(candidate), default=default)).encode()
        self.attempt_stage = "write_journal"
        self.write(journal, record)
        try:
            self.attempt_stage = "check_update"
            if self.pending():
                raise ValueError("update_pending")
            self.attempt_stage = "select"
            self.select(candidate)
            self.attempt_stage = "nginx_test"
            self.nginx_test()
            self.attempt_stage = "reload"
            self.reload()
            self.attempt_stage = "readback"
            self.wait_readback(pair["fingerprint"], default=default)
        except Exception as exc:
            self.remember_failure("activation_failed", exc)
            return self.rollback(previous, default)
        try:
            self.attempt_stage = "finalize"
            journal.unlink()
            self.sync(self.state)
        except Exception as exc:
            self.remember_failure("activation_failed", exc)
            # Selection/readback succeeded, but durable finalization did not.
            # Retain/recreate the exact recovery record, never an old ready leaf.
            self.write(journal, record)
            return self.publish("failed", "activation_failed")
        self.attempt_stage = "publish_ready"
        return self.ready(pair)

    def rollback(self, previous, default):
        try:
            self.select(previous)
            self.nginx_test()
            self.reload()
            if previous is not None:
                pair = self.validate_pair(previous.parent)
                self.wait_readback(pair["fingerprint"])
                result = self.ready(pair, "activation_failed")
            else:
                self.wait_default_readback(default)
                result = self.publish("failed", "activation_failed")
            (self.state / "transaction.json").unlink()
            self.sync(self.state)
            return result
        except Exception:
            # Keep durable recovery journal. Never erase uncertainty with ready.
            return self.publish("failed", "rollback_failed")

    def journal_target(self, value):
        if not isinstance(value, str):
            raise ValueError("state_invalid")
        target = Path(value)
        if (target.name != "server.conf" or target.parent.parent != self.base / "versions"
                or not re.fullmatch(r"[0-9a-f]{32}", target.parent.name)):
            raise ValueError("state_invalid")
        self.regular(target)
        return target

    def recover(self):
        try:
            journal = self.state / "transaction.json"
            self.regular(journal, private=True, limit=4096)
            record = json.loads(journal.read_text())
            if (set(record) != {"version", "candidate", "previous", "default"}
                    or type(record["version"]) is not int or record["version"] != 1):
                raise ValueError("state_invalid")
            candidate = self.journal_target(record["candidate"])
            previous = self.journal_target(record["previous"]) if record["previous"] is not None else None
            default = record["default"]
            if previous is None and (not isinstance(default, str) or not re.fullmatch(r"[0-9a-f]{64}", default)):
                raise ValueError("state_invalid")
            if self.active() not in (candidate, previous):
                raise ValueError("state_invalid")
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return self.publish("failed", "state_invalid")
        return self.rollback(previous, default)

    renewal_threshold = 30*86400
    cooldown = 3600

    def retry_record(self):
        path = self.state / "retry.json"
        if not path.exists() and not path.is_symlink():
            return 0
        self.regular(path, private=True, limit=4096)
        record = json.loads(path.read_text())
        retry = record.get("retry_at")
        if (set(record) != {"version", "retry_at"} or type(record["version"]) is not int
                or record["version"] != 1 or type(retry) is not int or retry < 0
                or retry > self.now()+7200):
            raise ValueError("state_invalid")
        return retry

    def set_retry(self, retry):
        self.write(self.state / "retry.json", json.dumps(dict(version=1, retry_at=retry)).encode())

    failure_stages = frozenset(("prepare", "issue", "validate_pair", "write_config", "sync_pair",
                                "previous_selection", "default_readback", "write_journal", "check_update",
                                "select", "nginx_test", "reload", "readback", "finalize", "publish_ready", "retry_commit"))
    failure_categories = frozenset(("os_error", "validation_error", "unexpected_error",
                                    "tls_verification", "tls_error", "timeout",
                                    "command_failed", "command_timeout", "command_output_limit"))

    def remember_failure(self, error, exc):
        # Optional evidence must never prevent rollback or replace its outcome.
        try:
            if self.attempt_failed:
                return
            self.attempt_failed = True
            number = exc.errno if isinstance(exc, OSError) else None
            if type(number) is not int or not 1 <= number <= 4095:
                number = None
            category = ("os_error" if isinstance(exc, OSError) else
                        "validation_error" if isinstance(exc, ValueError) else "unexpected_error")
            if isinstance(exc, ssl.SSLCertVerificationError):
                category = "tls_verification"
            elif isinstance(exc, ssl.SSLError):
                category = "tls_error"
            elif isinstance(exc, TimeoutError):
                category = "timeout"
            code = None
            if isinstance(exc, CommandFailure):
                category, code = exc.category, exc.returncode
            record = dict(version=1, **self.attempt, failed_at=int(self.now()),
                          error=error, stage=self.attempt_stage, category=category,
                          errno=number, returncode=code)
            self.write(self.state / "last-failure.json", json.dumps(record).encode()+b"\n", 0o644)
        except Exception:
            pass

    @staticmethod
    def unique_record(pairs):
        record = dict(pairs)
        if len(record) != len(pairs):
            raise ValueError("state_invalid")
        return record

    def cooldown_error(self, retry):
        try:
            path = self.state / "last-failure.json"
            self.regular(path, limit=4096)
            record = json.loads(path.read_text(), object_pairs_hook=self.unique_record)
            if (set(record) == {"version", "attempt_id", "started_at", "failed_at", "retry_at",
                                "error", "stage", "category", "errno", "returncode"}
                    and type(record["version"]) is int and record["version"] == 1
                    and type(record["retry_at"]) is int and record["retry_at"] == retry
                    and isinstance(record["attempt_id"], str)
                    and re.fullmatch(r"[0-9a-f]{32}", record["attempt_id"])
                    and type(record["started_at"]) is int and type(record["failed_at"]) is int
                    and 0 <= record["started_at"] <= record["failed_at"] <= self.now()
                    and record["started_at"]+self.cooldown == retry
                    and record["failed_at"] <= retry
                    and record["stage"] in self.failure_stages
                    and record["category"] in self.failure_categories
                    and (record["errno"] is None or
                         type(record["errno"]) is int and 1 <= record["errno"] <= 4095
                         and record["category"] in ("os_error", "tls_verification", "tls_error", "timeout"))
                    and (record["returncode"] is None or
                         type(record["returncode"]) is int and -255 <= record["returncode"] <= 255
                         and record["returncode"] != 0 and record["category"] == "command_failed")
                    and record["error"] in ("activation_failed", "issuance_failed")):
                return record["error"]
        except (OSError, ValueError, TypeError, AttributeError, RecursionError):
            pass
        return "issuance_failed"

    def eligible(self):
        pair = None
        active = self.active() if (self.base / "enabled").exists() else None
        if active is not None:
            try:
                pair = self.validate_pair(active.parent)
            except (OSError, ValueError, KeyError):
                pass
            if pair is not None:
                try:
                    self.readback(pair["fingerprint"])
                except Exception:
                    return self.publish("failed", "readback_failed")
        try:
            retry = self.retry_record()
        except (OSError, ValueError, TypeError, AttributeError):
            return self.publish("failed", "state_invalid")
        if pair is not None and pair["not_after"]-self.now() > self.renewal_threshold:
            return self.ready(pair)
        if retry > self.now():
            error = self.cooldown_error(retry)
            if pair is not None:
                return self.ready(pair, error, retry_at=retry)
            return self.publish("failed", error, retry_at=retry)
        self.publish("renewing")
        # Persist attempt before network IO: a killed worker cannot hot-loop ACME.
        started = int(self.now())
        self.set_retry(started+self.cooldown)
        self.attempt = dict(attempt_id=uuid.uuid4().hex, started_at=started, retry_at=started+self.cooldown)
        self.attempt_stage = "prepare"
        self.attempt_failed = False
        try:
            result = self.activate_new()
            if result == "ready" and not (self.state / "transaction.json").exists():
                status = json.loads((self.state / "status.json").read_text())
                if "error" not in status:
                    self.attempt_stage = "retry_commit"
                    self.set_retry(0)
            return result
        except Exception as exc:
            error = ("issuance_failed" if self.attempt_stage in ("prepare", "issue", "validate_pair")
                     else "activation_failed")
            self.remember_failure(error, exc)
            retry = self.attempt["retry_at"]
            self.set_retry(retry)
            if pair is not None:
                try:
                    journal = self.state / "transaction.json"
                    if journal.exists() or journal.is_symlink() or self.active() != active:
                        raise ValueError("activation_uncertain")
                    # The exception can occur after switching or finalization.
                    # Old validation is no longer evidence of the served leaf.
                    self.readback(pair["fingerprint"])
                except Exception:
                    return self.publish("failed", "activation_failed", retry_at=retry)
                return self.ready(pair, error, retry_at=retry)
            return self.publish("failed", error, retry_at=retry)

    def consent(self):
        try:
            path = self.base / "config.json"
            self.regular(path, limit=4096)
            data = json.loads(path.read_text())
            return (data == dict(version=1, domain=DOMAIN, consent=True)
                    and type(data.get("version")) is int and data.get("consent") is True)
        except (OSError, ValueError, TypeError):
            return False

    def work(self):
        if not self.consent():
            return self.publish("waiting", "consent_required")
        try:
            data = self.daemon()
            if data.get("BackendState") != "Running":
                return self.publish("waiting", "daemon_unavailable")
            if (data.get("Self", {}).get("DNSName") not in (DOMAIN, DOMAIN+".")
                    or DOMAIN not in data.get("CertDomains", [])):
                return self.publish("waiting", "identity_mismatch")
        except (OSError, ValueError, TypeError, AttributeError):
            return self.publish("waiting", "daemon_unavailable")
        return self.eligible()


def main():
    import argparse
    import sys
    parser = argparse.ArgumentParser(description="Reconcile the fixed approved tailnet TLS origin")
    parser.parse_args()  # No hostname, root, command or web-trigger switches.
    if os.geteuid() != 0:
        print("TLS lifecycle requires root", file=sys.stderr)
        return 1
    try:
        phase = Lifecycle().run()
        return 1 if phase == "failed" else 0
    except Exception:
        print("TLS lifecycle failed safely", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
