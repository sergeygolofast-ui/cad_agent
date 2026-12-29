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

    placement_report = Path("out/placement_report.json")
    if not placement_report.is_file():
        print(f"[FAIL] Missing required report: {placement_report}", file=sys.stderr)
        return 1
    try:
        payload = json.loads(placement_report.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[FAIL] Invalid JSON in {placement_report}: {exc}", file=sys.stderr)
        return 1
    if not isinstance(payload, (dict, list)):
        print(f"[FAIL] Unexpected JSON root in {placement_report}", file=sys.stderr)
        return 1
    print(f"[OK] Audited {len(report)} DXF files with 0 errors and 0 fixes; {placement_report} present.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
