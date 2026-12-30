from __future__ import annotations

import argparse
import hashlib
import json
import re
import tarfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from cad_agent.agent import AgentConfig, CadAgent, DEFAULT_TEST_TARGETS
from cad_agent.metrics_gate import MetricThreshold, evaluate_metrics, summarize_report
from cad_agent.release_agent import lint_workflow_and_targets
from cad_agent.trace_gate import audit_out_dir, load_json_dict, sync_out_dir


MAKEFILE_SUITE_BLOCK = """
# === CAD Agent Workspace Suite (managed) ===
PYTHON ?= .venv/bin/python
OUT_DIR ?= out
BASELINE_FILE ?= tests/fixtures/baseline_placement_report.json
MAX_DROPPED ?= 0
MAX_SHIFT_MM ?= 500

.PHONY: lint-ci
lint-ci:
\t$(PYTHON) -m cad_agent.workspace_suite verify-all --out-dir $(OUT_DIR) --baseline $(BASELINE_FILE) --max-dropped $(MAX_DROPPED) --max-shift-mm $(MAX_SHIFT_MM) --skip-tests

.PHONY: release-agent
release-agent:
\t$(PYTHON) -m cad_agent.release_agent --out-dir $(OUT_DIR) --report-out $(OUT_DIR)/release_report.json --max-dropped $(MAX_DROPPED) --max-shift-mm $(MAX_SHIFT_MM)

.PHONY: workspace-bundle
workspace-bundle:
\t$(PYTHON) -m cad_agent.workspace_suite bundle --out-dir $(OUT_DIR) --bundle-out $(OUT_DIR)/cad_agent_bundle.tar.gz
# === End CAD Agent Workspace Suite ===
"""


@dataclass
class ArtifactRecord:
    path: str
    exists: bool
    size_bytes: int
    sha256: str | None


@dataclass
class BaselineDiff:
    has_baseline: bool
    regressions: list[str] = field(default_factory=list)
    improvements: list[str] = field(default_factory=list)
    per_variant: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass
class WorkspaceReport:
    ok: bool
    command: str
    duration_sec: float
    out_dir: str
    lint: dict[str, Any]
    trace_summary: dict[str, Any]
    trace_issues: list[str]
    missing_artifacts: list[str]
    metrics_summary: dict[str, Any]
    metric_violations: list[str]
    baseline_diff: BaselineDiff
    artifacts: list[ArtifactRecord]
    markdown_summary: str
    bundle_path: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def collect_artifact_manifest(out_dir: Path) -> list[ArtifactRecord]:
    tracked = [
        "placement_report.json",
        "ci_report.json",
        "release_report.json",
        "workspace_manifest.json",
        "variants.dxf",
        "variants.png",
        "elevations_V1.dxf",
        "variant_V1.dxf",
        "variant_V2.dxf",
    ]
    dynamic = sorted(p.name for p in out_dir.glob("repair_trace_*.json")) if out_dir.exists() else []
    names = list(dict.fromkeys([*tracked, *dynamic]))

    records: list[ArtifactRecord] = []
    for name in names:
        p = out_dir / name
        if p.exists() and p.is_file():
            records.append(
                ArtifactRecord(
                    path=name,
                    exists=True,
                    size_bytes=p.stat().st_size,
                    sha256=_sha256_file(p),
                )
            )
        else:
            records.append(
                ArtifactRecord(
                    path=name,
                    exists=False,
                    size_bytes=0,
                    sha256=None,
                )
            )
    return records


