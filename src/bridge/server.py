"""stdio MCP server entry point (SPEC OPS-3, AUTH-1).

stdout carries only MCP protocol messages; all logging goes to stderr.
At startup STAFF_ID is resolved from the database into a StaffContext.
If that fails the server logs to stderr, exits non-zero and serves nothing.
No tools are registered yet (they arrive in task T7).
"""

import logging
import os
import sqlite3
import sys

from mcp.server.mcpserver import MCPServer

from bridge.auth import StaffContext, resolve_identity
from bridge.db import connect, db_path
from bridge.errors import BridgeError

log = logging.getLogger("bridge")


def configure_logging(level: int = logging.INFO) -> None:
    """Send all log records to stderr, never stdout."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)


def load_identity() -> StaffContext:
    """Resolve STAFF_ID against the database. Exits the process with status 1 on failure."""
    path = db_path()
    try:
        conn = connect(path, must_exist=True)
    except sqlite3.Error as exc:
        log.error("cannot open database %s (%s); run `python -m bridge.reset` first", path, exc)
        sys.exit(1)
    try:
        return resolve_identity(conn, os.environ.get("STAFF_ID"))
    except BridgeError as exc:
        log.error("%s: %s; refusing to start", exc.code.value, exc.message)
        sys.exit(1)
    except sqlite3.Error as exc:
        log.error("cannot read staff from %s (%s); run `python -m bridge.reset` first", path, exc)
        sys.exit(1)
    finally:
        conn.close()


def build_server(ctx: StaffContext) -> MCPServer:
    """Create the server for one fixed identity. Tools added in T7 will close over ctx."""
    return MCPServer(name="community-bridge")


def main() -> None:
    configure_logging()
    ctx = load_identity()
    server = build_server(ctx)
    log.info("starting community-bridge MCP server over stdio as %s (%s, %s)",
             ctx.staff_id, ctx.role.value, ctx.nonprofit_id)
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
