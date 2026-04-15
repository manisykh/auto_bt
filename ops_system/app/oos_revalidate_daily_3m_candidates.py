from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd

import optimizer
try:
    from candidate_universe import resolve_master_path
    from ops_paths import ROOT_DIR, STATE_DIR, REPORTS_DIR
    from instance_config import load_instance_config
    from research_schedule import load_research_schedule
except ModuleNotFoundError:
    from .candidate_universe import resolve_master_path
    from .ops_paths import ROOT_DIR, STATE_DIR, REPORTS_DIR
    from .instance_config import load_instance_config
    from .research_schedule import load_research_schedule


SOURCE_ROOT = ROOT_DIR
BOT_CONFIG_FILE = STATE_DIR / "bot_config.json"
OUT_JSON = REPORTS_DIR / "oos_revalidation_daily_candidates.json"
OUT_MD = REPORTS_DIR / "oos_revalidation_daily_candidates.md"
OUT_SUMMARY_MD = REPORTS_DIR / "oos_revalidation_daily_candidates_summary.md"

DATA_BY_TF = {
    "3m": SOURCE_ROOT / "regime_audit_cache" / "3m_14d_latest.csv",
    "5m": SOURCE_ROOT / "regime_audit_cache" / "5m_180d.csv",
    "15m": SOURCE_ROOT / "regime_audit_cache" / "15m_365d.csv",
    "30m": SOURCE_ROOT / "regime_audit_cache" / "30m_400d.csv",
    "1h": SOURCE_ROOT / "regime_audit_cache" / "1h_540d.csv",
    "4h": SOURCE_ROOT / "regime_audit_cache" / "4h_720d.csv",
    "1d": SOURCE_ROOT / "regime_audit_cache" / "1d_900d.csv",
}


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def build_display_name(params: dict) -> str:
    trend = str(params.get("trend_strategy_key", "")).split("/")[-1] or "?"
    box = str(params.get("box_strategy_key", "")).split("/")[-1] or "?"
    return f"{trend} + {box}"


def adapt_config_for_timeframe(cfg: dict, timeframe: str) -> dict:
    adapted = dict(cfg or {})
    adapted["timeframe"] = timeframe
    return adapted


def pick_top_candidates(master: dict, timeframe: str, limit: int = 3) -> list[dict]:
    rows = []
    for res in master.get("results", []):
        best = res.get("best") or {}
        params = best.get("params") or {}
        if params.get("timeframe") != timeframe:
            continue
        rows.append(best)
    ranked = sorted(
        rows,
        key=lambda item: (
            float(item.get("robust_score", item.get("score", 0)) or 0),
            float(item.get("score", 0) or 0),
        ),
        reverse=True,
    )
    seen = set()
    picked = []
    for item in ranked:
        params = item.get("params") or {}
        key = (params.get("trend_strategy_key"), params.get("box_strategy_key"), params.get("timeframe"))
        if key in seen:
            continue
        seen.add(key)
        picked.append(params)
        if len(picked) >= limit:
            break
    return picked


def run_window(df: pd.DataFrame, cfg: dict, cutoff: pd.Timestamp) -> dict:
    sub = df[df["ts"] >= cutoff].copy()
    trades, equity, final_cap = optimizer.run_backtest(sub, cfg)
    stats = optimizer.calc_stats(trades, equity, cfg.get("initial_capital", 5000), final_cap)
    if stats is None:
        stats = {"total": 0, "win_rate": 0, "profit_factor": 0, "roi": 0, "max_drawdown": 0}
    return {
        "from": sub["ts"].min().strftime("%Y-%m-%d %H:%M:%S") if not sub.empty else "",
        "to": sub["ts"].max().strftime("%Y-%m-%d %H:%M:%S") if not sub.empty else "",
        "candles": int(len(sub)),
        "stats": stats,
    }


def build_windows(df: pd.DataFrame, windows_cfg: dict) -> list[tuple[str, pd.Timestamp]]:
    anchor_label = str(windows_cfg.get("anchor_label", "since_manual_anchor"))
    anchor_timestamp = pd.Timestamp(str(windows_cfg.get("anchor_timestamp", "2026-04-11 18:53:00")))
    recent_days = [int(item) for item in windows_cfg.get("recent_days", [7, 14]) if int(item) > 0]
    windows = [(anchor_label, anchor_timestamp)]
    for days in recent_days:
        windows.append((f"last_{days}d", df["ts"].max() - pd.Timedelta(days=days)))
    return windows


