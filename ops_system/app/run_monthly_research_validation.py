from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

try:
    from instance_config import current_role, load_instance_config
    from research_monitor import build_schedule_status, update_runtime_status
    from research_schedule import load_research_schedule
except ModuleNotFoundError:
    from .instance_config import current_role, load_instance_config
    from .research_monitor import build_schedule_status, update_runtime_status
    from .research_schedule import load_research_schedule


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def save_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def run_step(step_name: str, cmd: list[str]) -> dict:
    started_at = now_str()
    update_runtime_status(
        event="heartbeat",
        job_name="monthly_research_validation",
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
    parser = argparse.ArgumentParser(description="Run monthly research validation steps.")
    parser.add_argument("--allow-live", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    role = current_role()
    if role != "research" and not args.allow_live:
        print(f"[MONTHLY] skip: current role is {role}, not research")
        return 0

    cfg = load_research_schedule()
    monthly_cfg = cfg.get("monthly", {})
    steps_cfg = monthly_cfg.get("steps", {})
    timeframes = monthly_cfg.get("timeframes", ["3m", "5m", "15m", "30m", "1h", "4h", "1d"])
    timeframe_csv = ",".join(timeframes)
    days = int(monthly_cfg.get("days", 365))

    instance_cfg = load_instance_config()
    reports_dir = Path(instance_cfg["reports_dir"])
    state_dir = Path(instance_cfg["state_dir"])
    root_dir = Path(instance_cfg["base_dir"]).parent
    summary_path = reports_dir / "monthly_research_validation_summary.json"

    selected_steps: list[tuple[str, list[str], list[tuple[Path, Path]]]] = []
    if steps_cfg.get("price_action_regime_study", True):
        for timeframe in timeframes:
            selected_steps.append(
                (
                    f"price_action_regime_study_{timeframe}",
                    [sys.executable, str(root_dir / "price_action_regime_study.py"), "--timeframe", timeframe, "--days", str(days)],
                    [
                        (root_dir / "price_action_regime_result.json", reports_dir / f"price_action_regime_result_{timeframe}.json"),
                        (root_dir / "price_action_regime_report.md", reports_dir / f"price_action_regime_report_{timeframe}.md"),
                        (root_dir / "price_action_regime_progress.json", reports_dir / f"price_action_regime_progress_{timeframe}.json"),
                    ],
                )
            )
    if steps_cfg.get("candidate_universe_refresh", True):
        for timeframe in timeframes:
            selected_steps.append(
                (
                    f"candidate_universe_refresh_{timeframe}",
                    [sys.executable, str(Path(__file__).resolve().parent / "run_candidate_universe_search.py"), "--timeframe", timeframe],
                    [
                        (reports_dir / f"candidate_universe_refresh_{timeframe}.json", reports_dir / f"candidate_universe_refresh_{timeframe}.json"),
                    ],
                )
            )
    if steps_cfg.get("multi_tf_regime_audit", True):
        selected_steps.append(
            (
                "multi_tf_regime_audit",
                [sys.executable, str(root_dir / "multi_tf_regime_audit.py"), "--timeframes", timeframe_csv],
                [
                    (root_dir / "multi_tf_regime_audit_result.json", state_dir / "multi_tf_regime_audit_result.json"),
                    (root_dir / "multi_tf_regime_audit_report.md", reports_dir / "multi_tf_regime_audit_report.md"),
                ],
            )
        )
    if steps_cfg.get("current_backtest_validation", True):
        selected_steps.append(
            (
                "current_backtest_validation",
                [sys.executable, str(root_dir / "current_backtest_validation.py"), "--timeframes", timeframe_csv],
                [
                    (root_dir / "current_backtest_validation_result.json", state_dir / "current_backtest_validation_result.json"),
                    (root_dir / "current_backtest_validation_report.md", reports_dir / "current_backtest_validation_report.md"),
                ],
            )
        )
    if steps_cfg.get("validate_regime_rule_structures", True):
        selected_steps.append(
            (
                "validate_regime_rule_structures",
                [sys.executable, str(root_dir / "validate_regime_rule_structures.py")],
                [
                    (root_dir / "regime_rule_structure_result.json", reports_dir / "regime_rule_structure_result.json"),
                    (root_dir / "regime_rule_structure_report.md", reports_dir / "regime_rule_structure_report.md"),
                ],
            )
        )

    update_runtime_status(
        event="start",
        job_name="monthly_research_validation",
        stage="bootstrap",
        message="monthly research validation started",
    )
    exit_code = 1
    try:
        steps = []
        for step_name, cmd, copies in selected_steps:
            step = run_step(step_name, cmd)
            if step["ok"]:
                for src, dst in copies:
                    if src == dst:
                        continue
                    if src.exists():
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src, dst)
            steps.append(step)
        ok = all(step["ok"] for step in steps) if steps else True
        payload = {
            "status": "ok" if ok else "error",
            "generated_at": now_str(),
            "instance_role": role,
            "instance_name": instance_cfg.get("instance_name"),
            "timeframes": timeframes,
            "days": days,
            "steps": steps,
        }
        save_json(summary_path, payload)
        exit_code = 0 if ok else 1
        print(f"[MONTHLY] status={payload['status']} summary={summary_path}")
        return exit_code
    finally:
        update_runtime_status(
            event="end",
            job_name="monthly_research_validation",
            stage="completed" if exit_code == 0 else "failed",
            message="monthly research validation finished" if exit_code == 0 else "monthly research validation failed",
            exit_code=exit_code,
        )
        build_schedule_status()


if __name__ == "__main__":
    raise SystemExit(main())
