from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from cad_agent.agent import AgentConfig, CadAgent
from cad_agent.metrics_gate import MetricThreshold


class TestAgentBundle(unittest.TestCase):
    def test_end_to_end_pass_and_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            out.mkdir(parents=True, exist_ok=True)
            (out / "variants.dxf").write_text("0\nEOF\n", encoding="utf-8")
            (out / "variants.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (out / "elevations_V1.dxf").write_text("0\nEOF\n", encoding="utf-8")
            (out / "placement_report.json").write_text(
                json.dumps({"V1": {"shifts": [{"delta": 120.0}], "dropped": []}}),
                encoding="utf-8",
            )
            (out / "repair_trace_V1.json").write_text(
                json.dumps({"variant": "V1", "status": "stagnated", "best_score": {"dropped_count": 1}}),
                encoding="utf-8",
            )
            report_path = Path(tmp) / "ci_report.json"

            cfg = AgentConfig(
                repo=Path.cwd(),
                out_dir=out,
                report_out=report_path,
                python_exe=sys.executable,
                run_pipeline=False,
                run_tests=True,
                test_targets=["tests/test_metrics_gate.py"],
                threshold=MetricThreshold(max_dropped_per_variant=0, max_shift_mm=500.0),
            )
            report = CadAgent(cfg).run()
            self.assertTrue(report.ok)
            self.assertFalse(report.rolled_back)
            self.assertTrue(report_path.exists())

    def test_rollback_on_violation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            out.mkdir(parents=True, exist_ok=True)
            (out / "variants.dxf").write_text("0\nEOF\n", encoding="utf-8")
            (out / "variants.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (out / "elevations_V1.dxf").write_text("0\nEOF\n", encoding="utf-8")
            (out / "placement_report.json").write_text(
                json.dumps({"V1": {"shifts": [{"delta": 900.0}], "dropped": ["F_TUB"]}}),
                encoding="utf-8",
            )
            original = {"variant": "V1", "status": "clean", "best_score": {"dropped_count": 0}}
            (out / "repair_trace_V1.json").write_text(json.dumps(original), encoding="utf-8")

            cfg = AgentConfig(
                repo=Path.cwd(),
                out_dir=out,
                python_exe=sys.executable,
                run_pipeline=False,
                run_tests=False,
                rollback_on_failure=True,
                threshold=MetricThreshold(max_dropped_per_variant=0),
            )
            report = CadAgent(cfg).run()
            self.assertFalse(report.ok)
            self.assertTrue(report.rolled_back)
            restored = json.loads((out / "repair_trace_V1.json").read_text(encoding="utf-8"))
            self.assertEqual(restored, original)


if __name__ == "__main__":
    unittest.main()
