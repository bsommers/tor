"""MCP server: read-only tools over ``query``. Parameter mapping only."""

from __future__ import annotations

import inspect
import logging
import sqlite3
import sys
from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field, ValidationError

from . import __version__, query
from .config import ConfigError
from .core import OneRing
from .store import IndexUnavailable

INSTRUCTIONS = (
    "One Ring is a read-only index of the git repositories on this machine, their branches, "
    "worktrees, open GitHub pull requests and AI coding agent sessions. Use list_activity "
    "for what agents did lately, list_repos and get_repo for repository state. Results are "
    "as fresh as the last `one-ring scan` / `one-ring sync`; nothing here changes anything. "
    "Page with next_cursor. " + query.UNTRUSTED)


class Server(MCPServer):
    async def call_tool(self, name, arguments, *args, **kwargs):
        # The SDK ignores unknown arguments; a misspelled filter must not widen a query.
        tool = self._tool_manager.get_tool(name)
        if tool:
            unknown = set(arguments or {}) - set(tool.parameters.get("properties", {}))
            if unknown:
                raise ToolError(f"unknown parameter(s): {', '.join(sorted(unknown))[:200]}")
        return await super().call_tool(name, arguments, *args, **kwargs)


def _tool(ring: OneRing, params, result, operation):
    def run(**arguments):
        try:
            page = operation(ring, params(**arguments), query.MCP_LIMITS)
        except (query.QueryError, IndexUnavailable, ConfigError, ValidationError) as exc:
            raise ToolError(str(exc)) from None
        except sqlite3.Error:
            raise ToolError("the index cannot be read right now; retry, or run "
                            "one-ring scan") from None
        data = page.model_dump(mode="json")
        return CallToolResult(content=[TextContent(type="text", text=query.dumps(data))],
                              structured_content=data)

    # One source of truth: the tool's parameters are the model's fields.
    fields = []
    for name, info in params.model_fields.items():
        annotation = Annotated[(info.annotation, *info.metadata,
                                Field(description=info.description))]
        default = inspect.Parameter.empty if info.is_required() else info.default
        fields.append(inspect.Parameter(name, inspect.Parameter.KEYWORD_ONLY,
                                        default=default, annotation=annotation))
    run.__signature__ = inspect.Signature(
        fields, return_annotation=Annotated[CallToolResult, result])
    return run


def build(ring: OneRing | None = None) -> Server:
    ring = ring or OneRing(readonly=True)
    server = Server("one-ring", instructions=INSTRUCTIONS, version=__version__,
                    log_level="WARNING")
    hints = ToolAnnotations(read_only_hint=True, destructive_hint=False,
                            idempotent_hint=True, open_world_hint=False)
    for name, (params, result, operation, description) in query.OPERATIONS.items():
        server.add_tool(_tool(ring, params, result, operation), name=name,
                        description=f"{description} {query.UNTRUSTED}", annotations=hints)
    return server


def serve_stdio() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)  # stdout is the protocol
    build().run("stdio")
