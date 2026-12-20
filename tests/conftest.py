import os
import subprocess
import sys

import pytest

from bridge.db import connect
from bridge.reset import reset


def bridge_env(db_path, staff_id=None):
    """Environment for a subprocess: our BRIDGE_DB, and STAFF_ID only if given."""
    env = {k: v for k, v in os.environ.items() if k not in ("STAFF_ID", "BRIDGE_DB")}
    env["BRIDGE_DB"] = str(db_path)
    if staff_id is not None:
        env["STAFF_ID"] = staff_id
    return env


def run_module(module, env, timeout=30):
    return subprocess.run(
        [sys.executable, "-m", module],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


@pytest.fixture
def seeded_db(tmp_path):
    """Path to a freshly reset database file."""
    path = tmp_path / "bridge.db"
    conn = connect(path)
    reset(conn)
    conn.close()
    return path


def assert_mon4(conn):
    """MON-4 for every fund: committed = total of Approved requests,
    paid = total of Paid requests = total of payments."""
    rows = conn.execute("""
        SELECT f.id, f.committed_cents, f.paid_cents,
               (SELECT COALESCE(SUM(amount_cents), 0) FROM assistance_request r
                 WHERE r.fund_id = f.id AND r.status = 'Approved') AS approved_total,
               (SELECT COALESCE(SUM(amount_cents), 0) FROM assistance_request r
                 WHERE r.fund_id = f.id AND r.status = 'Paid') AS paid_total,
               (SELECT COALESCE(SUM(p.amount_cents), 0) FROM payment p
                  JOIN assistance_request r ON r.id = p.request_id
                 WHERE r.fund_id = f.id) AS payments_total
          FROM fund f ORDER BY f.id
    """).fetchall()
    for r in rows:
        assert r["committed_cents"] == r["approved_total"], f"MON-4 committed drift on {r['id']}"
        assert r["paid_cents"] == r["paid_total"] == r["payments_total"], f"MON-4 paid drift on {r['id']}"
