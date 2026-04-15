from __future__ import annotations

import argparse
import json
import math
import traceback
from datetime import datetime
from pathlib import Path

import optimizer


ROOT = Path("/home/ubuntu/crypto_bot")
TO_DISCORD = ROOT / "to_discord"
OUT_DIR = ROOT / "revalidation_work"

SOURCE_FILES = {
    "1030": ROOT / "backtest_work_1030" / "strategy_combo_backtest_results_until_20260408_1030_kst.json",
    "1230": ROOT / "backtest_work_1230" / "strategy_combo_backtest_results_until_20260408_1230_kst.json",
    "1430": ROOT / "backtest_work_1430" / "strategy_combo_backtest_results_until_20260408_1430_kst.json",
}

WINDOW_DAYS = [30, 80, 180, 365]
COST_MULTIPLIERS = [1.0, 2.0, 3.0]


def now_kst() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S KST")


def save_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    tmp.replace(path)


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def score_stats(stats: dict) -> float:
    roi_n = min(max(float(stats.get("roi", 0)), -100), 250) / 250
    wr_n = float(stats.get("win_rate", 0)) / 100
    pf_n = min(float(stats.get("profit_factor", 0)), 4.0) / 4.0
    dd = abs(float(stats.get("max_drawdown", 0)))
    dd_n = max(0.0, 1.0 - dd / 100.0)
    trade_count = int(stats.get("total", 0))
    trade_n = min(trade_count / 80.0, 1.0)
    conflict_pct = float(stats.get("same_bar_conflict_pct", 0))
    return roi_n * 0.38 + wr_n * 0.17 + pf_n * 0.20 + dd_n * 0.20 + trade_n * 0.05 - conflict_pct / 1000


def summarize_candidate(original_rank: int, original: dict, scenarios: list[dict]) -> dict:
    valid = [s for s in scenarios if s.get("stats")]
    base = next(
        (
            s for s in valid
            if s.get("days") == 80 and float(s.get("cost_multiplier", 0)) == 1.0
        ),
        valid[0] if valid else None,
    )
    if not valid:
        return {
            "original_rank": original_rank,
            "params": original.get("params", {}),
            "scenarios": scenarios,
            "robust_score": -999,
            "valid_scenarios": 0,
            "base_stats": {},
        }

    rois = [float(s["stats"].get("roi", 0)) for s in valid]
    pfs = [float(s["stats"].get("profit_factor", 0)) for s in valid]
    mdds = [float(s["stats"].get("max_drawdown", 0)) for s in valid]
    trades = [int(s["stats"].get("total", 0)) for s in valid]
    pass_count = sum(
        1 for s in valid
        if float(s["stats"].get("roi", 0)) > 0
        and float(s["stats"].get("profit_factor", 0)) >= 1.2
        and float(s["stats"].get("max_drawdown", 0)) >= -60
        and int(s["stats"].get("total", 0)) >= 10
    )
    scenario_scores = [score_stats(s["stats"]) for s in valid]
    robust_score = (
        sum(scenario_scores) / len(scenario_scores)
        + pass_count / max(len(scenarios), 1) * 0.15
        + min(rois) / 1000
        - abs(min(mdds)) / 1000
    )

    return {
        "original_rank": original_rank,
        "original_score": original.get("score"),
        "params": original.get("params", {}),
        "base_stats": base.get("stats", {}) if base else {},
        "valid_scenarios": len(valid),
        "pass_count": pass_count,
        "avg_roi": round(sum(rois) / len(rois), 2),
        "min_roi": round(min(rois), 2),
        "avg_pf": round(sum(pfs) / len(pfs), 3),
        "min_pf": round(min(pfs), 3),
        "worst_mdd": round(min(mdds), 2),
        "min_trades": min(trades),
        "robust_score": round(robust_score, 6),
        "scenarios": scenarios,
    }


