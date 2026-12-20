"""T6: concurrency (INT-2, AC-12, AC-13).

Each competing call runs in a real thread with its own database connection.
A threading.Barrier releases the threads at the same moment. Each test is
repeated 50 times, every time on a fresh seeded database.
"""

import threading

import pytest
from conftest import assert_mon4

from bridge.auth import resolve_identity
from bridge.db import connect
from bridge.errors import BridgeError
from bridge.money import format_cents
from bridge.service import BridgeService

RUNS = 50


def service(db_path, staff_id):
    conn = connect(db_path, must_exist=True)
    return BridgeService(conn, resolve_identity(conn, staff_id))


def race(db_path, staff_id, method, request_ids):
    """Run service.<method>({"request_id": id}) for each id in its own thread,
    all released together by a barrier. Returns one outcome per thread:
    "ok", a BridgeError code, or the repr of an unexpected exception."""
    barrier = threading.Barrier(len(request_ids))
    outcomes = [None] * len(request_ids)

    def worker(i, request_id):
        svc = service(db_path, staff_id)  # connection made in this thread
        try:
            barrier.wait(timeout=10)
            getattr(svc, method)({"request_id": request_id})
            outcomes[i] = "ok"
        except BridgeError as exc:
            outcomes[i] = exc.code.value
        except Exception as exc:  # noqa: BLE001 - recorded and asserted on
            outcomes[i] = repr(exc)
        finally:
            svc.conn.close()

    threads = [threading.Thread(target=worker, args=(i, rid)) for i, rid in enumerate(request_ids)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not any(t.is_alive() for t in threads), "a thread did not finish"
    return outcomes


def f1(db):
    r = db.execute("SELECT allocation_cents, committed_cents, paid_cents FROM fund WHERE id = 'F1'").fetchone()
    alloc, committed, paid = r
    return tuple(format_cents(v) for v in (alloc, alloc - committed - paid, committed, paid))


def create(svc, amount):
    return svc.create_request({"participant_id": "P1", "fund_id": "F1",
                               "purpose": "rent", "amount": amount})["id"]


@pytest.mark.parametrize("run", range(RUNS))
def test_ac12_concurrent_approvals_cannot_overspend(seeded_db, run):
    cw, pm = service(seeded_db, "cw_a"), service(seeded_db, "pm_a")
    pm.approve_request({"request_id": create(cw, "9500.00")})  # leaves 500.00 available
    first, second = create(cw, "300.00"), create(cw, "300.00")
    cw.conn.close()
    pm.conn.close()

    outcomes = race(seeded_db, "pm_a", "approve_request", [first, second])

    assert sorted(outcomes) == ["INSUFFICIENT_FUNDS", "ok"], outcomes
    db = connect(seeded_db, must_exist=True)
    statuses = sorted(r[0] for r in db.execute(
        "SELECT status FROM assistance_request WHERE id IN (?, ?)", (first, second)))
    assert statuses == ["Approved", "Pending"]
    assert f1(db) == ("10000.00", "200.00", "9800.00", "0.00")
    assert_mon4(db)
    db.close()


@pytest.mark.parametrize("run", range(RUNS))
def test_ac13_concurrent_payments_pay_once(seeded_db, run):
    cw, pm = service(seeded_db, "cw_a"), service(seeded_db, "pm_a")
    rid = create(cw, "300.00")
    pm.approve_request({"request_id": rid})
    cw.conn.close()
    pm.conn.close()

    outcomes = race(seeded_db, "fin_a", "record_payment", [rid, rid])

    assert sorted(outcomes) == ["ALREADY_PAID", "ok"], outcomes
    db = connect(seeded_db, must_exist=True)
    assert db.execute("SELECT COUNT(*) FROM payment WHERE request_id = ?", (rid,)).fetchone()[0] == 1
    assert db.execute("SELECT status FROM assistance_request WHERE id = ?", (rid,)).fetchone()[0] == "Paid"
    assert f1(db) == ("10000.00", "9700.00", "0.00", "300.00")
    assert_mon4(db)
    db.close()
