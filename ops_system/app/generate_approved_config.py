from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

try:
    from instance_config import current_role, load_instance_config
    from ops_paths import CONFIG_DIR
except ModuleNotFoundError:
    from .instance_config import current_role, load_instance_config
    from .ops_paths import CONFIG_DIR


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


def load_approval_policy() -> dict:
    default = {
        "score_weights": {
            "since_0411_1853": 0.45,
            "last_7d": 0.35,
            "last_14d": 0.20,
        },
        "score_caps": {
            "roi_abs_cap": 20.0,
            "profit_factor_cap": 3.0,
            "max_drawdown_cap": 25.0,
            "trade_count_cap": 5,
        },
        "score_components": {
            "roi": 0.45,
            "profit_factor": 0.25,
            "max_drawdown": 0.20,
            "trade_count": 0.10,
        },
        "eligibility": {
            "last_7d_min_trades": 3,
            "last_7d_min_roi": 0.0,
            "last_7d_min_profit_factor": 1.1,
            "last_7d_min_max_drawdown": -15.0,
            "last_7d_min_roi_edge_vs_current": 0.0,
            "last_7d_min_pf_edge_vs_current": 0.0,
            "recent_window_require_edge_if_trades_exist": True,
        },
    }
    path = CONFIG_DIR / "approval_policy.json"
    loaded = load_json(path, {})
    policy = dict(default)
    for key in ("score_weights", "score_caps", "score_components", "eligibility"):
        policy[key] = {**default.get(key, {}), **loaded.get(key, {})}
    return policy


def group_rows_by_strategy(rows: list[dict]) -> dict[str, dict]:
    grouped = {}
    for row in rows:
        strategy = row["strategy"]
        grouped.setdefault(strategy, {"strategy": strategy, "windows": {}, "config": row.get("config", {})})
        grouped[strategy]["windows"][row["window"]] = row
        if row.get("config"):
            grouped[strategy]["config"] = row["config"]
    return grouped


def classify_windows(window_map: dict[str, dict]) -> tuple[str | None, list[str]]:
    anchor = None
    rolling = []
    for window in window_map:
        if window.startswith("last_") and window.endswith("d"):
            rolling.append(window)
        elif anchor is None:
            anchor = window
    rolling.sort(key=lambda name: int(name.split("_")[1][:-1]) if name.split("_")[1][:-1].isdigit() else 9999)
    return anchor, rolling


def effective_score_weights(group: dict, policy: dict) -> dict[str, float]:
    declared = policy["score_weights"]
    available = set(group.get("windows", {}).keys())
    selected = {key: float(value) for key, value in declared.items() if key in available}
    if selected:
        total = sum(selected.values()) or 1.0
        return {key: value / total for key, value in selected.items()}

    anchor, rolling = classify_windows(group.get("windows", {}))
    ordered = ([anchor] if anchor else []) + rolling
    defaults = [0.45, 0.35, 0.20]
    if not ordered:
        return {}
    weights = {}
    for idx, key in enumerate(ordered):
        weights[key] = defaults[idx] if idx < len(defaults) else 0.0
    total = sum(weights.values()) or 1.0
    return {key: value / total for key, value in weights.items()}


def score_strategy(group: dict, policy: dict) -> float:
    weights = effective_score_weights(group, policy)
    caps = policy["score_caps"]
    components = policy["score_components"]
    total = 0.0
    for window, weight in weights.items():
        row = group["windows"].get(window, {})
        stats = row.get("stats", {})
        roi = float(stats.get("roi", 0))
        pf = float(stats.get("profit_factor", 0))
        mdd = float(stats.get("max_drawdown", 0))
        trades = int(stats.get("total", 0))
        roi_cap = float(caps.get("roi_abs_cap", 20.0))
        pf_cap = float(caps.get("profit_factor_cap", 3.0))
        dd_cap = float(caps.get("max_drawdown_cap", 25.0))
        trade_cap = max(int(caps.get("trade_count_cap", 5)), 1)
        roi_n = min(max(roi, -roi_cap), roi_cap) / roi_cap
        pf_n = min(pf, pf_cap) / pf_cap
        dd_n = max(0.0, 1.0 - abs(mdd) / dd_cap)
        trade_n = min(trades / trade_cap, 1.0)
        total += weight * (
            roi_n * float(components.get("roi", 0.45))
            + pf_n * float(components.get("profit_factor", 0.25))
            + dd_n * float(components.get("max_drawdown", 0.20))
            + trade_n * float(components.get("trade_count", 0.10))
        )
    return round(total, 6)


