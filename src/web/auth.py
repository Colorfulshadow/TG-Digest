from __future__ import annotations

import base64
import secrets as stdlib_secrets

from fastapi import Request
from fastapi.responses import Response
from starlette.middleware.base import BaseHTTPMiddleware

from src.config.settings import SecretSettings


class OptionalBasicAuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, secrets: SecretSettings) -> None:
        super().__init__(app)
        self.secrets = secrets

    async def dispatch(self, request: Request, call_next):
        if not self._auth_enabled() or self._is_public_path(request.url.path):
            return await call_next(request)
        if self._authorized(request):
            return await call_next(request)
        return Response(
            "Authentication required",
            status_code=401,
            headers={"WWW-Authenticate": 'Basic realm="TG-Digest"'},
        )

    def _auth_enabled(self) -> bool:
        return self.secrets.is_configured("web_auth_user", "web_auth_pass")

    @staticmethod
    def _is_public_path(path: str) -> bool:
        return (
            path in {"/healthz", "/api/status"}
            or path.startswith("/docs")
            or path.startswith("/openapi")
        )

    def _authorized(self, request: Request) -> bool:
        header = request.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        try:
            decoded = base64.b64decode(header.removeprefix("Basic ").strip()).decode("utf-8")
            username, password = decoded.split(":", 1)
        except Exception:
            return False
        expected_user = self.secrets.reveal("web_auth_user") or ""
        expected_pass = self.secrets.reveal("web_auth_pass") or ""
        return stdlib_secrets.compare_digest(
            username, expected_user
        ) and stdlib_secrets.compare_digest(password, expected_pass)
