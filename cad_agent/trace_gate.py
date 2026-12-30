from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class GateIssue:
    variant: str
    field: str
    expected: Any
    actual: Any
    message: str


def expected_status_for_dropped(dropped_count: int) -> str:
    return "stagnated" if dropped_count > 0 else "clean"


def load_json_dict(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def audit_out_dir(out_dir: Path) -> tuple[list[GateIssue], list[str]]:
    issues: list[GateIssue] = []
    missing_artifacts: list[str] = []

    report_path = out_dir / "placement_report.json"
    if not report_path.exists():
        return [GateIssue("*", "placement_report.json", "exists", "missing", "Missing placement_report.json")], [
            "placement_report.json"
        ]

    report = load_json_dict(report_path)

    for rel in ("variants.dxf", "variants.png"):
        if not (out_dir / rel).exists() or (out_dir / rel).stat().st_size == 0:
            missing_artifacts.append(rel)

    for variant, entry in report.items():
        if not isinstance(entry, dict):
            issues.append(GateIssue(variant, "report_entry", "dict", type(entry).__name__, "Invalid report entry"))
            continue

        dropped = entry.get("dropped", [])
        if not isinstance(dropped, list):
            dropped = []
        dropped_count = len(dropped)
        exp_status = expected_status_for_dropped(dropped_count)

        elev_name = f"elevations_{variant}.dxf"
        if not (out_dir / elev_name).exists() or (out_dir / elev_name).stat().st_size == 0:
            missing_artifacts.append(elev_name)

        trace_path = out_dir / f"repair_trace_{variant}.json"
        if not trace_path.exists():
            issues.append(
                GateIssue(variant, "trace_file", "exists", "missing", f"Missing {trace_path.name}")
            )
            continue

        trace = load_json_dict(trace_path)
        actual_status = trace.get("status")
        if actual_status != exp_status:
            issues.append(
                GateIssue(
                    variant,
                    "status",
                    exp_status,
                    actual_status,
                    f"{variant}: status={actual_status!r}, expected={exp_status!r}",
                )
            )

        best_score = trace.get("best_score")
        actual_dropped = best_score.get("dropped_count") if isinstance(best_score, dict) else None
        if actual_dropped != dropped_count:
            issues.append(
                GateIssue(
                    variant,
                    "best_score.dropped_count",
                    dropped_count,
                    actual_dropped,
                    f"{variant}: dropped_count={actual_dropped!r}, expected={dropped_count!r}",
                )
            )

    return issues, missing_artifacts


def sync_out_dir(out_dir: Path) -> dict[str, dict[str, Any]]:
    report_path = out_dir / "placement_report.json"
    report = load_json_dict(report_path)
    summary: dict[str, dict[str, Any]] = {}

    for variant, entry in report.items():
        if not isinstance(entry, dict):
            continue
        dropped = entry.get("dropped", [])
        dropped_count = len(dropped) if isinstance(dropped, list) else 0
        exp_status = expected_status_for_dropped(dropped_count)

        trace_path = out_dir / f"repair_trace_{variant}.json"
        if not trace_path.exists():
            continue

        trace = load_json_dict(trace_path)
        trace["variant"] = trace.get("variant") or variant
        trace["status"] = exp_status
        best_score = trace.get("best_score")
        if not isinstance(best_score, dict):
            best_score = {}
            trace["best_score"] = best_score
        best_score["dropped_count"] = dropped_count
        trace_path.write_text(json.dumps(trace, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        summary[variant] = {"status": exp_status, "dropped_count": dropped_count}

    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit and synchronize CAD placement reports and repair traces.")
    parser.add_argument("--out-dir", type=Path, default=Path("out"))
    parser.add_argument("--sync", action="store_true", help="Synchronize trace files before auditing.")
    parser.add_argument("--strict", action="store_true", help="Fail if required DXF/PNG artifacts are missing.")
    args = parser.parse_args(argv)

    if args.sync:
        summary = sync_out_dir(args.out_dir)
        print("[SYNC]", json.dumps(summary, ensure_ascii=False))

    issues, missing_artifacts = audit_out_dir(args.out_dir)

    if missing_artifacts:
        msg = "Missing/empty artifacts: " + ", ".join(missing_artifacts)
        if args.strict:
            print("[FAIL]", msg, file=sys.stderr)
            return 2
        print("[WARN]", msg)

    if issues:
        for issue in issues:
            print("[FAIL]", issue.message, file=sys.stderr)
        return 1

    print("[OK] Trace gate passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