def eligible_candidate(candidate: dict, current: dict, policy: dict) -> tuple[bool, str]:
    rule = policy["eligibility"]
    anchor_window, rolling_windows = classify_windows(candidate["windows"])
    reference_window = "last_7d" if "last_7d" in candidate["windows"] else (rolling_windows[0] if rolling_windows else anchor_window)
    c7 = candidate["windows"].get(reference_window, {}).get("stats", {})
    cur7 = current["windows"].get(reference_window, {}).get("stats", {})
    since = candidate["windows"].get(anchor_window or reference_window, {}).get("stats", {})

    if int(c7.get("total", 0)) < int(rule.get("last_7d_min_trades", 3)):
        return False, f"last_7d trades < {rule.get('last_7d_min_trades', 3)}"
    if float(c7.get("roi", 0)) <= float(rule.get("last_7d_min_roi", 0.0)):
        return False, f"last_7d roi <= {rule.get('last_7d_min_roi', 0.0)}"
    if float(c7.get("profit_factor", 0)) < float(rule.get("last_7d_min_profit_factor", 1.1)):
        return False, f"last_7d pf < {rule.get('last_7d_min_profit_factor', 1.1)}"
    if float(c7.get("max_drawdown", 0)) < float(rule.get("last_7d_min_max_drawdown", -15.0)):
        return False, f"last_7d mdd < {rule.get('last_7d_min_max_drawdown', -15.0)}"
    roi_edge = float(rule.get("last_7d_min_roi_edge_vs_current", 0.0))
    pf_edge = float(rule.get("last_7d_min_pf_edge_vs_current", 0.0))
    if float(c7.get("roi", 0)) < float(cur7.get("roi", 0)) + roi_edge:
        return False, "not better than current on last_7d roi"
    if float(c7.get("profit_factor", 0)) < float(cur7.get("profit_factor", 0)) + pf_edge:
        return False, "not better than current on last_7d pf"
    current_anchor = current["windows"].get(anchor_window or reference_window, {}).get("stats", {})
    if bool(rule.get("recent_window_require_edge_if_trades_exist", True)) and int(since.get("total", 0)) > 0 and float(since.get("roi", 0)) <= float(
        current_anchor.get("roi", 0)
    ):
        return False, "recent window not better than current"
    return True, "eligible"


def build_candidate_rankings(groups: dict[str, dict], current_name: str, policy: dict) -> list[dict]:
    rankings = []
    for strategy, group in groups.items():
        rankings.append(
            {
                "strategy": strategy,
                "score": score_strategy(group, policy),
                "is_current": strategy == current_name,
                "windows": {
                    window: row.get("stats", {})
                    for window, row in group["windows"].items()
                },
                "config": group.get("config", {}),
            }
        )
    rankings.sort(key=lambda item: item["score"], reverse=True)
    return rankings


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate approved_bot_config.json from OOS revalidation report.")
    parser.add_argument("--allow-live", action="store_true", help="allow execution even if instance_role is live")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    role = current_role()
    if role != "research" and not args.allow_live:
        print(f"[APPROVER] skip: current role is {role}, not research")
        return 0

    instance_cfg = load_instance_config()
    reports_dir = Path(instance_cfg["reports_dir"])
    state_dir = Path(instance_cfg["state_dir"])
    shared_dir = Path(instance_cfg["shared_dir"])

    oos_path = reports_dir / "oos_revalidation_daily_candidates.json"
    oos_payload = load_json(oos_path, {})
    policy = load_approval_policy()
    primary_tf = oos_payload.get("primary_timeframe")
    tf_block = (oos_payload.get("timeframes") or {}).get(primary_tf, {})
    if tf_block.get("status") != "ok":
        print(f"[APPROVER] primary timeframe block not ready: {tf_block.get('status', 'missing')}")
        return 1
    rows = tf_block.get("rows", [])
    if not rows:
        print("[APPROVER] no OOS rows found")
        return 1

    grouped = group_rows_by_strategy(rows)
    current_name = "현재 라이브"
    if current_name not in grouped:
        print("[APPROVER] current live strategy row missing")
        return 1

    rankings = build_candidate_rankings(grouped, current_name, policy)
    current_group = grouped[current_name]

    chosen = None
    reasons = {}
    for item in rankings:
        if item["is_current"]:
            continue
        candidate_group = grouped[item["strategy"]]
        ok, reason = eligible_candidate(candidate_group, current_group, policy)
        reasons[item["strategy"]] = reason
        if ok:
            chosen = item
            break

    candidate_rankings_payload = {
        "status": "generated",
        "generated_at": now_str(),
        "source": str(oos_path),
        "timeframe": primary_tf,
        "instance_role": role,
        "instance_name": instance_cfg.get("instance_name"),
        "current_strategy": current_name,
        "approval_policy": policy,
        "candidates": [
            {
                **item,
                "approval_reason": reasons.get(item["strategy"], "current" if item["is_current"] else ""),
            }
            for item in rankings
        ],
    }
    save_json(Path(instance_cfg["candidate_rankings_file"]), candidate_rankings_payload)

    approved_path = Path(instance_cfg["approved_config_file"])
    if chosen is None:
        approved_payload = {
            "status": "no_change",
            "approved_at": "",
            "approved_by": "generate_approved_config",
            "source": str(oos_path),
            "timeframe": primary_tf,
            "reason": "no eligible candidate outperformed current strategy",
            "config": {},
        }
        save_json(approved_path, approved_payload)
        print("[APPROVER] no eligible candidate")
        return 0

    approved_payload = {
        "status": "approved",
        "approved_at": now_str(),
        "approved_by": "generate_approved_config",
        "source": str(oos_path),
        "timeframe": primary_tf,
        "reason": reasons.get(chosen["strategy"], "eligible"),
        "strategy": chosen["strategy"],
        "score": chosen["score"],
        "config": chosen["config"],
    }
    save_json(approved_path, approved_payload)
    print(f"[APPROVER] approved: {chosen['strategy']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
