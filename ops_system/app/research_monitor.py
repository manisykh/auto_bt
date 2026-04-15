from __future__ import annotations

import argparse
import json
import os
import socket
import sys
from datetime import datetime, timedelta
from pathlib import Path

try:
    from instance_config import load_instance_config
    from research_schedule import load_research_schedule
except ModuleNotFoundError:
    from .instance_config import load_instance_config
    from .research_schedule import load_research_schedule


DATETIME_FMT = "%Y-%m-%d %H:%M:%S"
HEARTBEAT_STALE_MINUTES = 10
SCHEDULE_SPECS = (
    {
        "task_key": "daily_research_pipeline",
        "label": "일간 OOS 재검증 + 승인 생성",
        "cadence": "daily",
        "interval": timedelta(days=1),
        "grace": timedelta(hours=6),
        "source_type": "pipeline_summary",
        "source_file": "daily_research_pipeline_summary.json",
    },
    {
        "task_key": "weekly_research_validation",
        "label": "주간 레짐/백테스트 재검증",
        "cadence": "weekly",
        "source_type": "pipeline_summary",
        "interval": timedelta(days=7),
        "grace": timedelta(days=1),
        "source_file": "weekly_research_validation_summary.json",
    },
    {
        "task_key": "monthly_research_validation",
        "label": "월간 구조/레짐 재검증",
        "cadence": "monthly",
        "source_type": "pipeline_summary",
        "interval": timedelta(days=31),
        "grace": timedelta(days=3),
        "source_file": "monthly_research_validation_summary.json",
    },
)


def now_dt() -> datetime:
    return datetime.now()


def now_str() -> str:
    return now_dt().strftime(DATETIME_FMT)


