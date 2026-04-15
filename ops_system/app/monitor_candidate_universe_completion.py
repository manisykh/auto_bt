from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    from discord_notify import send_discord_message
    from ops_paths import APP_DIR, REPORTS_DIR
except ModuleNotFoundError:
    from .discord_notify import send_discord_message
    from .ops_paths import APP_DIR, REPORTS_DIR


OUT_FILE = REPORTS_DIR / "candidate_universe_completion_monitor.json"


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Wait for candidate-universe refresh completion and notify Discord.")
    parser.add_argument("--timeframes", default="15m,30m")
    parser.add_argument("--poll-seconds", type=int, default=60)
    parser.add_argument("--timeout-hours", type=float, default=24.0)
    return parser.parse_args(argv)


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


def summary_path(timeframe: str) -> Path:
    return REPORTS_DIR / f"candidate_universe_refresh_{timeframe}.json"


def load_tf_status(timeframe: str) -> dict:
    payload = load_json(summary_path(timeframe), {})
    return {
        "timeframe": timeframe,
        "status": payload.get("status", "missing"),
        "returncode": payload.get("returncode"),
        "output_valid": payload.get("output_valid"),
        "started_at": payload.get("started_at", ""),
        "finished_at": payload.get("finished_at", ""),
        "log_file": payload.get("log_file", ""),
        "canonical_master_file": payload.get("canonical_master_file", ""),
    }


def run_aux(script_name: str) -> int:
    return subprocess.run([sys.executable, str(APP_DIR / script_name)]).returncode


def load_registry_summary() -> tuple[list[str], list[str]]:
    payload = load_json(REPORTS_DIR / "candidate_universe_registry.json", {})
    entries = payload.get("entries", [])
    ready = [item.get("timeframe") for item in entries if item.get("status") == "ready"]
    pending = [item.get("timeframe") for item in entries if item.get("status") != "ready"]
    return ready, pending


def load_baseline_audit_status() -> str:
    payload = load_json(REPORTS_DIR / "baseline_readiness_audit.json", {})
    return str(payload.get("status", "missing"))


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    timeframes = [item.strip() for item in args.timeframes.split(",") if item.strip()]
    started_at = time.time()
    timeout_seconds = max(int(args.timeout_hours * 3600), 600)

    save_json(
        OUT_FILE,
        {
            "generated_at": now_str(),
            "status": "running",
            "timeframes": timeframes,
            "poll_seconds": args.poll_seconds,
            "timeout_hours": args.timeout_hours,
            "started_at": now_str(),
            "finished_at": "",
            "last_seen": [],
        },
    )

    while True:
        statuses = [load_tf_status(tf) for tf in timeframes]
        save_json(
            OUT_FILE,
            {
                "generated_at": now_str(),
                "status": "running",
                "timeframes": timeframes,
                "poll_seconds": args.poll_seconds,
                "timeout_hours": args.timeout_hours,
                "started_at": load_json(OUT_FILE, {}).get("started_at", now_str()),
                "finished_at": "",
                "last_seen": statuses,
            },
        )
        if all(item["status"] in {"ok", "error", "missing"} for item in statuses):
            break
        if time.time() - started_at >= timeout_seconds:
            save_json(
                OUT_FILE,
                {
                    "generated_at": now_str(),
                    "status": "timeout",
                    "timeframes": timeframes,
                    "poll_seconds": args.poll_seconds,
                    "timeout_hours": args.timeout_hours,
                    "started_at": load_json(OUT_FILE, {}).get("started_at", now_str()),
                    "finished_at": now_str(),
                    "last_seen": statuses,
                },
            )
            sent, reason = send_discord_message(
                "[OPS] candidate universe monitor timeout\n"
                f"대상: {', '.join(timeframes)}\n"
                + "\n".join(f"- {item['timeframe']}: {item['status']}" for item in statuses)
            )
            return 1 if not sent else 0
        time.sleep(max(args.poll_seconds, 10))

    run_aux("write_candidate_universe_registry.py")
    run_aux("write_baseline_readiness_audit.py")

    ready, pending = load_registry_summary()
    baseline_status = load_baseline_audit_status()
    final_status = "ok" if all(item["status"] == "ok" for item in statuses) else "error"
    payload = {
        "generated_at": now_str(),
        "status": final_status,
        "timeframes": timeframes,
        "poll_seconds": args.poll_seconds,
        "timeout_hours": args.timeout_hours,
        "started_at": load_json(OUT_FILE, {}).get("started_at", now_str()),
        "finished_at": now_str(),
        "last_seen": statuses,
        "registry_ready": ready,
        "registry_pending": pending,
        "baseline_readiness_status": baseline_status,
    }
    save_json(OUT_FILE, payload)

    lines = [
        f"[OPS] candidate universe monitor {final_status.upper()}",
        f"대상: {', '.join(timeframes)}",
    ]
    lines.extend(
        f"- {item['timeframe']}: {item['status']} (output_valid={item['output_valid']})"
        for item in statuses
    )
    lines.append(f"- registry ready: {', '.join(ready) if ready else '-'}")
    lines.append(f"- registry pending: {', '.join(pending) if pending else '-'}")
    lines.append(f"- baseline readiness: {baseline_status}")
    send_discord_message("\n".join(lines))
    return 0 if final_status == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
