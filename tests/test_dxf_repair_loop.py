import copy
import unittest
from dataclasses import dataclass

from cad_agent.dxf_repair import (
    AuditScore,
    RepairLoopConfig,
    run_repair_loop,
)


@dataclass
class FakeSnapshot:
    label: str
    step: int = 0


class FakeOps:
    def __init__(self, scripted_audits):
        self._audits = list(scripted_audits)
        self.calls = 0

    def clone(self, snapshot: FakeSnapshot) -> FakeSnapshot:
        return copy.deepcopy(snapshot)

    def audit(self, snapshot: FakeSnapshot):
        idx = min(self.calls, len(self._audits) - 1)
        self.calls += 1
        return self._audits[idx]

    def apply_fixes(self, snapshot: FakeSnapshot, fixes):
        nxt = copy.deepcopy(snapshot)
        nxt.step += 1
        nxt.label = f"{snapshot.label}->fix{nxt.step}"
        return nxt


class TestDxfRepairLoop(unittest.TestCase):
    def test_rollback_on_metric_regression(self):
        baseline_score = AuditScore(
            errors=1, dropped_count=0, collisions=1, max_shift_mm=100.0, warnings=0
        )
        regressed_score = AuditScore(
            errors=2, dropped_count=1, collisions=2, max_shift_mm=400.0, warnings=1
        )
        issues = [
            {
                "id": "ERR-1",
                "code": "DOOR_SWING_COLLISION",
                "auto_fixable": True,
                "suggested_fix": {"action": "flip_door_swing"},
            }
        ]
        ops = FakeOps(
            scripted_audits=[
                (baseline_score, issues),
                (regressed_score, issues),
            ]
        )
        cfg = RepairLoopConfig(max_iterations=3, max_shift_mm=900.0, stagnation_limit=1)
        result = run_repair_loop(FakeSnapshot(label="V1_base"), ops, cfg)

        self.assertEqual(result.status, "stagnated")
        self.assertEqual(result.best_score, baseline_score)
        self.assertEqual(result.best_snapshot.label, "V1_base")
        self.assertEqual(len(result.attempts), 1)
        self.assertFalse(result.attempts[0].accepted)
        self.assertEqual(result.attempts[0].reason, "rolled_back:metric_regression_or_no_gain")

    def test_rollback_when_exceeding_max_shift_cap(self):
        baseline_score = AuditScore(
            errors=1, dropped_count=0, collisions=1, max_shift_mm=100.0, warnings=0
        )
        overshifted_score = AuditScore(
            errors=0, dropped_count=0, collisions=0, max_shift_mm=1450.0, warnings=0
        )
        issues = [
            {
                "id": "ERR-1",
                "code": "FIXTURE_OUT_OF_BOUNDS",
                "auto_fixable": True,
                "suggested_fix": {"action": "clamp_to_wall_u"},
            }
        ]
        ops = FakeOps(
            scripted_audits=[
                (baseline_score, issues),
                (overshifted_score, []),
            ]
        )
        cfg = RepairLoopConfig(max_iterations=2, max_shift_mm=500.0, stagnation_limit=2)
        result = run_repair_loop(FakeSnapshot("V2_base"), ops, cfg)

        self.assertEqual(result.best_score, baseline_score)
        self.assertEqual(result.best_snapshot.label, "V2_base")
        self.assertFalse(result.attempts[0].accepted)
        self.assertEqual(result.attempts[0].reason, "rolled_back:exceeded_max_shift_mm")

    def test_respects_max_iterations_without_looping(self):
        issues = [
            {
                "id": "ERR-1",
                "code": "POLYLINE_OPEN_GAP",
                "auto_fixable": True,
                "suggested_fix": {"action": "close_gap"},
            }
        ]
        scores_and_issues = [
            (AuditScore(3, 0, 2, 100.0, 0), issues),
            (AuditScore(2, 0, 1, 150.0, 0), issues),
            (AuditScore(1, 0, 1, 200.0, 0), issues),
            (AuditScore(1, 0, 1, 200.0, 0), issues),
        ]
        ops = FakeOps(scripted_audits=scores_and_issues)
        cfg = RepairLoopConfig(max_iterations=2, max_shift_mm=900.0, stagnation_limit=2)
        result = run_repair_loop(FakeSnapshot("V1_init"), ops, cfg)

        self.assertEqual(result.status, "max_iterations")
        self.assertEqual(len(result.attempts), 2)
        self.assertTrue(all(a.accepted for a in result.attempts))
        self.assertEqual(result.best_score.errors, 1)


if __name__ == "__main__":
    unittest.main()


