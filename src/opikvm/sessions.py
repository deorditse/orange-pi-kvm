"""Bounded process-local opaque sessions. No credential proof is retained."""
from __future__ import annotations

import hashlib
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Optional

COOKIE_NAME = 'opikvm_session'


@dataclass(frozen=True)
class Session:
    username: str
    generation: str
    restricted: bool
    scope: str
    csrf_token: str
    expires_at: float


class LoginLimiter:
    def __init__(self, *, clock=time.monotonic, capacity=1024):
        self.clock = clock
        self.capacity = capacity
        self.clients = OrderedDict()
        self.global_failures = []

    def _prune(self):
        cutoff = self.clock() - 60
        self.global_failures = [t for t in self.global_failures if t > cutoff]
        for key, times in list(self.clients.items()):
            times = [t for t in times if t > cutoff]
            if times:
                self.clients[key] = times
            else:
                self.clients.pop(key, None)

    def retry_after(self, client: str) -> int:
        import math
        self._prune()
        waits = []
        if len(self.global_failures) >= 30:
            waits.append(self.global_failures[0] + 60 - self.clock())
        times = self.clients.get(client, [])
        if len(times) >= 5:
            waits.append(times[0] + 60 - self.clock())
        return max(1, math.ceil(max(waits))) if waits else 0

    def failure(self, client: str) -> None:
        self._prune()
        if len(self.global_failures) < 30:
            self.global_failures.append(self.clock())
        if client not in self.clients:
            while len(self.clients) >= self.capacity:
                self.clients.popitem(last=False)
            self.clients[client] = []
        if len(self.clients[client]) < 5:
            self.clients[client].append(self.clock())


class SessionStore:
    def __init__(self, *, clock=time.monotonic, capacity=128):
        self.clock = clock
        self.capacity = capacity
        self.entries = OrderedDict()

    @staticmethod
    def digest(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def create(self, username: str, generation: str, restricted: bool, scope: str):
        now = self.clock()
        for key, entry in list(self.entries.items()):
            if entry.expires_at <= now:
                self.entries.pop(key, None)
        while len(self.entries) >= self.capacity:
            self.entries.popitem(last=False)
        token = secrets.token_urlsafe(32)
        entry = Session(username, generation, restricted, scope, secrets.token_urlsafe(32),
                        now + (600 if restricted else 28800))
        self.entries[self.digest(token)] = entry
        return token, entry

    def get(self, token: str, generation: str, scope: str) -> Optional[Session]:
        if not token or len(token) > 128:
            return None
        key = self.digest(token)
        entry = self.entries.get(key)
        if entry is None:
            return None
        if entry.expires_at <= self.clock() or entry.generation != generation:
            self.entries.pop(key, None)
            return None
        return entry if entry.scope == scope else None

    def revoke(self, token: str) -> None:
        self.entries.pop(self.digest(token), None)

    def revoke_all(self) -> None:
        self.entries.clear()
