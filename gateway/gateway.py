"""API-key gateway in front of chigwell/telegram-mcp, for a Claude custom connector.

Claude -> Caddy (HTTPS) -> this gateway (key check + read-only filter) -> telegram-mcp

Two ways to present the key (set one or both in gateway.env):
- MCP_API_KEY:     header  "Authorization: Bearer <key>"  on  https://HOST/mcp
- MCP_SECRET_PATH: URL     https://HOST/mcp/<secret>       (for accounts whose
                   custom-connector dialog has no "Request headers" section)
Anything else gets 401 (bad or missing header) or 404 (any other path).

The gateway also lists and runs only tools that telegram-mcp marks
readOnlyHint=True, even if TELEGRAM_EXPOSED_TOOLS is changed. It never sees the
Telegram session string.
"""

from __future__ import annotations

import hmac
import json
import logging
import os

from fastmcp.server import create_proxy
from fastmcp.server.middleware.authorization import AuthMiddleware
from fastmcp.utilities.authorization import AuthContext

log = logging.getLogger("telegram-gateway")

BACKEND_URL = os.environ.get("BACKEND_URL", "http://telegram:8765/mcp")
API_KEY = os.environ.get("MCP_API_KEY", "").strip()
SECRET_PATH = os.environ.get("MCP_SECRET_PATH", "").strip().strip("/")
MCP_PATH = "/eeQuia7ewei6ooWe"

if not API_KEY and not SECRET_PATH:
    raise SystemExit("Set MCP_API_KEY, MCP_SECRET_PATH, or both")
for name, value in (("MCP_API_KEY", API_KEY), ("MCP_SECRET_PATH", SECRET_PATH)):
    if value and len(value) < 32:
        raise SystemExit(f"{name} is too short; use at least 32 random characters")
    if name == "MCP_SECRET_PATH" and value and not value.replace("-", "").replace("_", "").isalnum():
        raise SystemExit("MCP_SECRET_PATH may only hold letters, digits, - and _")


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


class KeyCheck:
    """Pure ASGI middleware: allow a request only with the key, by header or path."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")

        # Secret URL: /mcp/<secret>  ->  served as /mcp
        if SECRET_PATH and path.startswith(MCP_PATH + "/"):
            given = path[len(MCP_PATH) + 1 :].rstrip("/")
            if _same(given, SECRET_PATH):
                scope["path"] = MCP_PATH          # in place, so access logs show /mcp
                scope["raw_path"] = MCP_PATH.encode()
                return await self.app(scope, receive, send)
            return await _reply(send, 404, "not found")

        # Header: Authorization: Bearer <key> on /mcp
        if path == MCP_PATH and API_KEY:
            auth = dict(scope.get("headers", [])).get(b"authorization", b"").decode()
            scheme, _, token = auth.partition(" ")
            if scheme.lower() == "bearer" and _same(token.strip(), API_KEY):
                return await self.app(scope, receive, send)
            return await _reply(send, 401, "invalid or missing API key")

        return await _reply(send, 404, "not found")


async def _reply(send, status: int, message: str):
    body = json.dumps({"error": message}).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


def read_only_tools(ctx: AuthContext) -> bool:
    """Allow non-tool components; allow tools only if marked read-only."""
    tool = ctx.tool
    if tool is None:
        return True
    ann = tool.annotations
    return bool(ann is not None and ann.readOnlyHint)


mcp = create_proxy(
    BACKEND_URL,
    name="telegram",
    middleware=[AuthMiddleware(auth=read_only_tools)],
)

if __name__ == "__main__":
    from starlette.middleware import Middleware

    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
    mcp.run(
        transport="http",
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8000")),
        path=MCP_PATH,
        middleware=[Middleware(KeyCheck)],
    )
