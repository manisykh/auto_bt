from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

try:
    from candidate_universe import (
        ROOT_DIR,
        SEARCH_SCRIPT_PATH,
        canonical_master_path,
        legacy_raw_master_path,
        log_path,
        master_metadata,
        raw_master_path,
        save_json,
        search_spec,
        summary_path,
        universe_dir,
    )
except ModuleNotFoundError:
    from .candidate_universe import (
        ROOT_DIR,
        SEARCH_SCRIPT_PATH,
        canonical_master_path,
        legacy_raw_master_path,
        log_path,
        master_metadata,
        raw_master_path,
        save_json,
        search_spec,
        summary_path,
        universe_dir,
    )


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate timeframe-specific candidate universe master files.")
    parser.add_argument("--timeframe", required=True)
    parser.add_argument("--search-days", type=int)
    parser.add_argument("--validate-days", type=int)
    parser.add_argument("--stability-days", type=int)
    parser.add_argument("--per-combo-target", type=int)
    parser.add_argument("--summary-every", type=int, default=20)
    parser.add_argument("--seed", type=int, default=20260410)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    spec = search_spec(args.timeframe)
    out_dir = universe_dir(args.timeframe)
    out_dir.mkdir(parents=True, exist_ok=True)

    search_days = int(args.search_days or spec["search_days"])
    validate_days = int(args.validate_days or spec["validate_days"])
    stability_days = int(args.stability_days or spec["stability_days"])
    per_combo_target = int(args.per_combo_target or spec["per_combo_target"])
    report_path = summary_path(args.timeframe)
    output_log = log_path(args.timeframe)

    cmd = [
        sys.executable,
        str(SEARCH_SCRIPT_PATH),
        "--timeframe",
        args.timeframe,
        "--out-dir",
        str(out_dir),
        "--deliver-dir",
        str(out_dir / "deliverables"),
        "--session-label",
        f"candidate_universe_{args.timeframe}",
        "--search-days",
        str(search_days),
        "--validate-days",
        str(validate_days),
        "--stability-days",
        str(stability_days),
        "--per-combo-target",
        str(per_combo_target),
        "--summary-every",
        str(args.summary_every),
        "--seed",
        str(args.seed),
    ]

    started_at = now_str()
    env = dict(os.environ)
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(ROOT_DIR) if not existing_pythonpath else f"{str(ROOT_DIR)}:{existing_pythonpath}"
    running_payload = {
        "generated_at": started_at,
        "started_at": started_at,
        "finished_at": "",
        "timeframe": args.timeframe,
        "status": "running",
        "returncode": None,
        "pid": os.getpid(),
        "search_days": search_days,
        "validate_days": validate_days,
        "stability_days": stability_days,
        "per_combo_target": per_combo_target,
        "command": cmd,
        "log_file": str(output_log),
        "raw_master_file": str(raw_master_path(args.timeframe)),
        "legacy_raw_master_file": str(legacy_raw_master_path(args.timeframe)),
        "canonical_master_file": str(canonical_master_path(args.timeframe)),
    }
    save_json(report_path, running_payload)

    output_log.parent.mkdir(parents=True, exist_ok=True)
    with output_log.open("a", encoding="utf-8") as log_fp:
        proc = subprocess.run(
            cmd,
            stdout=log_fp,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=str(ROOT_DIR),
            env=env,
        )

    raw_master = raw_master_path(args.timeframe)
    legacy_raw_master = legacy_raw_master_path(args.timeframe)
    canonical_master = canonical_master_path(args.timeframe)
    output_valid = False
    canonical_meta = {}
    if proc.returncode == 0 and legacy_raw_master.exists():
        shutil.copy2(legacy_raw_master, raw_master)
        shutil.copy2(raw_master, canonical_master)
    if canonical_master.exists():
        canonical_meta = master_metadata(canonical_master, args.timeframe)
        output_valid = bool(canonical_meta.get("usable"))
    final_returncode = 0 if proc.returncode == 0 and output_valid else 1

    payload = {
        "generated_at": now_str(),
        "started_at": started_at,
        "finished_at": now_str(),
        "timeframe": args.timeframe,
        "status": "ok" if final_returncode == 0 else "error",
        "returncode": final_returncode,
        "subprocess_returncode": proc.returncode,
        "pid": None,
        "search_days": search_days,
        "validate_days": validate_days,
        "stability_days": stability_days,
        "per_combo_target": per_combo_target,
        "command": cmd,
        "log_file": str(output_log),
        "raw_master_file": str(raw_master),
        "legacy_raw_master_file": str(legacy_raw_master),
        "canonical_master_file": str(canonical_master),
        "output_valid": output_valid,
        "canonical_master_meta": canonical_meta,
    }
    save_json(report_path, payload)
    print(f"[CANDIDATE_UNIVERSE] tf={args.timeframe} status={payload['status']} summary={report_path}")
    return final_returncode


if __name__ == "__main__":
    raise SystemExit(main())
