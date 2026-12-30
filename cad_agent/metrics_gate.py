from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class MetricThreshold:
    max_dropped_per_variant: int | None = None
    max_shifts_per_variant: int | None = None
    max_shift_mm: float | None = None
    max_dropped_delta: int | None = None
    max_shifts_delta: int | None = None


@dataclass(frozen=True)
class MetricViolation:
    variant: str
    metric: str
    limit: Any
    actual: Any
    message: str


def _extract_variant_metrics(entry: dict[str, Any]) -> dict[str, Any]:
    shifts = entry.get("shifts", [])
    dropped = entry.get("dropped", [])
    shift_list = shifts if isinstance(shifts, list) else []
    dropped_list = dropped if isinstance(dropped, list) else []

    max_shift_mm = 0.0
    for item in shift_list:
        if isinstance(item, dict):
            delta = item.get("delta")
            if isinstance(delta, (int, float)):
                max_shift_mm = max(max_shift_mm, abs(float(delta)))

    return {
        "shifts_count": len(shift_list),
        "dropped_count": len(dropped_list),
        "max_shift_mm": max_shift_mm,
    }


def summarize_report(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    summary: dict[str, dict[str, Any]] = {}
    for variant, entry in report.items():
        if isinstance(entry, dict):
            summary[variant] = _extract_variant_metrics(entry)
    return summary


def evaluate_metrics(
    current_report: dict[str, Any],
    threshold: MetricThreshold,
    baseline_report: dict[str, Any] | None = None,
) -> tuple[dict[str, dict[str, Any]], list[MetricViolation]]:
    current = summarize_report(current_report)
    baseline = summarize_report(baseline_report) if isinstance(baseline_report, dict) else {}
    violations: list[MetricViolation] = []

    for variant, metrics in current.items():
        dropped = metrics["dropped_count"]
        shifts = metrics["shifts_count"]
        max_shift = metrics["max_shift_mm"]

        if threshold.max_dropped_per_variant is not None and dropped > threshold.max_dropped_per_variant:
            violations.append(
                MetricViolation(
                    variant,
                    "dropped_count",
                    threshold.max_dropped_per_variant,
                    dropped,
                    f"{variant}: dropped_count={dropped} exceeds limit {threshold.max_dropped_per_variant}",
                )
            )

        if threshold.max_shifts_per_variant is not None and shifts > threshold.max_shifts_per_variant:
            violations.append(
                MetricViolation(
                    variant,
                    "shifts_count",
                    threshold.max_shifts_per_variant,
                    shifts,
                    f"{variant}: shifts_count={shifts} exceeds limit {threshold.max_shifts_per_variant}",
                )
            )

        if threshold.max_shift_mm is not None and max_shift > threshold.max_shift_mm:
            violations.append(
                MetricViolation(
                    variant,
                    "max_shift_mm",
                    threshold.max_shift_mm,
                    max_shift,
                    f"{variant}: max_shift_mm={max_shift} exceeds limit {threshold.max_shift_mm}",
                )
            )

        base = baseline.get(variant)
        if isinstance(base, dict):
            if threshold.max_dropped_delta is not None:
                delta_d = dropped - int(base["dropped_count"])
                if delta_d > threshold.max_dropped_delta:
                    violations.append(
                        MetricViolation(
                            variant,
                            "dropped_delta",
                            threshold.max_dropped_delta,
                            delta_d,
                            f"{variant}: dropped delta={delta_d} exceeds limit {threshold.max_dropped_delta}",
                        )
                    )
            if threshold.max_shifts_delta is not None:
                delta_s = shifts - int(base["shifts_count"])
                if delta_s > threshold.max_shifts_delta:
                    violations.append(
                        MetricViolation(
                            variant,
                            "shifts_delta",
                            threshold.max_shifts_delta,
                            delta_s,
                            f"{variant}: shifts delta={delta_s} exceeds limit {threshold.max_shifts_delta}",
                        )
                    )

    return current, violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate placement metrics and regression thresholds.")
    parser.add_argument("--report", type=Path, default=Path("out/placement_report.json"))
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--max-dropped", type=int, default=None)
    parser.add_argument("--max-shifts", type=int, default=None)
    parser.add_argument("--max-shift-mm", type=float, default=None)
    parser.add_argument("--max-dropped-delta", type=int, default=None)
    parser.add_argument("--max-shifts-delta", type=int, default=None)
    args = parser.parse_args(argv)

    if not args.report.exists():
        print(f"[FAIL] Missing report: {args.report}", file=sys.stderr)
        return 2

    current_report = json.loads(args.report.read_text(encoding="utf-8"))
    baseline_report = (
        json.loads(args.baseline.read_text(encoding="utf-8"))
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

    summary, violations = evaluate_metrics(current_report, threshold, baseline_report)
    print(json.dumps({"ok": not violations, "summary": summary, "violations": [v.message for v in violations]}, ensure_ascii=False))
    return 0 if not violations else 1


if __name__ == "__main__":
    raise SystemExit(main())
