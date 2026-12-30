from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from cad_agent.metrics_gate import MetricThreshold, evaluate_metrics
from cad_agent.trace_gate import audit_out_dir, load_json_dict, sync_out_dir


@dataclass
class AgentConfig:
    repo: Path
    out_dir: Path
    report_out: Path | None = None
    baseline_path: Path | None = None
    python_exe: str | None = None
    run_pipeline: bool = False
    sync_traces: bool = True
    strict_artifacts: bool = True
    rollback_on_failure: bool = True
    run_tests: bool = True
    test_targets: list[str] = field(
        default_factory=lambda: [
            "tests/test_trace_gate.py",
            "tests/test_metrics_gate.py",
            "tests/test_orchestrator.py",
            "tests/test_ci_runner.py",
        ]
    )
    threshold: MetricThreshold = field(default_factory=MetricThreshold)


@dataclass
class AgentReport:
    ok: bool
    rolled_back: bool
    duration_sec: float
    trace_summary: dict[str, Any]
    trace_issues: list[str]
    missing_artifacts: list[str]
    metrics_summary: dict[str, Any]
    metric_violations: list[str]
    stages: dict[str, dict[str, Any]]


class CadAgent:
    def __init__(self, config: AgentConfig) -> None:
        self.config = config
        venv_py = config.repo / ".venv/bin/python"
        self.python_exe = config.python_exe or (str(venv_py) if venv_py.exists() else sys.executable)

    def _snapshot(self) -> dict[str, bytes]:
        snap: dict[str, bytes] = {}
        if not self.config.out_dir.exists():
            return snap
        for path in self.config.out_dir.glob("repair_trace_*.json"):
            snap[path.name] = path.read_bytes()
        for name in ("placement_report.json", "ci_report.json"):
            path = self.config.out_dir / name
            if path.exists():
                snap[name] = path.read_bytes()
        return snap

    def _restore(self, snap: dict[str, bytes]) -> None:
        self.config.out_dir.mkdir(parents=True, exist_ok=True)
        for name, raw in snap.items():
            (self.config.out_dir / name).write_bytes(raw)

    def _run_cmd(self, name: str, args: list[str]) -> dict[str, Any]:
        t0 = time.monotonic()
        proc = subprocess.run(args, cwd=self.config.repo, text=True, capture_output=True)
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "duration_sec": round(time.monotonic() - t0, 4),
            "tail_stdout": "\n".join((proc.stdout or "").splitlines()[-12:]),
            "tail_stderr": "\n".join((proc.stderr or "").splitlines()[-12:]),
            "stage": name,
        }

    def run(self) -> AgentReport:
        t_start = time.monotonic()
        cfg = self.config
        cfg.out_dir.mkdir(parents=True, exist_ok=True)
        snap = self._snapshot() if cfg.rollback_on_failure else {}

        stages: dict[str, dict[str, Any]] = {}
        trace_summary: dict[str, Any] = {}
        trace_issues: list[str] = []
        missing_artifacts: list[str] = []
        metrics_summary: dict[str, Any] = {}
        metric_violations: list[str] = []

        try:
            if cfg.run_pipeline:
                stage = self._run_cmd(
                    "pipeline",
                    [self.python_exe, "pipeline.py", "--use-solver", "--out-dir", str(cfg.out_dir)],
                )
                stages["pipeline"] = stage
                if not stage["ok"]:
                    raise RuntimeError(f"pipeline.py failed (code {stage['returncode']})")

            t0 = time.monotonic()
            if cfg.sync_traces and (cfg.out_dir / "placement_report.json").exists():
                trace_summary = sync_out_dir(cfg.out_dir)
            issues, missing = audit_out_dir(cfg.out_dir)
            trace_issues = [i.message for i in issues]
            missing_artifacts = missing
            trace_ok = (len(trace_issues) == 0) and not (cfg.strict_artifacts and bool(missing_artifacts))
            stages["trace_gate"] = {
                "ok": trace_ok,
                "duration_sec": round(time.monotonic() - t0, 4),
                "synced": cfg.sync_traces,
                "issues": trace_issues,
                "missing_artifacts": missing_artifacts,
            }

            t0 = time.monotonic()
            report_path = cfg.out_dir / "placement_report.json"
            if report_path.exists():
                current_report = load_json_dict(report_path)
                baseline_report = (
                    load_json_dict(cfg.baseline_path)
                    if cfg.baseline_path and cfg.baseline_path.exists()
                    else None
                )
                metrics_summary, violations = evaluate_metrics(
                    current_report,
                    cfg.threshold,
                    baseline_report=baseline_report,
                )
                metric_violations = [v.message for v in violations]
                metrics_ok = len(metric_violations) == 0
            else:
                metrics_ok = False
                metric_violations = [f"Missing {report_path}"]
            stages["metrics_gate"] = {
                "ok": metrics_ok,
                "duration_sec": round(time.monotonic() - t0, 4),
                "violations": metric_violations,
            }

            if cfg.run_tests:
                test_stage = self._run_cmd(
                    "unittest",
                    [self.python_exe, "-m", "unittest", "-v", *cfg.test_targets],
                )
                stages["unittest"] = test_stage
            else:
                test_stage = {"ok": True, "skipped": True}

            ok = trace_ok and stages["metrics_gate"]["ok"] and bool(test_stage["ok"])
            rolled_back = False
            if not ok and cfg.rollback_on_failure and snap:
                self._restore(snap)
                rolled_back = True

            report = AgentReport(
                ok=ok,
                rolled_back=rolled_back,
                duration_sec=round(time.monotonic() - t_start, 4),
                trace_summary=trace_summary,
                trace_issues=trace_issues,
                missing_artifacts=missing_artifacts,
                metrics_summary=metrics_summary,
                metric_violations=metric_violations,
                stages=stages,
            )
        except Exception as exc:
            rolled_back = False
            if cfg.rollback_on_failure and snap:
                self._restore(snap)
                rolled_back = True
            stages["error"] = {"ok": False, "message": str(exc)}
            report = AgentReport(
                ok=False,
                rolled_back=rolled_back,
                duration_sec=round(time.monotonic() - t_start, 4),
                trace_summary=trace_summary,
                trace_issues=trace_issues or [str(exc)],
                missing_artifacts=missing_artifacts,
                metrics_summary=metrics_summary,
                metric_violations=metric_violations,
                stages=stages,
            )

        if cfg.report_out is not None:
            cfg.report_out.parent.mkdir(parents=True, exist_ok=True)
            cfg.report_out.write_text(
                json.dumps(asdict(report), indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Consolidated CAD Agent runner.")
    parser.add_argument("--out-dir", type=Path, default=Path("out"))
    parser.add_argument("--report-out", type=Path, default=Path("out/ci_report.json"))
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--run-pipeline", action="store_true")
    parser.add_argument("--no-sync", action="store_true")
    parser.add_argument("--no-strict", action="store_true")
    parser.add_argument("--no-rollback", action="store_true")
    parser.add_argument("--no-tests", action="store_true")
    parser.add_argument("--max-dropped", type=int, default=None)
    parser.add_argument("--max-shifts", type=int, default=None)
    parser.add_argument("--max-shift-mm", type=float, default=None)
    parser.add_argument("--max-dropped-delta", type=int, default=None)
    parser.add_argument("--max-shifts-delta", type=int, default=None)
    parser.add_argument("--tests", nargs="*", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = AgentConfig(
        repo=Path.cwd(),
        out_dir=args.out_dir,
        report_out=args.report_out,
        baseline_path=args.baseline,
        run_pipeline=args.run_pipeline,
        sync_traces=not args.no_sync,
        strict_artifacts=not args.no_strict,
        rollback_on_failure=not args.no_rollback,
        run_tests=not args.no_tests,
        test_targets=args.tests
        or [
            "tests/test_trace_gate.py",
            "tests/test_metrics_gate.py",
            "tests/test_orchestrator.py",
            "tests/test_ci_runner.py",
        ],
        threshold=MetricThreshold(
            max_dropped_per_variant=args.max_dropped,
            max_shifts_per_variant=args.max_shifts,
            max_shift_mm=args.max_shift_mm,
            max_dropped_delta=args.max_dropped_delta,
            max_shifts_delta=args.max_shifts_delta,
        ),
    )
    report = CadAgent(cfg).run()
    print(json.dumps(asdict(report), indent=2, ensure_ascii=False))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
