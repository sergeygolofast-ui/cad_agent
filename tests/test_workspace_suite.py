from __future__ import annotations

import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

from cad_agent.metrics_gate import MetricThreshold
from cad_agent.workspace_suite import (
    build_markdown_summary,
    collect_artifact_manifest,
    compute_baseline_diff,
    create_bundle,
    run_verify_all,
    snapshot_baseline,
    sync_repo_configs,
)


class TestWorkspaceSuite(unittest.TestCase):
    def test_baseline_diff_and_markdown_summary(self) -> None:
        base = {"V1": {"shifts": [{"delta": 100.0}], "dropped": []}}
        cur = {"V1": {"shifts": [{"delta": 350.0}, {"delta": 50.0}], "dropped": ["F_TUB"]}}
        diff = compute_baseline_diff(cur, base)
        self.assertTrue(diff.has_baseline)
        self.assertEqual(len(diff.regressions), 2)

        md = build_markdown_summary(
            ok=False,
            duration_sec=1.25,
            trace_summary={"V1": {"status": "stagnated", "dropped_count": 1}},
            metrics_summary={"V1": {"shifts_count": 2, "dropped_count": 1, "max_shift_mm": 350.0}},
            trace_issues=[],
            metric_violations=["V1: dropped_count=1 exceeds limit 0"],
            baseline_diff=diff,
        )
        self.assertIn("CAD Workspace Suite: FAIL", md)
        self.assertIn("Baseline Regressions:", md)

    def test_sync_repo_configs_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "Makefile").write_text("all:\n\t@echo ok\n", encoding="utf-8")
            wf_dir = repo / ".github/workflows"
            wf_dir.mkdir(parents=True, exist_ok=True)
            (wf_dir / "cad-agent.yml").write_text(
                "name: CI\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest --tests a.py b.py\n",
                encoding="utf-8",
            )

            first = sync_repo_configs(repo)
            second = sync_repo_configs(repo)
            self.assertTrue(first["changed"])
            self.assertFalse(second["changed"])
            self.assertIn("lint-ci", (repo / "Makefile").read_text(encoding="utf-8"))

    def test_manifest_baseline_snapshot_bundle_and_verify_all(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out = tmp_path / "out"
            out.mkdir(parents=True, exist_ok=True)
            (out / "variants.dxf").write_text("0\nEOF\n", encoding="utf-8")
            (out / "variants.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (out / "elevations_V1.dxf").write_text("0\nEOF\n", encoding="utf-8")
            (out / "placement_report.json").write_text(
                json.dumps({"V1": {"shifts": [{"delta": 100.0}], "dropped": []}}),
                encoding="utf-8",
            )
            (out / "repair_trace_V1.json").write_text(
                json.dumps({"variant": "V1", "status": "clean", "best_score": {"dropped_count": 0}}),
                encoding="utf-8",
            )

            manifest = collect_artifact_manifest(out)
            self.assertTrue(any(r.path == "placement_report.json" and r.exists and r.sha256 for r in manifest))

            base_file = tmp_path / "baseline.json"
            snap_info = snapshot_baseline(tmp_path, out, base_file)
            self.assertTrue(Path(snap_info["baseline_path"]).exists())

            report = run_verify_all(
                Path.cwd(),
                out,
                baseline_path=base_file,
                threshold=MetricThreshold(max_dropped_per_variant=0, max_shift_mm=500.0),
                skip_tests=True,
                strict_artifacts=True,
                python_exe=sys.executable,
            )
            self.assertTrue(report.ok, report.metric_violations or report.trace_issues)
            self.assertTrue((out / "workspace_manifest.json").exists())

            bundle = create_bundle(out, tmp_path / "bundle.tar.gz")
            with tarfile.open(bundle, "r:gz") as tar:
                names = tar.getnames()
            self.assertIn("placement_report.json", names)
            self.assertIn("workspace_manifest.json", names)


if __name__ == "__main__":
    unittest.main()
