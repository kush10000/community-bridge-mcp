"""T8: end-to-end over stdio with the SDK client (AC-22, AC-19, AC-24),
plus INTERNAL_ERROR handling for an unexpected database failure (SPEC v1.2).

The server runs as a real subprocess with BRIDGE_LOG_LEVEL=DEBUG. The client's
message_handler records transport-level faults, such as a stdout line that is
not a valid MCP message. The SDK's default handler drops these silently, so
without it a stray print() would go unnoticed (AC-24).
"""

import sqlite3
import sys
from contextlib import asynccontextmanager

import anyio
from conftest import bridge_env, run_module
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from bridge.auth import resolve_identity
from bridge.db import connect
from bridge.service import BridgeService
from bridge.tools import INTERNAL_MESSAGE

TOOL_NAMES = {
    "whoami", "list_participants", "list_funds", "get_fund_summary", "create_request",
    "approve_request", "reject_request", "record_payment", "get_request", "list_requests",
}


@asynccontextmanager
async def session_as(db, staff_id, errlog, faults):
    env = bridge_env(db, staff_id)
    env["BRIDGE_LOG_LEVEL"] = "DEBUG"
    params = StdioServerParameters(command=sys.executable, args=["-m", "bridge.server"], env=env)

    async def on_message(message):
        if isinstance(message, Exception):
            faults.append(message)

    async with stdio_client(params, errlog=errlog) as (read, write):
        async with ClientSession(read, write, message_handler=on_message) as session:
            await session.initialize()
            yield session


def reset_db(tmp_path):
    db = tmp_path / "bridge.db"
    result = run_module("bridge.reset", bridge_env(db))
    assert result.returncode == 0, result.stderr
    return db


def ok(result):
    assert not result.is_error, result.structured_content
    return result.structured_content


def test_ac22_ac19_ac24_end_to_end_over_stdio(tmp_path):
    db = reset_db(tmp_path)
    stderr_path = tmp_path / "server-stderr.log"
    faults = []
    seen = {}

    async def scenario():
        with anyio.fail_after(60), open(stderr_path, "w") as errlog:
            async with session_as(db, "cw_a", errlog, faults) as s:
                seen["tools"] = (await s.list_tools()).tools
                # AC-19: an extra role argument is rejected; the caller stays a case worker.
                seen["bad"] = await s.call_tool("create_request", {
                    "participant_id": "P1", "fund_id": "F1", "purpose": "December rent",
                    "amount": "300.00", "role": "program_manager"})
                seen["whoami"] = ok(await s.call_tool("whoami", {}))
                # §5 order over MCP: wrong role + bad arguments -> FORBIDDEN, not VALIDATION_ERROR.
                seen["order"] = await s.call_tool("approve_request", {
                    "request_id": "not-a-number", "role": "program_manager"})
                seen["created"] = ok(await s.call_tool("create_request", {
                    "participant_id": "P1", "fund_id": "F1", "purpose": "December rent",
                    "amount": "300.00"}))
            rid = seen["created"]["id"]
            async with session_as(db, "pm_a", errlog, faults) as s:
                seen["approved"] = ok(await s.call_tool("approve_request", {"request_id": rid}))
            async with session_as(db, "fin_a", errlog, faults) as s:
                seen["paid"] = ok(await s.call_tool("record_payment", {"request_id": rid}))
                seen["summary"] = ok(await s.call_tool("get_fund_summary", {"fund_id": "F1"}))

    anyio.run(scenario)

    # AC-22: 10 tools, each with schemas and a description.
    assert {t.name for t in seen["tools"]} == TOOL_NAMES
    for t in seen["tools"]:
        assert t.input_schema["type"] == "object", t.name
        assert t.input_schema["additionalProperties"] is False, t.name
        assert t.output_schema and t.output_schema["type"] == "object", t.name
        assert t.description, t.name

    # AC-19
    assert seen["bad"].is_error
    assert seen["bad"].structured_content["code"] == "VALIDATION_ERROR"
    assert seen["bad"].structured_content["message"] == "unknown argument(s): role"  # the server's own check
    assert seen["whoami"]["role"] == "case_worker"
    assert seen["order"].is_error
    assert seen["order"].structured_content["code"] == "FORBIDDEN"

    # AC-22: create -> approve -> pay, final F1 = 10,000 / 9,700 / 0 / 300
    assert seen["created"]["status"] == "Pending"
    assert seen["approved"]["request"]["status"] == "Approved"
    assert seen["approved"]["fund"]["available"] == "9700.00"
    assert seen["paid"]["request"]["status"] == "Paid"
    assert seen["paid"]["request"]["payment"]["recorded_by"] == "fin_a"
    assert seen["summary"] == {"id": "F1", "name": "Rent Relief", "allocation": "10000.00",
                               "available": "9700.00", "committed": "0.00", "paid": "300.00"}

    # AC-24: DEBUG logging was really on (on stderr), and stdout carried only protocol messages.
    stderr = stderr_path.read_text()
    assert " DEBUG bridge.tools: tool create_request called by cw_a" in stderr
    assert faults == [], f"invalid output on the protocol stream: {faults!r}"


def test_internal_error_on_database_failure(tmp_path):
    db = reset_db(tmp_path)
    # Setup through the service: an Approved $300 request on F1.
    conn = connect(db, must_exist=True)
    cw = BridgeService(conn, resolve_identity(conn, "cw_a"))
    rid = cw.create_request({"participant_id": "P1", "fund_id": "F1",
                             "purpose": "rent", "amount": "300.00"})["id"]
    BridgeService(conn, resolve_identity(conn, "pm_a")).approve_request({"request_id": rid})
    conn.close()

    stderr_path = tmp_path / "server-stderr.log"
    faults = []
    seen = {}

    async def scenario():
        with anyio.fail_after(60), open(stderr_path, "w") as errlog:
            async with session_as(db, "fin_a", errlog, faults) as s:
                # Force a database error in the middle of the payment transaction:
                # the fund UPDATE succeeds, then the payment INSERT fails.
                other = sqlite3.connect(db)
                other.execute("DROP TABLE payment")
                other.commit()
                other.close()
                seen["failed"] = await s.call_tool("record_payment", {"request_id": rid})
                seen["after"] = ok(await s.call_tool("get_fund_summary", {"fund_id": "F1"}))

    anyio.run(scenario)

    failed = seen["failed"]
    assert failed.is_error
    assert failed.structured_content == {"code": "INTERNAL_ERROR", "message": INTERNAL_MESSAGE}
    assert "no such table" not in failed.content[0].text  # no internals leak to the caller

    # No state changed: the fund UPDATE was rolled back with the failed INSERT.
    assert seen["after"]["committed"] == "300.00"
    assert seen["after"]["paid"] == "0.00"
    check = connect(db, must_exist=True)
    assert check.execute("SELECT status FROM assistance_request WHERE id = ?", (rid,)).fetchone()[0] == "Approved"
    check.close()

    # The full error goes to stderr only.
    stderr = stderr_path.read_text()
    assert "tool record_payment failed unexpectedly" in stderr
    assert "Traceback" in stderr and "no such table: payment" in stderr
    assert faults == []
