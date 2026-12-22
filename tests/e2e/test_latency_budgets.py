"""The code around the models must stay far below the latency budgets of the specification."""

import json
import subprocess
import sys
from pathlib import Path

BENCHMARKS = Path(__file__).parents[2] / "benchmarks"
P95_BUDGET_MS = {"resample": 35, "vad": 5, "glossary_mt": 150, "ui_paint": 16}


def test_mock_benchmark_report(tmp_path: Path) -> None:
    path = tmp_path / "report.json"
    result = subprocess.run(
        [sys.executable, "latency_bench.py", "--mock", "--iterations", "20", "--json", str(path)],
        cwd=BENCHMARKS,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "| Stage, p50 / p95 ms |" in result.stdout
    clips = json.loads(path.read_text(encoding="utf-8"))["clips"]
    assert len(clips) == 2
    for clip in clips.values():
        for stage, values in clip["stages"].items():
            assert values["p95_ms"] <= P95_BUDGET_MS.get(stage, float("inf")), stage
