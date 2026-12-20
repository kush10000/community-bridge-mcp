"""SQLite storage: connection setup and the SPEC §6 schema.

All money columns are INTEGER cents (64-bit in SQLite).
All timestamps are UTC ISO 8601 text.
"""

import os
import sqlite3
from pathlib import Path

DEFAULT_DB_PATH = "data/bridge.db"

# Drop order respects foreign keys (children first).
TABLES = ("payment", "assistance_request", "fund", "participant", "staff", "nonprofit")

SCHEMA = """
CREATE TABLE IF NOT EXISTS nonprofit (
    id   TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS staff (
    id           TEXT PRIMARY KEY,
    nonprofit_id TEXT NOT NULL REFERENCES nonprofit(id),
    name         TEXT NOT NULL,
    role         TEXT NOT NULL
                 CHECK (role IN ('case_worker', 'program_manager', 'finance'))
);

CREATE TABLE IF NOT EXISTS participant (
    id           TEXT PRIMARY KEY,
    nonprofit_id TEXT NOT NULL REFERENCES nonprofit(id),
    name         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fund (
    id               TEXT PRIMARY KEY,
    nonprofit_id     TEXT NOT NULL REFERENCES nonprofit(id),
    name             TEXT NOT NULL,
    allocation_cents INTEGER NOT NULL,
    committed_cents  INTEGER NOT NULL DEFAULT 0,
    paid_cents       INTEGER NOT NULL DEFAULT 0,
    CHECK (committed_cents >= 0),
    CHECK (paid_cents >= 0),
    CHECK (committed_cents + paid_cents <= allocation_cents)
);

CREATE TABLE IF NOT EXISTS assistance_request (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    nonprofit_id     TEXT NOT NULL REFERENCES nonprofit(id),
    participant_id   TEXT NOT NULL REFERENCES participant(id),
    fund_id          TEXT NOT NULL REFERENCES fund(id),
    purpose          TEXT NOT NULL,
    amount_cents     INTEGER NOT NULL CHECK (amount_cents > 0),
    status           TEXT NOT NULL
                     CHECK (status IN ('Pending', 'Approved', 'Rejected', 'Paid')),
    created_by       TEXT NOT NULL REFERENCES staff(id),
    created_at       TEXT NOT NULL,
    decided_by       TEXT REFERENCES staff(id),
    decided_at       TEXT,
    rejection_reason TEXT
);

CREATE TABLE IF NOT EXISTS payment (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    nonprofit_id TEXT NOT NULL REFERENCES nonprofit(id),
    request_id   INTEGER NOT NULL UNIQUE REFERENCES assistance_request(id),
    amount_cents INTEGER NOT NULL,
    recorded_by  TEXT NOT NULL REFERENCES staff(id),
    recorded_at  TEXT NOT NULL
);
"""


def db_path() -> Path:
    """Database file from BRIDGE_DB, defaulting to data/bridge.db (relative to the working directory)."""
    return Path(os.environ.get("BRIDGE_DB", DEFAULT_DB_PATH))


def connect(path: str | Path, *, must_exist: bool = False) -> sqlite3.Connection:
    """Open the database with foreign keys on and a busy timeout.

    isolation_level=None leaves transactions to explicit BEGIN statements
    (SPEC §5: writes use BEGIN IMMEDIATE).
    With must_exist=True a missing file raises sqlite3.OperationalError
    instead of silently creating an empty database.
    """
    if must_exist:
        target, uri = f"{Path(path).resolve().as_uri()}?mode=rw", True
    else:
        target, uri = str(path), False
    conn = sqlite3.connect(target, timeout=5.0, isolation_level=None, uri=uri)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def create_schema(conn: sqlite3.Connection) -> None:
    """Create all tables if they do not exist.

    Runs statement by statement (not executescript) so it can be part of a
    caller's open transaction.
    """
    for statement in SCHEMA.split(";"):
        if statement.strip():
            conn.execute(statement)
