from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
from dataclasses import asdict, dataclass
from pathlib import Path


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


class ApplianceStateStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    @staticmethod
    def _derive(password: str, salt_hex: str) -> str:
        return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 240_000).hex()

    @classmethod
    def _new_state(cls) -> ApplianceState:
        salt = secrets.token_hex(16)
        return ApplianceState("123", cls._derive("123", salt), salt, False, "orangepi-kvm")

    def load(self) -> ApplianceState:
        if not self.path.exists():
            return self._new_state()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return ApplianceState(
                username=str(data["username"]),
                password_hash=str(data["password_hash"]),
                password_salt=str(data["password_salt"]),
                onboarding_complete=bool(data["onboarding_complete"]),
                hostname=str(data["hostname"]),
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise StateError("Appliance state is invalid") from exc

    def save(self, state: ApplianceState) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o750)
        temp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        try:
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(asdict(state), handle, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp, 0o600)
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

    def ensure(self) -> ApplianceState:
        state = self.load()
        if not self.path.exists():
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
        if username == '123' or password == '123':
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
