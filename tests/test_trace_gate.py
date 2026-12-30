from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from cad_agent.trace_gate import audit_out_dir, sync_out_dir


class TestTraceGateModule(unittest.TestCase):
    def test_sync_and_audit_detects_and_fixes_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "variants.dxf").write_text("0\nEOF\n", encoding="utf-8")
            (out / "variants.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (out / "elevations_V1.dxf").write_text("0\nEOF\n", encoding="utf-8")
            (out / "elevations_V2.dxf").write_text("0\nEOF\n", encoding="utf-8")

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

            issues_before, missing = audit_out_dir(out)
            self.assertEqual(missing, [])
            self.assertEqual(len(issues_before), 4)

            summary = sync_out_dir(out)
            self.assertEqual(summary["V1"], {"status": "clean", "dropped_count": 0})
            self.assertEqual(summary["V2"], {"status": "stagnated", "dropped_count": 1})

            issues_after, missing_after = audit_out_dir(out)
            self.assertEqual(missing_after, [])
            self.assertEqual(issues_after, [])


if __name__ == "__main__":
    unittest.main()