def compute_baseline_diff(
    current_report: dict[str, Any],
    baseline_report: dict[str, Any] | None,
) -> BaselineDiff:
    current_sum = summarize_report(current_report)
    if not baseline_report:
        return BaselineDiff(has_baseline=False, per_variant={k: {"current": v} for k, v in current_sum.items()})

    base_sum = summarize_report(baseline_report)
    regressions: list[str] = []
    improvements: list[str] = []
    per_variant: dict[str, dict[str, Any]] = {}

    variants = sorted(set(current_sum) | set(base_sum))
    for v in variants:
        cur = current_sum.get(v, {"shifts_count": 0, "dropped_count": 0, "max_shift_mm": 0.0})
        base = base_sum.get(v, {"shifts_count": 0, "dropped_count": 0, "max_shift_mm": 0.0})
        d_drop = cur["dropped_count"] - base["dropped_count"]
        d_shift = cur["shifts_count"] - base["shifts_count"]
        d_mm = round(cur["max_shift_mm"] - base["max_shift_mm"], 3)

        per_variant[v] = {
            "baseline": base,
            "current": cur,
            "delta": {"dropped_count": d_drop, "shifts_count": d_shift, "max_shift_mm": d_mm},
        }
        if d_drop > 0:
            regressions.append(f"{v}: dropped +{d_drop}")
        elif d_drop < 0:
            improvements.append(f"{v}: dropped {d_drop}")
        if d_mm > 0:
            regressions.append(f"{v}: max_shift_mm +{d_mm}")
        elif d_mm < 0:
            improvements.append(f"{v}: max_shift_mm {d_mm}")

    return BaselineDiff(
        has_baseline=True,
        regressions=regressions,
        improvements=improvements,
        per_variant=per_variant,
    )


def build_markdown_summary(
    ok: bool,
    duration_sec: float,
    trace_summary: dict[str, Any],
    metrics_summary: dict[str, Any],
    trace_issues: list[str],
    metric_violations: list[str],
    baseline_diff: BaselineDiff,
) -> str:
    status = "PASS" if ok else "FAIL"
    lines = [
        f"### CAD Workspace Suite: {status} ({duration_sec}s)",
        "",
        "| Variant | Trace Status | Dropped | Shifts | Max Shift (mm) |",
        "| --- | --- | --- | --- | --- |",
    ]
    variants = sorted(set(trace_summary) | set(metrics_summary))
    for v in variants:
        t = trace_summary.get(v, {})
        m = metrics_summary.get(v, {})
        lines.append(
            f"| {v} | {t.get('status', '-')} | {m.get('dropped_count', 0)} | "
            f"{m.get('shifts_count', 0)} | {m.get('max_shift_mm', 0.0)} |"
        )
    if trace_issues:
        lines.append("\n**Trace Issues:** " + "; ".join(trace_issues))
    if metric_violations:
        lines.append("\n**Metric Violations:** " + "; ".join(metric_violations))
    if baseline_diff.has_baseline and baseline_diff.regressions:
        lines.append("\n**Baseline Regressions:** " + "; ".join(baseline_diff.regressions))
    return "\n".join(lines) + "\n"


def sync_repo_configs(repo: Path, workflow_rel: str = ".github/workflows/cad-agent.yml") -> dict[str, Any]:
    changes: list[str] = []

    makefile_path = repo / "Makefile"
    makefile_text = makefile_path.read_text(encoding="utf-8") if makefile_path.exists() else ""
    start_marker = "# === CAD Agent Workspace Suite (managed) ==="
    end_marker = "# === End CAD Agent Workspace Suite ==="
    managed_block = MAKEFILE_SUITE_BLOCK.strip("\r\n")

    if start_marker in makefile_text and end_marker in makefile_text:
        start_idx = makefile_text.index(start_marker)
        end_idx = makefile_text.index(end_marker) + len(end_marker)
        prefix = makefile_text[:start_idx].rstrip("\r\n")
        suffix = makefile_text[end_idx:]
        rebuilt = (prefix + "\n\n" + managed_block if prefix else managed_block) + suffix
        if rebuilt != makefile_text:
            makefile_path.write_text(rebuilt, encoding="utf-8")
            changes.append("Makefile: updated managed workspace-suite block")
    elif start_marker not in makefile_text:
        prefix = makefile_text.rstrip("\r\n")
        rebuilt = (prefix + "\n\n" + managed_block + "\n" if prefix else managed_block + "\n")
        makefile_path.write_text(rebuilt, encoding="utf-8")
        changes.append("Makefile: appended managed workspace-suite targets")

    wf_path = repo / workflow_rel
    if wf_path.exists():
        wf_text = wf_path.read_text(encoding="utf-8")
        expected_tests = " ".join(DEFAULT_TEST_TARGETS)
        new_wf_text, count = re.subn(
            r"(--tests\s+)([^\n]+)",
            rf"\g<1>{expected_tests}",
            wf_text,
            count=1,
        )
        if count and new_wf_text != wf_text:
            wf_path.write_text(new_wf_text, encoding="utf-8")
            changes.append(f"{workflow_rel}: aligned --tests order with DEFAULT_TEST_TARGETS")

    return {"changed": bool(changes), "changes": changes}

