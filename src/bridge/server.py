"""stdio MCP server entry point (SPEC OPS-3).

stdout carries only MCP protocol messages; all logging goes to stderr.
No tools are registered yet (task T1).
"""

import logging
import sys

from mcp.server.mcpserver import MCPServer

log = logging.getLogger("bridge")


def configure_logging(level: int = logging.INFO) -> None:
    """Send all log records to stderr, never stdout."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)


def build_server() -> MCPServer:
    return MCPServer(name="community-bridge")


def main() -> None:
    configure_logging()
    server = build_server()
    log.info("starting community-bridge MCP server over stdio")
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
