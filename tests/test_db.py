"""T2: the §6 schema rejects invalid data at the database level."""

import sqlite3

import pytest

from bridge.db import connect, create_schema

NOW = "2026-12-20T10:00:00Z"


@pytest.fixture
def conn():
    c = connect(":memory:")
    create_schema(c)
    c.execute("INSERT INTO nonprofit (id, name) VALUES ('A', 'Community Bridge')")
    c.execute("INSERT INTO staff VALUES ('cw_a', 'A', 'Case Worker A', 'case_worker')")
    c.execute("INSERT INTO staff VALUES ('fin_a', 'A', 'Finance A', 'finance')")
    c.execute("INSERT INTO participant VALUES ('P1', 'A', 'Participant 1')")
    c.execute(
        "INSERT INTO fund (id, nonprofit_id, name, allocation_cents) "
        "VALUES ('F1', 'A', 'Rent Relief 2026', 1000000)"
    )
    yield c
    c.close()


def insert_request(conn, amount_cents, status="Approved"):
    cur = conn.execute(
        "INSERT INTO assistance_request "
        "(nonprofit_id, participant_id, fund_id, purpose, amount_cents, status, created_by, created_at) "
        "VALUES ('A', 'P1', 'F1', 'December rent', ?, ?, 'cw_a', ?)",
        (amount_cents, status, NOW),
    )
    return cur.lastrowid


def insert_payment(conn, request_id, amount_cents=30000):
    conn.execute(
        "INSERT INTO payment (nonprofit_id, request_id, amount_cents, recorded_by, recorded_at) "
        "VALUES ('A', ?, ?, 'fin_a', ?)",
        (request_id, amount_cents, NOW),
    )


def test_rejects_negative_amount(conn):
    with pytest.raises(sqlite3.IntegrityError):
        insert_request(conn, -500)
    assert conn.execute("SELECT COUNT(*) FROM assistance_request").fetchone()[0] == 0


def test_rejects_duplicate_payment_for_one_request(conn):
    request_id = insert_request(conn, 30000)
    insert_payment(conn, request_id)
    with pytest.raises(sqlite3.IntegrityError):
        insert_payment(conn, request_id)
    assert conn.execute("SELECT COUNT(*) FROM payment").fetchone()[0] == 1


def test_rejects_fund_overcommitted_on_insert(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO fund VALUES ('F9', 'A', 'Over', 1000, 600, 500)"
        )


def test_rejects_fund_overcommitted_on_update(conn):
    conn.execute("UPDATE fund SET committed_cents = 600000, paid_cents = 400000 WHERE id = 'F1'")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE fund SET committed_cents = committed_cents + 1 WHERE id = 'F1'")
    row = conn.execute("SELECT committed_cents, paid_cents FROM fund WHERE id = 'F1'").fetchone()
    assert (row["committed_cents"], row["paid_cents"]) == (600000, 400000)
