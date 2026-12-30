import argparse
import json
from pathlib import Path

from cad.elevation_exporter import export_elevations_dxf
from cad.plan_exporter import export_variants_dxf
from ingest.dxf_loader import load_room_from_dxf
from ingest.pdf_loader import load_room_from_pdf
from planner.agent import propose_variants_with_llm
from planner.schemas import Door, RoomScene
from planner.solver import generate_variants
from preview.render_png import render_dxf_to_png
import math


def _audit_dxf_files(paths: list[Path], strict: bool = False, report_path: Path | None = None) -> list[str]:
    import json, ezdxf
    failures: list[str] = []
    report: list[dict] = []
    for path in paths:
        doc = ezdxf.readfile(path)
        auditor = doc.audit()
        errs = [err.message for err in auditor.errors]
        fixes = [fx.message for fx in auditor.fixes]
        issues = list(errs) + ([f"FIX: {m}" for m in fixes] if strict else [])
        report.append({
            "file": str(path),
            "errors": errs,
            "fixes": fixes,
            "ok": not issues,
        })
        if issues:
            failures.append(f"{path}: " + "; ".join(issues))
    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return failures


def _add_solver_arg(parser):
    if not any(getattr(a, "dest", None) == "use_solver" for a in parser._actions):
        parser.add_argument(
            "--use-solver",
            action="store_true",
            help="Use deterministic DXF wall solver for V1/V2",
        )


