from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    from discord_notify import send_discord_message
    from instance_config import current_role, load_instance_config
    from ops_paths import REPORTS_DIR, STATE_DIR
    from strategy_engine import normalize_strategy_config
except ModuleNotFoundError:
    from .discord_notify import send_discord_message
    from .instance_config import current_role, load_instance_config
    from .ops_paths import REPORTS_DIR, STATE_DIR
    from .strategy_engine import normalize_strategy_config


DEFAULT_POLL_SECONDS = 30


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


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


def write_watcher_status(instance_cfg: dict, status: str, message: str, *, applied: bool = False) -> None:
    status_path = REPORTS_DIR / "approved_config_watcher_status.json"
    payload = {
        "status": status,
        "message": message,
        "applied": applied,
        "checked_at": now_str(),
        "instance_role": instance_cfg.get("instance_role"),
        "instance_name": instance_cfg.get("instance_name"),
        "approved_config_file": instance_cfg.get("approved_config_file"),
        "deployment_history_file": instance_cfg.get("deployment_history_file"),
    }
    save_json(status_path, payload)


def build_deploy_token(approved_payload: dict) -> str:
    approved_at = approved_payload.get("approved_at", "")
    source = approved_payload.get("source", "")
    config = approved_payload.get("config") or {}
    strategy_names = config.get("strategy_names") or (
        f"{config.get('trend_strategy_key', '')} + {config.get('box_strategy_key', '')}".strip(" +")
    )
    return f"{approved_at}|{source}|{strategy_names}"


def normalize_for_live(current_cfg: dict, approved_payload: dict) -> dict:
    config = dict(approved_payload.get("config") or {})
    merged = dict(current_cfg)
    merged.update(config)

    for key in ("symbol", "max_positions", "fee_rate", "slippage", "initial_capital"):
        if key in current_cfg and key not in merged:
            merged[key] = current_cfg[key]

    merged["applied_at"] = now_str()
    merged["tracking_started_at"] = merged["applied_at"]
    merged["applied_by"] = "approved_config_watcher"
    merged["approval_source"] = approved_payload.get("source", "")
    merged["approved_at"] = approved_payload.get("approved_at", "")
    merged["approved_by"] = approved_payload.get("approved_by", "")
    merged["deployment_token"] = build_deploy_token(approved_payload)
    return normalize_strategy_config(merged, include_metadata=True)


def already_deployed(history: list[dict], deploy_token: str) -> bool:
    return any(item.get("deployment_token") == deploy_token for item in history)


def apply_approved_config(instance_cfg: dict) -> tuple[bool, str]:
    approved_path = Path(instance_cfg["approved_config_file"])
    deployment_history_path = Path(instance_cfg["deployment_history_file"])
    bot_config_path = STATE_DIR / "bot_config.json"

    approved_payload = load_json(approved_path, {})
    if not approved_payload:
        return False, "approved config file is empty"
    if approved_payload.get("status") != "approved":
        return False, f"approved config status is {approved_payload.get('status', 'missing')}"
    if not approved_payload.get("config"):
        return False, "approved config payload has no config"

    deploy_token = build_deploy_token(approved_payload)
    history = load_json(deployment_history_path, [])
    if already_deployed(history, deploy_token):
        return False, "approved config already deployed"

    current_cfg = load_json(bot_config_path, {})
    next_cfg = normalize_for_live(current_cfg, approved_payload)
    save_json(bot_config_path, next_cfg)

    history.append(
        {
            "deployed_at": now_str(),
            "deployment_token": deploy_token,
            "approved_at": approved_payload.get("approved_at", ""),
            "approved_by": approved_payload.get("approved_by", ""),
            "approval_source": approved_payload.get("source", ""),
            "strategy_names": next_cfg.get("strategy_names", ""),
            "timeframe": next_cfg.get("timeframe", ""),
            "trend_strategy_key": next_cfg.get("trend_strategy_key", ""),
            "box_strategy_key": next_cfg.get("box_strategy_key", ""),
            "regime_rule": next_cfg.get("regime_rule", ""),
            "previous_config": current_cfg,
            "deployed_config": next_cfg,
        }
    )
    save_json(deployment_history_path, history[-200:])
    return True, f"deployed {next_cfg.get('strategy_names', 'N/A')}"


def run_once() -> int:
    instance_cfg = load_instance_config()
    role = current_role()
    if role != "live":
        message = f"skip: current role is {role}, not live"
        write_watcher_status(instance_cfg, "skipped", message, applied=False)
        print(f"[WATCHER] {message}")
        return 0
    applied, message = apply_approved_config(instance_cfg)
    write_watcher_status(instance_cfg, "ok", message, applied=applied)
    if applied:
        cfg = load_json(STATE_DIR / "bot_config.json", {})
        msg_lines = [
            f"[A 라이브적용] 전략 적용 완료 | {now_str()}",
            f"인스턴스: {instance_cfg.get('instance_name')} ({role})",
            f"전략: {cfg.get('strategy_names', 'N/A')}",
            f"레짐: {cfg.get('regime_rule', 'N/A')}",
            f"적용시각: {cfg.get('applied_at', '')}",
        ]
        send_discord_message("\n".join(msg_lines))
    print(f"[WATCHER] {message}")
    return 0


def run_loop(poll_seconds: int) -> int:
    print(f"[WATCHER] starting approved config watcher | role={current_role()} | poll={poll_seconds}s")
    while True:
        try:
            run_once()
        except Exception as exc:
            instance_cfg = load_instance_config()
            write_watcher_status(instance_cfg, "error", str(exc), applied=False)
            send_discord_message(
                "\n".join(
                    [
                        f"[A 라이브적용] 감시기 오류 | {now_str()}",
                        f"인스턴스: {instance_cfg.get('instance_name')} ({instance_cfg.get('instance_role')})",
                        f"오류: {exc}",
                    ]
                )
            )
            print(f"[WATCHER] error: {exc}")
        time.sleep(poll_seconds)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Watch approved_bot_config.json and deploy it on live instance.")
    parser.add_argument("--once", action="store_true", help="run a single deployment check and exit")
    parser.add_argument("--poll-seconds", type=int, default=DEFAULT_POLL_SECONDS, help="poll interval for loop mode")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    if args.once:
        return run_once()
    return run_loop(args.poll_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
