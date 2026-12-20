"""T7: tool definitions match the service (in-process, no subprocess)."""

import jsonschema
import pytest

from bridge.auth import resolve_identity
from bridge.db import connect
from bridge.errors import ErrorCode
from bridge.service import BridgeService
from bridge.tools import BY_NAME, TOOLS, call_tool, list_tools


def test_ten_tools_with_schemas_and_descriptions():
    listed = list_tools()
    assert len(listed) == 10
    for spec in TOOLS:
        assert spec.input_schema["additionalProperties"] is False, spec.name
        jsonschema.Draft202012Validator.check_schema(spec.input_schema)
        jsonschema.Draft202012Validator.check_schema(spec.output_schema)
        d = spec.description.lower()
        assert "role" in d, f"{spec.name}: description must state the role"
        assert "money" in d, f"{spec.name}: description must state the money effect"


@pytest.fixture
def svc(seeded_db):
    conns = []

    def make(staff_id):
        conn = connect(seeded_db, must_exist=True)
        conns.append(conn)
        return BridgeService(conn, resolve_identity(conn, staff_id))

    yield make
    for c in conns:
        c.close()


def test_every_tool_output_matches_its_output_schema(svc):
    cw, pm, fin = svc("cw_a"), svc("pm_a"), svc("fin_a")
    paid = call_tool(cw, "create_request", {"participant_id": "P1", "fund_id": "F1",
                                            "purpose": "rent", "amount": "300.00"})
    rid = paid.structured_content["id"]
    rejected = call_tool(cw, "create_request", {"participant_id": "P3", "fund_id": "F3",
                                                "purpose": "power", "amount": "20.50"})
    calls = [
        (cw, "whoami", {}), (cw, "list_participants", {}), (cw, "list_funds", {}),
        (cw, "get_fund_summary", {"fund_id": "F1"}),
        (pm, "approve_request", {"request_id": rid}),
        (fin, "record_payment", {"request_id": rid}),
        (pm, "reject_request", {"request_id": rejected.structured_content["id"], "reason": "dup"}),
        (fin, "get_request", {"request_id": rid}), (fin, "list_requests", {}),
    ]
    results = [("create_request", paid), ("create_request", rejected)] + \
              [(name, call_tool(s, name, args)) for s, name, args in calls]
    assert {name for name, _ in results} == set(BY_NAME)
    for name, result in results:
        assert not result.is_error, (name, result.structured_content)
        jsonschema.validate(result.structured_content, BY_NAME[name].output_schema)


def test_business_error_format(svc):
    result = call_tool(svc("cw_a"), "approve_request", {"request_id": 1})
    assert result.is_error
    assert set(result.structured_content) == {"code", "message"}
    assert result.structured_content["code"] == ErrorCode.FORBIDDEN.value
    assert result.structured_content["message"]
