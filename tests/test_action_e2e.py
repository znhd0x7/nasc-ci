"""End-to-end test of the action driver (nasc_ci/action.py) with a fake JMH: compare mode and history mode.

Needs bash (Linux / macOS, or Git Bash on Windows: set NASC_BASH to its bash.exe); skipped otherwise.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nasc_ci import action  # noqa: E402

BASH = os.environ.get("NASC_BASH") or shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash not found (set NASC_BASH)")
FAKE = f"\"{Path(sys.executable).as_posix()}\" \"{(ROOT / 'tests' / 'fake_jmh.py').as_posix()}\""


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("NASC_BASH", BASH or "bash")
    monkeypatch.setenv("PYTHONPATH", str(ROOT))          # the confirmation re-runs start `python -m nasc_ci.action`
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)


def tree(path, speed):
    path.mkdir()
    (path / "speed.json").write_text(json.dumps(speed))
    return path


def profile(tmp_path):
    p = tmp_path / "profile.csv"
    p.write_text("bench_id,versions,c_w_pct,c_t_pct\n"
                 + "".join(f"demo.Bench.{b},5,0.3,0.3\n" for b in ["fast", "slow", "steady"]))
    return p


def test_compare_mode_confirms_injected_slowdown(tmp_path):
    base = tree(tmp_path / "base", {})
    head = tree(tmp_path / "head", {"demo.Bench.slow": 1.10})
    summary = tmp_path / "summary.md"
    code = action.main(["run", "--mode", "compare", "--work", str(tmp_path / "work"),
                        "--source-dir", str(head), "--base-dir", str(base),
                        "--head-sha", "a" * 40, "--base-sha", "b" * 40,
                        "--jmh-command", FAKE, "--noise-profile", str(profile(tmp_path)),
                        "--set", "detector=bootstrap", "--summary", str(summary)])
    rep = json.loads((tmp_path / "work" / "nasc-report.json").read_text())
    dec = {r["benchmark"]: r["decision"] for r in rep["rows"]}
    assert dec["demo.Bench.slow"] == "confirmed"
    assert code == 1                                       # fail-on-confirmed defaults to true
    text = summary.read_text(encoding="utf-8")
    assert "confirmed slowdown" in text and "LLR after k" in text and "Mode:** `compare`" in text


def test_history_mode_warm_up_then_check(tmp_path):
    src = tree(tmp_path / "src", {})
    hist = tmp_path / "nasc_history.json"
    for i in range(3):
        code = action.main(["run", "--mode", "history", "--work", str(tmp_path / f"work{i}"),
                            "--source-dir", str(src), "--head-sha", f"{i:040d}", "--jmh-command", FAKE,
                            "--history", str(hist), "--set", "window=2", "--set", "detector=threshold",
                            "--noise-profile", str(profile(tmp_path)), "--summary", str(tmp_path / f"s{i}.md")])
        assert code == 0
    h = json.loads(hist.read_text())
    assert len(h["versions"]) == 3
    assert "Warm-up" in (tmp_path / "s0.md").read_text(encoding="utf-8")
    assert "Warm-up" not in (tmp_path / "s2.md").read_text(encoding="utf-8")
