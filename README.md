# Community Bridge – Emergency Assistance Funding MCP Server

A headless [Model Context Protocol](https://modelcontextprotocol.io) server that tracks emergency assistance requests from submission to payment against fixed grant funds. AI assistants and other MCP clients call ten tools over stdio; there is no UI. The specification, with requirement IDs, acceptance criteria and traceability, is in [SPEC.md](SPEC.md).

Approval moves a request's amount from *available* to *committed*, and recording the simulated payment moves it to *paid*. Available is always allocation − committed − paid, so it is reduced only once. Case workers submit requests, program managers approve or reject them, and finance records payments. Each staff member belongs to one nonprofit and sees only its records.

## Stack

| Component | Version |
|---|---|
| Python | 3.12 (`.python-version`; tested on 3.12.16) |
| Official MCP Python SDK (`mcp`) | **2.4.0** (pinned with `==` in `pyproject.toml`) |
| pytest | 9.2.0 (pinned with `==`) |
| SQLite | standard library `sqlite3` |
| Package manager | uv (tested with 0.13.15); every dependency is locked in `uv.lock` |

Notable locked transitive packages: anyio 4.16.0, pydantic 2.14.4, jsonschema 4.26.0. `uv.lock` holds 37 entries, including this project.

## Commands

Run all commands from the repository root. uv downloads Python 3.12 if it is missing.

```bash
# Setup: create .venv with the exact locked versions
uv sync --locked

# Reset: wipe the database and load the seed data (separate from server startup)
uv run python -m bridge.reset

# Run: start the stdio server as one fixture identity (waits for MCP messages on stdin)
STAFF_ID=cw_a uv run python -m bridge.server

# Test
uv run pytest -v

# Demo: reset, then run the server as cw_a, pm_a and fin_a in turn
uv run python -m bridge.demo
```

Environment variables:

| Variable | Meaning | Default |
|---|---|---|
| `STAFF_ID` | Fixture identity the server runs as | required; the server exits non-zero if it is missing or unknown |
| `BRIDGE_DB` | SQLite database file | `data/bridge.db` (relative to the working directory) |
| `BRIDGE_LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING` or `ERROR` | `INFO` |

The seed has two nonprofits. **Community Bridge** has fund F1 "Rent Relief" ($10,000.00), fund F3 "Utilities" ($5,000.00), participants P1 and P3, and staff `cw_a`, `pm_a` and `fin_a`. **Harbor Aid** has fund F2 ($8,000.00), participant P2, and staff `cw_b`, `pm_b` and `fin_b`.

## Claude Desktop configuration

Each process runs as one staff member, so add one entry per identity. Replace `/ABSOLUTE/PATH/TO/community-bridge-mcp` with your checkout, use the full path from `which uv` if Claude Desktop can't find `uv`, and run the reset once first.

```json
{
  "mcpServers": {
    "community-bridge-case-worker": {
      "command": "uv",
      "args": ["--directory", "/ABSOLUTE/PATH/TO/community-bridge-mcp",
               "run", "python", "-m", "bridge.server"],
      "env": {
        "STAFF_ID": "cw_a",
        "BRIDGE_DB": "/ABSOLUTE/PATH/TO/community-bridge-mcp/data/bridge.db"
      }
    },
    "community-bridge-program-manager": {
      "command": "uv",
      "args": ["--directory", "/ABSOLUTE/PATH/TO/community-bridge-mcp",
               "run", "python", "-m", "bridge.server"],
      "env": {
        "STAFF_ID": "pm_a",
        "BRIDGE_DB": "/ABSOLUTE/PATH/TO/community-bridge-mcp/data/bridge.db"
      }
    }
  }
}
```

This configuration was **not** tried in Claude Desktop. It uses the same command and environment variables that the end-to-end tests and the demo use to start the server.

## Demo output

Real output of `uv run python -m bridge.demo`, run on 2026-12-20:

```
Community Bridge MCP demo
Database reset: data/bridge.db (server logs: data/demo-server.log)

[1] Server started as cw_a (case_worker, Community Bridge)
    Discovered 10 tools: approve_request, create_request, get_fund_summary, get_request, list_funds, list_participants, list_requests, record_payment, reject_request, whoami
    create_request -> request #1: P1 on F1, $300.00, "December rent", status Pending
    F1 now: allocation 10000.00 | available 10000.00 | committed 0.00 | paid 0.00
[2] Server started as pm_a (program_manager, Community Bridge)
    approve_request -> request #1 Approved by pm_a
    F1 now: allocation 10000.00 | available 9700.00 | committed 300.00 | paid 0.00
[3] Server started as fin_a (finance, Community Bridge)
    record_payment -> request #1 Paid; payment #1 of $300.00 recorded by fin_a

Final fund summary: F1 Rent Relief
    allocation 10000.00 | available 9700.00 | committed 0.00 | paid 300.00
```

## How it is built

`money.py` converts decimal strings to integer cents and back with `Decimal`, never floats, and rejects anything not matching `^\d+(\.\d{1,2})?$`. A second guard rejects values that aren't whole cents, so nothing is silently truncated. `db.py` stores money as INTEGER cents and enforces last-resort rules: committed plus paid never exceeds the allocation, amounts are positive, and a request has at most one payment (`UNIQUE(request_id)`).

`auth.py` resolves `STAFF_ID` against the `staff` table once at startup into a fixed context (staff ID, role, nonprofit), or the server logs to stderr and exits with status 1. It also holds the single permission table (tool → allowed roles) and its guard.

`service.py` holds all business rules. Every operation runs in this order: role check, input validation, loading records filtered by the caller's nonprofit, state check, funds check, commit. Role and nonprofit come only from the startup context. Another nonprofit's records return `NOT_FOUND`, and a wrong-role caller gets `FORBIDDEN` even for an ID that doesn't exist, so errors can't reveal which IDs exist.

`tools.py` declares the ten SPEC §7 tools, each with an input schema that rejects unknown properties, an output schema, and a description of its purpose, role and money effect. Results are structured content; errors are tool results with `isError: true` and `{"code", "message"}`. Unexpected exceptions become `INTERNAL_ERROR` with a generic message, with the traceback on stderr only. `server.py` uses the SDK's **low-level** `Server`. The high-level `MCPServer` validates arguments before tool code runs, so it would report bad input before checking the role. An end-to-end test confirms the order: a case worker calling `approve_request` with a non-numeric ID and an extra `role` gets `FORBIDDEN`, not `VALIDATION_ERROR`.

## Competing approvals

Two approvals may arrive at once on a fund that can cover only one. Three layers protect it:

1. **`BEGIN IMMEDIATE`.** Approval and payment take SQLite's write lock at the start, so competing writes run in turn. A waiting writer blocks for up to the 5-second busy timeout.
2. **A guarded UPDATE.** Money is reserved with `UPDATE fund SET committed_cents = committed_cents + :amt WHERE … AND allocation_cents - committed_cents - paid_cents >= :amt`. The check and the write are one statement. If no row changes, the result is `INSUFFICIENT_FUNDS`, the transaction rolls back and the request stays Pending. Status changes are guarded the same way (`WHERE status = 'Pending'` for approval, `WHERE status = 'Approved'` for payment).
3. **Database constraints.** The fund CHECK and the payment UNIQUE rule are a final backstop.

The concurrency tests run real threads, each with its own connection, released together by a `threading.Barrier`, 50 times each on a fresh database. AC-12 approves two $300 requests against $500 available: exactly one must succeed, available must end at $200.00, and MON-4 must hold. AC-13 records two payments on one request at once, and exactly one Payment may result.

As a break-it, approval was rewritten without the lock or the guard: read the fund, check in Python, then write the computed total. **AC-12 failed in 50 of 50 runs**, always with both approvals `ok`. Both threads read $500 available and wrote committed = $9,800.00, so one write erased the other and $600 was approved against $500. The CHECK missed it because $9,800 is within the allocation, and all 27 single-threaded service tests still passed. With the real code restored, **AC-12 and AC-13 passed 50 of 50 runs each**.

## Verification approach

I did not write code. I reviewed every test list and break-it report against the §9 acceptance criteria, with a second AI (Claude chat) as a reviewer, before each commit. This follows SPEC §10 (v1.1), where the agent writes tests and code together. Every acceptance criterion has at least one test named after it (for example `test_ac05_insufficient_funds`). AC-19, AC-22 and AC-24 share an end-to-end test, and AC-19 also has a service-level test. Failure tests snapshot the fund, request and payment tables and assert they are unchanged. A MON-4 test checks, after mixed activity, that committed equals the Approved total and paid equals both the Paid total and the payment total.

Tests can pass for the wrong reason, so each key rule also got a **break-it check**: break the code on purpose, require the matching test to fail, then revert and compare against a backup checksum. Every check from T2 to T8, plus one in T10:

| Task | Deliberate break | What caught it |
|---|---|---|
| T2 | `parse_amount` accepts `"0"` | `test_parse_rejects[0]`, `test_parse_rejects[0.00]` |
| T2 | Pattern allows 3 decimal places | `test_parse_rejects[10.555]` |
| T2 | `UNIQUE` removed from `payment.request_id` | `test_rejects_duplicate_payment_for_one_request` |
| T2 | Fund CHECK committed + paid ≤ allocation removed | `test_rejects_fund_overcommitted_on_insert`, `…_on_update` |
| T2 | Whole-cents guard switched off | `test_conversion_never_truncates_when_pattern_is_bypassed` ("got 1055 (truncated)") |
| T4 | Role guard lets every role through | 11 tests: the 8 forbidden role/tool pairs in `test_guard`, and the 3 `test_guard_denies_unknown_tool` |
| T4 | Server starts with an unknown `STAFF_ID` | `test_ac18_…[unset]`, `test_ac18_…[ghost]` (exit code was 0) |
| T5 | Funds check removed from the approval UPDATE | `test_ac05_insufficient_funds`, `test_mon4_…` (the database CHECK raised a raw `IntegrityError`) |
| T5 | Pay a Pending request: state check only | **Nothing failed** (89 passed); see below |
| T5 | Pay a Pending request: state check and guarded status UPDATE | `test_ac10_pay_pending_request` (after the test was strengthened) |
| T5 | No `nonprofit_id` filter when loading a request | `test_ac15_other_nonprofit_not_found` |
| T5 | Case worker allowed to approve | `test_guard[approve_request-case_worker]`, `test_ac14_…`, `test_ac20_…` |
| T5 | Second payment allowed by the state check | `test_ac09_repeat_payment` (UNIQUE raised `IntegrityError`), `test_mon4_…` |
| T5 | Payment does not release committed | `test_ac03_…`, `test_ac09_…`, `test_ac11_…`, `test_mon4_…` |
| T6 | Approval without lock or guard: read, check in Python, write | `test_ac12_…` failed 50/50 |
| T8 | `print()` added in `approve_request` | `test_no_print_in_src` only; the end-to-end test passed (see below) |
| T10 | Role check moved after input validation in `approve_request` | `test_ac22_ac19_ac24_end_to_end_over_stdio` |

**The AC-10 fix (T5).** Allowing payment of a Pending request at first broke nothing. Paying requires the amount to be committed in the fund, and the original test had nothing committed in F1, so that layer refused the payment. AC-10 (and AC-9, which had the same weakness) now keeps another approved request committed. The break then passed because of the guarded `WHERE status = 'Approved'` update, and only breaking both made AC-10 fail. The code was right, but the test had not isolated its rule.

**The `print()` finding (T8).** A `print()` in a tool did not fail the end-to-end test. While serving, MCP SDK 2.4.0's `stdio_server` points file descriptor 1 at stderr and keeps the protocol on a private copy of stdout; with `flush=True`, the text appeared in the server's stderr log. The static check `test_no_print_in_src` caught it. The end-to-end test still records invalid protocol lines with its own `message_handler`, since the SDK client's default handler silently ignores them.

One break-it result changed the specification. In T5 the database constraints stopped two bad writes, but the caller got a raw database exception, so SPEC v1.2 added `INTERNAL_ERROR`. A test drops the `payment` table while the server runs, forcing a failure halfway through a payment. It checks that the caller gets a generic `INTERNAL_ERROR`, the fund update is rolled back, and the traceback appears only on stderr.

## Test results

Final run, 2026-12-20:

```
platform darwin -- Python 3.12.16, pytest-9.2.0, pluggy-1.7.0
plugins: anyio-4.16.0
============================= 195 passed in 9.25s ==============================
```

| File | Tests |
|---|---|
| `test_auth.py` | 40 |
| `test_concurrency.py` | 100 (AC-12 ×50, AC-13 ×50) |
| `test_db.py` | 4 |
| `test_demo.py` | 1 |
| `test_money.py` | 14 |
| `test_reset.py` | 2 |
| `test_scaffold.py` | 2 |
| `test_service.py` | 27 |
| `test_tools.py` | 3 |
| `test_e2e.py` | 2 |

No test failed or was skipped. These checks were **not** run or have no test:

- `list_requests` with a `status` filter, and `VALIDATION_ERROR` for an invalid status.
- `get_request` returning the payment of a Paid request. It is checked only through the result of `record_payment`.
- The 64-bit upper limit on amounts.
- SQLite busy past the 5-second timeout.
- The Claude Desktop configuration above.
- The tool descriptions were not evaluated with a real LLM client.

SPEC §14 maps every requirement ID to code and tests, and marks these gaps.

## Time spent

| Phase | Active minutes |
|---|---|
| Specification and AI discussion | 90 (5:00 am to 6:30 am)|
| Implementation and testing (T1–T10) | 90 (10:30 am to 12 noon)|
| **Total** | 180 |

## Known limitations

- **One identity per server process.** `STAFF_ID` is read once at startup, so several staff members need several processes or Claude Desktop entries. SPEC §11 describes per-request identity from OAuth tokens. The service already reads identity from a context object, so business code would not change.
- **SQLite has a single writer.** `BEGIN IMMEDIATE` queues competing writes, so they never run in parallel. A writer waiting past the 5-second busy timeout gets a database error, reported as a generic `INTERNAL_ERROR` that callers can't recognise as retryable. This path is untested.
- **One request at a time per process.** The service is synchronous and runs inside the async tool handler. That is fine for one stdio client, but not for many clients on one process.
- **No OAuth.** Identity comes from a launcher environment variable. That is enough for local stdio use but not for hosting. The SPEC §11 production design is not built.
- **AC-24 relies partly on the SDK.** The protocol stream stays clean partly because SDK 2.4.0 redirects stdout while serving. The project's own guard is the static no-print check. It exempts `bridge/demo.py` by name (SPEC v1.3), because the demo is a client printing to the terminal.
- **Seed data only.** Funds, staff and participants come only from the reset command, as specified.

## Next priorities

1. Test the gaps listed under Test results, starting with the `list_requests` status filter and `get_request` with a payment.
2. Return a distinct, retryable error when SQLite stays busy past its timeout, tested by holding a write lock from a second connection.
3. Try Claude Desktop and check that the tool descriptions lead the model to the right tools.
4. Plan the HTTP transport with OAuth and per-request identity (SPEC §11).

## Repository history

```
be1f037 Clarify AC-9 test comment
ec1a9a5 T9–T10: demo, README, traceability, AI notes
beecaf8 T7–T8: MCP tools, end-to-end tests, INTERNAL_ERROR handling
d7fa0ed T6: concurrency tests
3ac9bac T5: domain service; spec v1.2
5b0e220 T3–T4: seed/reset, identity, role guard
04d8b89 T1–T2: scaffold, schema, money helpers
0f80dbd Spec v1.1: revise verification approach in §10
59d825b Add initial specification
```

The AI-assisted workflow is described in [AI_NOTES.md](AI_NOTES.md).