def load_json(path: Path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default
    return default


def save_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    for parser in (datetime.fromisoformat,):
        try:
            return parser(text.replace("Z", "+00:00"))
        except Exception:
            pass
    for fmt in (DATETIME_FMT, "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except Exception:
            pass
    return None


def process_is_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
        return True
    except Exception:
        return False


def reports_dir() -> Path:
    return Path(load_instance_config()["reports_dir"])


def state_dir() -> Path:
    return Path(load_instance_config()["state_dir"])


def runtime_status_path() -> Path:
    return reports_dir() / "b_runtime_status.json"


def schedule_status_path() -> Path:
    return reports_dir() / "b_schedule_status.json"


def normalize_runtime_status(payload: dict) -> dict:
    normalized = dict(payload or {})
    state = str(normalized.get("state", "UNKNOWN")).upper()
    pid = normalized.get("pid")
    last_heartbeat_at = parse_dt(normalized.get("last_heartbeat_at"))
    pid_alive = process_is_alive(pid)
    live_state = state
    if state == "RUNNING":
        if not pid_alive:
            live_state = "DOWN"
        elif last_heartbeat_at and now_dt() - last_heartbeat_at > timedelta(minutes=HEARTBEAT_STALE_MINUTES):
            live_state = "STALLED"
        else:
            live_state = "RUNNING"
    elif state == "IDLE":
        live_state = "IDLE"
    elif state == "ERROR":
        live_state = "ERROR"
    normalized["live_state"] = live_state
    normalized["pid_alive"] = pid_alive
    normalized["heartbeat_stale_minutes"] = HEARTBEAT_STALE_MINUTES
    return normalized


def update_runtime_status(*, event: str, job_name: str, stage: str = "", message: str = "", exit_code: int | None = None) -> dict:
    instance_cfg = load_instance_config()
    path = runtime_status_path()
    payload = load_json(path, {})
    timestamp = now_str()

    payload.update(
        {
            "instance_role": instance_cfg.get("instance_role"),
            "instance_name": instance_cfg.get("instance_name"),
            "host": socket.gethostname(),
            "job_name": job_name or payload.get("job_name", ""),
            "stage": stage or payload.get("stage", ""),
            "message": message or payload.get("message", ""),
            "last_heartbeat_at": timestamp,
        }
    )

    if event == "start":
        payload.update(
            {
                "state": "RUNNING",
                "started_at": timestamp,
                "finished_at": "",
                "pid": os.getpid(),
                "last_exit_code": None,
            }
        )
    elif event == "heartbeat":
        payload["state"] = "RUNNING"
        payload["pid"] = os.getpid()
    elif event == "end":
        success = (exit_code or 0) == 0
        payload.update(
            {
                "state": "IDLE" if success else "ERROR",
                "finished_at": timestamp,
                "last_exit_code": exit_code,
            }
        )
        if success:
            payload["last_success_at"] = timestamp
            payload["last_success_job"] = job_name
        else:
            payload["last_failure_at"] = timestamp
            payload["last_failure_job"] = job_name
    else:
        raise ValueError(f"unsupported runtime event: {event}")

    payload = normalize_runtime_status(payload)
    save_json(path, payload)
    return payload


def summarize_pipeline(source_path: Path) -> dict:
    payload = load_json(source_path, {})
    status = str(payload.get("status", "")).lower()
    generated_at = payload.get("generated_at", "")
    steps = payload.get("steps", [])
    duration_sec = 0.0
    for step in steps:
        started_at = parse_dt(step.get("started_at"))
        finished_at = parse_dt(step.get("finished_at"))
        if started_at and finished_at:
            duration_sec += max(0.0, (finished_at - started_at).total_seconds())
    last_failure_at = generated_at if status == "error" else ""
    return {
        "raw_status": status or "missing",
        "last_started_at": steps[0].get("started_at", generated_at) if steps else generated_at,
        "last_finished_at": generated_at,
        "last_success_at": generated_at if status == "ok" else "",
        "last_failure_at": last_failure_at,
        "last_duration_sec": round(duration_sec, 2),
        "note": "",
    }


def summarize_progress(source_path: Path) -> dict:
    payload = load_json(source_path, {})
    raw_status = str(payload.get("status", "missing")).lower()
    updated_at = payload.get("updated_at", "")
    elapsed_sec = float(payload.get("elapsed_sec", 0) or 0)
    return {
        "raw_status": raw_status,
        "last_started_at": updated_at,
        "last_finished_at": updated_at,
        "last_success_at": updated_at if raw_status == "done" else "",
        "last_failure_at": updated_at if raw_status == "error" else "",
        "last_duration_sec": elapsed_sec,
        "note": f"done {payload.get('done', 0)}/{payload.get('total', 0)}",
    }


def classify_schedule(summary: dict, spec: dict, runtime: dict) -> dict:
    result = dict(summary)
    current_running = (
        runtime.get("live_state") == "RUNNING"
        and runtime.get("job_name") == spec["task_key"]
    )
    if current_running:
        result["status"] = "RUNNING"
    else:
        last_success = parse_dt(summary.get("last_success_at"))
        last_failure = parse_dt(summary.get("last_failure_at"))
        if summary.get("raw_status") == "error" and last_failure:
            result["status"] = "FAILED"
        elif last_success:
            age = now_dt() - last_success
            if age <= spec["interval"]:
                result["status"] = "ON_TRACK"
            elif age <= spec["interval"] + spec["grace"]:
                result["status"] = "LATE"
            else:
                result["status"] = "MISSED"
            result["age_hours"] = round(age.total_seconds() / 3600, 2)
            result["next_due_at"] = (last_success + spec["interval"]).strftime(DATETIME_FMT)
        elif summary.get("raw_status") == "running":
            result["status"] = "RUNNING"
        else:
            result["status"] = "NO_DATA"
    result["task_key"] = spec["task_key"]
    result["label"] = spec["label"]
    result["cadence"] = spec["cadence"]
    result["expected_schedule"] = spec.get("expected_schedule", "")
    result["source_file"] = spec["source_file"]
    return result


def build_schedule_status() -> dict:
    instance_cfg = load_instance_config()
    research_schedule = load_research_schedule()
    runtime = normalize_runtime_status(load_json(runtime_status_path(), {}))
    tasks = []
    reports = reports_dir()
    state = state_dir()

    for spec in SCHEDULE_SPECS:
        source_path = reports / spec["source_file"] if spec["source_type"] == "pipeline_summary" else state / spec["source_file"]
        if spec["source_type"] == "pipeline_summary":
            summary = summarize_pipeline(source_path)
        else:
            summary = summarize_progress(source_path)
        task = classify_schedule(summary, spec, runtime)
        if spec["task_key"] == "daily_research_pipeline":
            task["expected_schedule"] = f"매일 {research_schedule.get('daily', {}).get('time_kst', '01:00')} KST"
        elif spec["task_key"] == "weekly_research_validation":
            weekly = research_schedule.get("weekly", {})
            task["expected_schedule"] = f"매주 {str(weekly.get('day_of_week', 'sun')).upper()} {weekly.get('time_kst', '02:00')} KST"
        elif spec["task_key"] == "monthly_research_validation":
            monthly = research_schedule.get("monthly", {})
            task["expected_schedule"] = f"매월 {monthly.get('day_of_month', 1)}일 {monthly.get('time_kst', '03:00')} KST"
        task["source_path"] = str(source_path)
        tasks.append(task)

    payload = {
        "generated_at": now_str(),
        "instance_role": instance_cfg.get("instance_role"),
        "instance_name": instance_cfg.get("instance_name"),
        "runtime": runtime,
        "tasks": tasks,
    }
    save_json(schedule_status_path(), payload)
    return payload


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Update B runtime and schedule monitor files.")
    parser.add_argument("--write-schedule-status", action="store_true")
    parser.add_argument("--runtime-event", choices=["start", "heartbeat", "end"])
    parser.add_argument("--job-name", default="")
    parser.add_argument("--stage", default="")
    parser.add_argument("--message", default="")
    parser.add_argument("--exit-code", type=int, default=0)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    if args.runtime_event:
        if not args.job_name:
            raise SystemExit("--job-name is required with --runtime-event")
        update_runtime_status(
            event=args.runtime_event,
            job_name=args.job_name,
            stage=args.stage,
            message=args.message,
            exit_code=args.exit_code,
        )
    if args.write_schedule_status or args.runtime_event:
        build_schedule_status()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
