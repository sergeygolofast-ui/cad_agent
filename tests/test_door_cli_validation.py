import math
import shutil
import tempfile
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

import pipeline


class TestPipelineDoorCliValidation(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._backup_dir = Path(self._tmpdir.name)
        self._artifacts = [
            Path("out/placement_report.json"),
            Path("out/variants.dxf"),
            Path("out/elevations_V1.dxf"),
            Path("out/variants.png"),
        ]
        self._backups = {}
        for art in self._artifacts:
            if art.exists():
                dst = self._backup_dir / art.name
                shutil.copy2(art, dst)
                self._backups[art] = dst

    def tearDown(self):
        for art in self._artifacts:
            dst = self._backups.get(art)
            if dst is not None and dst.exists():
                art.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dst, art)
            elif art.exists():
                art.unlink()
        self._tmpdir.cleanup()

    def _run_main(self, extra_args):
        report_path = Path("out/placement_report.json")
        had_report = report_path.exists()
        backup_bytes = report_path.read_bytes() if had_report else None
        argv = ["pipeline.py", *extra_args]
        try:
            with patch.object(sys, "argv", argv), \
                 patch.object(pipeline, "_audit_dxf_files", return_value=[]):
                pipeline.main()
        finally:
            if had_report and backup_bytes is not None:
                report_path.parent.mkdir(parents=True, exist_ok=True)
                report_path.write_bytes(backup_bytes)
            elif report_path.exists():
                report_path.unlink()

    def test_valid_door_args(self):
        cases = [
            ["--door-wall", "W1", "--door-swing", "in_left", "--door-width", "900", "--door-u", "500"],
            ["--door-wall", "W1", "--door-swing", "out_right", "--door-width", "800", "--door-u", "1800"],
            ["--door-wall", "W2", "--door-swing", "in_right", "--door-width", "700", "--door-u", "1500"],
        ]
        for args in cases:
            with self.subTest(args=args):
                try:
                    self._run_main(args)
                except SystemExit as exc:
                    self.assertIn(exc.code, (0, None))

        extra_valid = [
            ["--door-wall", "W1", "--door-swing", "out_left", "--door-width", "800", "--door-u", "0"],
            ["--door-wall", "W1", "--door-swing", "in_left", "--door-width", "900", "--door-u", "1700"],
        ]
        for args in extra_valid:
            with self.subTest(args=args):
                try:
                    self._run_main(args)
                except SystemExit as exc:
                    self.assertIn(exc.code, (0, None))

    def test_invalid_door_args_raise_value_error(self):
        cases = [
            ["--door-wall", "W9", "--door-swing", "in_left", "--door-width", "900", "--door-u", "500"],
            ["--door-wall", "W1", "--door-swing", "invalid", "--door-width", "900", "--door-u", "500"],
            ["--door-wall", "W1", "--door-swing", "in_left", "--door-width", "0", "--door-u", "500"],
            ["--door-wall", "W1", "--door-swing", "in_left", "--door-width=-800", "--door-u", "500"],
            ["--door-wall", "W1", "--door-swing", "in_left", "--door-width", "900", "--door-u=-10"],
            ["--door-wall", "W1", "--door-swing", "in_left", "--door-width", str(math.nan), "--door-u", "500"],
            ["--door-wall", "W1", "--door-swing", "in_left", "--door-width", "inf", "--door-u", "500"],
            ["--door-wall", "W1", "--door-swing", "in_left", "--door-width=-inf", "--door-u", "500"],
            ["--door-wall", "W1", "--door-swing", "in_left", "--door-width", "900", "--door-u", "inf"],
            ["--door-wall", "W1", "--door-swing", "in_left", "--door-width", "900", "--door-u=-inf"],
            ["--door-wall", "W1", "--door-swing", "in_left", "--door-width", "900", "--door-u", "1801"],
            ["--door-wall", "W2", "--door-swing", "in_left", "--door-width", "800", "--door-u", "1500"],
        ]
        for args in cases:
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    self._run_main(args)

    def test_use_solver_flag_accepted(self):
        import argparse
        import unittest.mock as mock
        import pipeline

        captured = {}
        orig_parse_args = argparse.ArgumentParser.parse_args

        def fake_parse_args(parser_self, args=None, namespace=None):
            parsed = orig_parse_args(parser_self, args, namespace)
            captured["use_solver"] = getattr(parsed, "use_solver", False)
            raise SystemExit(0)

        with mock.patch("sys.argv", ["pipeline.py", "--use-solver"]), \
             mock.patch.object(argparse.ArgumentParser, "parse_args", fake_parse_args):
            with self.assertRaises(SystemExit):
                pipeline.main()
        self.assertTrue(captured.get("use_solver"))

if __name__ == "__main__":
    unittest.main()


    def test_invalid_door_swing_and_bounds_raise_value_error(self):
        cases = [
            ["--door-wall", "W1", "--door-swing", "in_left", "--door-width", "900", "--door-u", "1800"],
            ["--door-wall", "W1", "--door-swing", "", "--door-width", "900", "--door-u", "500"],
            ["--door-wall", "W1", "--door-swing", "IN_LEFT", "--door-width", "900", "--door-u", "500"],
            ["--door-wall", "W1", "--door-swing", "up", "--door-width", "900", "--door-u", "500"],
            ["--door-wall", "W1", "--door-swing", "in_left", "--door-width", "900", "--door-u", "-0.01"],
            ["--door-wall", "W1", "--door-swing", "in_left", "--door-width", "900", "--door-u", "1800.01"],
            ["--door-wall", "W2", "--door-swing", "in_right", "--door-width", "800", "--door-u", "1501"],
        ]
        for args in cases:
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    self._run_main(args)
