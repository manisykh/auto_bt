from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

try:
    from discord_notify import send_discord_message
    from instance_config import current_role, load_instance_config
    from research_monitor import build_schedule_status, update_runtime_status
except ModuleNotFoundError:
    from .discord_notify import send_discord_message
    from .instance_config import current_role, load_instance_config
    from .research_monitor import build_schedule_status, update_runtime_status


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def save_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def run_step(step_name: str, cmd: list[str]) -> dict:
    started_at = now_str()
    update_runtime_status(
        event="heartbeat",
        job_name="daily_research_pipeline",
        stage=step_name,
        message=f"{step_name} running",
    )
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return {
        "step": step_name,
        "command": cmd,
        "started_at": started_at,
        "finished_at": now_str(),
        "returncode": proc.returncode,
        "stdout": proc.stdout[-4000:],
        "stderr": proc.stderr[-4000:],
        "ok": proc.returncode == 0,
    }


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run daily OOS revalidation and approval generation for research instance.")
    parser.add_argument("--allow-live", action="store_true", help="allow execution even if instance_role is live")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    role = current_role()
    if role != "research" and not args.allow_live:
        print(f"[PIPELINE] skip: current role is {role}, not research")
        return 0

    instance_cfg = load_instance_config()
    reports_dir = Path(instance_cfg["reports_dir"])
    summary_path = reports_dir / "daily_research_pipeline_summary.json"
    log_path = reports_dir / "daily_research_pipeline_summary.md"
    app_dir = Path(__file__).resolve().parent

    update_runtime_status(
        event="start",
        job_name="daily_research_pipeline",
        stage="bootstrap",
        message="daily research pipeline started",
    )

    exit_code = 1
    try:
        steps = [
            run_step(
                "oos_revalidation",
                [sys.executable, str(app_dir / "oos_revalidate_daily_candidates.py")],
            ),
            run_step(
                "approval_generation",
                [sys.executable, str(app_dir / "generate_approved_config.py"), "--allow-live"] if args.allow_live else
                [sys.executable, str(app_dir / "generate_approved_config.py")],
            ),
        ]

        ok = all(step["ok"] for step in steps)
        payload = {
            "status": "ok" if ok else "error",
            "generated_at": now_str(),
            "instance_role": role,
            "instance_name": instance_cfg.get("instance_name"),
            "steps": steps,
            "primary_timeframe": "",
            "shadow_timeframes": [],
            "approved_config_file": instance_cfg["approved_config_file"],
            "candidate_rankings_file": instance_cfg["candidate_rankings_file"],
        }
        try:
            oos_payload = json.loads((reports_dir / "oos_revalidation_daily_candidates.json").read_text(encoding="utf-8"))
            payload["primary_timeframe"] = oos_payload.get("primary_timeframe", "")
            payload["shadow_timeframes"] = oos_payload.get("shadow_timeframes", []) or []
        except Exception:
            pass
        save_json(summary_path, payload)

        lines = [
            "# Daily Research Pipeline Summary",
            "",
            f"- generated_at: `{payload['generated_at']}`",
            f"- instance: `{payload['instance_role']} / {payload['instance_name']}`",
            f"- status: `{payload['status']}`",
            "",
            "## Steps",
            "",
            "| Step | Result | Finished |",
            "|---|---|---|",
        ]
        for step in steps:
            lines.append(
                f"| {step['step']} | {'OK' if step['ok'] else 'FAIL'} | {step['finished_at']} |"
            )
        lines.extend(["", "## Tail Logs", ""])
        for step in steps:
            lines.append(f"### {step['step']}")
            lines.append("")
            lines.append("```text")
            stdout = step["stdout"].strip() or "(no stdout)"
            stderr = step["stderr"].strip()
            lines.append(stdout)
            if stderr:
                lines.append("")
                lines.append("[stderr]")
                lines.append(stderr)
            lines.append("```")
            lines.append("")
        log_path.write_text("\n".join(lines), encoding="utf-8")

        approved_strategy = ""
        try:
            approved_payload = json.loads(Path(instance_cfg["approved_config_file"]).read_text(encoding="utf-8"))
            approved_strategy = approved_payload.get("strategy", "") or approved_payload.get("reason", "")
        except Exception:
            approved_strategy = ""

        msg_lines = [
            f"[B 연구배치] {payload['status'].upper()} | {payload['generated_at']}",
            f"인스턴스: {payload['instance_name']} ({payload['instance_role']})",
        ]
        for step in steps:
            msg_lines.append(f"- {step['step']}: {'OK' if step['ok'] else 'FAIL'}")
        if approved_strategy:
            msg_lines.append(f"- 승인 결과: {approved_strategy}")
        sent, reason = send_discord_message("\n".join(msg_lines))
        payload["discord_sent"] = sent
        payload["discord_reason"] = reason
        save_json(summary_path, payload)

        exit_code = 0 if ok else 1
        print(f"[PIPELINE] status={payload['status']} summary={summary_path}")
        return exit_code
    finally:
        update_runtime_status(
            event="end",
            job_name="daily_research_pipeline",
            stage="completed" if exit_code == 0 else "failed",
            message="daily research pipeline finished" if exit_code == 0 else "daily research pipeline failed",
            exit_code=exit_code,
        )
        build_schedule_status()


if __name__ == "__main__":
    raise SystemExit(main())