def format_params(params: dict) -> str:
    keys = [
        "trend_strategy_key",
        "box_strategy_key",
        "regime_rule",
        "indicator_period",
        "adx_threshold",
        "di_gap_threshold",
        "dx_threshold",
        "tr_multiplier",
        "trend_tp",
        "trend_sl",
        "rsi_long_entry",
        "rsi_short_entry",
        "box_sl_buffer",
        "box_min_tp_dist",
        "leverage",
        "risk_percent",
        "use_candle_filter",
        "st_multiplier",
        "bb_multiplier",
        "kc_multiplier",
        "ema_short",
        "ema_long",
        "atr_sl_mult",
        "macd_fast",
        "macd_slow",
        "macd_signal_period",
        "stoch_k",
        "stoch_d",
        "stoch_ob",
        "stoch_os",
        "atr_ch_mult",
        "atr_low_pct",
        "dc_period",
        "vol_mult",
        "div_swing_order",
        "div_lookback",
        "div_cooldown",
    ]
    return ", ".join(f"{k}={params.get(k)}" for k in keys if k in params)


def write_summary(path: Path, payload: dict) -> None:
    lines = [
        f"# 저장 결과 Top 10 재검증 요약 - {payload['label']}",
        "",
        f"- 상태: {payload['status']}",
        f"- 시작: {payload['started_at']}",
        f"- 마지막 갱신: {payload['updated_at']}",
        f"- 원본 파일: `{payload['source_file']}`",
        f"- 검증 대상: 원본 Top {payload['source_top_n']} 중 {payload['evaluated']}개",
        f"- 검증 구간: {', '.join(str(d) + '일' for d in payload['window_days'])}",
        f"- 비용 스트레스: {', '.join(str(x) + 'x' for x in payload['cost_multipliers'])}",
        f"- 총 시나리오: {payload['completed_scenarios']}/{payload['total_scenarios']}",
        "",
        "## Revalidated Top 10",
        "",
        "| Rank | Original | Robust | Base ROI | Base WR | Base PF | Base MDD | Base Trades | Avg ROI | Min ROI | Avg PF | Worst MDD | Pass | Strategy |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for rank, item in enumerate(payload["top10"], start=1):
        base = item.get("base_stats", {})
        params = item.get("params", {})
        strategy = f"{params.get('trend_strategy_key')} + {params.get('box_strategy_key')}"
        lines.append(
            f"| {rank} | {item.get('original_rank')} | {item.get('robust_score', 0):.4f} | "
            f"{base.get('roi', 0):+.2f}% | {base.get('win_rate', 0):.2f}% | "
            f"{base.get('profit_factor', 0):.3f} | {base.get('max_drawdown', 0):.2f}% | "
            f"{base.get('total', 0)} | {item.get('avg_roi', 0):+.2f}% | {item.get('min_roi', 0):+.2f}% | "
            f"{item.get('avg_pf', 0):.3f} | {item.get('worst_mdd', 0):.2f}% | "
            f"{item.get('pass_count', 0)}/{item.get('valid_scenarios', 0)} | {strategy} |"
        )

    lines.extend(["", "## Rank 1 Params", "", "```text"])
    if payload["top10"]:
        lines.append(format_params(payload["top10"][0].get("params", {})))
    lines.extend(["```", ""])

    if payload.get("errors"):
        lines.extend(["## Errors", ""])
        for err in payload["errors"][:20]:
            lines.append(f"- {err}")
        lines.append("")

    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("\n".join(lines), encoding="utf-8")
    tmp.replace(path)


def evaluate_source(label: str, source_file: Path, datasets: dict[int, object], args) -> dict:
    source = load_json(source_file)
    candidates = source.get("top", [])[: args.top_n]
    started_at = now_kst()
    total_scenarios = len(candidates) * len(WINDOW_DAYS) * len(COST_MULTIPLIERS)
    payload = {
        "label": label,
        "status": "running",
        "started_at": started_at,
        "updated_at": started_at,
        "source_file": str(source_file),
        "source_status": source.get("status"),
        "source_top_n": len(source.get("top", [])),
        "evaluated": 0,
        "window_days": WINDOW_DAYS,
        "cost_multipliers": COST_MULTIPLIERS,
        "total_scenarios": total_scenarios,
        "completed_scenarios": 0,
        "errors": [],
        "results": [],
        "top10": [],
    }

    work_json = OUT_DIR / f"revalidation_{label}_top10_result.json"
    work_md = OUT_DIR / f"revalidation_{label}_top10_summary.md"
    discord_json = TO_DISCORD / f"revalidation_{label}_top10_result.json"
    discord_md = TO_DISCORD / f"revalidation_{label}_top10_summary.md"

    save_json(work_json, payload)
    write_summary(work_md, payload)

    for original_rank, candidate in enumerate(candidates, start=1):
        scenarios = []
        base_params = dict(candidate.get("params", {}))
        for days in WINDOW_DAYS:
            raw_df = datasets[days]
            for cost_multiplier in COST_MULTIPLIERS:
                params = dict(base_params)
                params["fee_rate"] = float(params.get("fee_rate", 0.0004)) * cost_multiplier
                params["slippage"] = float(params.get("slippage", 0.0005)) * cost_multiplier
                try:
                    trades, equity, final_cap = optimizer.run_backtest(raw_df, params)
                    stats = optimizer.calc_stats(trades, equity, params.get("initial_capital", 5000), final_cap)
                    if stats is None:
                        stats = {
                            "total": 0,
                            "roi": 0,
                            "win_rate": 0,
                            "profit_factor": 0,
                            "max_drawdown": 0,
                        }
                    scenarios.append({
                        "days": days,
                        "cost_multiplier": cost_multiplier,
                        "stats": stats,
                    })
                except Exception as exc:
                    message = f"{label} rank {original_rank} {days}d {cost_multiplier}x: {exc}"
                    payload["errors"].append(message)
                    scenarios.append({
                        "days": days,
                        "cost_multiplier": cost_multiplier,
                        "error": message,
                        "traceback": traceback.format_exc(limit=3),
                    })
                payload["completed_scenarios"] += 1

        item = summarize_candidate(original_rank, candidate, scenarios)
        payload["results"].append(item)
        payload["results"].sort(key=lambda x: x.get("robust_score", -999), reverse=True)
        payload["top10"] = payload["results"][:10]
        payload["evaluated"] += 1
        payload["updated_at"] = now_kst()
        save_json(work_json, payload)
        write_summary(work_md, payload)
        save_json(discord_json, payload)
        write_summary(discord_md, payload)
        print(
            f"[{now_kst()}] {label} candidate {original_rank}/{len(candidates)} "
            f"done; current top robust={payload['top10'][0].get('robust_score') if payload['top10'] else 'n/a'}",
            flush=True,
        )

    payload["status"] = "done"
    payload["updated_at"] = now_kst()
    save_json(work_json, payload)
    write_summary(work_md, payload)
    save_json(discord_json, payload)
    write_summary(discord_md, payload)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--top-n", type=int, default=10)
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    TO_DISCORD.mkdir(parents=True, exist_ok=True)
    print(f"[{now_kst()}] revalidation started", flush=True)

    datasets = {}
    for days in WINDOW_DAYS:
        print(f"[{now_kst()}] fetching {days}d data", flush=True)
        datasets[days] = optimizer.fetch_data("15m", days)
        print(f"[{now_kst()}] fetched {days}d candles={len(datasets[days])}", flush=True)

    combined = {
        "status": "running",
        "started_at": now_kst(),
        "updated_at": now_kst(),
        "sources": {},
    }
    combined_path = TO_DISCORD / "revalidation_all_three_top10_result.json"
    save_json(combined_path, combined)

    for label, path in SOURCE_FILES.items():
        print(f"[{now_kst()}] evaluating source {label}: {path}", flush=True)
        payload = evaluate_source(label, path, datasets, args)
        combined["sources"][label] = {
            "status": payload["status"],
            "summary_file": str(TO_DISCORD / f"revalidation_{label}_top10_summary.md"),
            "result_file": str(TO_DISCORD / f"revalidation_{label}_top10_result.json"),
            "top10": payload["top10"],
        }
        combined["updated_at"] = now_kst()
        save_json(combined_path, combined)

    combined["status"] = "done"
    combined["updated_at"] = now_kst()
    save_json(combined_path, combined)
    print(f"[{now_kst()}] revalidation finished", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
