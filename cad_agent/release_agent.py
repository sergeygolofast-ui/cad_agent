from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from cad_agent.agent import AgentConfig, CadAgent, DEFAULT_TEST_TARGETS
from cad_agent.metrics_gate import MetricThreshold


@dataclass
class LintResult:
    ok: bool
    yaml_mode: str
    workflow_tests: list[str]
    agent_tests: list[str]
    missing_tests: list[str]
    drift_warnings: list[str]


@dataclass
class ReleaseReport:
    ok: bool
    duration_sec: float
    lint: LintResult
    agent: dict[str, Any]
    git: dict[str, Any] | None = None


def lint_workflow_and_targets(repo: Path, workflow_rel: str = ".github/workflows/cad-agent.yml") -> LintResult:
    wf_path = repo / workflow_rel
    if not wf_path.exists():
        return LintResult(
            ok=False,
            yaml_mode="missing",
            workflow_tests=[],
            agent_tests=list(DEFAULT_TEST_TARGETS),
            missing_tests=[workflow_rel],
            drift_warnings=[f"Missing {workflow_rel}"],
        )

    raw = wf_path.read_text(encoding="utf-8")
    yaml_mode = "basic"
    yaml_ok = True
    try:
        import yaml  # type: ignore

        parsed = yaml.safe_load(raw)
        yaml_mode = "pyyaml"
        yaml_ok = isinstance(parsed, dict) and "jobs" in parsed
    except ImportError:
        yaml_ok = all(k in raw for k in ("name:", "on:", "jobs:"))

    match = re.search(r"--tests\s+([^\n]+)", raw)
    workflow_tests = match.group(1).strip().split() if match else []

    agent_path = repo / "cad_agent/agent.py"
    agent_tests = list(DEFAULT_TEST_TARGETS)
    if agent_path.exists():
        src = agent_path.read_text(encoding="utf-8")
        m_def = re.search(r"DEFAULT_TEST_TARGETS\s*:\s*list\[str\]\s*=\s*\[([^\]]+)\]", src, re.S)
        if m_def:
            pairs = re.findall(r'"([^"]+)"|\'([^\']+)\'', m_def.group(1))
            parsed_targets = [a or b for a, b in pairs]
            if parsed_targets:
                agent_tests = parsed_targets

    missing_tests = [t for t in workflow_tests if not (repo / t).exists()]
    drift_warnings: list[str] = []
    if set(workflow_tests) != set(agent_tests):
        drift_warnings.append(
            f"Set drift between workflow and agent targets: workflow={sorted(workflow_tests)} agent={sorted(agent_tests)}"
        )

    ok = bool(yaml_ok and workflow_tests and not missing_tests and not drift_warnings)
    return LintResult(
        ok=ok,
        yaml_mode=yaml_mode,
        workflow_tests=workflow_tests,
        agent_tests=agent_tests,
        missing_tests=missing_tests,
        drift_warnings=drift_warnings,
    )


def _run_git(repo: Path, args: list[str]) -> dict[str, Any]:
    proc = subprocess.run(["git", *args], cwd=repo, text=True, capture_output=True)
    return {
        "args": args,
        "returncode": proc.returncode,
        "stdout": (proc.stdout or "").strip(),
        "stderr": (proc.stderr or "").strip(),
    }


@dataclass
class ReleaseConfig:
    repo: Path
    out_dir: Path = Path("out")
    report_out: Path | None = Path("out/release_report.json")
    baseline_path: Path | None = None
    python_exe: str | None = None
    run_pipeline: bool = False
    rollback_on_failure: bool = True
    threshold: MetricThreshold = field(default_factory=lambda: MetricThreshold(max_dropped_per_variant=0, max_shift_mm=500.0))
    commit_paths: list[str] = field(default_factory=list)
    commit_message: str | None = None
    push: bool = False


def run_release_agent(cfg: ReleaseConfig) -> ReleaseReport:
    t0 = time.monotonic()
    lint = lint_workflow_and_targets(cfg.repo)

    agent_cfg = AgentConfig(
        repo=cfg.repo,
        out_dir=cfg.out_dir,
        report_out=cfg.repo / "out/ci_report.json" if cfg.report_out else None,
        baseline_path=cfg.baseline_path,
        python_exe=cfg.python_exe,
        run_pipeline=cfg.run_pipeline,
        sync_traces=True,
        strict_artifacts=True,
        rollback_on_failure=cfg.rollback_on_failure,
        run_tests=True,
        test_targets=list(lint.workflow_tests or DEFAULT_TEST_TARGETS),
        threshold=cfg.threshold,
    )
    agent_report = CadAgent(agent_cfg).run()
    agent_dict = asdict(agent_report)

    git_info: dict[str, Any] | None = None
    ok = lint.ok and agent_report.ok

    if ok and cfg.commit_paths and cfg.commit_message:
        add_res = _run_git(cfg.repo, ["add", *cfg.commit_paths])
        commit_res = _run_git(cfg.repo, ["commit", "-m", cfg.commit_message])
        push_res = _run_git(cfg.repo, ["push", "origin", "main"]) if cfg.push else None
        status_res = _run_git(cfg.repo, ["status", "-sb"])
        git_info = {
            "add": add_res,
            "commit": commit_res,
            "push": push_res,
            "status": status_res,
        }
        if add_res["returncode"] != 0 or commit_res["returncode"] != 0 or (push_res and push_res["returncode"] != 0):
            ok = False

    report = ReleaseReport(
        ok=ok,
        duration_sec=round(time.monotonic() - t0, 4),
        lint=lint,
        agent=agent_dict,
        git=git_info,
    )

    if cfg.report_out is not None:
        out_path = cfg.report_out if cfg.report_out.is_absolute() else cfg.repo / cfg.report_out
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(asdict(report), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Unified CAD release agent: CI lint + gates + tests + git.")
    parser.add_argument("--out-dir", type=Path, default=Path("out"))
    parser.add_argument("--report-out", type=Path, default=Path("out/release_report.json"))
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--run-pipeline", action="store_true")
    parser.add_argument("--no-rollback", action="store_true")
    parser.add_argument("--max-dropped", type=int, default=0)
    parser.add_argument("--max-shifts", type=int, default=None)
    parser.add_argument("--max-shift-mm", type=float, default=500.0)
    parser.add_argument("--max-dropped-delta", type=int, default=None)
    parser.add_argument("--max-shifts-delta", type=int, default=None)
    parser.add_argument("--commit-paths", nargs="*", default=[])
    parser.add_argument("--commit-message", default=None)
    parser.add_argument("--push", action="store_true")
    args = parser.parse_args(argv)

    cfg = ReleaseConfig(
        repo=Path.cwd(),
        out_dir=args.out_dir,
        report_out=args.report_out,
        baseline_path=args.baseline,
        run_pipeline=args.run_pipeline,
        rollback_on_failure=not args.no_rollback,
        threshold=MetricThreshold(
            max_dropped_per_variant=args.max_dropped,
            max_shifts_per_variant=args.max_shifts,
            max_shift_mm=args.max_shift_mm,
            max_dropped_delta=args.max_dropped_delta,
            max_shifts_delta=args.max_shifts_delta,
        ),
        commit_paths=args.commit_paths,
        commit_message=args.commit_message,
        push=args.push,
    )
    report = run_release_agent(cfg)
    print(json.dumps(asdict(report), indent=2, ensure_ascii=False))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
