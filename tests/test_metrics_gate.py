from __future__ import annotations

import unittest

from cad_agent.metrics_gate import MetricThreshold, evaluate_metrics, summarize_report


class TestMetricsGate(unittest.TestCase):
    def test_summary_and_thresholds(self) -> None:
        report = {
            "V1": {
                "shifts": [{"fixture_id": "F_SINK", "delta": 250.0}],
                "dropped": [],
            },
            "V2": {
                "shifts": [{"fixture_id": "F_WC", "delta": -1200.0}],
                "dropped": ["F_TUB"],
            },
        }
        summary = summarize_report(report)
        self.assertEqual(summary["V1"], {"shifts_count": 1, "dropped_count": 0, "max_shift_mm": 250.0})
        self.assertEqual(summary["V2"], {"shifts_count": 1, "dropped_count": 1, "max_shift_mm": 1200.0})

        _, strict_violations = evaluate_metrics(
            report,
            MetricThreshold(max_dropped_per_variant=0, max_shift_mm=500.0),
        )
        self.assertEqual(len(strict_violations), 2)

    def test_baseline_deltas(self) -> None:
        baseline = {"V1": {"shifts": [], "dropped": []}}
        current = {"V1": {"shifts": [{"delta": 100.0}, {"delta": 200.0}], "dropped": ["F_TUB"]}}

        _, violations = evaluate_metrics(
            current,
            MetricThreshold(max_dropped_delta=0, max_shifts_delta=1),
            baseline_report=baseline,
        )
        self.assertEqual(len(violations), 2)


if __name__ == "__main__":
    unittest.main()
