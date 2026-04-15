from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

try:
    from candidate_universe import TARGET_TIMEFRAMES, save_json
    from ops_paths import APP_DIR, REPORTS_DIR
except ModuleNotFoundError:
    from .candidate_universe import TARGET_TIMEFRAMES, save_json
    from .ops_paths import APP_DIR, REPORTS_DIR


SUMMARY_FILE = REPORTS_DIR / "candidate_universe_refresh_all.json"
LOG_FILE = REPORTS_DIR / "candidate_universe_refresh_all.log"


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Refresh candidate universes for all official timeframes.")
    parser.add_argument("--timeframes", default="", help="comma-separated subset; default is the full official set")
    parser.add_argument("--summary-every", type=int, default=20)
    parser.add_argument("--seed", type=int, default=20260410)
    return parser.parse_args(argv)


def selected_timeframes(raw: str) -> list[str]:
    requested = [item.strip() for item in str(raw).split(",") if item.strip()]
    if requested:
        return [tf for tf in TARGET_TIMEFRAMES if tf in requested]
    return list(TARGET_TIMEFRAMES)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    timeframes = selected_timeframes(args.timeframes)
    steps = []
    overall_ok = True
    started_at = now_str()

    save_json(
        SUMMARY_FILE,
        {
            "generated_at": started_at,
            "started_at": started_at,
            "finished_at": "",
            "status": "running",
            "pid": os.getpid(),
            "timeframes": timeframes,
            "steps": [],
            "log_file": str(LOG_FILE),
        },
    )

    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as log_fp:
        for timeframe in timeframes:
            step_started_at = now_str()
            cmd = [
                sys.executable,
                str(APP_DIR / "run_candidate_universe_search.py"),
                "--timeframe",
                timeframe,
                "--summary-every",
                str(args.summary_every),
                "--seed",
                str(args.seed),
            ]
            proc = subprocess.run(cmd, stdout=log_fp, stderr=subprocess.STDOUT, text=True)
            step = {
                "timeframe": timeframe,
                "started_at": step_started_at,
                "finished_at": now_str(),
                "returncode": proc.returncode,
                "ok": proc.returncode == 0,
                "command": cmd,
            }
            steps.append(step)
            overall_ok = overall_ok and step["ok"]
            save_json(
                SUMMARY_FILE,
                {
                    "generated_at": now_str(),
                    "started_at": started_at,
                    "finished_at": "",
                    "status": "running",
                    "pid": os.getpid(),
                    "timeframes": timeframes,
                    "steps": steps,
                    "log_file": str(LOG_FILE),
                },
            )

    payload = {
        "generated_at": now_str(),
        "started_at": started_at,
        "finished_at": now_str(),
        "status": "ok" if overall_ok else "error",
        "pid": None,
        "timeframes": timeframes,
        "steps": steps,
        "log_file": str(LOG_FILE),
    }
    save_json(SUMMARY_FILE, payload)
    print(f"[CANDIDATE_UNIVERSE_ALL] status={payload['status']} summary={SUMMARY_FILE}")
    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
