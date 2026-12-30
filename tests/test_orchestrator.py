from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from cad_agent.orchestrator import run_orchestrated_cycle


class TestOrchestrator(unittest.TestCase):
    def test_skip_pipeline_syncs_and_passes_strict_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "variants.dxf").write_text("0\nEOF\n", encoding="utf-8")
            (out / "variants.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (out / "elevations_V1.dxf").write_text("0\nEOF\n", encoding="utf-8")
            (out / "placement_report.json").write_text(
                json.dumps({"V1": {"dropped": []}, "V2": {"dropped": ["F_TUB"]}}),
                encoding="utf-8",
            )
            (out / "repair_trace_V1.json").write_text(
                json.dumps({"variant": "V1", "status": "stagnated", "best_score": {"dropped_count": 1}}),
                encoding="utf-8",
            )
            (out / "repair_trace_V2.json").write_text(
                json.dumps({"variant": "V2", "status": "clean", "best_score": {"dropped_count": 0}}),
                encoding="utf-8",
            )

            res = run_orchestrated_cycle(Path.cwd(), out, strict=True, skip_pipeline=True)
            self.assertTrue(res.ok)
            self.assertFalse(res.rolled_back)
            self.assertEqual(res.summary["V1"], {"status": "clean", "dropped_count": 0})
            self.assertEqual(res.summary["V2"], {"status": "stagnated", "dropped_count": 1})

    def test_rollback_when_strict_artifact_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "placement_report.json").write_text(
                json.dumps({"V1": {"dropped": []}}),
                encoding="utf-8",
            )
            original_trace = {"variant": "V1", "status": "stagnated", "best_score": {"dropped_count": 1}}
            (out / "repair_trace_V1.json").write_text(json.dumps(original_trace), encoding="utf-8")

            res = run_orchestrated_cycle(Path.cwd(), out, strict=True, rollback_on_failure=True, skip_pipeline=True)
            self.assertFalse(res.ok)
            self.assertTrue(res.rolled_back)
            restored = json.loads((out / "repair_trace_V1.json").read_text(encoding="utf-8"))
            self.assertEqual(restored, original_trace)


if __name__ == "__main__":
    unittest.main()
