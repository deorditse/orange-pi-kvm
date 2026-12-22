from __future__ import annotations

import contextlib
import fcntl
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from functools import lru_cache


def _process_exited(entry: Path) -> bool:
    # Linux may deny fd symlink access during task teardown before /proc/PID
    # disappears. Only independently observed terminal state permits omission.
    try:
        with (entry / 'stat').open('rb') as stream:
            record = stream.read(4097)
        if len(record) > 4096:
            return False
        identity, separator, remainder = record.partition(b' (')
        _, end, status = remainder.rpartition(b') ')
        fields = status.split()
        return (separator == b' (' and identity == entry.name.encode('ascii')
                and end == b') ' and bool(fields) and fields[0] in {b'Z', b'X'})
    except FileNotFoundError:
        try:
            entry.stat()
        except FileNotFoundError:
            return True
        except OSError:
            pass
        return False
    except (OSError, UnicodeError):
        return False


def drain_credential_writers(helper, *, expected_uid=0, proc=Path('/proc'), timeout: float = 10):
    """Drain old bash helpers AFTER atomic DENY replacement, before migration.

    The supported complete-state branch does not exec Python: bash retains its
    script FD until the unlocked old writer exits. A helper not yet opened reads
    the replacement DENY script instead. provision execs a lock-cooperating
    writer, which ensure's provisioning.lock already serializes. No argv, stdin,
    environment, process signals, or unrelated service changes are needed.
    """
    deadline = time.monotonic() + timeout
    helper = Path(helper).resolve()
    targets = {str(helper), str(helper) + ' (deleted)'}
    while True:
        busy = False
        inspection_error = None
        try:
            for entry in proc.iterdir():
                if not entry.name.isdigit():
                    continue
                try:
                    if entry.stat().st_uid != expected_uid:
                        continue
                    for fd in (entry / 'fd').iterdir():
                        try:
                            if os.readlink(fd) in targets:
                                busy = True
                        except FileNotFoundError:
                            pass
                except FileNotFoundError:
                    pass  # Exited helpers cannot subsequently write credentials.
                except PermissionError as exc:
                    if not _process_exited(entry):
                        # FD access may disappear before terminal status is
                        # observable. Keep live/unknown tasks as barriers and
                        # retry only within the existing drain deadline.
                        busy = True
                        inspection_error = exc
        except OSError as exc:
            raise StateError('Cannot safely inspect credential writers') from exc
        if not busy:
            return
        if time.monotonic() >= deadline:
            if inspection_error is not None:
                raise StateError('Cannot safely inspect credential writers') from inspection_error
            raise StateError('Credential writers did not drain before deadline')
        time.sleep(min(0.05, max(0, deadline - time.monotonic())))


HOSTNAME_RE = re.compile(r"^(?=.{1,63}$)[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?$")


class StateError(RuntimeError):
    pass


@dataclass(frozen=True)
class ApplianceState:
    username: str
    password_hash: str
    password_salt: str
    onboarding_complete: bool
    hostname: str
    schema_version: int = 2

    @property
    def password_change_required(self) -> bool:
        return not self.onboarding_complete


class ApplianceStateStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    @staticmethod
    def _derive(password: str, salt_hex: str) -> str:
        return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 240_000).hex()

    @staticmethod
    @lru_cache(maxsize=128)
    def _known_factory(password_hash: str, password_salt: str) -> bool:
        return any(hmac.compare_digest(ApplianceStateStore._derive(password, password_salt), password_hash)
                   for password in ("123", "12345678"))

    @classmethod
    def _new_state(cls) -> ApplianceState:
        salt = secrets.token_hex(16)
        return ApplianceState("admin", cls._derive("12345678", salt), salt, False, "orangepi-kvm")

    def load(self) -> ApplianceState:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            quarantined = isinstance(data, dict) and isinstance(data.get('password_hash'), str) and data['password_hash'].startswith('!')
            if quarantined:
                data['password_hash'] = data['password_hash'][1:]
            if (not isinstance(data, dict) or type(data.get("onboarding_complete")) is not bool
                    or any(not isinstance(data.get(key), str) for key in
                           ("username", "password_hash", "password_salt", "hostname"))
                    or not data["username"] or len(data["username"]) > 64
                    or ":" in data["username"] or any(ord(c) < 32 or ord(c) == 127 for c in data["username"])
                    or not HOSTNAME_RE.fullmatch(data["hostname"])
                    or not re.fullmatch(r"[a-f0-9]{64}", data["password_hash"])
                    or not re.fullmatch(r"[a-f0-9]{32}", data["password_salt"])):
                raise ValueError("Invalid state fields")
            if type(data.get('schema_version', 1)) is not int or data.get('schema_version', 1) not in {1, 2}:
                raise ValueError('Invalid state version')
            state = ApplianceState(**{key: data[key] for key in
                                     ("username", "password_hash", "password_salt", "onboarding_complete", "hostname")},
                                   schema_version=data.get('schema_version', 1))
            weak = self._known_factory(state.password_hash, state.password_salt)
            if quarantined and (not weak or state.schema_version != 2 or state.onboarding_complete):
                raise ValueError('Invalid factory credential quarantine')
            return replace(state, onboarding_complete=False) if weak else state
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise StateError("Appliance state is invalid") from exc

    def save(self, state: ApplianceState) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o750)
        temp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        try:
            previous = self.path.stat()
        except FileNotFoundError:
            previous = None
        try:
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                data = asdict(state)
                if self._known_factory(state.password_hash, state.password_salt):
                    # Old readers compare a 64-character hex digest literally.
                    # A non-hex prefix disables ALL old-release authentication;
                    # only this reader unwraps it, retaining the original identity.
                    data.update(password_hash='!' + state.password_hash,
                                onboarding_complete=False, schema_version=2)
                json.dump(data, handle, sort_keys=True)
                handle.write("\n")
                handle.flush()
                if previous is not None:
                    os.fchown(handle.fileno(), previous.st_uid, previous.st_gid)
                os.fchmod(handle.fileno(), 0o640 if previous is not None and previous.st_mode & 0o777 == 0o640 else 0o600)
                os.fsync(handle.fileno())
            os.replace(temp, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            try:
                temp.unlink()
            except FileNotFoundError:
                pass

    @contextlib.contextmanager
    def credential_lock(self, timeout=None):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o750)
        with open(self.path.parent / 'provisioning.lock', 'a', encoding='utf-8') as stream:
            os.chmod(stream.name, 0o600)
            if timeout is None:
                fcntl.flock(stream, fcntl.LOCK_EX)
            else:
                deadline = time.monotonic() + timeout
                while True:
                    try:
                        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise StateError('Credential lock deadline exceeded') from None
                        time.sleep(min(0.05, max(0, deadline - time.monotonic())))
            yield

    def ensure(self, *, lock_timeout=None) -> ApplianceState:
        # Supported old complete-state writers must first be quiesced by the
        # installer/updater: their old save() does not take this advisory lock.
        with self.credential_lock(timeout=lock_timeout):
            if not self.path.exists():
                self.save(self._new_state())
            state = self.load()
            persisted = json.loads(self.path.read_text(encoding="utf-8"))
            if (state.schema_version == 1 and persisted['onboarding_complete'] is False
                    and state.username == "123"
                    and hmac.compare_digest(state.password_hash, self._derive("123", state.password_salt))):
                state = replace(self._new_state(), hostname=state.hostname)
                self.save(state)
            elif (persisted["onboarding_complete"] != state.onboarding_complete
                  or (self._known_factory(state.password_hash, state.password_salt)
                      and not persisted['password_hash'].startswith('!'))):
                state = replace(state, schema_version=2)
                self.save(state)
            return state

    def authenticate(self, username: str, password: str) -> bool:
        state = self.load()
        candidate = self._derive(password, state.password_salt)
        return hmac.compare_digest(username.encode('utf-8'), state.username.encode('utf-8')) and hmac.compare_digest(
            candidate, state.password_hash
        )

    def prepare_onboarding(self, username: str, password: str, hostname: str) -> ApplianceState:
        username = username.strip()
        hostname = hostname.strip().lower()
        if not username or len(username) > 64 or ":" in username or any(ord(char) < 32 or ord(char) == 127 for char in username):
            raise StateError("Username is invalid")
        if password in {'123', '12345678'}:
            raise StateError("Default credentials must be changed")
        if not 8 <= len(password) <= 256:
            raise StateError("Password must contain at least 8 characters")
        if not HOSTNAME_RE.fullmatch(hostname):
            raise StateError("Hostname is invalid")
        salt = secrets.token_hex(16)
        return ApplianceState(username, self._derive(password, salt), salt, True, hostname)

    def complete_onboarding(self, username: str, password: str, hostname: str) -> ApplianceState:
        state = self.prepare_onboarding(username, password, hostname)
        self.save(state)
        return state

    def reset_onboarding(self) -> ApplianceState:
        state = self._new_state()
        self.save(state)
        return state