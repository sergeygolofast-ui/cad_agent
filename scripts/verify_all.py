from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import ezdxf


def main() -> int:
    for cmd in (
        [sys.executable, "smoke_test.py"],
        [sys.executable, "pipeline.py", "--approve", "V1", "--out-dir", "out", "--strict-audit"],
    ):
        res = subprocess.run(cmd, check=False)
        if res.returncode != 0:
            return res.returncode

    report_path = pathlib.Path("out/audit_report.json")
    if not report_path.is_file():
        print("ERROR: out/audit_report.json missing")
        return 1

    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"ERROR: invalid out/audit_report.json: {exc}")
        return 1

    if not isinstance(report, list) or not report or not all(
        isinstance(row, dict) and row.get("ok") is True for row in report
    ):
        print(f"ERROR: audit report check failed: {report}")
        return 1

    out_dir = pathlib.Path("out")
    dxf_files = sorted(out_dir.rglob("*.dxf")) if out_dir.exists() else []
    failures: list[str] = []

    for path in dxf_files:
        doc = ezdxf.readfile(path)
        auditor = doc.audit()
        errs = [e.message for e in auditor.errors]
        fixes = [fx.message for fx in auditor.fixes]
        status = "OK" if not errs and not fixes else f"ERR={len(errs)} FIX={len(fixes)}"
        print(f"{path} {status} {errs} {fixes}")
        if errs or fixes:
            failures.append(str(path))

    if not dxf_files:
        print("WARN: DXF files not found in out/")
    if failures:
        print("FAILED DXF AUDIT:", ", ".join(failures))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
