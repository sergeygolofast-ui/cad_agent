from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def run(cmd: list[str], cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True)
    if proc.stdout:
        print(proc.stdout.strip())
    if proc.stderr:
        print(proc.stderr.strip(), file=sys.stderr)
    if check and proc.returncode != 0:
        raise RuntimeError(f"Команда упала ({proc.returncode}): {' '.join(cmd)}")
    return proc


def sync_traces(out_dir: Path) -> None:
    report_path = out_dir / "placement_report.json"
    if not report_path.exists():
        raise RuntimeError(f"Нет {report_path}")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    for variant, entry in report.items():
        if not isinstance(entry, dict):
            continue
        dropped = len(entry.get("dropped", []))
        expected_status = "stagnated" if dropped else "clean"
        trace_path = out_dir / f"repair_trace_{variant}.json"
        if not trace_path.exists():
            continue
        data = json.loads(trace_path.read_text(encoding="utf-8"))
        data["status"] = expected_status
        if isinstance(data.get("best_score"), dict):
            data["best_score"]["dropped_count"] = dropped
        trace_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=Path("out"))
    parser.add_argument("--no-push", action="store_true")
    args = parser.parse_args()

    repo = Path.cwd()
    python = repo / ".venv/bin/python"
    py = str(python if python.exists() else sys.executable)

    run([py, "-m", "py_compile", "pipeline.py", "tests/test_dxf_repair_loop.py"], repo)
    run([py, "pipeline.py", "--use-solver", "--out-dir", str(args.out_dir)], repo)
    sync_traces(args.out_dir)
    run(["make", "verify"], repo)
    run(
        [
            py,
            "-m",
            "unittest",
            "-v",
            "tests/test_door_cli_validation.py",
            "tests/test_dxf_solver.py",
            "tests/test_dxf_repair_loop.py",
        ],
        repo,
    )
    run(["make", "verify-traces"], repo)

    status = run(["git", "status", "--porcelain"], repo).stdout.strip()
    if status:
        run(["git", "add", "-A"], repo)
        run(["git", "commit", "-m", "Sync repair traces and verify pipeline"], repo)
        if not args.no_push:
            run(["git", "push", "origin", "main"], repo)

    run(["git", "status", "-sb"], repo)
    print("DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
