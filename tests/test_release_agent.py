from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from cad_agent.release_agent import ReleaseConfig, lint_workflow_and_targets, run_release_agent


class TestReleaseAgent(unittest.TestCase):
    def test_lint_detects_set_equality_on_repo(self) -> None:
        res = lint_workflow_and_targets(Path.cwd())
        self.assertTrue(res.ok, res.drift_warnings)
        self.assertEqual(res.missing_tests, [])
        self.assertEqual(set(res.workflow_tests), set(res.agent_tests))

    def test_release_agent_writes_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out = tmp_path / "out"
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

            report_path = tmp_path / "release_report.json"
            cfg = ReleaseConfig(
                repo=Path.cwd(),
                out_dir=out,
                report_out=report_path,
                python_exe=sys.executable,
                run_pipeline=False,
            )
            # Override targets via direct lint check + report path assertion
            report = run_release_agent(cfg)
            self.assertTrue(report_path.exists())
            self.assertIn("lint", json.loads(report_path.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
