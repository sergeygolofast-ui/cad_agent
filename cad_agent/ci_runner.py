from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from cad_agent.metrics_gate import MetricThreshold, evaluate_metrics
from cad_agent.trace_gate import audit_out_dir, load_json_dict, sync_out_dir


@dataclass(frozen=True)
class StepReport:
    name: str
    ok: bool
    duration_sec: float
    details: dict[str, Any]


@dataclass(frozen=True)
class CiReport:
    ok: bool
    out_dir: str
    steps: list[StepReport]
    total_duration_sec: float


def _run_unittest_step(repo: Path, python_exe: str, targets: list[str]) -> StepReport:
    t0 = time.monotonic()
    cmd = [python_exe, "-m", "unittest", "-v", *targets]
    proc = subprocess.run(cmd, cwd=repo, text=True, capture_output=True)
    duration = round(time.monotonic() - t0, 4)
    return StepReport(
        name="unittest",
        ok=proc.returncode == 0,
        duration_sec=duration,
        details={
            "returncode": proc.returncode,
            "targets": targets,
            "tail_stdout": "\n".join((proc.stdout or "").splitlines()[-10:]),
            "tail_stderr": "\n".join((proc.stderr or "").splitlines()[-10:]),
        },
    )


def run_ci_suite(
    repo: Path,
    out_dir: Path,
    *,
    python_exe: str | None = None,
    sync: bool = True,
    strict: bool = True,
    threshold: MetricThreshold | None = None,
    baseline_report: dict[str, Any] | None = None,
    test_targets: list[str] | None = None,
    report_out: Path | None = None,
) -> CiReport:
    t_start = time.monotonic()
    steps: list[StepReport] = []

    venv_py = repo / ".venv/bin/python"
    py = python_exe or (str(venv_py) if venv_py.exists() else sys.executable)

    # 1. Trace gate (optional sync + audit)
    t0 = time.monotonic()
    sync_summary: dict[str, Any] = {}
    trace_error: str | None = None
    try:
        if sync:
            sync_summary = sync_out_dir(out_dir)
        issues, missing = audit_out_dir(out_dir)
        trace_ok = (len(issues) == 0) and not (strict and bool(missing))
        trace_details = {
            "synced": sync,
            "sync_summary": sync_summary,
            "issues": [i.message for i in issues],
            "missing_artifacts": missing,
            "strict": strict,
        }
    except Exception as exc:
        trace_ok = False
        trace_error = str(exc)
        trace_details = {"error": trace_error, "strict": strict}
    steps.append(
        StepReport(
            name="trace_gate",
            ok=trace_ok,
            duration_sec=round(time.monotonic() - t0, 4),
            details=trace_details,
        )
    )

    # 2. Metrics gate
    t0 = time.monotonic()
    report_path = out_dir / "placement_report.json"
    try:
        current_report = load_json_dict(report_path)
        metrics_summary, violations = evaluate_metrics(
            current_report,
            threshold or MetricThreshold(),
            baseline_report=baseline_report,
        )
        metrics_ok = len(violations) == 0
        metrics_details = {
            "summary": metrics_summary,
            "violations": [v.message for v in violations],
        }
    except Exception as exc:
        metrics_ok = False
        metrics_details = {"error": str(exc)}
    steps.append(
        StepReport(
            name="metrics_gate",
            ok=metrics_ok,
            duration_sec=round(time.monotonic() - t0, 4),
            details=metrics_details,
        )
    )

    # 3. Unittest suite
    targets = test_targets or [
        "tests/test_trace_gate.py",
        "tests/test_metrics_gate.py",
        "tests/test_orchestrator.py",
    ]
    steps.append(_run_unittest_step(repo, py, targets))

    ci_report = CiReport(
        ok=all(s.ok for s in steps),
        out_dir=str(out_dir),
        steps=steps,
        total_duration_sec=round(time.monotonic() - t_start, 4),
    )

    if report_out is not None:
        report_out.parent.mkdir(parents=True, exist_ok=True)
        report_out.write_text(
            json.dumps(asdict(ci_report), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    return ci_report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run trace_gate, metrics_gate, and unittest with JSON report.")
    parser.add_argument("--out-dir", type=Path, default=Path("out"))
    parser.add_argument("--report-out", type=Path, default=Path("out/ci_report.json"))
    parser.add_argument("--no-sync", action="store_true")
    parser.add_argument("--no-strict", action="store_true")
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--max-dropped", type=int, default=None)
    parser.add_argument("--max-shifts", type=int, default=None)
    parser.add_argument("--max-shift-mm", type=float, default=None)
    parser.add_argument("--max-dropped-delta", type=int, default=None)
    parser.add_argument("--max-shifts-delta", type=int, default=None)
    parser.add_argument("--tests", nargs="*", default=None)
    args = parser.parse_args(argv)

    baseline = (
        load_json_dict(args.baseline)
        if args.baseline and args.baseline.exists()
        else None
    )
    threshold = MetricThreshold(
        max_dropped_per_variant=args.max_dropped,
        max_shifts_per_variant=args.max_shifts,
        max_shift_mm=args.max_shift_mm,
        max_dropped_delta=args.max_dropped_delta,
        max_shifts_delta=args.max_shifts_delta,
    )

    report = run_ci_suite(
        Path.cwd(),
        args.out_dir,
        sync=not args.no_sync,
        strict=not args.no_strict,
        threshold=threshold,
        baseline_report=baseline,
        test_targets=args.tests,
        report_out=args.report_out,
    )
    print(json.dumps(asdict(report), indent=2, ensure_ascii=False))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
