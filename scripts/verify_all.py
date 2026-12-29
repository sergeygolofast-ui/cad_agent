import json
import sys
from pathlib import Path
import ezdxf


REQUIRED_LAYERS = ("0",)

def check_layers(doc, required=REQUIRED_LAYERS):
    present = {layer.dxf.name for layer in doc.layers}
    return sorted(set(required) - present)

def audit_dxf(path: Path) -> dict:
    doc = ezdxf.readfile(path)
    auditor = doc.audit()
    errors = list(auditor.errors)
    fixes = list(auditor.fixes)
    return {
        "file": str(path),
        "missing_layers": check_layers(doc),
        "ok": len(errors) == 0 and len(fixes) == 0 and not check_layers(doc),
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
                f"errors={item['error_count']}, fixes={item['fix_count']}, missing_layers={item.get('missing_layers', [])}",
                file=sys.stderr,
            )
        return 1

    print(f"[OK] Audited {len(report)} DXF files with 0 errors and 0 fixes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