class TestRepairTraceWriter(unittest.TestCase):
    def test_write_repair_trace_persists_attempts(self):
        import json
        import tempfile
        from pathlib import Path

        from cad_agent.dxf_repair import FixAttempt, RepairResult, write_repair_trace

        result = RepairResult(
            status="repaired",
            best_snapshot={"label": "V1_fixed"},
            best_score=AuditScore(0, 0, 0, 120.0, 0),
            attempts=[
                FixAttempt(
                    iteration=1,
                    applied_fixes=[{"issue_id": "ERR-1", "action": "flip_door_swing"}],
                    score_before=AuditScore(1, 0, 1, 0.0, 0),
                    score_after=AuditScore(0, 0, 0, 120.0, 0),
                    accepted=True,
                    reason="improved_within_limits",
                )
            ],
        )

        with tempfile.TemporaryDirectory() as tmp:
            trace_path = Path(tmp) / "nested" / "repair_trace.json"
            written = write_repair_trace(trace_path, "V1", result)
            self.assertEqual(written, trace_path)
            self.assertTrue(trace_path.exists())

            data = json.loads(trace_path.read_text(encoding="utf-8"))
            self.assertEqual(data["variant"], "V1")
            self.assertEqual(data["status"], "repaired")
            self.assertEqual(data["best_score"]["max_shift_mm"], 120.0)
            self.assertEqual(len(data["attempts"]), 1)
            self.assertTrue(data["attempts"][0]["accepted"])


class TestPipelineRepairVariants(unittest.TestCase):
    def test_repair_variants_writes_separate_traces(self):
        import json
        import tempfile
        from pathlib import Path

        import pipeline

        states = {
            "V1": {"label": "V1_init"},
            "V2": {"label": "V2_init"},
        }

        def build_fn(snap):
            return f"DXF:{snap['label']}".encode("utf-8")

        def audit_fn(variant, snap, _dxf_bytes):
            score = AuditScore(0, 0, 0, 100.0 if variant == "V1" else 250.0, 0)
            return score, []

        def apply_fn(snap, _fixes):
            return snap

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            results = pipeline.repair_variants(states, out_dir, build_fn, audit_fn, apply_fn)

            trace_v1 = out_dir / "repair_trace_V1.json"
            trace_v2 = out_dir / "repair_trace_V2.json"
            self.assertTrue(trace_v1.exists())
            self.assertTrue(trace_v2.exists())

            data_v1 = json.loads(trace_v1.read_text(encoding="utf-8"))
            data_v2 = json.loads(trace_v2.read_text(encoding="utf-8"))
            self.assertEqual(data_v1["variant"], "V1")
            self.assertEqual(data_v2["variant"], "V2")
            self.assertEqual(data_v1["best_score"]["max_shift_mm"], 100.0)
            self.assertEqual(data_v2["best_score"]["max_shift_mm"], 250.0)
            self.assertTrue((out_dir / "variant_V1.dxf").exists())
            self.assertTrue((out_dir / "variant_V2.dxf").exists())
            self.assertEqual(set(results.keys()), {"V1", "V2"})


class TestDefaultRepairTracesHook(unittest.TestCase):
    def test_write_default_repair_traces_statuses(self):
        import json
        import tempfile
        from pathlib import Path
        import pipeline

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            report = {
                "V1": {"shifts": [{"fixture_id": "F_SINK", "delta": 900.0}], "dropped": ["F_TUB"]},
                "V2": {"shifts": [{"fixture_id": "F_SINK", "delta": 900.0}], "dropped": []},
            }
            res = pipeline._write_default_repair_traces(out, report)
            self.assertEqual(set(res.keys()), {"V1", "V2"})
            v1 = json.loads((out / "repair_trace_V1.json").read_text(encoding="utf-8"))
            v2 = json.loads((out / "repair_trace_V2.json").read_text(encoding="utf-8"))
            self.assertEqual(v1["status"], "stagnated")
            self.assertEqual(v2["status"], "clean")

    def test_write_default_repair_traces_syncs_dropped_count(self):
        import json
        import tempfile
        from pathlib import Path
        import pipeline

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            report = {
                "V1": {"shifts": [], "dropped": []},
                "V2": {"shifts": [], "dropped": ["F_TUB", "F_SINK"]},
            }
            pipeline._write_default_repair_traces(out, report)
            v1 = json.loads((out / "repair_trace_V1.json").read_text(encoding="utf-8"))
            v2 = json.loads((out / "repair_trace_V2.json").read_text(encoding="utf-8"))
            self.assertEqual(v1["status"], "clean")
            self.assertEqual(v1["best_score"]["dropped_count"], 0)
            self.assertEqual(v2["status"], "stagnated")
            self.assertEqual(v2["best_score"]["dropped_count"], 2)
