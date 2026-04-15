from __future__ import annotations

import argparse
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    from instance_config import current_role
    from research_monitor import build_schedule_status
    from research_schedule import load_research_schedule, load_scheduler_state, now_str, save_scheduler_state
except ModuleNotFoundError:
    from .instance_config import current_role
    from .research_monitor import build_schedule_status
    from .research_schedule import load_research_schedule, load_scheduler_state, now_str, save_scheduler_state


WEEKDAY_MAP = {
    "mon": 0,
    "tue": 1,
    "wed": 2,
    "thu": 3,
    "fri": 4,
    "sat": 5,
    "sun": 6,
}


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Poll research schedule config and trigger due jobs.")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--allow-live", action="store_true")
    parser.add_argument("--poll-seconds", type=int, default=60)
    return parser.parse_args(argv)


def parse_time_hm(value: str) -> tuple[int, int]:
    hour, minute = str(value).split(":", 1)
    return int(hour), int(minute)


def should_run_daily(cfg: dict, last_run_key: str, now: datetime) -> bool:
    if not cfg.get("enabled", False):
        return False
    hour, minute = parse_time_hm(cfg.get("time_kst", "01:00"))
    if now.hour != hour or now.minute != minute:
        return False
    return last_run_key != now.strftime("%Y-%m-%d")


def should_run_weekly(cfg: dict, last_run_key: str, now: datetime) -> bool:
    if not cfg.get("enabled", False):
        return False
    hour, minute = parse_time_hm(cfg.get("time_kst", "02:00"))
    target_wd = WEEKDAY_MAP.get(str(cfg.get("day_of_week", "sun")).lower(), 6)
    if now.weekday() != target_wd or now.hour != hour or now.minute != minute:
        return False
    return last_run_key != now.strftime("%Y-%W")


def should_run_monthly(cfg: dict, last_run_key: str, now: datetime) -> bool:
    if not cfg.get("enabled", False):
        return False
    hour, minute = parse_time_hm(cfg.get("time_kst", "03:00"))
    if now.day != int(cfg.get("day_of_month", 1)) or now.hour != hour or now.minute != minute:
        return False
    return last_run_key != now.strftime("%Y-%m")


def trigger(script_name: str, allow_live: bool) -> int:
    app_dir = Path(__file__).resolve().parent
    cmd = [sys.executable, str(app_dir / script_name)]
    if allow_live:
        cmd.append("--allow-live")
    return subprocess.run(cmd).returncode


def tick(allow_live: bool) -> None:
    role = current_role()
    if role != "research" and not allow_live:
        build_schedule_status()
        return

    now = datetime.now()
    cfg = load_research_schedule()
    state = load_scheduler_state()
    last_runs = state.setdefault("last_runs", {})

    if should_run_daily(cfg.get("daily", {}), last_runs.get("daily", ""), now):
        if trigger("run_daily_research_pipeline.py", allow_live or cfg.get("daily", {}).get("allow_live", False)) == 0:
            last_runs["daily"] = now.strftime("%Y-%m-%d")
            last_runs["daily_at"] = now_str()
    if should_run_weekly(cfg.get("weekly", {}), last_runs.get("weekly", ""), now):
        if trigger("run_weekly_research_validation.py", allow_live or cfg.get("weekly", {}).get("allow_live", False)) == 0:
            last_runs["weekly"] = now.strftime("%Y-%W")
            last_runs["weekly_at"] = now_str()
    if should_run_monthly(cfg.get("monthly", {}), last_runs.get("monthly", ""), now):
        if trigger("run_monthly_research_validation.py", allow_live or cfg.get("monthly", {}).get("allow_live", False)) == 0:
            last_runs["monthly"] = now.strftime("%Y-%m")
            last_runs["monthly_at"] = now_str()

    save_scheduler_state(state)
    build_schedule_status()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    if args.once:
        tick(args.allow_live)
        return 0
    while True:
        tick(args.allow_live)
        time.sleep(max(args.poll_seconds, 10))


if __name__ == "__main__":
    raise SystemExit(main())
