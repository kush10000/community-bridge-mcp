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
| Drop "add fund" and "allocate money" tools | Included both | Not in the required tool list; grant applications are out of scope |
| Add a Participant entity and lookup tool | Not in my data model | "Requests for existing participants"; "participant and fund lookup" |
| Store money as integer cents, not floats | Described money flows, not number types | "Exact cent-level arithmetic in USD" |

**My correction:** the AI suggested integer cents; I changed this to 64-bit integers so that large
fund allocations cannot overflow a 32-bit value (about $21.4M in cents). Recorded as MON-1.

**Result:** SPEC.md v1 (commit "Add initial specification"), written before any code.

## Example 2 – Implementation planning or coding

_To be written from a real implementation task: prompt excerpt, what the AI produced, what I
changed, and the test or review evidence I used._

## Example 3 – Debugging or verification

_To be written from a real failure or verification step: what went wrong or was checked, what the
AI suggested, and the independent evidence (test output, query, log) that confirmed it._
