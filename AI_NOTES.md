# AI-assisted workflow

Tools used: Claude (chat) for requirements analysis and specification; Claude Code for implementation.
Rule: every AI suggestion was checked against the brief, the spec, or actual test output before being accepted.

## Example 1 – Requirements analysis and specification

**Context / prompt (excerpt):** I gave Claude the brief and my own rough spec draft, and asked it to
review my understanding, explain terms I didn't know (non-goals, ownership, side effects), and
point out where my draft differed from the brief.

**What the AI suggested, and how I checked it:**

| Suggestion | My draft said | Checked against the brief |
|---|---|---|
| "Staff" covers all three roles; it is not a fourth role | Listed "Staff" as a separate user type | "All three staff roles can read the exercise's records" |
| Read access is limited by nonprofit, not by fund | Case workers and PMs see only "their" funds | "Staff must only access records belonging to their nonprofit"; all three roles can read records and summaries |
| "Retry" means the same call arriving twice; it must not double-reserve or double-pay | Retry when a lock blocks the move; on payment failure "just transfer it" | "Payment… can succeed only once per request"; "prevent… duplicate financial effects"; "Invalid… actions must leave business state unchanged" |
| Identity comes from launcher config resolved by the server, never from the LLM | The LLM would use the signed-in user's details to know their role | "Resolve each identity to its role and nonprofit on the server"; "Tool arguments, prompts and stored text must not grant additional permissions" |
| Drop "add fund" and "allocate money" tools | Included both | "Each fund has a fixed allocation"; the required tool list (participant and fund lookup, request creation, approval or rejection, payment recording, request retrieval, funding summaries) includes no fund creation |
| Add a Participant entity and lookup tool | Not in my data model | "submit assistance requests for existing participants"; "participant and fund lookup" |
| Store money as integer cents, not floats | Described money flows, not number types | "Exact cent-level arithmetic in USD" |

**My correction:** the AI suggested integer cents; I changed this to 64-bit integers so that large
fund allocations cannot overflow a 32-bit value (about $21.4M in cents). Recorded as MON-1.

**Result:** SPEC.md v1 (commit "Add initial specification"), written before any code.

## Example 2 – Implementation: low-level Server so the role check runs first

**Prompt (excerpt):** "wrap the service as the 10 MCP tools in SPEC.md §7. Each tool needs: its input
schema (with extra properties rejected) and its output schema…"

**What the AI produced:** Claude Code read the SDK source (version 2.4.0, as pinned in uv.lock). The
high-level `MCPServer` validates arguments before tool code runs, so a wrong-role caller with bad
input would get a validation error, not `FORBIDDEN`, breaking the SPEC §5 order. Claude Code used the
low-level Server with its own handlers, so the service checks the role first, then the input.

**Correction:** AC-19 was tightened to require the server's own message ("unknown argument(s):
role"). T10 added a test of the order: a case worker calling `approve_request` with a bad ID and an
extra `role` must get `FORBIDDEN`.

**Evidence:** Both pass over stdio. Moving the role check after input validation failed that test
(1 failed, 194 passed); after the revert, 195 passed.

## Example 3 – Verification: a test that passed for the wrong reason

**Prompt (excerpt):** "Then run break-it checks one at a time and report which test failed for
each: … 2. Allow paying a Pending request."

**What happened:** Changing only the state check left all 89 tests passing: nothing was committed in
F1, so the guarded fund UPDATE still refused the payment.

**Correction:** AC-10 (and AC-9) now keep another $500 committed in F1. The break still passed,
stopped by the guarded `WHERE status = 'Approved'` update; only breaking both lines made AC-10 fail.
The final test proves the state rules (code check plus guarded status update together) block the
payment, no longer hidden by the fund guard.

**Evidence:** pytest output: 89 passed, 89 passed, `FAILED test_ac10_pay_pending_request`, then 89
passed after the revert.

**Also (T2):** a break-it showed that with three decimals allowed, `"10.555"` would be silently cut
to 1055 cents. Claude (chat) flagged this when reviewing the break-it report; I asked Claude Code to
add a whole-cents guard. With the guard switched off, its test failed with "got 1055 (truncated)".
