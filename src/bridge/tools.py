"""MCP tool layer (SPEC §7, task T7): thin wrappers over BridgeService.

Each tool declares an input schema (additionalProperties: false), an output
schema, and a description stating purpose, required role and money effect.
Results are returned as structured content (plus the same JSON as text).
Errors are tool results with isError: true and {"code", "message"}.

Input validation, role checks and nonprofit filtering all live in the
service, so the §5 check order holds: the role is checked before the
arguments, and both before any data is loaded. The schemas below tell
clients the same rules the service enforces.

Any unexpected exception becomes INTERNAL_ERROR with a generic message;
the full error and traceback go to stderr only (SPEC v1.2).
"""

import json
import logging
from dataclasses import dataclass
from typing import Any

from mcp import types

from bridge.errors import BridgeError, ErrorCode
from bridge.service import MAX_TEXT, STATUSES, BridgeService

log = logging.getLogger("bridge.tools")

INTERNAL_MESSAGE = "Internal error. No changes were made. Try again or contact support."

# ---------------------------------------------------------------- shared schema pieces

_ID = {"type": "string", "minLength": 1}
_REQUEST_ID = {"type": "integer", "minimum": 1, "description": "Assistance request ID"}
_MONEY = {"type": "string", "pattern": r"^\d+(\.\d{1,2})?$",
          "description": 'USD amount as a decimal string, e.g. "300.00"'}
_TIMESTAMP = {"type": "string", "description": "UTC ISO 8601"}


def _obj(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": properties,
            "required": list(properties) if required is None else required,
            "additionalProperties": False}


_NO_INPUT = _obj({})

FUND = _obj({"id": _ID, "name": {"type": "string"}, "allocation": _MONEY,
             "committed": _MONEY, "paid": _MONEY, "available": _MONEY})

PAYMENT = _obj({"id": {"type": "integer"}, "amount": _MONEY,
                "recorded_by": {"type": "string"}, "recorded_at": _TIMESTAMP})

REQUEST = _obj({
    "id": {"type": "integer"},
    "participant_id": {"type": "string"},
    "fund_id": {"type": "string"},
    "purpose": {"type": "string"},
    "amount": _MONEY,
    "status": {"type": "string", "enum": list(STATUSES)},
    "created_by": {"type": "string"},
    "created_at": _TIMESTAMP,
    "decided_by": {"type": ["string", "null"]},
    "decided_at": {"type": ["string", "null"]},
    "rejection_reason": {"type": ["string", "null"]},
    "payment": {"anyOf": [PAYMENT, {"type": "null"}]},
})

REQUEST_AND_FUND = _obj({"request": REQUEST, "fund": FUND})


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]


TOOLS: list[ToolSpec] = [
    ToolSpec(
        "whoami",
        "Show who you are signed in as: staff ID, name, role and nonprofit. "
        "Any role. Read-only; no money moves.",
        _NO_INPUT,
        _obj({"staff_id": _ID, "name": {"type": "string"}, "role": {"type": "string"},
              "nonprofit_id": _ID, "nonprofit_name": {"type": "string"}}),
    ),
    ToolSpec(
        "list_participants",
        "List the participants of your nonprofit (ID and name). "
        "Any role. Read-only; no money moves.",
        _NO_INPUT,
        _obj({"participants": {"type": "array", "items": _obj({"id": _ID, "name": {"type": "string"}})}}),
    ),
    ToolSpec(
        "list_funds",
        "List your nonprofit's funds, each with allocation, committed, paid and available amounts. "
        "Any role. Read-only; no money moves.",
        _NO_INPUT,
        _obj({"funds": {"type": "array", "items": FUND}}),
    ),
    ToolSpec(
        "get_fund_summary",
        "Get one fund's allocation, committed, paid and available amounts "
        "(available = allocation - committed - paid). Any role. Read-only; no money moves.",
        _obj({"fund_id": _ID}),
        FUND,
    ),
    ToolSpec(
        "create_request",
        "Submit a new assistance request for a participant against one fund. It starts as Pending. "
        "Role: case worker only. Money effect: none; no money is reserved until a program manager "
        "approves it, and the balance is not checked at submission.",
        _obj({"participant_id": _ID, "fund_id": _ID,
              "purpose": {"type": "string", "minLength": 1, "maxLength": MAX_TEXT},
              "amount": _MONEY}),
        REQUEST,
    ),
    ToolSpec(
        "approve_request",
        "Approve a Pending request. Role: program manager only. Money effect: moves the request "
        "amount from the fund's available to committed, atomically; fails with INSUFFICIENT_FUNDS "
        "(and changes nothing) if available is less than the amount. Repeating it returns "
        "ALREADY_APPROVED and changes nothing.",
        _obj({"request_id": _REQUEST_ID}),
        REQUEST_AND_FUND,
    ),
    ToolSpec(
        "reject_request",
        "Reject a Pending request, with an optional reason. Rejection is final. "
        "Role: program manager only. Money effect: none.",
        _obj({"request_id": _REQUEST_ID,
              "reason": {"type": ["string", "null"], "maxLength": MAX_TEXT}},
             required=["request_id"]),
        REQUEST,
    ),
    ToolSpec(
        "record_payment",
        "Record the simulated payment of an Approved request, for its full amount. "
        "Role: finance only. Money effect: moves the amount from committed to paid, atomically; "
        "available does not change. Repeating it returns ALREADY_PAID and never pays twice.",
        _obj({"request_id": _REQUEST_ID}),
        REQUEST_AND_FUND,
    ),
    ToolSpec(
        "get_request",
        "Get one assistance request by ID, including its payment if it has been paid. "
        "Any role. Read-only; no money moves.",
        _obj({"request_id": _REQUEST_ID}),
        REQUEST,
    ),
    ToolSpec(
        "list_requests",
        "List your nonprofit's assistance requests, optionally filtered by status, fund or "
        "participant. Any role. Read-only; no money moves.",
        _obj({"status": {"type": "string", "enum": list(STATUSES)},
              "fund_id": _ID, "participant_id": _ID}, required=[]),
        _obj({"requests": {"type": "array", "items": REQUEST}}),
    ),
]

BY_NAME = {spec.name: spec for spec in TOOLS}


# ---------------------------------------------------------------- results


def _result(payload: dict[str, Any], *, is_error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(payload))],
        structured_content=payload,
        is_error=is_error,
    )


def error_result(code: ErrorCode, message: str) -> types.CallToolResult:
    return _result({"code": code.value, "message": message}, is_error=True)


def list_tools() -> list[types.Tool]:
    return [types.Tool(name=s.name, description=s.description,
                       input_schema=s.input_schema, output_schema=s.output_schema)
            for s in TOOLS]


def call_tool(service: BridgeService, name: str, arguments: dict[str, Any] | None) -> types.CallToolResult:
    """Run one tool. Never raises: every outcome is a CallToolResult."""
    if name not in BY_NAME:
        return error_result(ErrorCode.VALIDATION_ERROR, f"unknown tool {name!r}")
    log.debug("tool %s called by %s", name, service.ctx.staff_id)
    try:
        payload = getattr(service, name)(arguments or {})
    except BridgeError as exc:
        log.debug("tool %s -> %s", name, exc.code.value)
        return error_result(exc.code, exc.message)
    except Exception:
        # Full details to stderr only; the caller gets a generic message (SPEC v1.2).
        log.exception("tool %s failed unexpectedly", name)
        return error_result(ErrorCode.INTERNAL_ERROR, INTERNAL_MESSAGE)
    log.debug("tool %s -> ok", name)
    return _result(payload)