def snapshot_baseline(repo: Path, out_dir: Path, baseline_path: Path) -> dict[str, Any]:
    report_path = out_dir / "placement_report.json"
    if not report_path.exists():
        raise FileNotFoundError(f"Missing {report_path}")
    target = baseline_path if baseline_path.is_absolute() else repo / baseline_path
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = report_path.read_text(encoding="utf-8")
    target.write_text(raw, encoding="utf-8")
    return {"baseline_path": str(target), "bytes": len(raw.encode("utf-8"))}


def create_bundle(out_dir: Path, bundle_path: Path) -> Path:
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    include_patterns = [
        "placement_report.json",
        "ci_report.json",
        "release_report.json",
        "workspace_manifest.json",
        "repair_trace_*.json",
    ]
    files: list[Path] = []
    for pat in include_patterns:
        files.extend(sorted(out_dir.glob(pat)))
    unique_files = list(dict.fromkeys(p for p in files if p.is_file() and p.resolve() != bundle_path.resolve()))

    with tarfile.open(bundle_path, "w:gz") as tar:
        for p in unique_files:
            tar.add(p, arcname=p.name)
    return bundle_path


def run_verify_all(
    repo: Path,
    out_dir: Path,
    *,
    baseline_path: Path | None = None,
    threshold: MetricThreshold | None = None,
    skip_tests: bool = False,
    run_pipeline: bool = False,
    strict_artifacts: bool = True,
    python_exe: str | None = None,
    manifest_out: Path | None = None,
) -> WorkspaceReport:
    t0 = time.monotonic()
    out_dir.mkdir(parents=True, exist_ok=True)
    lint = lint_workflow_and_targets(repo)
    thresh = threshold or MetricThreshold()

    agent_cfg = AgentConfig(
        repo=repo,
        out_dir=out_dir,
        report_out=out_dir / "ci_report.json",
        baseline_path=baseline_path,
        python_exe=python_exe,
        run_pipeline=run_pipeline,
        sync_traces=True,
        strict_artifacts=strict_artifacts,
        rollback_on_failure=True,
        run_tests=not skip_tests,
        test_targets=list(DEFAULT_TEST_TARGETS),
        threshold=thresh,
    )
    agent_report = CadAgent(agent_cfg).run()

    report_path = out_dir / "placement_report.json"
    current_report = load_json_dict(report_path) if report_path.exists() else {}
    baseline_report = None
    if baseline_path is not None:
        resolved_base = baseline_path if baseline_path.is_absolute() else repo / baseline_path
        if resolved_base.exists():
            baseline_report = load_json_dict(resolved_base)

    baseline_diff = compute_baseline_diff(current_report, baseline_report)
    metrics_summary, violations = evaluate_metrics(current_report, thresh, baseline_report=baseline_report)
    metric_violations = [v.message for v in violations]

    trace_summary = sync_out_dir(out_dir) if report_path.exists() else {}
    issues, missing = audit_out_dir(out_dir) if report_path.exists() else ([], ["placement_report.json"])
    trace_issues = [i.message for i in issues]

    artifacts = collect_artifact_manifest(out_dir)
    duration = round(time.monotonic() - t0, 4)
    ok = (
        lint.ok
        and agent_report.ok
        and not metric_violations
        and not trace_issues
        and not (strict_artifacts and missing)
    )
    md = build_markdown_summary(
        ok=ok,
        duration_sec=duration,
        trace_summary=trace_summary,
        metrics_summary=metrics_summary,
        trace_issues=trace_issues,
        metric_violations=metric_violations,
        baseline_diff=baseline_diff,
    )

    ws_report = WorkspaceReport(
        ok=ok,
        command="verify-all",
        duration_sec=duration,
        out_dir=str(out_dir),
        lint=asdict(lint),
        trace_summary=trace_summary,
        trace_issues=trace_issues,
        missing_artifacts=missing,
        metrics_summary=metrics_summary,
        metric_violations=metric_violations,
        baseline_diff=baseline_diff,
        artifacts=artifacts,
        markdown_summary=md,
    )

    target_manifest = manifest_out or (out_dir / "workspace_manifest.json")
    target_manifest.parent.mkdir(parents=True, exist_ok=True)
    target_manifest.write_text(json.dumps(asdict(ws_report), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return ws_report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Consolidated CAD workspace suite.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sync = sub.add_parser("sync-repo")
    p_sync.add_argument("--workflow", default=".github/workflows/cad-agent.yml")

    p_base = sub.add_parser("snapshot-baseline")
    p_base.add_argument("--out-dir", type=Path, default=Path("out"))
    p_base.add_argument("--baseline", type=Path, default=Path("tests/fixtures/baseline_placement_report.json"))

    p_bundle = sub.add_parser("bundle")
    p_bundle.add_argument("--out-dir", type=Path, default=Path("out"))
    p_bundle.add_argument("--bundle-out", type=Path, default=Path("out/cad_agent_bundle.tar.gz"))

    p_ver = sub.add_parser("verify-all")
    p_ver.add_argument("--out-dir", type=Path, default=Path("out"))
    p_ver.add_argument("--baseline", type=Path, default=None)
    p_ver.add_argument("--manifest-out", type=Path, default=None)
    p_ver.add_argument("--max-dropped", type=int, default=0)
    p_ver.add_argument("--max-shifts", type=int, default=None)
    p_ver.add_argument("--max-shift-mm", type=float, default=500.0)
    p_ver.add_argument("--max-dropped-delta", type=int, default=None)
    p_ver.add_argument("--max-shifts-delta", type=int, default=None)
    p_ver.add_argument("--skip-tests", action="store_true")
    p_ver.add_argument("--run-pipeline", action="store_true")
    p_ver.add_argument("--no-strict", action="store_true")

    args = parser.parse_args(argv)
    repo = Path.cwd()

    if args.cmd == "sync-repo":
        res = sync_repo_configs(repo, args.workflow)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "snapshot-baseline":
        res = snapshot_baseline(repo, args.out_dir, args.baseline)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "bundle":
        bundle = create_bundle(args.out_dir, args.bundle_out)
        print(json.dumps({"ok": True, "bundle": str(bundle)}, indent=2, ensure_ascii=False))
        return 0

    threshold = MetricThreshold(
        max_dropped_per_variant=args.max_dropped,
        max_shifts_per_variant=args.max_shifts,
        max_shift_mm=args.max_shift_mm,
        max_dropped_delta=args.max_dropped_delta,
        max_shifts_delta=args.max_shifts_delta,
    )
    report = run_verify_all(
        repo,
        args.out_dir,
        baseline_path=args.baseline,
        threshold=threshold,
        skip_tests=args.skip_tests,
        run_pipeline=args.run_pipeline,
        strict_artifacts=not args.no_strict,
        manifest_out=args.manifest_out,
    )
    print(json.dumps(asdict(report), indent=2, ensure_ascii=False))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
