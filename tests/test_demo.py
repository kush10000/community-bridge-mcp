"""T9: the demo runs from a clean reset and prints the final summary."""

from conftest import bridge_env, run_module


def test_demo_runs_from_clean_reset(tmp_path):
    db = tmp_path / "bridge.db"
    result = run_module("bridge.demo", bridge_env(db), timeout=60)
    assert result.returncode == 0, result.stderr
    out = result.stdout
    assert "Discovered 10 tools" in out
    assert "[1] Server started as cw_a (case_worker, Community Bridge)" in out
    assert "[2] Server started as pm_a (program_manager, Community Bridge)" in out
    assert "[3] Server started as fin_a (finance, Community Bridge)" in out
    assert out.rstrip().endswith(
        "allocation 10000.00 | available 9700.00 | committed 0.00 | paid 300.00")
    assert (tmp_path / "demo-server.log").exists()