def evaluate_timeframe(timeframe: str, current_cfg: dict, windows_cfg: dict, candidate_limit: int) -> dict:
    data_path = DATA_BY_TF.get(timeframe)
    if not data_path or not data_path.exists():
        return {"status": "missing_data", "timeframe": timeframe, "data_file": str(data_path) if data_path else ""}

    df = pd.read_csv(data_path)
    df["ts"] = pd.to_datetime(df["ts"])
    windows = build_windows(df, windows_cfg)

    strategies = []
    strategies.append(("현재 라이브", adapt_config_for_timeframe(current_cfg, timeframe)))

    master_path = resolve_master_path(timeframe)
    if master_path and master_path.exists():
        master = load_json(master_path)
        for idx, params in enumerate(pick_top_candidates(master, timeframe, limit=candidate_limit), start=1):
            strategies.append((f"후보{idx} {build_display_name(params)}", params))
    elif not strategies:
        return {
            "status": "missing_candidates",
            "timeframe": timeframe,
            "data_file": str(data_path),
            "master_file": str(master_path) if master_path else "",
        }

    rows = []
    for strategy_name, cfg in strategies:
        for window_name, cutoff in windows:
            result = run_window(df, cfg, cutoff)
            rows.append(
                {
                    "timeframe": timeframe,
                    "strategy": strategy_name,
                    "window": window_name,
                    "cutoff": cutoff.strftime("%Y-%m-%d %H:%M:%S"),
                    "from": result["from"],
                    "to": result["to"],
                    "candles": result["candles"],
                    "trend_strategy_key": cfg.get("trend_strategy_key"),
                    "box_strategy_key": cfg.get("box_strategy_key"),
                    "regime_rule": cfg.get("regime_rule"),
                    "config": cfg,
                    "stats": result["stats"],
                }
            )

    return {
        "status": "ok",
        "timeframe": timeframe,
        "data_file": str(data_path),
        "master_file": str(master_path) if master_path else "",
        "data_range": {
            "from": df["ts"].min().strftime("%Y-%m-%d %H:%M:%S"),
            "to": df["ts"].max().strftime("%Y-%m-%d %H:%M:%S"),
        },
        "configured_windows": {
            "anchor_label": windows_cfg.get("anchor_label", "since_manual_anchor"),
            "anchor_timestamp": str(windows_cfg.get("anchor_timestamp", "2026-04-11 18:53:00")),
            "recent_days": [int(item) for item in windows_cfg.get("recent_days", [7, 14]) if int(item) > 0],
        },
        "current_live_timeframe": current_cfg.get("timeframe"),
        "rows": rows,
    }


def write_markdown(path: Path, payload: dict) -> None:
    lines = [
        "# Daily OOS Revalidation",
        "",
        f"- 생성 시각: `{payload['generated_at']}`",
        f"- primary timeframe: `{payload['primary_timeframe']}`",
        f"- shadow timeframes: `{', '.join(payload['shadow_timeframes']) if payload['shadow_timeframes'] else '-'}`",
        "",
    ]
    for tf in payload["timeframes"]:
        block = payload["timeframes"][tf]
        lines.append(f"## {tf}")
        lines.append("")
        lines.append(f"- status: `{block.get('status', 'unknown')}`")
        if block.get("status") != "ok":
            lines.append("")
            continue
        lines.append("| 전략 | 구간 | ROI | WR | PF | MDD | Trades |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|")
        for row in block["rows"]:
            stats = row["stats"]
            lines.append(
                f"| {row['strategy']} | {row['window']} | {stats.get('roi', 0):+.2f}% | "
                f"{stats.get('win_rate', 0):.2f}% | {stats.get('profit_factor', 0):.3f} | "
                f"{stats.get('max_drawdown', 0):.2f}% | {stats.get('total', 0)} |"
            )
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def write_summary_markdown(path: Path, payload: dict) -> None:
    lines = [
        "# Daily OOS Summary",
        "",
        f"- 생성 시각: `{payload['generated_at']}`",
        f"- primary timeframe: `{payload['primary_timeframe']}`",
        "",
        "## Timeframes",
        "",
    ]
    for tf in payload["timeframes"]:
        block = payload["timeframes"][tf]
        lines.append(f"- `{tf}`: status `{block.get('status', 'unknown')}`")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    instance_cfg = load_instance_config()
    daily_cfg = load_research_schedule().get("daily", {})
    current_cfg = load_json(BOT_CONFIG_FILE)
    primary_tf = daily_cfg.get("primary_timeframe") or current_cfg.get("timeframe", "15m")
    shadow_tfs = [tf for tf in daily_cfg.get("shadow_timeframes", []) if tf and tf != primary_tf]
    candidate_limit = int(daily_cfg.get("candidate_limit", 3))
    targets = [primary_tf, *shadow_tfs]

    payload = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "instance_role": instance_cfg.get("instance_role"),
        "instance_name": instance_cfg.get("instance_name"),
        "primary_timeframe": primary_tf,
        "shadow_timeframes": shadow_tfs,
        "candidate_limit": candidate_limit,
        "timeframes": {},
    }
    for tf in targets:
        payload["timeframes"][tf] = evaluate_timeframe(tf, current_cfg, daily_cfg.get("windows", {}), candidate_limit)

    save_json(OUT_JSON, payload)
    write_markdown(OUT_MD, payload)
    write_summary_markdown(OUT_SUMMARY_MD, payload)


if __name__ == "__main__":
    main()
