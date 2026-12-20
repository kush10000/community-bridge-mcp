"""stdio MCP server entry point (SPEC OPS-3, AUTH-1, §7).

stdout carries only MCP protocol messages; all logging goes to stderr.
At startup STAFF_ID is resolved from the database into a StaffContext.
If that fails the server logs to stderr, exits non-zero and serves nothing.

The low-level SDK Server is used so the tools' arguments reach the service
unvalidated: the service checks the role before the arguments (SPEC §5).

Environment:
    STAFF_ID           fixture identity to run as (required)
    BRIDGE_DB          database file (default data/bridge.db)
    BRIDGE_LOG_LEVEL   DEBUG, INFO (default), WARNING or ERROR
"""

import logging
import os
import sqlite3
import sys
from typing import Any

import anyio
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from bridge import tools
from bridge.auth import resolve_identity
from bridge.db import connect, db_path
from bridge.errors import BridgeError
from bridge.service import BridgeService

log = logging.getLogger("bridge")


def configure_logging(level: int | str = logging.INFO) -> None:
    """Send all log records to stderr, never stdout."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)


def open_service() -> BridgeService:
    """Open the database and resolve STAFF_ID. Exits the process with status 1 on failure."""
    path = db_path()
    try:
        conn = connect(path, must_exist=True)
    except sqlite3.Error as exc:
        log.error("cannot open database %s (%s); run `python -m bridge.reset` first", path, exc)
        sys.exit(1)
    try:
        ctx = resolve_identity(conn, os.environ.get("STAFF_ID"))
    except BridgeError as exc:
        conn.close()
        log.error("%s: %s; refusing to start", exc.code.value, exc.message)
        sys.exit(1)
    except sqlite3.Error as exc:
        conn.close()
        log.error("cannot read staff from %s (%s); run `python -m bridge.reset` first", path, exc)
        sys.exit(1)
    return BridgeService(conn, ctx)


def build_server(service: BridgeService) -> Server[Any]:
    """The MCP server for one fixed identity, exposing the 10 tools of SPEC §7."""

    async def on_list_tools(ctx: Any, params: types.PaginatedRequestParams | None) -> types.ListToolsResult:
        return types.ListToolsResult(tools=tools.list_tools())

    async def on_call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        return tools.call_tool(service, params.name, params.arguments)

    return Server("community-bridge", on_list_tools=on_list_tools, on_call_tool=on_call_tool)


async def serve_stdio(server: Server[Any]) -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    configure_logging(os.environ.get("BRIDGE_LOG_LEVEL", "INFO").upper())
    service = open_service()
    ctx = service.ctx
    log.info("starting community-bridge MCP server over stdio as %s (%s, %s)",
             ctx.staff_id, ctx.role.value, ctx.nonprofit_id)
    try:
        anyio.run(serve_stdio, build_server(service))
    finally:
        service.conn.close()


if __name__ == "__main__":
    main()