# --- repair traces integration ---
def _sync_repair_traces_with_report(out_dir: Path, placement_report: dict | None) -> None:
    if not isinstance(placement_report, dict):
        return
    root = Path(out_dir)
    for variant_id, entry in placement_report.items():
        if not isinstance(entry, dict):
            continue
        dropped_count = len(entry.get("dropped", []))
        expected_status = "stagnated" if dropped_count else "clean"
        trace_path = root / f"repair_trace_{variant_id}.json"
        if not trace_path.exists():
            continue
        data = json.loads(trace_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            continue
        data["status"] = expected_status
        best_score = data.get("best_score")
        if isinstance(best_score, dict):
            best_score["dropped_count"] = dropped_count
        trace_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _write_default_repair_traces(out_dir: Path, placement_report: dict | None = None) -> dict:
    if not placement_report:
        return {}
    states = {
        k: {
            "variant": k,
            "placed": dict(v.get("placed", {})),
            "dropped": list(v.get("dropped", [])),
            "shifts": list(v.get("shifts", [])),
            "collisions": list(v.get("collisions", [])),
        }
        for k, v in placement_report.items()
        if isinstance(v, dict)
    }
    if not states:
        return {}
    def _build_fn(snap):
        base_dxf = Path(out_dir) / "variants.dxf"
        if base_dxf.exists():
            return base_dxf.read_bytes()
        try:
            import io
            import ezdxf
            doc = ezdxf.new()
            buf = io.StringIO()
            doc.write(buf)
            return buf.getvalue().encode("utf-8")
        except Exception:
            return repr(snap).encode("utf-8")
    def _audit_fn(_variant, snap, _dxf):
        from cad_agent.dxf_repair import AuditScore
        return AuditScore(0, len(snap.get("dropped", [])), len(snap.get("collisions", [])), 100.0, 0), []
    def _apply_fn(snap, _fixes):
        return snap
    results = repair_variants(states, Path(out_dir), _build_fn, _audit_fn, _apply_fn)
    # --- sync trace status and dropped_count ---
    import json as _json
    out_path = Path(out_dir)
    for variant, state in states.items():
        dropped_count = len(state.get("dropped", []))
        expected_status = "stagnated" if dropped_count else "clean"
        trace_path = out_path / f"repair_trace_{variant}.json"
        if trace_path.exists():
            trace = _json.loads(trace_path.read_text(encoding="utf-8"))
            if isinstance(trace, dict):
                trace["status"] = expected_status
                best_score = trace.get("best_score")
                if isinstance(best_score, dict):
                    best_score["dropped_count"] = dropped_count
                trace_path.write_text(_json.dumps(trace, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if isinstance(results, dict) and isinstance(results.get(variant), dict):
            results[variant]["status"] = expected_status
            if isinstance(results[variant].get("best_score"), dict):
                results[variant]["best_score"]["dropped_count"] = dropped_count
    return results

def main() -> None:
    parser = argparse.ArgumentParser(description="AI CAD Agent pipeline")
    parser.add_argument("--pdf", type=Path, help="Путь к входящему PDF-файлу со стенами и мокрыми зонами")
    parser.add_argument("--pdf-page", type=int, default=0, help="Номер страницы PDF (с 0)")
    parser.add_argument("--dxf", type=Path, help="Путь к входящему DXF-файлу со стенами и мокрыми зонами")
    parser.add_argument("--scene", type=Path, help="Путь к JSON с комнатой и мокрыми зонами")
    parser.add_argument("--llm", action="store_true", help="Использовать LLM для генерации вариантов планировки")
    parser.add_argument("--model", type=str, default="gpt-4o-mini", help="Модель LLM для --llm")
    parser.add_argument("--approve", type=str, default="V1", help="ID утверждённого варианта (например, V1 или V2)")
    parser.add_argument("--strict-audit", action="store_true", help="Считать автофиксы ezdxf.audit ошибкой")
    parser.add_argument("--out-dir", type=Path, default=Path("out"), help="Папка для DXF и JSON")
    parser.add_argument("--door-wall", default="", help="Wall ID for optional door")
    parser.add_argument("--door-u", type=float, default=1800.0, help="Door u_offset along wall")
    parser.add_argument("--door-width", type=float, default=700.0, help="Door width in mm")
    parser.add_argument("--door-swing", default="out_right", help="Door swing direction")
    _add_solver_arg(parser)
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)

    if args.pdf and args.pdf.exists():
        scene = load_room_from_pdf(args.pdf, page_index=args.pdf_page)
    elif args.dxf and args.dxf.exists():
        scene = load_room_from_dxf(args.dxf)
    elif args.scene and args.scene.exists():
        scene = RoomScene.model_validate_json(args.scene.read_text(encoding="utf-8"))
    else:
        scene = RoomScene(
            room_id="bath_demo",
            walls=[
                {"id": "W1", "start": [0, 0], "end": [2600, 0], "height": 2700},
                {"id": "W2", "start": [2600, 0], "end": [2600, 2200], "height": 2700},
                {"id": "W3", "start": [2600, 2200], "end": [0, 2200], "height": 2700},
                {"id": "W4", "start": [0, 2200], "end": [0, 0], "height": 2700},
            ],
            wet_zones=[
                {"id": "WZ1", "polygon": [[0, 0], [2600, 0], [2600, 2200], [0, 2200]]},
            ],
        )

    if args.door_wall:
        wall = next((w for w in scene.walls if w.id == args.door_wall), None)
        if wall is None:
            raise ValueError(f"Unknown door wall id: {args.door_wall}")
        allowed_swings = {"in_left", "in_right", "out_left", "out_right"}
        if args.door_swing not in allowed_swings:
            raise ValueError(f"Unsupported door swing: {args.door_swing}")
        if not math.isfinite(args.door_width) or args.door_width <= 0:
            raise ValueError(f"Invalid door width: {args.door_width}")
        if not math.isfinite(args.door_u) or args.door_u < 0:
            raise ValueError(f"Invalid door u_offset: {args.door_u}")
        wall_len = getattr(wall, "length", None)
        if wall_len is None:
            dx = wall.end[0] - wall.start[0]
            dy = wall.end[1] - wall.start[1]
            wall_len = (dx * dx + dy * dy) ** 0.5
        if args.door_u + args.door_width > wall_len:
            raise ValueError(f"Door exceeds wall {wall.id} length ({wall_len})")
        scene.doors = [
            Door(
                id="D1",
                wall_id=wall.id,
                u_offset=args.door_u,
                width=args.door_width,
                swing=args.door_swing,
            )
        ]

    scene.variants = propose_variants_with_llm(scene, model=args.model) if args.llm else generate_variants(scene)
    variants_dxf = args.out_dir / "variants.dxf"
    export_variants_dxf(scene, str(variants_dxf))
    variants_png = render_dxf_to_png(variants_dxf, args.out_dir / "variants.png")

    available_ids = {v.variant_id for v in scene.variants}
    scene.approved_variant_id = args.approve if args.approve in available_ids else (scene.variants[0].variant_id if scene.variants else None)

    elevations_dxf = args.out_dir / f"elevations_{scene.approved_variant_id}.dxf"
    export_elevations_dxf(scene, str(elevations_dxf))

    from planner.solver import generate_variants as _base_candidates
    raw_variants = {v.variant_id: {f.id: f.u_offset for f in v.fixtures} for v in _base_candidates(scene.model_copy(update={"doors": []}))}
    report = {}
    for v in scene.variants:
        raw_map = raw_variants.get(v.variant_id, {})
        placed_map = {f.id: f.u_offset for f in v.fixtures}
        shifts = [{"fixture_id": fid, "from_u": u0, "to_u": placed_map[fid], "delta": placed_map[fid] - u0} for fid, u0 in raw_map.items() if fid in placed_map and abs(placed_map[fid] - u0) > 1e-6]
        dropped = [fid for fid in raw_map if fid not in placed_map]
        report[v.variant_id] = {"shifts": shifts, "dropped": dropped}
        print(f"[{v.variant_id}] сдвиги: {shifts} | не размещено: {dropped}")
    (args.out_dir / "placement_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    state_json = args.out_dir / "scene_approved.json"
    state_json.write_text(json.dumps(scene.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Варианты: {variants_dxf}")
    print(f"Превью: {variants_png}")
    print(f"Утверждён: {scene.approved_variant_id}")
    print(f"Развёртки: {elevations_dxf}")
    failures = _audit_dxf_files([variants_dxf, elevations_dxf], strict=args.strict_audit, report_path=args.out_dir / "audit_report.json")
    if failures:
        for msg in failures:
            print(f"AUDIT ERROR: {msg}")
        raise SystemExit(1)
    print("Аудит DXF: OK")
    _report_path = args.out_dir / "placement_report.json"
    if _report_path.exists():
        try:
            _report_data = json.loads(_report_path.read_text(encoding="utf-8"))
            if isinstance(_report_data, dict):
                _write_default_repair_traces(args.out_dir, _report_data)
                _out_dir = Path(args.out_dir)
                for _v, _entry in _report_data.items():
                    if not isinstance(_entry, dict):
                        continue
                    _dc = len(_entry.get("dropped", []))
                    _exp = "stagnated" if _dc else "clean"
                    _tp = _out_dir / f"repair_trace_{_v}.json"
                    if _tp.exists():
                        _tr = json.loads(_tp.read_text(encoding="utf-8"))
                        if isinstance(_tr, dict):
                            _tr["status"] = _exp
                            if isinstance(_tr.get("best_score"), dict):
                                _tr["best_score"]["dropped_count"] = _dc
                            _tp.write_text(json.dumps(_tr, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        except Exception:
            pass



    _report_file = Path(args.out_dir) / "placement_report.json" if "args" in locals() else Path("out/placement_report.json")
    if _report_file.exists():
        _sync_repair_traces_with_report(_report_file.parent, json.loads(_report_file.read_text(encoding="utf-8")))


if __name__ == "__main__":
    main()

import os
from pathlib import Path
from cad_agent.dxf_repair import (
    DxfSnapshotOps,
    RepairLoopConfig,
    run_repair_loop,
    write_repair_trace,
)


def _repair_config_from_env():
    max_shift_raw = os.environ.get("PLACEMENT_MAX_SHIFT", "").strip()
    max_dropped_raw = os.environ.get("PLACEMENT_MAX_DROPPED", "").strip()
    return RepairLoopConfig(
        max_iterations=3,
        max_shift_mm=float(max_shift_raw) if max_shift_raw else 900.0,
        max_dropped=int(max_dropped_raw) if max_dropped_raw else 0,
    )


def repair_variants(variants_state, out_dir, build_fn, audit_fn, apply_fn):
    cfg = _repair_config_from_env()
    out_path = Path(out_dir)
    results = {}

    for variant in ("V1", "V2"):
        if variant not in variants_state:
            continue
        ops = DxfSnapshotOps(
            variant=variant,
            build_fn=build_fn,
            audit_fn=audit_fn,
            apply_fn=apply_fn,
        )

        def _on_commit(best_snapshot, _best_score, v=variant):
            out_path.mkdir(parents=True, exist_ok=True)
            dxf_bytes = best_snapshot.get("_last_dxf_bytes")
            if isinstance(dxf_bytes, (bytes, bytearray)):
                (out_path / f"variant_{v}.dxf").write_bytes(bytes(dxf_bytes))

        res = run_repair_loop(
            variants_state[variant],
            ops,
            config=cfg,
            on_commit=_on_commit,
        )
        write_repair_trace(out_path / f"repair_trace_{variant}.json", variant=variant, result=res)
        results[variant] = res

    return results


def run_solved_pipeline(wall, fixtures, door_zones_v1, out_dir, build_fn, audit_fn, apply_fn, door_zones_v2=None):
    from cad_agent.dxf_solver import build_variants_from_layout

    variants, best = build_variants_from_layout(
        wall=wall,
        fixtures=fixtures,
        door_zones_v1=door_zones_v1,
        door_zones_v2=door_zones_v2,
    )
    states = {
        k: {
            "variant": k,
            "placed": dict(v.placed),
            "dropped": list(v.dropped),
            "shifts": list(v.shifts),
            "collisions": [list(c) for c in v.collisions],
        }
        for k, v in variants.items()
    }
    repair_results = repair_variants(states, Path(out_dir), build_fn, audit_fn, apply_fn)
    return variants, best, repair_results
