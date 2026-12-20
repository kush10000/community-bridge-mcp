"""T4: identity resolution (AUTH-1, AC-18) and the role guard (AUTH-4)."""

import pytest
from conftest import bridge_env, run_module

from bridge.auth import Role, StaffContext, require_role, resolve_identity
from bridge.db import connect
from bridge.errors import BridgeError, ErrorCode

CW, PM, FIN = Role.CASE_WORKER, Role.PROGRAM_MANAGER, Role.FINANCE

# Written by hand from SPEC §7 (not imported from the code), so a wrong
# permission table or guard in the code makes these tests fail.
EXPECTED = {
    "whoami": {CW, PM, FIN},
    "list_participants": {CW, PM, FIN},
    "list_funds": {CW, PM, FIN},
    "get_fund_summary": {CW, PM, FIN},
    "get_request": {CW, PM, FIN},
    "list_requests": {CW, PM, FIN},
    "create_request": {CW},
    "approve_request": {PM},
    "reject_request": {PM},
    "record_payment": {FIN},
}

CASES = [(tool, role) for tool in EXPECTED for role in Role]


def ctx(role):
    return StaffContext(staff_id="someone", role=role, nonprofit_id="np_a")


@pytest.mark.parametrize(("tool", "role"), CASES, ids=[f"{t}-{r.value}" for t, r in CASES])
def test_guard(tool, role):
    if role in EXPECTED[tool]:
        require_role(ctx(role), tool)  # must not raise
    else:
        with pytest.raises(BridgeError) as exc:
            require_role(ctx(role), tool)
        assert exc.value.code is ErrorCode.FORBIDDEN


@pytest.mark.parametrize("role", list(Role))
def test_guard_denies_unknown_tool(role):
    with pytest.raises(BridgeError) as exc:
        require_role(ctx(role), "delete_everything")
    assert exc.value.code is ErrorCode.FORBIDDEN


def test_resolve_identity_known(seeded_db):
    conn = connect(seeded_db, must_exist=True)
    assert resolve_identity(conn, "pm_b") == StaffContext("pm_b", Role.PROGRAM_MANAGER, "np_b")
    conn.close()


@pytest.mark.parametrize("staff_id", [None, "", "ghost"])
def test_resolve_identity_rejects(seeded_db, staff_id):
    conn = connect(seeded_db, must_exist=True)
    with pytest.raises(BridgeError) as exc:
        resolve_identity(conn, staff_id)
    assert exc.value.code is ErrorCode.UNAUTHENTICATED
    conn.close()


@pytest.mark.parametrize("staff_id", [None, "ghost"], ids=["unset", "ghost"])
def test_ac18_server_exits_nonzero_without_valid_identity(seeded_db, staff_id):
    result = run_module("bridge.server", bridge_env(seeded_db, staff_id))
    assert result.returncode != 0
    assert "STAFF_ID" in result.stderr
    assert "UNAUTHENTICATED" in result.stderr
    assert result.stdout == ""


def test_server_exits_nonzero_when_database_missing(tmp_path):
    missing = tmp_path / "nope.db"
    result = run_module("bridge.server", bridge_env(missing, "cw_a"))
    assert result.returncode != 0
    assert "bridge.reset" in result.stderr
    assert not missing.exists()  # startup must not create an empty database
