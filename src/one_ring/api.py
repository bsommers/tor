"""Localhost HTTP server: GET-only JSON API and Streamable HTTP MCP at /mcp.

One middleware guards every route (including the mounted MCP app): Host, Origin,
bearer token, method and body size. It binds 127.0.0.1 and sends no CORS headers.
"""

from __future__ import annotations

import contextlib
import hmac
import json
import socket
import sqlite3
import sys
from typing import Annotated

import uvicorn
from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from mcp.server.transport_security import TransportSecuritySettings
from starlette.exceptions import HTTPException

from . import __version__, auth, mcp_server, query
from .config import ConfigError
from .core import OneRing
from .store import IndexUnavailable

HOST = "127.0.0.1"
DEFAULT_PORT = 47821
MAX_BODY = 64 * 1024

ROUTES = {
    "get_overview": "/api/v1/overview",
    "list_repos": "/api/v1/repos",
    "get_repo": "/api/v1/repos/{repo_id}",
    "list_branches": "/api/v1/branches",
    "list_worktrees": "/api/v1/worktrees",
    "list_pull_requests": "/api/v1/pull-requests",
    "list_activity": "/api/v1/activity",
}


def problem(status: int, detail: str, title: str) -> Response:
    body = json.dumps({"type": "about:blank", "title": title, "status": status,
                       "detail": detail})
    headers = {"www-authenticate": "Bearer"} if status == 401 else None
    return Response(body, status, headers, media_type="application/problem+json")


class Guard:
    """Pure ASGI, so that it also covers mounted apps."""

    def __init__(self, app, port: int):
        self.app = app
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.origins = {f"http://{h}" for h in self.hosts}

    def refusal(self, scope) -> Response | None:
        seen: dict[bytes, list[bytes]] = {}
        for name, value in scope["headers"]:
            seen.setdefault(name.lower(), []).append(value)

        def one(name: bytes) -> str | None:
            values = seen.get(name)
            if values is None:
                return None
            return values[0].decode("latin-1") if len(values) == 1 else "\0repeated"

        host = one(b"host")
        if host is None or host.lower() not in self.hosts:
            return problem(421, "unexpected Host header", "Misdirected request")
        origin = one(b"origin")
        if origin is not None and origin.lower() not in self.origins:
            return problem(403, "cross-origin requests are refused", "Forbidden")
        if (one(b"sec-fetch-site") or "").lower() == "cross-site":
            return problem(403, "cross-site requests are refused", "Forbidden")
        try:
            token = auth.read()  # per request, so a rotation takes effect at once
        except ConfigError:
            return problem(503, "the server token cannot be read", "Unavailable")
        scheme, _, given = (one(b"authorization") or "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(
                given.strip().encode("latin-1", "replace"), token.encode()):
            return problem(401, "a bearer token is required (one-ring token show)",
                           "Unauthorized")
        allowed = ("POST",) if scope["path"].rstrip("/") == "/mcp" else ("GET", "HEAD")
        if scope["method"] not in allowed:
            return problem(405, f"only {' and '.join(allowed)} here", "Method not allowed")
        length = one(b"content-length")
        if length is not None and (not length.isdigit() or int(length) > MAX_BODY):
            return problem(413, "request body too large", "Content too large")
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return  # no websockets
        if refused := self.refusal(scope):
            return await refused(scope, receive, send)

        async def private(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []),
                                      (b"cache-control", b"no-store"),
                                      (b"x-content-type-options", b"nosniff")]
            await send(message)

        await self.app(scope, receive, private)


def _route(app: FastAPI, ring: OneRing, name: str, path: str) -> None:
    params, result, operation, description = query.OPERATIONS[name]

    def answer(values):
        return operation(ring, values, query.HTTP_LIMITS)

    if name == "get_repo":
        def endpoint(repo_id: str, request: Request, detail: str = "summary"):
            if extra := set(request.query_params) - {"detail"}:
                raise query.QueryError(
                    f"unknown parameter(s): {', '.join(sorted(extra))[:200]}")
            if len(repo_id) != 12 or set(repo_id) - set("0123456789abcdef"):
                raise query.NotFound("no such repo_id")
            if detail not in ("summary", "full"):
                raise query.QueryError("'detail' must be summary or full")
            return answer(params(repo=repo_id, detail=detail))
    elif not params.model_fields:
        def endpoint(request: Request):
            if request.query_params:
                raise query.QueryError("this route takes no parameters")
            return answer(params())
    else:
        def endpoint(values: Annotated[params, Query()]):
            return answer(values)
        endpoint.__annotations__ = {"values": Annotated[params, Query()]}

    app.add_api_route(path, endpoint, methods=["GET", "HEAD"], name=name, operation_id=name,
                      description=f"{description} {query.UNTRUSTED}", response_model=result)


def build(port: int, ring: OneRing | None = None):
    """The guarded ASGI application for a server listening on ``port``."""
    ring = ring or OneRing(readonly=True)
    server = mcp_server.build(ring)
    hosts = [f"127.0.0.1:{port}", f"localhost:{port}"]
    mcp_app = server.streamable_http_app(
        stateless_http=True, json_response=True, max_request_body_size=MAX_BODY,
        transport_security=TransportSecuritySettings(
            allowed_hosts=hosts, allowed_origins=[f"http://{h}" for h in hosts]))

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        async with server.session_manager.run():
            yield

    # No docs pages: the default ones load scripts from a CDN.
    app = FastAPI(title="One Ring", version=__version__, docs_url=None, redoc_url=None,
                  lifespan=lifespan, description=query.UNTRUSTED)
    for name, path in ROUTES.items():
        _route(app, ring, name, path)

    @app.exception_handler(query.NotFound)
    def not_found(_request, exc):
        return problem(404, str(exc), "Not found")

    @app.exception_handler(query.QueryError)
    def bad_query(_request, exc):
        return problem(400, str(exc), "Bad request")

    @app.exception_handler(RequestValidationError)
    def invalid(_request, exc):
        where = "; ".join(f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}"
                          for e in exc.errors()[:5])
        return problem(400, where[:500], "Bad request")

    @app.exception_handler(IndexUnavailable)
    def unavailable(_request, exc):
        return problem(503, str(exc), "Index unavailable")

    @app.exception_handler(sqlite3.Error)
    def database(_request, _exc):
        return problem(503, "the index cannot be read right now", "Index unavailable")

    @app.exception_handler(HTTPException)
    def http_error(_request, exc):
        return problem(exc.status_code, str(exc.detail), "Error")

    app.mount("/", mcp_app)  # serves /mcp; after the API routes
    return Guard(app, port)


def serve(port: int = DEFAULT_PORT) -> None:
    auth.ensure()
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listener.bind((HOST, port))
    except (OSError, OverflowError) as exc:
        listener.close()
        raise ConfigError(f"cannot listen on {HOST}:{port}: {exc} (try --port)") from exc
    port = listener.getsockname()[1]
    config = uvicorn.Config(build(port), log_level="warning", access_log=False,
                            limit_concurrency=32, server_header=False, proxy_headers=False,
                            ws="none")
    print(f"One Ring read-only API on http://{HOST}:{port}/api/v1 and MCP on "
          f"http://{HOST}:{port}/mcp\nToken: one-ring token show", file=sys.stderr, flush=True)
    try:
        uvicorn.Server(config).run(sockets=[listener])
    finally:
        listener.close()
