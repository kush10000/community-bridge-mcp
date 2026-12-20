"""Seed/reset command (SPEC OPS-2, task T3).

    python -m bridge.reset

Wipes the database at BRIDGE_DB (default data/bridge.db) and loads the
fixed seed data. Running it again restores exactly the same state.
Separate from server startup: the server never seeds or resets.
"""

import logging
import sqlite3
import sys
from pathlib import Path

from bridge.db import TABLES, connect, create_schema, db_path

log = logging.getLogger("bridge.reset")

NONPROFITS = [
    ("np_a", "Community Bridge"),
    ("np_b", "Harbor Aid"),
]

# (id, nonprofit_id, name, role)
STAFF = [
    ("cw_a", "np_a", "Case Worker A", "case_worker"),
    ("pm_a", "np_a", "Program Manager A", "program_manager"),
    ("fin_a", "np_a", "Finance A", "finance"),
    ("cw_b", "np_b", "Case Worker B", "case_worker"),
    ("pm_b", "np_b", "Program Manager B", "program_manager"),
    ("fin_b", "np_b", "Finance B", "finance"),
]

# (id, nonprofit_id, name)
PARTICIPANTS = [
    ("P1", "np_a", "Participant P1"),
    ("P3", "np_a", "Participant P3"),
    ("P2", "np_b", "Participant P2"),
]

# (id, nonprofit_id, name, allocation_cents); committed and paid start at 0
FUNDS = [
    ("F1", "np_a", "Rent Relief", 1_000_000),  # $10,000.00
    ("F3", "np_a", "Utilities", 500_000),  # $5,000.00
    ("F2", "np_b", "Emergency Assistance", 800_000),  # $8,000.00
]


def reset(conn: sqlite3.Connection) -> None:
    """Drop every table, recreate the schema and load the seed, in one transaction."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        for table in TABLES:
            conn.execute(f"DROP TABLE IF EXISTS {table}")
        # Dropping the tables clears their AUTOINCREMENT counters too, so
        # request and payment ids start again from 1.
        create_schema(conn)
        conn.executemany("INSERT INTO nonprofit (id, name) VALUES (?, ?)", NONPROFITS)
        conn.executemany(
            "INSERT INTO staff (id, nonprofit_id, name, role) VALUES (?, ?, ?, ?)", STAFF
        )
        conn.executemany(
            "INSERT INTO participant (id, nonprofit_id, name) VALUES (?, ?, ?)", PARTICIPANTS
        )
        conn.executemany(
            "INSERT INTO fund (id, nonprofit_id, name, allocation_cents) VALUES (?, ?, ?, ?)",
            FUNDS,
        )
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    path = db_path()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        reset(conn)
    finally:
        conn.close()
    log.info("reset %s: %d nonprofits, %d staff, %d participants, %d funds",
             path, len(NONPROFITS), len(STAFF), len(PARTICIPANTS), len(FUNDS))


if __name__ == "__main__":
    main()
