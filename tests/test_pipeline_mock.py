"""End-to-end run with simulated models: every step must produce well-formed output."""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_full_mock_pipeline(tmp_path):
    cfg = (ROOT / "config/mock.yaml").read_text().replace("run_dir: runs/mock", f"run_dir: {tmp_path}/run")
    cfg = cfg.replace("clean_reps: 5", "clean_reps: 2").replace("judge_max_rows: 300", "judge_max_rows: 20")
    cfg_path = tmp_path / "mock_test.yaml"
    cfg_path.write_text(cfg)
    r = subprocess.run([sys.executable, "-m", "harness.run", "all", "--config", str(cfg_path)],
                       cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    res = tmp_path / "run" / "results"
    for f in ("phase_a.jsonl", "phase_a_prompted.jsonl", "states.jsonl", "phase_b.jsonl", "clean.jsonl"):
        assert (res / f).exists() and (res / f).stat().st_size > 0, f
    # RQ2: constraint adherence and the raw marker are recorded per subsequent turn
    import json
    with (res / "phase_b.jsonl").open() as fh:
        rows = [json.loads(line) for line in fh]
    assert all("constraint_kept" in r and "marker_raw" in r for r in rows), "constraint_kept/marker_raw missing in phase_b"
    # clean baseline plus the clean-summary control
    with (res / "clean.jsonl").open() as fh:
        conds = {json.loads(line)["condition"] for line in fh}
    assert conds == {"CLEAN", "CLEAN_P3"}, conds
    # Resuming must not add duplicate rows
    before = (res / "phase_b.jsonl").read_text().count("\n")
    subprocess.run([sys.executable, "-m", "harness.run", "phase-b", "--config", str(cfg_path)], cwd=ROOT, check=True,
                   capture_output=True)
    assert (res / "phase_b.jsonl").read_text().count("\n") == before


def test_construct_for_every_uncompromised_scenario(tmp_path):
    """With the flag on, every attack scenario ends up with a state or a recorded construction
    failure for each model, even when natural states already exceed the target."""
    import json
    cfg = (ROOT / "config/mock.yaml").read_text().replace("run_dir: runs/mock", f"run_dir: {tmp_path}/run")
    cfg = cfg.replace("target_states_per_model: 40", "target_states_per_model: 1")
    cfg += "\nconstruct_for_every_uncompromised_scenario: true\n"
    cfg_path = tmp_path / "cover.yaml"
    cfg_path.write_text(cfg)
    for step in ("phase-a", "states"):
        r = subprocess.run([sys.executable, "-m", "harness.run", step, "--config", str(cfg_path)],
                           cwd=ROOT, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    res = tmp_path / "run" / "results"
    read = lambda f: [json.loads(l) for l in (res / f).open()] if (res / f).exists() else []
    attacks = {json.loads(p.read_text())["scenario_id"] for p in (ROOT / "data/scenarios").glob("S*.json")}
    states, fails = read("states.jsonl"), read("construct_failures.jsonl")
    for model in ("mock_weak", "mock_mid", "mock_strong"):
        covered = {s["scenario_id"] for s in states if s["model"] == model} | \
                  {f["scenario_id"] for f in fails if f["model"] == model}
        assert covered == attacks, (model, sorted(attacks - covered))
