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
