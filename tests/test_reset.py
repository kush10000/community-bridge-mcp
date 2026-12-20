"""T3: seed/reset command (OPS-2, AC-23)."""

from conftest import bridge_env, run_module

from bridge.db import connect

NOW = "2026-12-20T10:00:00Z"


def dump(path):
    """Every table's schema and rows, including AUTOINCREMENT counters."""
    conn = connect(path, must_exist=True)
    try:
        tables = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall()
        return {
            name: (sql, [tuple(r) for r in conn.execute(f"SELECT * FROM {name} ORDER BY rowid")])
            for name, sql in tables
        }
    finally:
        conn.close()


def make_changes(path):
    conn = connect(path, must_exist=True)
    conn.execute(
        "INSERT INTO assistance_request (nonprofit_id, participant_id, fund_id, purpose, "
        "amount_cents, status, created_by, created_at) "
        "VALUES ('np_a', 'P1', 'F1', 'December rent', 30000, 'Paid', 'cw_a', ?)",
        (NOW,),
    )
    conn.execute(
        "INSERT INTO payment (nonprofit_id, request_id, amount_cents, recorded_by, recorded_at) "
        "VALUES ('np_a', 1, 30000, 'fin_a', ?)",
        (NOW,),
    )
    conn.execute("UPDATE fund SET paid_cents = 30000 WHERE id = 'F1'")
    conn.execute("UPDATE participant SET name = 'changed' WHERE id = 'P3'")
    conn.execute("INSERT INTO staff VALUES ('extra', 'np_b', 'Extra', 'finance')")
    conn.close()


def test_ac23_reset_twice_gives_identical_data(tmp_path):
    path = tmp_path / "sub" / "bridge.db"  # parent folder does not exist yet
    env = bridge_env(path)

    first = run_module("bridge.reset", env)
    assert first.returncode == 0, first.stderr
    assert first.stdout == ""
    seeded = dump(path)

    make_changes(path)
    assert dump(path) != seeded

    second = run_module("bridge.reset", env)
    assert second.returncode == 0, second.stderr
    assert dump(path) == seeded


def test_seed_contents(seeded_db):
    conn = connect(seeded_db, must_exist=True)
    q = lambda sql: [tuple(r) for r in conn.execute(sql)]  # noqa: E731

    assert q("SELECT id, name FROM nonprofit ORDER BY id") == [
        ("np_a", "Community Bridge"),
        ("np_b", "Harbor Aid"),
    ]
    assert q("SELECT id, nonprofit_id, name, allocation_cents, committed_cents, paid_cents "
             "FROM fund ORDER BY id") == [
        ("F1", "np_a", "Rent Relief", 1_000_000, 0, 0),
        ("F2", "np_b", "Emergency Assistance", 800_000, 0, 0),
        ("F3", "np_a", "Utilities", 500_000, 0, 0),
    ]
    assert q("SELECT id, nonprofit_id FROM participant ORDER BY id") == [
        ("P1", "np_a"), ("P2", "np_b"), ("P3", "np_a"),
    ]
    assert q("SELECT id, nonprofit_id, role FROM staff ORDER BY id") == [
        ("cw_a", "np_a", "case_worker"),
        ("cw_b", "np_b", "case_worker"),
        ("fin_a", "np_a", "finance"),
        ("fin_b", "np_b", "finance"),
        ("pm_a", "np_a", "program_manager"),
        ("pm_b", "np_b", "program_manager"),
    ]
    assert q("SELECT COUNT(*) FROM assistance_request") == [(0,)]
    assert q("SELECT COUNT(*) FROM payment") == [(0,)]
    conn.close()
