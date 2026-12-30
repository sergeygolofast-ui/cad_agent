#!/usr/bin/env python3
"""Verify V1/V2 placement shifts, dropped items, and diffs."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any


def to_list(val: Any) -> list[Any]:
    if isinstance(val, list):
        return val
    if isinstance(val, dict):
        return [{"id": k, **(v if isinstance(v, dict) else {"value": v})} for k, v in val.items()]
    return []


def extract_id(entry: Any, idx: int) -> str:
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        for k in ("id", "name", "tag", "item", "key"):
            if entry.get(k) is not None:
                return str(entry[k])
    return f"item_{idx}"


def extract_shift_mag(entry: Any) -> float | None:
    if not isinstance(entry, dict):
        return None
    for k in ("shift", "distance", "dist", "delta", "magnitude"):
        if isinstance(entry.get(k), (int, float)):
            return float(entry[k])
    dx = entry.get("dx")
    dy = entry.get("dy")
    if isinstance(dx, (int, float)) and isinstance(dy, (int, float)):
        return math.hypot(float(dx), float(dy))
    return None


def summarize_variant(name: str, block: Any) -> dict[str, Any]:
    if not isinstance(block, dict):
        raise ValueError(f"Variant {name!r} must be a dict")
    shifts_raw = to_list(block.get("shifts"))
    dropped_raw = to_list(block.get("dropped"))

    shifts_map: dict[str, dict[str, Any]] = {}
    mags: list[float] = []
    for i, item in enumerate(shifts_raw):
        item_id = extract_id(item, i)
        mag = extract_shift_mag(item) if isinstance(item, dict) else None
        if mag is not None:
            mags.append(mag)
        shifts_map[item_id] = item if isinstance(item, dict) else {"value": item}

    dropped_ids = sorted({extract_id(item, i) for i, item in enumerate(dropped_raw)})

    return {
        "shifts_count": len(shifts_raw),
        "dropped_count": len(dropped_raw),
        "dropped_ids": dropped_ids,
        "max_shift": round(max(mags), 4) if mags else None,
        "avg_shift": round(sum(mags) / len(mags), 4) if mags else None,
        "shift_ids": sorted(shifts_map.keys()),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", default="out/placement_report.json")
    parser.add_argument("--out", default="out/placement_diff_report.json")
    parser.add_argument("--allow-missing-in-ci", action="store_true")
    parser.add_argument("--max-shift", type=float, default=None, help="Max allowed shift magnitude for V1 and V2")
    parser.add_argument("--max-dropped", type=int, default=None, help="Max allowed dropped count for V1 and V2")
    args = parser.parse_args()

    report_path = Path(args.report)
    if not report_path.exists():
        if args.allow_missing_in_ci and os.environ.get("GITHUB_ACTIONS") == "true":
            print("SKIP: placement report missing in GITHUB_ACTIONS")
            return 0
        print(f"ERROR: missing {report_path}", file=sys.stderr)
        return 2

    data = json.loads(report_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "V1" not in data or "V2" not in data:
        print("ERROR: report must be dict with V1 and V2", file=sys.stderr)
        return 1

    v1 = summarize_variant("V1", data["V1"])
    v2 = summarize_variant("V2", data["V2"])

    v1_shifts, v2_shifts = set(v1["shift_ids"]), set(v2["shift_ids"])
    v1_drop, v2_drop = set(v1["dropped_ids"]), set(v2["dropped_ids"])

    diff = {
        "shifts_only_v1": sorted(v1_shifts - v2_shifts),
        "shifts_only_v2": sorted(v2_shifts - v1_shifts),
        "dropped_only_v1": sorted(v1_drop - v2_drop),
        "dropped_only_v2": sorted(v2_drop - v1_drop),
    }

    summary = {
        "V1": {k: v for k, v in v1.items() if k != "shift_ids"},
        "V2": {k: v for k, v in v2.items() if k != "shift_ids"},
        "diff": diff,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(
        f"V1: shifts={v1['shifts_count']} dropped={v1['dropped_count']} max_shift={v1['max_shift']} | "
        f"V2: shifts={v2['shifts_count']} dropped={v2['dropped_count']} max_shift={v2['max_shift']} | "
        f"diff_shifts: +{len(diff['shifts_only_v2'])}/-{len(diff['shifts_only_v1'])} "
        f"diff_dropped: +{len(diff['dropped_only_v2'])}/-{len(diff['dropped_only_v1'])}"
    )

    violations: list[str] = []
    for name, block in (("V1", v1), ("V2", v2)):
        if args.max_dropped is not None and block["dropped_count"] > args.max_dropped:
            violations.append(f"{name}: dropped={block['dropped_count']} > max_dropped={args.max_dropped}")
        if args.max_shift is not None and block["max_shift"] is not None and block["max_shift"] > args.max_shift:
            violations.append(f"{name}: max_shift={block['max_shift']} > max_shift={args.max_shift}")

    if violations:
        for v in violations:
            print(f"THRESHOLD VIOLATION: {v}", file=sys.stderr)
        return 3

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
