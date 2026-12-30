from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol, TypeVar

SnapshotT = TypeVar("SnapshotT")


@dataclass(frozen=True)
class AuditScore:
    errors: int
    dropped_count: int
    collisions: int
    max_shift_mm: float
    warnings: int

    def sort_key(self) -> tuple[int, int, int, float, int]:
        return (
            self.errors,
            self.dropped_count,
            self.collisions,
            self.max_shift_mm,
            self.warnings,
        )


@dataclass
class FixAttempt:
    iteration: int
    applied_fixes: list[dict[str, Any]]
    score_before: AuditScore
    score_after: AuditScore
    accepted: bool
    reason: str


@dataclass
class RepairLoopConfig:
    max_iterations: int = 3
    max_shift_mm: float = 900.0
    max_dropped: int = 0
    stagnation_limit: int = 2
    allowed_codes: set[str] = field(
        default_factory=lambda: {
            "FIXTURE_OUT_OF_BOUNDS",
            "DOOR_SWING_COLLISION",
            "POLYLINE_OPEN_GAP",
        }
    )


@dataclass
class RepairResult:
    status: str
    best_snapshot: Any
    best_score: AuditScore
    attempts: list[FixAttempt]


class SnapshotOps(Protocol[SnapshotT]):
    def clone(self, snapshot: SnapshotT) -> SnapshotT: ...
    def audit(self, snapshot: SnapshotT) -> tuple[AuditScore, list[dict[str, Any]]]: ...
    def apply_fixes(self, snapshot: SnapshotT, fixes: list[dict[str, Any]]) -> SnapshotT: ...


def select_fixes(
    issues: list[dict[str, Any]],
    config: RepairLoopConfig,
) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    for issue in issues:
        if not issue.get("auto_fixable"):
            continue
        if issue.get("code") not in config.allowed_codes:
            continue
        fix = issue.get("suggested_fix")
        if isinstance(fix, dict):
            selected.append({"issue_id": issue.get("id"), "code": issue.get("code"), **fix})
    return selected


def is_clean(score: AuditScore, config: RepairLoopConfig) -> bool:
    return (
        score.errors == 0
        and score.collisions == 0
        and score.dropped_count <= config.max_dropped
        and score.max_shift_mm <= config.max_shift_mm
    )


def run_repair_loop(
    initial_snapshot: SnapshotT,
    ops: SnapshotOps[SnapshotT],
    config: RepairLoopConfig | None = None,
    on_commit: Callable[[SnapshotT, AuditScore], None] | None = None,
) -> RepairResult:
    cfg = config or RepairLoopConfig()
    best_snapshot = ops.clone(initial_snapshot)
    best_score, issues = ops.audit(best_snapshot)

    if is_clean(best_score, cfg):
        if on_commit is not None:
            on_commit(best_snapshot, best_score)
        return RepairResult(
            status="clean",
            best_snapshot=best_snapshot,
            best_score=best_score,
            attempts=[],
        )

    attempts: list[FixAttempt] = []
    rejected_streak = 0
    stop_reason = "max_iterations"

    for iteration in range(1, cfg.max_iterations + 1):
        fixes = select_fixes(issues, cfg)
        if not fixes:
            stop_reason = "stagnated"
            break

        candidate = ops.apply_fixes(ops.clone(best_snapshot), fixes)
        candidate_score, candidate_issues = ops.audit(candidate)

        within_shift_cap = candidate_score.max_shift_mm <= cfg.max_shift_mm
        improved = candidate_score.sort_key() < best_score.sort_key()

        if improved and within_shift_cap:
            attempts.append(
                FixAttempt(
                    iteration=iteration,
                    applied_fixes=fixes,
                    score_before=best_score,
                    score_after=candidate_score,
                    accepted=True,
                    reason="improved_within_limits",
                )
            )
            best_snapshot = candidate
            best_score = candidate_score
            issues = candidate_issues
            rejected_streak = 0

            if is_clean(best_score, cfg):
                stop_reason = "repaired"
                break
        else:
            reason = (
                "exceeded_max_shift_mm"
                if not within_shift_cap
                else "metric_regression_or_no_gain"
            )
            attempts.append(
                FixAttempt(
                    iteration=iteration,
                    applied_fixes=fixes,
                    score_before=best_score,
                    score_after=candidate_score,
                    accepted=False,
                    reason=f"rolled_back:{reason}",
                )
            )
            rejected_streak += 1
            if rejected_streak >= cfg.stagnation_limit:
                stop_reason = "stagnated"
                break

    if on_commit is not None:
        on_commit(best_snapshot, best_score)

    return RepairResult(
        status=stop_reason,
        best_snapshot=best_snapshot,
        best_score=best_score,
        attempts=attempts,
    )

import json
from dataclasses import asdict
from pathlib import Path


def write_repair_trace(out_path, variant, result):
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "variant": variant,
        "status": result.status,
        "best_score": asdict(result.best_score),
        "attempts": [
            {
                "iteration": a.iteration,
                "accepted": a.accepted,
                "reason": a.reason,
                "score_before": asdict(a.score_before),
                "score_after": asdict(a.score_after),
                "applied_fixes": a.applied_fixes,
            }
            for a in result.attempts
        ],
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


class DxfSnapshotOps:
    def __init__(self, variant, build_fn, audit_fn, apply_fn):
        self.variant = variant
        self._build_fn = build_fn
        self._audit_fn = audit_fn
        self._apply_fn = apply_fn

    def clone(self, snapshot):
        return json.loads(json.dumps(snapshot))

    def audit(self, snapshot):
        dxf_bytes = self._build_fn(snapshot)
        snapshot["_last_dxf_bytes"] = dxf_bytes
        return self._audit_fn(self.variant, snapshot, dxf_bytes)

    def apply_fixes(self, snapshot, fixes):
        updated = self._apply_fn(self.clone(snapshot), fixes)
        updated.pop("_last_dxf_bytes", None)
        return updated
