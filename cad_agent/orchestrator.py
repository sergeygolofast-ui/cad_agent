from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cad_agent.metrics_gate import MetricThreshold, evaluate_metrics
from cad_agent.trace_gate import audit_out_dir, load_json_dict, sync_out_dir


@dataclass(frozen=True)
class OrchestratorResult:
    ok: bool
    out_dir: Path
    summary: dict[str, dict[str, Any]]
    issues: list[str]
    missing_artifacts: list[str]
    metric_violations: list[str] = field(default_factory=list)
    metrics_summary: dict[str, dict[str, Any]] = field(default_factory=dict)
    rolled_back: bool = False


def _snapshot_traces(out_dir: Path) -> dict[str, bytes]:
    snap: dict[str, bytes] = {}
    for p in out_dir.glob("repair_trace_*.json"):
        snap[p.name] = p.read_bytes()
    report = out_dir / "placement_report.json"
    if report.exists():
        snap[report.name] = report.read_bytes()
    return snap


def _restore_traces(out_dir: Path, snap: dict[str, bytes]) -> None:
    for name, raw in snap.items():
        (out_dir / name).write_bytes(raw)


def _run_pipeline(repo: Path, python_exe: str, out_dir: Path) -> None:
    proc = subprocess.run(
        [python_exe, "pipeline.py", "--use-solver", "--out-dir", str(out_dir)],
        cwd=repo,
        text=True,
        capture_output=True,
    )
    if proc.stdout:
        print(proc.stdout.strip())
    if proc.stderr:
        print(proc.stderr.strip(), file=sys.stderr)
    if proc.returncode != 0:
        raise RuntimeError(f"pipeline.py failed with code {proc.returncode}")


def run_orchestrated_cycle(
    repo: Path,
    out_dir: Path,
    *,
    python_exe: str | None = None,
    strict: bool = True,
    rollback_on_failure: bool = True,
    skip_pipeline: bool = False,
    metric_threshold: MetricThreshold | None = None,
    baseline_report: dict[str, Any] | None = None,
) -> OrchestratorResult:
    out_dir.mkdir(parents=True, exist_ok=True)
    snap = _snapshot_traces(out_dir) if rollback_on_failure else {}

    venv_py = repo / ".venv/bin/python"
    py = python_exe or (str(venv_py) if venv_py.exists() else sys.executable)

    try:
        if not skip_pipeline:
            _run_pipeline(repo, py, out_dir)
        summary = sync_out_dir(out_dir)
        issues, missing = audit_out_dir(out_dir)

        metrics_summary: dict[str, dict[str, Any]] = {}
        metric_violations: list[str] = []
        report_path = out_dir / "placement_report.json"
        if report_path.exists():
            report_data = load_json_dict(report_path)
            threshold = metric_threshold or MetricThreshold()
            metrics_summary, violations = evaluate_metrics(
                report_data,
                threshold,
                baseline_report=baseline_report,
            )
            metric_violations = [v.message for v in violations]

        artifact_fail = strict and bool(missing)
        ok = (len(issues) == 0) and (len(metric_violations) == 0) and not artifact_fail

        if not ok and rollback_on_failure and snap:
            _restore_traces(out_dir, snap)
            return OrchestratorResult(
                ok=False,
                out_dir=out_dir,
                summary=summary,
                issues=[i.message for i in issues],
                missing_artifacts=missing,
                metric_violations=metric_violations,
                metrics_summary=metrics_summary,
                rolled_back=True,
            )

        return OrchestratorResult(
            ok=ok,
            out_dir=out_dir,
            summary=summary,
            issues=[i.message for i in issues],
            missing_artifacts=missing,
            metric_violations=metric_violations,
            metrics_summary=metrics_summary,
            rolled_back=False,
        )
    except Exception as exc:
        if rollback_on_failure and snap:
            _restore_traces(out_dir, snap)
        return OrchestratorResult(
            ok=False,
            out_dir=out_dir,
            summary={},
            issues=[str(exc)],
            missing_artifacts=[],
            metric_violations=[],
            metrics_summary={},
            rolled_back=bool(rollback_on_failure and snap),
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Orchestrate solver -> trace sync -> trace & metrics gate.")
    parser.add_argument("--out-dir", type=Path, default=Path("out"))
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--no-rollback", action="store_true")
    parser.add_argument("--skip-pipeline", action="store_true")
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--max-dropped", type=int, default=None)
    parser.add_argument("--max-shifts", type=int, default=None)
    parser.add_argument("--max-shift-mm", type=float, default=None)
    parser.add_argument("--max-dropped-delta", type=int, default=None)
    parser.add_argument("--max-shifts-delta", type=int, default=None)
    args = parser.parse_args(argv)

    baseline_data = (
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

    res = run_orchestrated_cycle(
        Path.cwd(),
        args.out_dir,
        strict=args.strict,
        rollback_on_failure=not args.no_rollback,
        skip_pipeline=args.skip_pipeline,
        metric_threshold=threshold,
        baseline_report=baseline_data,
    )
    print(
        json.dumps(
            {
                "ok": res.ok,
                "rolled_back": res.rolled_back,
                "summary": res.summary,
                "metrics_summary": res.metrics_summary,
                "metric_violations": res.metric_violations,
                "issues": res.issues,
                "missing_artifacts": res.missing_artifacts,
            },
            ensure_ascii=False,
        )
    )
    return 0 if res.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
