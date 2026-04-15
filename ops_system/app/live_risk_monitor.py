from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

try:
    from discord_notify import send_discord_message
    from instance_config import current_role, load_instance_config
    from ops_paths import CONFIG_DIR, REPORTS_DIR, STATE_DIR
    from strategy_engine import normalize_strategy_config
except ModuleNotFoundError:
    from .discord_notify import send_discord_message
    from .instance_config import current_role, load_instance_config
    from .ops_paths import CONFIG_DIR, REPORTS_DIR, STATE_DIR
    from .strategy_engine import normalize_strategy_config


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


def load_policy() -> dict:
    defaults = {
        "enabled": True,
        "max_consecutive_losses": 3,
        "max_daily_seed_loss_pct": -5.0,
        "max_post_apply_seed_loss_pct": -6.0,
        "min_exit_trades_after_apply": 2,
        "rollback_on_breach": True,
    }
    loaded = load_json(CONFIG_DIR / "live_risk_policy.json", {})
    return {**defaults, **loaded}


def parse_timestamp(value: str) -> datetime | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(value), fmt)
        except ValueError:
            continue
    return None


def exit_rows_after_apply(history: list[dict], strategy_name: str, applied_at: datetime | None) -> list[dict]:
    rows = []
    for item in history:
        if not str(item.get("action", "")).startswith("EXIT_"):
            continue
        if item.get("strategy_names") != strategy_name:
            continue
        ts = parse_timestamp(item.get("timestamp", ""))
        if applied_at and ts and ts < applied_at:
            continue
        rows.append(item)
    rows.sort(key=lambda row: row.get("timestamp", ""))
    return rows


def consecutive_losses(rows: list[dict]) -> int:
    count = 0
    for row in reversed(rows):
        pnl = float(row.get("realized_pnl", 0) or 0)
        if pnl < 0:
            count += 1
        else:
            break
    return count


def post_apply_seed_change(rows: list[dict]) -> float:
    total = 0.0
    for row in rows:
        total += float(row.get("seed_change_pct", 0) or 0)
    return round(total, 4)


def today_seed_change(rows: list[dict]) -> float:
    today = datetime.now().date()
    total = 0.0
    for row in rows:
        ts = parse_timestamp(row.get("timestamp", ""))
        if ts and ts.date() == today:
            total += float(row.get("seed_change_pct", 0) or 0)
    return round(total, 4)


def latest_deployment(history: list[dict], current_cfg: dict) -> dict | None:
    token = current_cfg.get("deployment_token")
    if token:
        for item in reversed(history):
            if item.get("deployment_token") == token:
                return item
    return history[-1] if history else None


def rollback(instance_cfg: dict, current_cfg: dict, deployment_entry: dict) -> tuple[bool, str]:
    previous_cfg = deployment_entry.get("previous_config") or {}
    if not previous_cfg:
        return False, "previous_config missing"
    rollback_cfg = normalize_strategy_config(dict(previous_cfg), include_metadata=True)
    rollback_cfg["applied_at"] = now_str()
    rollback_cfg["tracking_started_at"] = rollback_cfg["applied_at"]
    rollback_cfg["applied_by"] = "live_risk_monitor"
    rollback_cfg["rollback_from"] = current_cfg.get("strategy_names", "")
    rollback_cfg["rollback_reason"] = "risk_policy_breach"
    save_json(STATE_DIR / "bot_config.json", rollback_cfg)

    deployment_history_path = Path(instance_cfg["deployment_history_file"])
    history = load_json(deployment_history_path, [])
    history.append(
        {
            "deployed_at": now_str(),
            "deployment_token": f"rollback|{now_str()}|{rollback_cfg.get('strategy_names','')}",
            "approval_source": "live_risk_monitor",
            "strategy_names": rollback_cfg.get("strategy_names", ""),
            "trend_strategy_key": rollback_cfg.get("trend_strategy_key", ""),
            "box_strategy_key": rollback_cfg.get("box_strategy_key", ""),
            "regime_rule": rollback_cfg.get("regime_rule", ""),
            "previous_config": current_cfg,
            "deployed_config": rollback_cfg,
            "rollback": True,
        }
    )
    save_json(deployment_history_path, history[-200:])
    return True, f"rolled back to {rollback_cfg.get('strategy_names', 'N/A')}"


def evaluate_and_maybe_rollback() -> dict:
    instance_cfg = load_instance_config()
    policy = load_policy()
    role = current_role()
    status_path = REPORTS_DIR / "live_risk_monitor_status.json"
    if role != "live":
        payload = {"status": "skipped", "checked_at": now_str(), "message": f"role is {role}"}
        save_json(status_path, payload)
        return payload
    if not policy.get("enabled", True):
        payload = {"status": "disabled", "checked_at": now_str(), "message": "policy disabled"}
        save_json(status_path, payload)
        return payload

    current_cfg = load_json(STATE_DIR / "bot_config.json", {})
    trade_history = load_json(STATE_DIR / "trade_history.json", [])
    deployment_history = load_json(Path(instance_cfg["deployment_history_file"]), [])
    applied_at = parse_timestamp(current_cfg.get("applied_at", ""))
    strategy_name = current_cfg.get("strategy_names", "")
    rows = exit_rows_after_apply(trade_history, strategy_name, applied_at)
    consec = consecutive_losses(rows)
    post_apply_seed = post_apply_seed_change(rows)
    today_seed = today_seed_change(rows)
    breach_reason = ""

    if consec >= int(policy.get("max_consecutive_losses", 3)):
        breach_reason = f"consecutive_losses >= {policy.get('max_consecutive_losses', 3)}"
    elif today_seed <= float(policy.get("max_daily_seed_loss_pct", -5.0)):
        breach_reason = f"today_seed_change <= {policy.get('max_daily_seed_loss_pct', -5.0)}"
    elif len(rows) >= int(policy.get("min_exit_trades_after_apply", 2)) and post_apply_seed <= float(
        policy.get("max_post_apply_seed_loss_pct", -6.0)
    ):
        breach_reason = f"post_apply_seed_change <= {policy.get('max_post_apply_seed_loss_pct', -6.0)}"

    payload = {
        "status": "ok",
        "checked_at": now_str(),
        "strategy_names": strategy_name,
        "applied_at": current_cfg.get("applied_at", ""),
        "exit_trades_after_apply": len(rows),
        "consecutive_losses": consec,
        "post_apply_seed_change_pct": post_apply_seed,
        "today_seed_change_pct": today_seed,
        "breach_reason": breach_reason,
        "rolled_back": False,
    }

    if breach_reason and policy.get("rollback_on_breach", True):
        latest = latest_deployment(deployment_history, current_cfg)
        ok, message = rollback(instance_cfg, current_cfg, latest or {})
        payload["rolled_back"] = ok
        payload["rollback_message"] = message
        payload["status"] = "rollback" if ok else "breach"
        send_discord_message(
            "\n".join(
                [
                    f"[A 리스크모니터] {payload['status'].upper()} | {now_str()}",
                    f"전략: {strategy_name}",
                    f"사유: {breach_reason}",
                    f"연속손실: {consec}",
                    f"적용후 seed 변화: {post_apply_seed:+.2f}%",
                    f"당일 seed 변화: {today_seed:+.2f}%",
                    f"결과: {message}",
                ]
            )
        )

    save_json(status_path, payload)
    return payload


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Monitor live performance and roll back on policy breach.")
    parser.add_argument("--once", action="store_true", help="run a single risk evaluation and exit")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    parse_args(argv or sys.argv[1:])
    payload = evaluate_and_maybe_rollback()
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
