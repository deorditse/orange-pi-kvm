from __future__ import annotations

import base64
import secrets
from collections.abc import Callable

from fastapi import HTTPException, Request, WebSocket, status


class BasicAuth:
    def __init__(
        self,
        username: str | None = None,
        password: str | None = None,
        verifier: Callable[[str, str], bool] | None = None,
    ) -> None:
        self.username = username
        self.password = password
        self.verifier = verifier

    @staticmethod
    def credentials(header: str | None) -> tuple[str, str] | None:
        if not header or not header.startswith("Basic "):
            return None
        try:
            raw = base64.b64decode(header[6:], validate=True).decode("utf-8")
            username, password = raw.split(":", 1)
        except (ValueError, UnicodeDecodeError):
            return None
        return username, password

    def valid_header(self, header: str | None) -> bool:
        credentials = self.credentials(header)
        if credentials is None:
            return False
        username, password = credentials
        if self.verifier is not None:
            return self.verifier(username, password)
        if self.username is None or self.password is None:
            return False
        return secrets.compare_digest(username, self.username) and secrets.compare_digest(password, self.password)

    def require_request(self, request: Request) -> None:
        if not self.valid_header(request.headers.get("authorization")):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required",
                headers={"WWW-Authenticate": 'Basic realm="Orange Pi KVM"'},
            )

    async def require_websocket(self, websocket: WebSocket) -> bool:
        if self.valid_header(websocket.headers.get("authorization")):
            return True
        await websocket.close(code=4401, reason="Authentication required")
        return False
