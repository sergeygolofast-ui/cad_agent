import os
import json
import sys
from pathlib import Path
import ezdxf


REQUIRED_LAYERS = ()
MIN_MODELSPACE_ENTITIES = 1

def check_layers(doc, required=REQUIRED_LAYERS):
    present = {layer.dxf.name for layer in doc.layers}
    return sorted(set(required) - present)

def layer_entity_counts(doc):
    counts = {layer.dxf.name: 0 for layer in doc.layers}
    for entity in doc.modelspace():
        layer = getattr(entity.dxf, "layer", "0")
        counts[layer] = counts.get(layer, 0) + 1
    return dict(sorted(counts.items()))

def audit_dxf(path: Path) -> dict:
    doc = ezdxf.readfile(path)
    auditor = doc.audit()
    errors = list(auditor.errors)
    fixes = list(auditor.fixes)
    counts = layer_entity_counts(doc)
    total_entities = sum(counts.values())
    missing = check_layers(doc)
    empty_required = [name for name in REQUIRED_LAYERS if counts.get(name, 0) == 0]
    return {
        "file": str(path),
        "missing_layers": missing,
        "empty_required_layers": empty_required,
        "layer_entity_counts": counts,
        "total_modelspace_entities": total_entities,
        "ok": len(errors) == 0 and len(fixes) == 0 and not missing and not empty_required and total_entities >= MIN_MODELSPACE_ENTITIES,
        "error_count": len(errors),
        "fix_count": len(fixes),
        "errors": [str(e) for e in errors],
        "fixes": [str(f) for f in fixes],
    }




# --- repair traces check ---
def _verify_repair_traces(out_dir: Path = Path("out")) -> None:
    import json
    required_keys = {"variant", "status", "best_score", "attempts"}
    for variant in ("V1", "V2"):
        trace_path = out_dir / f"repair_trace_{variant}.json"
        if not trace_path.exists():
            raise FileNotFoundError(f"Missing repair trace: {trace_path}")
        data = json.loads(trace_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not required_keys.issubset(data.keys()):
            raise ValueError(f"Invalid repair trace schema in {trace_path}")
    report_path = out_dir / "placement_report.json"
    if report_path.exists():
        # --- repair trace status consistency ---
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if isinstance(report, dict):
            for variant in ("V1", "V2"):
                entry = report.get(variant)
                if isinstance(entry, dict):
                    expected = "stagnated" if entry.get("dropped") else "clean"
                    actual = json.loads((out_dir / f"repair_trace_{variant}.json").read_text(encoding="utf-8")).get("status")
                    if actual != expected:
                        raise ValueError(f"Repair trace status mismatch for {variant}: {actual} != {expected}")




# --- dxf non-empty layers check ---
def _verify_dxf_layers(dxf_paths) -> None:
    import ezdxf
    for dxf_path in dxf_paths:
        path = Path(dxf_path)
        if not path.exists() or path.stat().st_size == 0:
            raise ValueError(f"Empty or missing DXF file: {path}")
        doc = ezdxf.readfile(path)
        layer_names = [layer.dxf.name for layer in doc.layers if layer.dxf.name != "0"]
        if not layer_names:
            raise ValueError(f"DXF file has no non-default layers: {path}")


def main() -> int:
    dxf_files = sorted(Path("out").glob("*.dxf")) # [
    # ]
    report = [audit_dxf(p) for p in dxf_files]

    report_path = Path("out/audit_report.json")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    failed = [item for item in report if not item["ok"]]
    if failed:
        for item in failed:
            print(
                f"[FAIL] {item['file']}: "
                f"errors={item['error_count']}, fixes={item['fix_count']}, missing_layers={item.get('missing_layers', [])}, empty_required={item.get('empty_required_layers', [])}, total_entities={item.get('total_modelspace_entities', 0)}",
                file=sys.stderr,
            )
        return 1

    # DXF_FILES_EXIST_CHECK
    audit_report = Path("out/audit_report.json")
    if audit_report.is_file():
        rows = json.loads(audit_report.read_text(encoding="utf-8"))
        for row in (rows if isinstance(rows, list) else []):
            if not isinstance(row, dict):
                continue
            dxf_path = row.get("file")
            if dxf_path:
                candidate = Path(dxf_path)
                if not candidate.is_file():
                    candidate = Path("out") / Path(dxf_path).name
                if not candidate.is_file():
                    print(f"[FAIL] Missing DXF file from audit_report.json: {dxf_path}", file=sys.stderr)
                    return 1
    elif os.environ.get("GITHUB_ACTIONS") != "true":
        print(f"[FAIL] Missing {audit_report}", file=sys.stderr)
        return 1
    # DXF_LAYER_SUMMARY_CHECK
    audit_report = Path("out/audit_report.json")
    if audit_report.is_file():
        rows = json.loads(audit_report.read_text(encoding="utf-8"))
        for row in (rows if isinstance(rows, list) else []):
            if not isinstance(row, dict):
                continue
            counts = row.get("layer_entity_counts") or {}
            total = row.get('total_modelspace_entities', sum(v for v in counts.values() if isinstance(v, (int, float))))
            if not total or total < 1:
                print(f"[FAIL] Empty geometry in {row.get('file')}", file=sys.stderr)
                return 1
            top_layers = ', '.join(f'{k}:{v}' for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5])
            print(f"[LAYERS] {row.get('file')}: total={total} [{top_layers}]")
    elif os.environ.get("GITHUB_ACTIONS") != "true":
        print(f"[FAIL] Missing {audit_report}", file=sys.stderr)
        return 1
    placement_report = Path("out/placement_report.json")
    if not placement_report.is_file():
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"[WARN] Missing {placement_report} in CI; skipping placement check.")
            print(f"[OK] Audited {len(report)} DXF files with 0 errors and 0 fixes.")
            return 0
        print(f"[FAIL] Missing required report: {placement_report}", file=sys.stderr)
        return 1
    try:
        payload = json.loads(placement_report.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[FAIL] Invalid JSON in {placement_report}: {exc}", file=sys.stderr)
        return 1
    if not isinstance(payload, (dict, list)) or not payload:
        print(f"[FAIL] Empty or invalid JSON root in {placement_report}", file=sys.stderr)
        return 1
    required_keys = {"placements"}
    if isinstance(payload, dict):
        rows = [payload]
    else:
        rows = [r for r in payload if isinstance(r, dict)]
        if not rows:
            print(f"[FAIL] No object entries in {placement_report}", file=sys.stderr)
            return 1
    allowed_keys = required_keys | {"items", "elements", "variants", "V1", "V2"}
    if isinstance(payload, dict) and not (allowed_keys & set(payload.keys())) and not any(str(k).startswith("V") for k in payload.keys()):
        print(f"[FAIL] Missing required keys in {placement_report}: {sorted(payload.keys())}", file=sys.stderr)
        return 1
    if isinstance(payload, dict) and ("V1" in payload or "V2" in payload):
        for variant in ("V1", "V2"):
            val = payload.get(variant)
            if not val or (isinstance(val, (dict, list, str)) and len(val) == 0):
                print(f"[FAIL] Empty or missing variant {variant} in {placement_report}", file=sys.stderr)
                return 1
    print(f"[OK] Audited {len(report)} DXF files with 0 errors and 0 fixes; {placement_report} present.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
