"""Demo client (task T9).

    python -m bridge.demo

Resets the database at BRIDGE_DB (default data/bridge.db), then starts the
MCP server over stdio three times, as cw_a, pm_a and fin_a, using the official
SDK client. It discovers the tools, creates a $300.00 request, approves it,
records the payment and prints each step and the final fund summary.

This is a client, not the server: its stdout is the terminal, not an MCP
stream, so it prints. (tests/test_scaffold.py exempts this one file from the
no-print rule.) Server logs go to demo-server.log next to the database.
"""

import os
import sys
from pathlib import Path

import anyio
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from bridge.db import connect, db_path
from bridge.reset import reset


def say(line: str = "") -> None:
    print(line, flush=True)


def fund_line(f: dict) -> str:
    return (f"allocation {f['allocation']} | available {f['available']} | "
            f"committed {f['committed']} | paid {f['paid']}")


async def call(session: ClientSession, name: str, args: dict) -> dict:
    result = await session.call_tool(name, args)
    if result.is_error:
        raise SystemExit(f"{name} failed: {result.structured_content}")
    return result.structured_content


class Demo:
    def __init__(self, db: Path, errlog) -> None:
        self.db = db
        self.errlog = errlog

    def params(self, staff_id: str) -> StdioServerParameters:
        env = dict(os.environ, BRIDGE_DB=str(self.db), STAFF_ID=staff_id)
        return StdioServerParameters(command=sys.executable, args=["-m", "bridge.server"], env=env)

    async def as_staff(self, step: int, staff_id: str, work) -> None:
        async with stdio_client(self.params(staff_id), errlog=self.errlog) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                me = await call(session, "whoami", {})
                say(f"[{step}] Server started as {me['staff_id']} "
                    f"({me['role']}, {me['nonprofit_name']})")
                await work(session)

    async def run(self) -> None:
        state: dict = {}

        async def case_worker(s: ClientSession) -> None:
            tools = (await s.list_tools()).tools
            say(f"    Discovered {len(tools)} tools: {', '.join(sorted(t.name for t in tools))}")
            req = await call(s, "create_request", {
                "participant_id": "P1", "fund_id": "F1",
                "purpose": "December rent", "amount": "300.00"})
            state["id"] = req["id"]
            say(f"    create_request -> request #{req['id']}: {req['participant_id']} on "
                f"{req['fund_id']}, ${req['amount']}, \"{req['purpose']}\", status {req['status']}")
            f = await call(s, "get_fund_summary", {"fund_id": "F1"})
            say(f"    F1 now: {fund_line(f)}")

        async def program_manager(s: ClientSession) -> None:
            out = await call(s, "approve_request", {"request_id": state["id"]})
            r = out["request"]
            say(f"    approve_request -> request #{r['id']} {r['status']} by {r['decided_by']}")
            say(f"    F1 now: {fund_line(out['fund'])}")

        async def finance(s: ClientSession) -> None:
            out = await call(s, "record_payment", {"request_id": state["id"]})
            r, p = out["request"], out["request"]["payment"]
            say(f"    record_payment -> request #{r['id']} {r['status']}; payment #{p['id']} "
                f"of ${p['amount']} recorded by {p['recorded_by']}")
            state["final"] = await call(s, "get_fund_summary", {"fund_id": "F1"})

        await self.as_staff(1, "cw_a", case_worker)
        await self.as_staff(2, "pm_a", program_manager)
        await self.as_staff(3, "fin_a", finance)

        f = state["final"]
        say()
        say(f"Final fund summary: {f['id']} {f['name']}")
        say(f"    {fund_line(f)}")


def main() -> None:
    db = db_path()
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(db)
    try:
        reset(conn)
    finally:
        conn.close()
    log_path = db.parent / "demo-server.log"
    say("Community Bridge MCP demo")
    say(f"Database reset: {db} (server logs: {log_path})")
    say()
    with open(log_path, "w") as errlog:
        anyio.run(Demo(db, errlog).run)


if __name__ == "__main__":
    main()
