import unittest

from cad_agent.dxf_solver import (
    DoorSwingZone,
    FixtureSpec,
    SolverConfig,
    WallBounds,
    select_best_variant,
    solve_wall_layout,
)


class TestDxfSolver(unittest.TestCase):
    def test_avoids_door_swing_and_clamps_to_wall(self):
        wall = WallBounds(wall_id="W1", u_min=0.0, u_max=2600.0, clearance_mm=50.0)
        fixtures = [
            FixtureSpec("F_SINK", width_mm=600.0, preferred_u=900.0, priority=3),
            FixtureSpec("F_WC", width_mm=450.0, preferred_u=1600.0, priority=2),
        ]
        door_zone = DoorSwingZone("D1", u_start=900.0, u_end=1500.0, buffer_mm=100.0)
        cfg = SolverConfig(
            max_shift_mm=900.0,
            step_mm=50.0,
            door_zones=[door_zone],
        )
        res = solve_wall_layout("V1", wall, fixtures, cfg)
        self.assertEqual(res.dropped, [])
        self.assertEqual(res.collisions, [])
        sink_u = res.placed["F_SINK"]
        sink_end = sink_u + 600.0
        zone_start = door_zone.u_start - door_zone.buffer_mm
        zone_end = door_zone.u_end + door_zone.buffer_mm
        self.assertTrue(sink_end <= zone_start or sink_u >= zone_end)
        self.assertGreaterEqual(sink_u, 50.0)
        self.assertLessEqual(sink_end, 2550.0)

    def test_drops_when_wall_too_tight(self):
        wall = WallBounds(wall_id="W1", u_min=0.0, u_max=900.0, clearance_mm=50.0)
        fixtures = [
            FixtureSpec("F_TUB", width_mm=700.0, preferred_u=100.0, priority=2),
            FixtureSpec("F_SINK", width_mm=600.0, preferred_u=200.0, priority=1),
        ]
        res = solve_wall_layout("V1", wall, fixtures, SolverConfig(max_shift_mm=500.0))
        self.assertIn("F_SINK", res.dropped)

    def test_select_best_variant_prefers_fewer_dropped_and_lower_shift(self):
        wall = WallBounds(wall_id="W1", u_min=0.0, u_max=2000.0, clearance_mm=50.0)
        fixtures = [
            FixtureSpec("F_TUB", width_mm=700.0, preferred_u=100.0, priority=3),
            FixtureSpec("F_WC", width_mm=450.0, preferred_u=850.0, priority=2),
            FixtureSpec("F_SINK", width_mm=600.0, preferred_u=1350.0, priority=1),
        ]
        v1 = solve_wall_layout(
            "V1",
            wall,
            fixtures,
            SolverConfig(
                max_shift_mm=400.0,
                door_zones=[DoorSwingZone("D1", u_start=600.0, u_end=1500.0, buffer_mm=150.0)],
            ),
        )
        v2 = solve_wall_layout(
            "V2",
            wall,
            fixtures,
            SolverConfig(
                max_shift_mm=900.0,
                door_zones=[DoorSwingZone("D1", u_start=1750.0, u_end=1900.0, buffer_mm=50.0)],
            ),
        )
        self.assertGreater(len(v1.dropped), len(v2.dropped))
        best = select_best_variant([v1, v2])
        self.assertEqual(best.variant, "V2")


if __name__ == "__main__":
    unittest.main()


    def test_run_solved_pipeline_end_to_end(self):
        import json
        import tempfile
        from pathlib import Path

        import pipeline
        from cad_agent.dxf_repair import AuditScore

        wall = WallBounds(wall_id="W1", u_min=0.0, u_max=2600.0, clearance_mm=50.0)
        fixtures = [
            FixtureSpec("F_TUB", width_mm=700.0, preferred_u=100.0, priority=3),
            FixtureSpec("F_WC", width_mm=450.0, preferred_u=900.0, priority=2),
            FixtureSpec("F_SINK", width_mm=600.0, preferred_u=1500.0, priority=1),
        ]
        zones_v1 = [DoorSwingZone("D1", u_start=800.0, u_end=1500.0, buffer_mm=150.0)]
        zones_v2 = [DoorSwingZone("D1", u_start=1800.0, u_end=2200.0, buffer_mm=50.0)]

        def build_fn(snap):
            return f"DXF:{snap['variant']}".encode("utf-8")

        def audit_fn(variant, snap, _dxf_bytes):
            return AuditScore(0, len(snap["dropped"]), len(snap["collisions"]), 100.0, 0), []

        def apply_fn(snap, _fixes):
            return snap

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            variants, best, repair_res = pipeline.run_solved_pipeline(
                wall, fixtures, zones_v1, out_dir, build_fn, audit_fn, apply_fn, door_zones_v2=zones_v2
            )
            self.assertEqual(set(variants.keys()), {"V1", "V2"})
            self.assertIn(best.variant, {"V1", "V2"})
            self.assertEqual(set(repair_res.keys()), {"V1", "V2"})
            self.assertTrue((out_dir / "repair_trace_V1.json").exists())
            self.assertTrue((out_dir / "repair_trace_V2.json").exists())
            data_v1 = json.loads((out_dir / "repair_trace_V1.json").read_text(encoding="utf-8"))
            self.assertEqual(data_v1["variant"], "V1")
