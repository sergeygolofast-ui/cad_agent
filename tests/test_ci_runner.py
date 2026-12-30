from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from cad_agent.ci_runner import run_ci_suite
from cad_agent.metrics_gate import MetricThreshold


class TestCiRunner(unittest.TestCase):
    def test_ci_runner_passes_and_writes_json_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            out.mkdir(parents=True, exist_ok=True)
            (out / "variants.dxf").write_text("0\nEOF\n", encoding="utf-8")
            (out / "variants.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (out / "elevations_V1.dxf").write_text("0\nEOF\n", encoding="utf-8")
            (out / "placement_report.json").write_text(
                json.dumps({"V1": {"shifts": [], "dropped": []}}),
                encoding="utf-8",
            )
            (out / "repair_trace_V1.json").write_text(
                json.dumps({"variant": "V1", "status": "stagnated", "best_score": {"dropped_count": 1}}),
                encoding="utf-8",
            )
            report_path = Path(tmp) / "ci_report.json"

            report = run_ci_suite(
                Path.cwd(),
                out,
                python_exe=sys.executable,
                sync=True,
                strict=True,
                threshold=MetricThreshold(max_dropped_per_variant=0),
                test_targets=["tests/test_metrics_gate.py"],
                report_out=report_path,
            )

            self.assertTrue(report.ok)
            self.assertTrue(report_path.exists())
            payload = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual([s["name"] for s in payload["steps"]], ["trace_gate", "metrics_gate", "unittest"])
            self.assertTrue(all(s["ok"] for s in payload["steps"]))

    def test_ci_runner_fails_on_metrics_threshold(self) -> None:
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
            (out / "repair_trace_V1.json").write_text(
                json.dumps({"variant": "V1", "status": "stagnated", "best_score": {"dropped_count": 1}}),
                encoding="utf-8",
            )
            report_path = Path(tmp) / "ci_report.json"

            report = run_ci_suite(
                Path.cwd(),
                out,
                python_exe=sys.executable,
                sync=True,
                strict=True,
                threshold=MetricThreshold(max_dropped_per_variant=0),
                test_targets=["tests/test_metrics_gate.py"],
                report_out=report_path,
            )

            self.assertFalse(report.ok)
            by_name = {s.name: s for s in report.steps}
            self.assertTrue(by_name["trace_gate"].ok)
            self.assertFalse(by_name["metrics_gate"].ok)


if __name__ == "__main__":
    unittest.main()
