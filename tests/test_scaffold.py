"""T1: the server starts over stdio, and src/ never writes to stdout."""

import re
import sys
from pathlib import Path

import anyio
from conftest import bridge_env
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

SRC = Path(__file__).resolve().parent.parent / "src"


def test_server_starts_over_stdio(seeded_db):
    async def run():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "bridge.server"],
            env=bridge_env(seeded_db, "cw_a"),
        )
        with anyio.fail_after(30):
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await session.list_tools()

    result = anyio.run(run)
    assert len(result.tools) == 10  # T7; the full listing is checked in test_e2e.py


# The demo is an MCP *client*: its stdout is the terminal, not a protocol stream.
NO_PRINT_EXEMPT = {Path("bridge/demo.py")}


def test_no_print_in_src():
    offenders = [
        f"{path.relative_to(SRC)}:{n}"
        for path in SRC.rglob("*.py")
        if path.relative_to(SRC) not in NO_PRINT_EXEMPT
        for n, line in enumerate(path.read_text().splitlines(), 1)
        if re.search(r"\bprint\s*\(|sys\.stdout", line)
    ]
    assert offenders == []
