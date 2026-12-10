"""Optional lightweight control-plane authentication middleware for enterprise intranet deployments."""

from __future__ import annotations

import secrets

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from ontopulse.core.config import get_settings

PUBLIC_PATHS = {"/health", "/docs", "/openapi.json", "/redoc", "/api/v1/mcp"}


class OptionalAdminTokenMiddleware(BaseHTTPMiddleware):
    """If ONTOPULSE_ADMIN_TOKEN is configured, require it on control-plane /api/v1/* endpoints.

    Retrieval/MCP routes authenticated via X-Grant-Key remain accessible to authorized agents.
    When ONTOPULSE_ADMIN_TOKEN is empty (default local dev), all requests pass transparently.
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        expected = get_settings().admin_token.strip()
        if not expected:
            return await call_next(request)

        path = request.url.path
        if path in PUBLIC_PATHS or not path.startswith("/api/"):
            return await call_next(request)

        # Allow retrieval routes authenticated with a namespace-scoped X-Grant-Key
        if "/retrieve/" in path and request.headers.get("x-grant-key"):
            return await call_next(request)

        provided = request.headers.get("x-admin-token", "").strip()
        if not provided:
            auth_hdr = request.headers.get("authorization", "")
            if auth_hdr.lower().startswith("bearer "):
                provided = auth_hdr[7:].strip()

        if not provided or not secrets.compare_digest(provided, expected):
            return JSONResponse(
                status_code=401,
                content={"detail": "Unauthorized: missing or invalid admin token (X-Admin-Token or Bearer)"},
            )

        return await call_next(request)
