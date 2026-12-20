"""Identity resolution and role guard (SPEC AUTH-1, AUTH-4, §8; task T4).

The caller's identity comes only from the STAFF_ID environment variable,
resolved against the staff table at startup. Role and nonprofit are never
taken from tool arguments.
"""

import sqlite3
from dataclasses import dataclass
from enum import StrEnum

from bridge.errors import BridgeError, ErrorCode


class Role(StrEnum):
    CASE_WORKER = "case_worker"
    PROGRAM_MANAGER = "program_manager"
    FINANCE = "finance"


@dataclass(frozen=True)
class StaffContext:
    """Server-side identity, fixed for the life of the process."""

    staff_id: str
    role: Role
    nonprofit_id: str


ALL_ROLES = frozenset(Role)

# The one permission table: tool name -> roles allowed to call it (SPEC §7).
PERMISSIONS: dict[str, frozenset[Role]] = {
    "whoami": ALL_ROLES,
    "list_participants": ALL_ROLES,
    "list_funds": ALL_ROLES,
    "get_fund_summary": ALL_ROLES,
    "get_request": ALL_ROLES,
    "list_requests": ALL_ROLES,
    "create_request": frozenset({Role.CASE_WORKER}),
    "approve_request": frozenset({Role.PROGRAM_MANAGER}),
    "reject_request": frozenset({Role.PROGRAM_MANAGER}),
    "record_payment": frozenset({Role.FINANCE}),
}


def resolve_identity(conn: sqlite3.Connection, staff_id: str | None) -> StaffContext:
    """Look up STAFF_ID in the staff table. Raises UNAUTHENTICATED if missing or unknown."""
    if not staff_id:
        raise BridgeError(ErrorCode.UNAUTHENTICATED, "STAFF_ID is not set")
    row = conn.execute(
        "SELECT id, role, nonprofit_id FROM staff WHERE id = ?", (staff_id,)
    ).fetchone()
    if row is None:
        raise BridgeError(ErrorCode.UNAUTHENTICATED, f"unknown STAFF_ID {staff_id!r}")
    return StaffContext(staff_id=row["id"], role=Role(row["role"]), nonprofit_id=row["nonprofit_id"])


def require_role(ctx: StaffContext, tool: str) -> None:
    """Raise FORBIDDEN unless the caller's role may use this tool.

    Runs before any data is loaded (SPEC §5). Unknown tools are denied.
    """
    if ctx.role not in PERMISSIONS.get(tool, frozenset()):
        raise BridgeError(ErrorCode.FORBIDDEN, f"role {ctx.role.value} cannot use {tool}")
