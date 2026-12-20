"""Domain service (SPEC §5–§8, task T5). No MCP here.

Every operation takes the raw tool arguments as a mapping and runs the §5
check order:

    1. Identity        - the StaffContext, resolved at startup (T4)
    2. Role            - require_role, before any data is loaded (FORBIDDEN)
    3. Input schema    - unknown or bad arguments (VALIDATION_ERROR)
    4. Load records    - always filtered by the caller's nonprofit (NOT_FOUND)
    5. State check     - INVALID_TRANSITION / ALREADY_APPROVED / ALREADY_PAID
    6. Funds check     - guarded UPDATE (INSUFFICIENT_FUNDS)
    7. Commit

nonprofit_id comes only from self.ctx, never from arguments. Every write
runs in one BEGIN IMMEDIATE transaction and rolls back on any error (INT-1).
"""

import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from bridge.auth import StaffContext, require_role
from bridge.errors import BridgeError, ErrorCode
from bridge.money import format_cents, parse_amount

STATUSES = ("Pending", "Approved", "Rejected", "Paid")
MAX_TEXT = 500

Args = Mapping[str, Any] | None


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- step 3: input schema


def _invalid(message: str) -> BridgeError:
    return BridgeError(ErrorCode.VALIDATION_ERROR, message)


def _check_args(args: Args, required: frozenset[str] = frozenset(),
                optional: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Reject non-objects, unknown properties (AUTH-2) and missing required ones."""
    if args is None:
        args = {}
    if not isinstance(args, Mapping):
        raise _invalid("arguments must be an object")
    extra = set(args) - required - optional
    if extra:
        raise _invalid(f"unknown argument(s): {', '.join(sorted(map(str, extra)))}")
    missing = required - set(args)
    if missing:
        raise _invalid(f"missing argument(s): {', '.join(sorted(missing))}")
    return dict(args)


def _record_id(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value:
        raise _invalid(f"{name} must be a non-empty string")
    return value


def _request_id(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise _invalid("request_id must be a positive integer")
    return value


def _text(value: Any, name: str, *, required: bool) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise _invalid(f"{name} must be a string")
    if required and not value.strip():
        raise _invalid(f"{name} must not be empty")
    if len(value) > MAX_TEXT:
        raise _invalid(f"{name} must be at most {MAX_TEXT} characters")
    return value


# ---------------------------------------------------------------- the service


class BridgeService:
    def __init__(self, conn: sqlite3.Connection, ctx: StaffContext,
                 now: Callable[[], str] = utc_now) -> None:
        self.conn = conn
        self.ctx = ctx  # step 1: identity, fixed for this service
        self._now = now

    # -- helpers

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")

    @property
    def _np(self) -> str:
        return self.ctx.nonprofit_id

    def _load_request(self, request_id: int) -> sqlite3.Row:
        row = self.conn.execute(
            "SELECT * FROM assistance_request WHERE id = ? AND nonprofit_id = ?",
            (request_id, self._np),
        ).fetchone()
        if row is None:
            raise BridgeError(ErrorCode.NOT_FOUND, f"request {request_id} not found")
        return row

    def _load_fund(self, fund_id: str) -> sqlite3.Row:
        row = self.conn.execute(
            "SELECT * FROM fund WHERE id = ? AND nonprofit_id = ?", (fund_id, self._np)
        ).fetchone()
        if row is None:
            raise BridgeError(ErrorCode.NOT_FOUND, f"fund {fund_id} not found")
        return row

    def _require_participant(self, participant_id: str) -> None:
        row = self.conn.execute(
            "SELECT 1 FROM participant WHERE id = ? AND nonprofit_id = ?",
            (participant_id, self._np),
        ).fetchone()
        if row is None:
            raise BridgeError(ErrorCode.NOT_FOUND, f"participant {participant_id} not found")

    @staticmethod
    def _fund_dict(row: sqlite3.Row) -> dict[str, Any]:
        available = row["allocation_cents"] - row["committed_cents"] - row["paid_cents"]
        return {
            "id": row["id"],
            "name": row["name"],
            "allocation": format_cents(row["allocation_cents"]),
            "committed": format_cents(row["committed_cents"]),
            "paid": format_cents(row["paid_cents"]),
            "available": format_cents(available),
        }

    def _request_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        pay = self.conn.execute(
            "SELECT id, amount_cents, recorded_by, recorded_at FROM payment "
            "WHERE request_id = ? AND nonprofit_id = ?",
            (row["id"], self._np),
        ).fetchone()
        return {
            "id": row["id"],
            "participant_id": row["participant_id"],
            "fund_id": row["fund_id"],
            "purpose": row["purpose"],
            "amount": format_cents(row["amount_cents"]),
            "status": row["status"],
            "created_by": row["created_by"],
            "created_at": row["created_at"],
            "decided_by": row["decided_by"],
            "decided_at": row["decided_at"],
            "rejection_reason": row["rejection_reason"],
            "payment": None if pay is None else {
                "id": pay["id"],
                "amount": format_cents(pay["amount_cents"]),
                "recorded_by": pay["recorded_by"],
                "recorded_at": pay["recorded_at"],
            },
        }

    # -- reads (all roles, AUTH-3)

    def whoami(self, args: Args = None) -> dict[str, Any]:
        require_role(self.ctx, "whoami")
        _check_args(args)
        row = self.conn.execute(
            "SELECT s.id, s.name, s.role, n.id AS np_id, n.name AS np_name "
            "FROM staff s JOIN nonprofit n ON n.id = s.nonprofit_id "
            "WHERE s.id = ? AND s.nonprofit_id = ?",
            (self.ctx.staff_id, self._np),
        ).fetchone()
        return {"staff_id": row["id"], "name": row["name"], "role": row["role"],
                "nonprofit_id": row["np_id"], "nonprofit_name": row["np_name"]}

    def list_participants(self, args: Args = None) -> dict[str, Any]:
        require_role(self.ctx, "list_participants")
        _check_args(args)
        rows = self.conn.execute(
            "SELECT id, name FROM participant WHERE nonprofit_id = ? ORDER BY id", (self._np,)
        ).fetchall()
        return {"participants": [{"id": r["id"], "name": r["name"]} for r in rows]}

    def list_funds(self, args: Args = None) -> dict[str, Any]:
        require_role(self.ctx, "list_funds")
        _check_args(args)
        rows = self.conn.execute(
            "SELECT * FROM fund WHERE nonprofit_id = ? ORDER BY id", (self._np,)
        ).fetchall()
        return {"funds": [self._fund_dict(r) for r in rows]}

    def get_fund_summary(self, args: Args = None) -> dict[str, Any]:
        require_role(self.ctx, "get_fund_summary")
        a = _check_args(args, frozenset({"fund_id"}))
        fund_id = _record_id(a["fund_id"], "fund_id")
        return self._fund_dict(self._load_fund(fund_id))

    def get_request(self, args: Args = None) -> dict[str, Any]:
        require_role(self.ctx, "get_request")
        a = _check_args(args, frozenset({"request_id"}))
        request_id = _request_id(a["request_id"])
        return self._request_dict(self._load_request(request_id))

    def list_requests(self, args: Args = None) -> dict[str, Any]:
        require_role(self.ctx, "list_requests")
        a = _check_args(args, optional=frozenset({"status", "fund_id", "participant_id"}))
        sql = "SELECT * FROM assistance_request WHERE nonprofit_id = ?"
        params: list[Any] = [self._np]
        if a.get("status") is not None:
            if a["status"] not in STATUSES:
                raise _invalid(f"status must be one of {', '.join(STATUSES)}")
            sql += " AND status = ?"
            params.append(a["status"])
        for key in ("fund_id", "participant_id"):
            if a.get(key) is not None:
                sql += f" AND {key} = ?"
                params.append(_record_id(a[key], key))
        rows = self.conn.execute(sql + " ORDER BY id", params).fetchall()
        return {"requests": [self._request_dict(r) for r in rows]}

    # -- writes

    def create_request(self, args: Args = None) -> dict[str, Any]:
        require_role(self.ctx, "create_request")                         # 2
        a = _check_args(args, frozenset({"participant_id", "fund_id", "purpose", "amount"}))
        participant_id = _record_id(a["participant_id"], "participant_id")  # 3
        fund_id = _record_id(a["fund_id"], "fund_id")
        purpose = _text(a["purpose"], "purpose", required=True)
        amount_cents = parse_amount(a["amount"])
        with self._transaction():
            self._require_participant(participant_id)                    # 4 (REQ-5)
            self._load_fund(fund_id)
            cur = self.conn.execute(                                     # 7 (no money moves)
                "INSERT INTO assistance_request (nonprofit_id, participant_id, fund_id, purpose, "
                "amount_cents, status, created_by, created_at) VALUES (?, ?, ?, ?, ?, 'Pending', ?, ?)",
                (self._np, participant_id, fund_id, purpose, amount_cents,
                 self.ctx.staff_id, self._now()),
            )
            result = self._request_dict(self._load_request(cur.lastrowid))
        return result

    def approve_request(self, args: Args = None) -> dict[str, Any]:
        require_role(self.ctx, "approve_request")                        # 2
        a = _check_args(args, frozenset({"request_id"}))
        request_id = _request_id(a["request_id"])                        # 3
        with self._transaction():
            req = self._load_request(request_id)                         # 4
            if req["status"] == "Approved":                              # 5
                raise BridgeError(ErrorCode.ALREADY_APPROVED, f"request {request_id} is already approved")
            if req["status"] != "Pending":
                raise BridgeError(ErrorCode.INVALID_TRANSITION,
                                  f"cannot approve a {req['status']} request")
            cur = self.conn.execute(                                     # 6 guarded reserve
                "UPDATE fund SET committed_cents = committed_cents + :amt "
                "WHERE id = :fund AND nonprofit_id = :np "
                "AND allocation_cents - committed_cents - paid_cents >= :amt",
                {"amt": req["amount_cents"], "fund": req["fund_id"], "np": self._np},
            )
            if cur.rowcount != 1:
                fund = self._fund_dict(self._load_fund(req["fund_id"]))
                raise BridgeError(
                    ErrorCode.INSUFFICIENT_FUNDS,
                    f"fund {req['fund_id']} has {fund['available']} available; "
                    f"request needs {format_cents(req['amount_cents'])}",
                )
            cur = self.conn.execute(
                "UPDATE assistance_request SET status = 'Approved', decided_by = ?, decided_at = ? "
                "WHERE id = ? AND nonprofit_id = ? AND status = 'Pending'",
                (self.ctx.staff_id, self._now(), request_id, self._np),
            )
            if cur.rowcount != 1:
                raise BridgeError(ErrorCode.INVALID_TRANSITION, "request is no longer Pending")
            result = {"request": self._request_dict(self._load_request(request_id)),
                      "fund": self._fund_dict(self._load_fund(req["fund_id"]))}
        return result                                                    # 7

    def reject_request(self, args: Args = None) -> dict[str, Any]:
        require_role(self.ctx, "reject_request")                         # 2
        a = _check_args(args, frozenset({"request_id"}), frozenset({"reason"}))
        request_id = _request_id(a["request_id"])                        # 3
        reason = _text(a.get("reason"), "reason", required=False)
        with self._transaction():
            req = self._load_request(request_id)                         # 4
            if req["status"] != "Pending":                               # 5
                raise BridgeError(ErrorCode.INVALID_TRANSITION,
                                  f"cannot reject a {req['status']} request")
            cur = self.conn.execute(                                     # no money moves
                "UPDATE assistance_request SET status = 'Rejected', decided_by = ?, decided_at = ?, "
                "rejection_reason = ? WHERE id = ? AND nonprofit_id = ? AND status = 'Pending'",
                (self.ctx.staff_id, self._now(), reason, request_id, self._np),
            )
            if cur.rowcount != 1:
                raise BridgeError(ErrorCode.INVALID_TRANSITION, "request is no longer Pending")
            result = self._request_dict(self._load_request(request_id))
        return result                                                    # 7

    def record_payment(self, args: Args = None) -> dict[str, Any]:
        require_role(self.ctx, "record_payment")                         # 2
        a = _check_args(args, frozenset({"request_id"}))
        request_id = _request_id(a["request_id"])                        # 3
        with self._transaction():
            req = self._load_request(request_id)                         # 4
            if req["status"] == "Paid":                                  # 5
                raise BridgeError(ErrorCode.ALREADY_PAID, f"request {request_id} is already paid")
            if req["status"] != "Approved":
                raise BridgeError(ErrorCode.INVALID_TRANSITION,
                                  f"cannot pay a {req['status']} request")
            amount = req["amount_cents"]
            cur = self.conn.execute(                                     # committed -> paid
                "UPDATE fund SET committed_cents = committed_cents - :amt, "
                "paid_cents = paid_cents + :amt "
                "WHERE id = :fund AND nonprofit_id = :np AND committed_cents >= :amt",
                {"amt": amount, "fund": req["fund_id"], "np": self._np},
            )
            if cur.rowcount != 1:
                raise BridgeError(ErrorCode.INVALID_TRANSITION,
                                  "fund does not hold this amount as committed")
            now = self._now()
            self.conn.execute(
                "INSERT INTO payment (nonprofit_id, request_id, amount_cents, recorded_by, recorded_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (self._np, request_id, amount, self.ctx.staff_id, now),
            )
            cur = self.conn.execute(
                "UPDATE assistance_request SET status = 'Paid' "
                "WHERE id = ? AND nonprofit_id = ? AND status = 'Approved'",
                (request_id, self._np),
            )
            if cur.rowcount != 1:
                raise BridgeError(ErrorCode.INVALID_TRANSITION, "request is no longer Approved")
            result = {"request": self._request_dict(self._load_request(request_id)),
                      "fund": self._fund_dict(self._load_fund(req["fund_id"]))}
        return result                                                    # 7
