from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import shutil
import signal
import subprocess
import time
import traceback
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import optimizer
from export_uncovered_strategy_reports import build_xlsx
from strategy_lab import get_filtered_strategy_keys
from strategy_combo_backtest_until_1430kst import (
    compact_params,
    format_elapsed,
    make_candidate,
    params_key,
    save_json,
    score_stats,
)


DEFAULT_OUT_DIR = Path("/home/ubuntu/crypto_bot/daily_trading_3m_work")
DEFAULT_DELIVER_DIR = Path("/home/ubuntu/to_discord")
DEFAULT_TIMEFRAME = "3m"
DEFAULT_SEARCH_DAYS = 90
DEFAULT_VALIDATE_DAYS = 30
DEFAULT_STABILITY_DAYS = 180
STOP_REQUESTED = False


def now_kst() -> datetime:
    return datetime.now()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    parser.add_argument("--deliver-dir", default=str(DEFAULT_DELIVER_DIR))
    parser.add_argument("--seed", type=int, default=20260410)
    parser.add_argument("--per-combo-target", type=int, default=80)
    parser.add_argument("--summary-every", type=int, default=20)
    parser.add_argument("--timeframe", default=DEFAULT_TIMEFRAME)
    parser.add_argument("--search-days", type=int, default=DEFAULT_SEARCH_DAYS)
    parser.add_argument("--validate-days", type=int, default=DEFAULT_VALIDATE_DAYS)
    parser.add_argument("--stability-days", type=int, default=DEFAULT_STABILITY_DAYS)
    parser.add_argument("--progress-step", type=int, default=1)
    parser.add_argument("--session-label", default="daily_3m")
    return parser.parse_args()


def install_signal_handlers() -> None:
    def _handler(signum, _frame):
        global STOP_REQUESTED
        STOP_REQUESTED = True
        print(f"[{now_kst():%Y-%m-%d %H:%M:%S}] stop requested by signal {signum}", flush=True)

    signal.signal(signal.SIGTERM, _handler)
    signal.signal(signal.SIGINT, _handler)


def safe_name(text: str) -> str:
    safe = text.replace("/", "_").replace(" ", "_")
    for ch in "()+[],:.%":
        safe = safe.replace(ch, "")
    while "__" in safe:
        safe = safe.replace("__", "_")
    return safe.strip("_")[:120]


def build_plan(timeframe: str) -> list[dict]:
    trend_keys = get_filtered_strategy_keys("trend")
    box_keys = get_filtered_strategy_keys("box")
    plan = []
    for trend in trend_keys:
        for box in box_keys:
            plan.append(
                {
                    "mode": "integrated",
                    "tf": timeframe,
                    "trend": trend,
                    "box": box,
                }
            )
    return plan


def send_discord_webhook(payload: dict) -> bool:
    url = optimizer.DISCORD_WEBHOOK_URL
    if not url:
        return False
    body = json.dumps(payload, ensure_ascii=False)
    try:
        response = subprocess.run(
            [
                "curl",
                "-sS",
                "-X",
                "POST",
                "-H",
                "Content-Type: application/json",
                "--data",
                body,
                url,
                "-o",
                "/dev/null",
                "-w",
                "%{http_code}",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if response.returncode != 0:
            print(
                f"[{now_kst():%Y-%m-%d %H:%M:%S}] discord webhook curl failed: {response.stderr.strip()}",
                flush=True,
            )
            return False
        status = int((response.stdout or "0").strip() or "0")
        return 200 <= status < 300
    except Exception as exc:
        print(f"[{now_kst():%Y-%m-%d %H:%M:%S}] discord webhook send failed: {exc}", flush=True)
    return False


def send_discord_start(master: dict) -> bool:
    return send_discord_webhook(
        {
            "content": (
                "[3m 데이트레이딩 전략 탐색 시작]\n"
                f"세션: {master['session_label']}\n"
                f"분봉: {master['timeframe']}\n"
                f"탐색/검증/안정성: {master['search_days']}일 / {master['validate_days']}일 / {master['stability_days']}일\n"
                f"전체 케이스: {master['planned_tasks']}\n"
                f"케이스당 탐색: {master['per_combo_target']}개\n"
                f"총 후보 테스트 예정: {master['total_planned_tests']:,}개\n"
                f"시작 시각: {master['started_at']}"
            )
        }
    )


def send_discord_progress(master: dict, percent: int, best: dict | None) -> None:
    lines = [
        f"[3m 데이트레이딩 전략 탐색 진행 {percent}%]",
        f"후보 테스트: {master.get('total_tested', 0):,}/{master.get('total_planned_tests', 0):,}",
        f"완료 케이스: {master['completed_tasks']}/{master['planned_tasks']}",
        (
            f"평가창: 탐색 {master['search_days']}일 / "
            f"검증 {master['validate_days']}일 / 안정성 {master['stability_days']}일"
        ),
    ]
    if best:
        params = best.get("params", {})
        stats_30 = best.get("validation_stats", {})
        stats_180 = best.get("stability_stats", {})
        lines.extend(
            [
                "현재 전체 1위:",
                f"{params.get('trend_strategy_key', '?')} + {params.get('box_strategy_key', '?')}",
                (
                    f"30d ROI {stats_30.get('roi', 0):+.2f}% | "
                    f"30d PF {stats_30.get('profit_factor', 0):.3f} | "
                    f"180d MDD {stats_180.get('max_drawdown', 0):.2f}% | "
                    f"Pass {best.get('pass_count', 0)}/{best.get('valid_scenarios', 0)}"
                ),
            ]
        )
    send_discord_webhook({"content": "\n".join(lines)})


def send_discord_complete(master: dict, deliverables: list[Path]) -> None:
    lines = [
        "[3m 데이트레이딩 전략 탐색 완료]",
        f"상태: {master['status']}",
        f"후보 테스트: {master.get('total_tested', 0):,}/{master.get('total_planned_tests', 0):,}",
        f"완료 케이스: {master['completed_tasks']}/{master['planned_tasks']}",
    ]
    best = master.get("best") or {}
    if best:
        params = best.get("params", {})
        stats_30 = best.get("validation_stats", {})
        stats_180 = best.get("stability_stats", {})
        lines.extend(
            [
                "최종 전체 1위:",
                f"{params.get('trend_strategy_key', '?')} + {params.get('box_strategy_key', '?')}",
                (
                    f"30d ROI {stats_30.get('roi', 0):+.2f}% | "
                    f"30d PF {stats_30.get('profit_factor', 0):.3f} | "
                    f"180d MDD {stats_180.get('max_drawdown', 0):.2f}% | "
                    f"Pass {best.get('pass_count', 0)}/{best.get('valid_scenarios', 0)}"
                ),
            ]
        )
    if deliverables:
        lines.append("산출물:")
        lines.extend(str(path) for path in deliverables)
    send_discord_webhook({"content": "\n".join(lines)})


def slice_recent_days(raw_df, days: int):
    if raw_df.empty:
        return raw_df
    cutoff = raw_df["ts"].max() - timedelta(days=days)
    sliced = raw_df[raw_df["ts"] >= cutoff].copy()
    return sliced.reset_index(drop=True)


def calc_window_stats(raw_df, params: dict) -> tuple[dict | None, int]:
    trades, equity, final_cap = optimizer.run_backtest(raw_df, params)
    stats = optimizer.calc_stats(trades, equity, params["initial_capital"], final_cap)
    return stats, len(trades)


def compute_activity_score(trade_count: int, days: int) -> float:
    if days <= 0:
        return 0.0
    trades_per_day = trade_count / days
    return min(trades_per_day / 1.0, 1.0)


def compute_candidate_result(params: dict, data_windows: dict[str, object]) -> dict | None:
    search_stats, search_trades = calc_window_stats(data_windows["search"], params)
    validation_stats, validation_trades = calc_window_stats(data_windows["validation"], params)
    stability_stats, stability_trades = calc_window_stats(data_windows["stability"], params)

    if not search_stats or not validation_stats or not stability_stats:
        return None

    search_score = score_stats(search_stats)
    validation_score = score_stats(validation_stats)
    stability_score = score_stats(stability_stats)
    activity_score = compute_activity_score(validation_trades, data_windows["validation_days"])

    pass_checks = {
        "search": search_trades >= 20,
        "validation": (
            validation_trades >= 8
            and float(validation_stats.get("profit_factor", 0)) >= 1.0
            and float(validation_stats.get("max_drawdown", -999)) >= -25.0
        ),
        "stability": (
            stability_trades >= 40
            and float(stability_stats.get("max_drawdown", -999)) >= -35.0
            and float(stability_stats.get("roi", -999)) >= -20.0
        ),
    }
    pass_count = sum(int(v) for v in pass_checks.values())

    robust_score = (
        validation_score * 0.50
        + search_score * 0.30
        + stability_score * 0.15
        + activity_score * 0.05
    )
    robust_score += pass_count * 0.02
    if not pass_checks["validation"]:
        robust_score -= 0.08
    if not pass_checks["stability"]:
        robust_score -= 0.05

    avg_roi = (
        float(search_stats.get("roi", 0))
        + float(validation_stats.get("roi", 0))
        + float(stability_stats.get("roi", 0))
    ) / 3.0
    min_roi = min(
        float(search_stats.get("roi", 0)),
        float(validation_stats.get("roi", 0)),
        float(stability_stats.get("roi", 0)),
    )
    worst_mdd = min(
        float(search_stats.get("max_drawdown", 0)),
        float(validation_stats.get("max_drawdown", 0)),
        float(stability_stats.get("max_drawdown", 0)),
    )

    labels = {
        "30d ROI": f"{validation_stats.get('roi', 0):+.2f}%",
        "30d PF": f"{validation_stats.get('profit_factor', 0):.3f}",
        "180d MDD": f"{stability_stats.get('max_drawdown', 0):.2f}%",
        "Pass": f"{pass_count}/3",
    }

    return {
        "score": round(robust_score, 7),
        "robust_score": round(robust_score, 7),
        "params": params,
        "stats": validation_stats,
        "base_stats": search_stats,
        "validation_stats": validation_stats,
        "stability_stats": stability_stats,
        "window_stats": {
            "search_90d": search_stats,
            "validation_30d": validation_stats,
            "stability_180d": stability_stats,
        },
        "activity_score": round(activity_score, 4),
        "pass_checks": pass_checks,
        "pass_count": pass_count,
        "valid_scenarios": 3,
        "avg_roi": round(avg_roi, 2),
        "min_roi": round(min_roi, 2),
        "worst_mdd": round(worst_mdd, 2),
        "labels": labels,
        "tested_at": now_kst().strftime("%Y-%m-%d %H:%M:%S KST"),
        "trade_counts": {
            "search_90d": search_trades,
            "validation_30d": validation_trades,
            "stability_180d": stability_trades,
        },
    }


def build_payload(
    status: str,
    started_at: str,
    task: dict,
    tested: int,
    valid: int,
    errors: int,
    first_error: str | None,
    top_results: list[dict],
    started_ts: float,
    candles: int,
    args: argparse.Namespace,
) -> dict:
    return {
        "status": status,
        "started_at": started_at,
        "updated_at": now_kst().strftime("%Y-%m-%d %H:%M:%S KST"),
        "elapsed_sec": time.time() - started_ts,
        "data_source": "ccxt_binance",
        "tf": task["tf"],
        "days": args.stability_days,
        "search_days": args.search_days,
        "validate_days": args.validate_days,
        "stability_days": args.stability_days,
        "candles": candles,
        "tested": tested,
        "valid": valid,
        "errors": errors,
        "first_error": first_error,
        "criteria": "3m_daily_trading_search",
        "criteria_key": "daily_trading_90_30_180",
        "strategy_combos": [{"trend": task["trend"], "box": task["box"]}],
        "top": top_results[:20],
        "top10": top_results[:10],
        "best": top_results[0] if top_results else {},
    }


def write_summary(summary_path: Path, payload: dict) -> None:
    combo = payload["strategy_combos"][0]
    lines = [
        f"# 3m 데이트레이딩 전략 Top10 - {combo['trend']} + {combo['box']}",
        "",
        f"- 상태: {payload['status']}",
        f"- 시작: {payload['started_at']}",
        f"- 마지막 갱신: {payload['updated_at']}",
        f"- 경과: {format_elapsed(payload['elapsed_sec'])}",
        (
            f"- 평가창: 탐색 {payload['search_days']}일 / "
            f"검증 {payload['validate_days']}일 / 안정성 {payload['stability_days']}일"
        ),
        f"- 데이터: {payload['data_source']} / {payload['tf']} / {payload['days']}일 / {payload['candles']:,} candles",
        f"- 테스트 완료: {payload['tested']:,}개",
        f"- 유효 결과: {payload['valid']:,}개",
        f"- 오류: {payload['errors']:,}개",
        f"- 전략 조합: {combo['trend']} + {combo['box']}",
        "",
        "## Top 10",
        "",
        "| Rank | Score | 30d ROI | 30d PF | 180d MDD | Pass | Trades(30d) | Params |",
        "|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for idx, item in enumerate(payload["top10"], start=1):
        params = compact_params(item["params"])
        validation_stats = item.get("validation_stats", {})
        stability_stats = item.get("stability_stats", {})
        trades_30d = item.get("trade_counts", {}).get("validation_30d", 0)
        param_text = ", ".join(
            f"{k}={v}" for k, v in params.items() if k not in {"trend_strategy_key", "box_strategy_key"}
        )
        lines.append(
            f"| {idx} | {item['score']:.4f} | {validation_stats.get('roi', 0):+.2f}% | "
            f"{validation_stats.get('profit_factor', 0):.3f} | "
            f"{stability_stats.get('max_drawdown', 0):.2f}% | "
            f"{item.get('pass_count', 0)}/{item.get('valid_scenarios', 0)} | "
            f"{trades_30d} | {param_text} |"
        )

    if payload.get("first_error"):
        lines.extend(["", "## 첫 오류", "", f"```text\n{payload['first_error']}\n```"])

    tmp = summary_path.with_suffix(summary_path.suffix + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(summary_path)


def persist(paths: dict, payload: dict) -> None:
    save_json(paths["work_json"], payload)
    write_summary(paths["work_md"], payload)


def evaluate_task(task: dict, data_windows: dict[str, object], args, sequence: int, on_tested=None) -> dict:
    combo_label = safe_name(f"{task['trend']}__{task['box']}")
    stamp = f"{now_kst():%Y%m%d_%H%M%S}_kst_{sequence:03d}_{task['tf']}_{combo_label}"
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "work_json": out_dir / f"strategy_combo_backtest_results_{stamp}.json",
        "work_md": out_dir / f"strategy_combo_top10_summary_{stamp}.md",
    }

    started_ts = time.time()
    started_at = now_kst().strftime("%Y-%m-%d %H:%M:%S KST")
    top_results: list[dict] = []
    seen: set[tuple] = set()
    tested = 0
    valid = 0
    errors = 0
    first_error = None
    status = "running"

    def current_payload(current_status: str) -> dict:
        return build_payload(
            current_status,
            started_at,
            task,
            tested,
            valid,
            errors,
            first_error,
            top_results,
            started_ts,
            len(data_windows["stability"]),
            args,
        )

    persist(paths, current_payload(status))

    while not STOP_REQUESTED and tested < args.per_combo_target:
        params = make_candidate([(task["trend"], task["box"])])
        params["timeframe"] = task["tf"]
        key = params_key(params)
        tries = 0
        while key in seen and tries < 100:
            params = make_candidate([(task["trend"], task["box"])])
            params["timeframe"] = task["tf"]
            key = params_key(params)
            tries += 1
        if key in seen:
            continue
        seen.add(key)
        tested += 1
        if on_tested:
            on_tested()

        try:
            item = compute_candidate_result(params, data_windows)
            if item is None:
                continue
            valid += 1
            top_results.append(item)
            top_results.sort(key=lambda x: x["score"], reverse=True)
            del top_results[100:]
        except Exception as exc:
            errors += 1
            if first_error is None:
                first_error = "".join(traceback.format_exception_only(type(exc), exc)).strip()
            if errors <= 3:
                print(f"[{now_kst():%Y-%m-%d %H:%M:%S}] candidate error: {exc}", flush=True)

        if tested % args.summary_every == 0:
            persist(paths, current_payload(status))

    status = "stopped" if STOP_REQUESTED else "done_combo"
    payload = current_payload(status)
    persist(paths, payload)
    best = payload.get("best", {})
    best_validation = best.get("validation_stats", {})
    print(
        f"[{now_kst():%Y-%m-%d %H:%M:%S}] combo done {sequence} {task['tf']} "
        f"{task['trend']} + {task['box']} tested={tested} valid={valid} "
        f"best_30d_roi={best_validation.get('roi', 0):+.2f}%",
        flush=True,
    )
    return payload


def write_master(out_dir: Path, payload: dict) -> None:
    save_json(out_dir / "uncovered_strategy_validation_daily_3m_master.json", payload)


def markdown_table(headers: list[str], rows: list[list[object]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers) + []) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(v) for v in row) + " |")
    return out


def export_final_reports(out_dir: Path, deliver_dir: Path, master: dict) -> list[Path]:
    deliver_dir.mkdir(parents=True, exist_ok=True)
    result_paths = sorted(out_dir.glob("strategy_combo_backtest_results_*.json"))
    file_map = {}
    for path in result_paths:
        match = re.search(r"_kst_(\d{3})_", path.name)
        if not match:
            continue
        case_id = int(match.group(1))
        file_map[case_id] = path

    case_best_rows = []
    all_top10_rows = []
    for index, case in enumerate(master["results"], start=1):
        path = file_map.get(index)
        if path is None:
            continue
        data = optimizer.load_json(str(path), {})
        trend = case["trend"]
        box = case["box"]
        strategy_name = f"{trend} + {box}"
        best = case.get("best") or {}
        search_stats = best.get("base_stats", {})
        validation_stats = best.get("validation_stats", {})
        stability_stats = best.get("stability_stats", {})
        case_best_rows.append(
            {
                "case_id": index,
                "strategy_name": strategy_name,
                "trend_strategy": trend,
                "box_strategy": box,
                "timeframe": case["tf"],
                "search_days": master["search_days"],
                "validate_days": master["validate_days"],
                "stability_days": master["stability_days"],
                "tested": case["tested"],
                "valid": case["valid"],
                "best_score": round(best.get("score", -999), 7),
                "search_roi": search_stats.get("roi"),
                "validation_roi": validation_stats.get("roi"),
                "validation_pf": validation_stats.get("profit_factor"),
                "stability_roi": stability_stats.get("roi"),
                "stability_mdd": stability_stats.get("max_drawdown"),
                "pass_count": best.get("pass_count"),
                "trades_30d": best.get("trade_counts", {}).get("validation_30d"),
                "tested_at": best.get("tested_at"),
                "source_file": str(path),
            }
        )
        for rank, entry in enumerate(data.get("top10", []), start=1):
            search_stats = entry.get("base_stats", {})
            validation_stats = entry.get("validation_stats", {})
            stability_stats = entry.get("stability_stats", {})
            all_top10_rows.append(
                {
                    "case_id": index,
                    "rank": rank,
                    "strategy_name": strategy_name,
                    "trend_strategy": trend,
                    "box_strategy": box,
                    "timeframe": case["tf"],
                    "score": round(entry.get("score", 0), 7),
                    "search_roi": search_stats.get("roi"),
                    "validation_roi": validation_stats.get("roi"),
                    "validation_pf": validation_stats.get("profit_factor"),
                    "validation_wr": validation_stats.get("win_rate"),
                    "stability_roi": stability_stats.get("roi"),
                    "stability_mdd": stability_stats.get("max_drawdown"),
                    "pass_count": entry.get("pass_count"),
                    "trades_30d": entry.get("trade_counts", {}).get("validation_30d"),
                    "tested_at": entry.get("tested_at"),
                    "source_file": str(path),
                }
            )

    overall_top10 = []
    for rank, entry in enumerate(master.get("top10", []), start=1):
        params = entry.get("params", {})
        validation_stats = entry.get("validation_stats", {})
        stability_stats = entry.get("stability_stats", {})
        overall_top10.append(
            {
                "rank": rank,
                "strategy_name": f"{params.get('trend_strategy_key', '?')} + {params.get('box_strategy_key', '?')}",
                "trend_strategy": params.get("trend_strategy_key"),
                "box_strategy": params.get("box_strategy_key"),
                "timeframe": params.get("timeframe"),
                "score": round(entry.get("score", -999), 7),
                "validation_roi": validation_stats.get("roi"),
                "validation_pf": validation_stats.get("profit_factor"),
                "stability_mdd": stability_stats.get("max_drawdown"),
                "pass_count": entry.get("pass_count"),
                "trades_30d": entry.get("trade_counts", {}).get("validation_30d"),
                "tested_at": entry.get("tested_at"),
            }
        )

    meta_rows = [
        ["field", "value"],
        ["status", master["status"]],
        ["started_at", master["started_at"]],
        ["updated_at", master["updated_at"]],
        ["timeframe", master["timeframe"]],
        ["search_days", master["search_days"]],
        ["validate_days", master["validate_days"]],
        ["stability_days", master["stability_days"]],
        ["planned_tasks", master["planned_tasks"]],
        ["completed_tasks", master["completed_tasks"]],
        ["per_combo_target", master["per_combo_target"]],
        ["total_tested", master.get("total_tested", 0)],
        ["all_top10_rows", len(all_top10_rows)],
        ["case_best_rows", len(case_best_rows)],
    ]

    all_top10_sheet = [[
        "case_id", "rank", "strategy_name", "trend_strategy", "box_strategy",
        "timeframe", "score", "search_roi", "validation_roi", "validation_pf",
        "validation_wr", "stability_roi", "stability_mdd", "pass_count",
        "trades_30d", "tested_at", "source_file",
    ]]
    for row in all_top10_rows:
        all_top10_sheet.append([row[key] for key in all_top10_sheet[0]])

    case_best_sheet = [[
        "case_id", "strategy_name", "trend_strategy", "box_strategy", "timeframe",
        "search_days", "validate_days", "stability_days", "tested", "valid",
        "best_score", "search_roi", "validation_roi", "validation_pf",
        "stability_roi", "stability_mdd", "pass_count", "trades_30d",
        "tested_at", "source_file",
    ]]
    for row in case_best_rows:
        case_best_sheet.append([row[key] for key in case_best_sheet[0]])

    overall_sheet = [[
        "rank", "strategy_name", "trend_strategy", "box_strategy", "timeframe",
        "score", "validation_roi", "validation_pf", "stability_mdd",
        "pass_count", "trades_30d", "tested_at",
    ]]
    for row in overall_top10:
        overall_sheet.append([row[key] for key in overall_sheet[0]])

    stamp = now_kst().strftime("%Y%m%d_%H%M%S_kst")
    xlsx_path = deliver_dir / f"daily_trading_3m_search_{stamp}.xlsx"
    md_path = deliver_dir / f"daily_trading_3m_search_summary_{stamp}.md"
    master_copy = deliver_dir / f"daily_trading_3m_search_master_{stamp}.json"

    build_xlsx(
        xlsx_path,
        [
            ("meta", meta_rows),
            ("all_top10", all_top10_sheet),
            ("case_best", case_best_sheet),
            ("overall_top10", overall_sheet),
        ],
    )

    md_lines = [
        "# 3m 데이트레이딩 전략 탐색 Summary Report",
        "",
        f"- 상태: `{master['status']}`",
        f"- 실행 시작: `{master['started_at']}`",
        f"- 마지막 갱신: `{master['updated_at']}`",
        f"- 분봉: `{master['timeframe']}`",
        (
            f"- 평가창: 탐색 `{master['search_days']}일` / "
            f"검증 `{master['validate_days']}일` / 안정성 `{master['stability_days']}일`"
        ),
        f"- 계획 케이스: `{master['planned_tasks']}`",
        f"- 완료 케이스: `{master['completed_tasks']}`",
        f"- 케이스당 목표 테스트 수: `{master['per_combo_target']}`",
        f"- 총 테스트 수: `{master.get('total_tested', 0):,}`",
        "",
        "## 전체 베스트 Top 10",
        "",
    ]
    md_lines.extend(
        markdown_table(
            ["Rank", "전략 이름", "Score", "30d ROI", "30d PF", "180d MDD", "Pass", "Trades(30d)"],
            [
                [
                    item["rank"],
                    item["strategy_name"],
                    f'{item["score"]:.4f}',
                    f'{item["validation_roi"]:+.2f}%',
                    f'{item["validation_pf"]:.3f}',
                    f'{item["stability_mdd"]:.2f}%',
                    item["pass_count"],
                    item["trades_30d"],
                ]
                for item in overall_top10
            ],
        )
    )
    md_lines.extend(
        [
            "",
            "## 산출물",
            "",
            f"- XLSX: `{xlsx_path}`",
            f"- Master JSON: `{master_copy}`",
        ]
    )
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    save_json(master_copy, master)
    return [md_path, xlsx_path, master_copy]


def main() -> int:
    args = parse_args()
    install_signal_handlers()
    random.seed(args.seed)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    started_at = now_kst().strftime("%Y-%m-%d %H:%M:%S KST")
    plan = build_plan(args.timeframe)
    total_planned_tests = len(plan) * args.per_combo_target
    master = {
        "status": "starting",
        "started_at": started_at,
        "updated_at": started_at,
        "session_label": args.session_label,
        "timeframe": args.timeframe,
        "search_days": args.search_days,
        "validate_days": args.validate_days,
        "stability_days": args.stability_days,
        "per_combo_target": args.per_combo_target,
        "planned_tasks": len(plan),
        "completed_tasks": 0,
        "total_planned_tests": total_planned_tests,
        "total_tested": 0,
        "results": [],
        "top10": [],
        "best": {},
        "progress_step": args.progress_step,
        "deliverables": [],
    }
    write_master(out_dir, master)
    print(f"[{now_kst():%Y-%m-%d %H:%M:%S}] 3m daily trading search started", flush=True)
    print(
        f"[{now_kst():%Y-%m-%d %H:%M:%S}] windows search={args.search_days} "
        f"validate={args.validate_days} stability={args.stability_days}",
        flush=True,
    )
    print(
        f"[{now_kst():%Y-%m-%d %H:%M:%S}] tasks={len(plan)} per_combo_target={args.per_combo_target}",
        flush=True,
    )

    sent_start = send_discord_start(master)
    print(f"[{now_kst():%Y-%m-%d %H:%M:%S}] discord start sent={sent_start}", flush=True)

    print(
        f"[{now_kst():%Y-%m-%d %H:%M:%S}] fetching {args.timeframe} {args.stability_days}d",
        flush=True,
    )
    raw_df = optimizer.fetch_data(args.timeframe, args.stability_days)
    data_windows = {
        "search": slice_recent_days(raw_df, args.search_days),
        "validation": slice_recent_days(raw_df, args.validate_days),
        "stability": raw_df.copy().reset_index(drop=True),
        "search_days": args.search_days,
        "validation_days": args.validate_days,
        "stability_days": args.stability_days,
    }
    print(f"[{now_kst():%Y-%m-%d %H:%M:%S}] candles={len(raw_df):,}", flush=True)

    last_sent_percent = -1

    def on_tested():
        nonlocal last_sent_percent
        master["total_tested"] += 1
        if master["total_planned_tests"] <= 0:
            return
        pct = int(master["total_tested"] * 100 / master["total_planned_tests"])
        if pct >= 100:
            pct = 99
        if pct >= 0 and pct % max(args.progress_step, 1) == 0 and pct > last_sent_percent:
            send_discord_progress(master, pct, master.get("best"))
            last_sent_percent = pct

    for index, task in enumerate(plan, start=1):
        if STOP_REQUESTED:
            break
        payload = evaluate_task(task, data_windows, args, index, on_tested=on_tested)
        best = payload.get("best")
        master["results"].append(
            {
                "tf": task["tf"],
                "trend": task["trend"],
                "box": task["box"],
                "tested": payload["tested"],
                "valid": payload["valid"],
                "errors": payload["errors"],
                "best": best,
            }
        )
        if best:
            master["top10"].append(best)
            master["top10"].sort(key=lambda x: x.get("score", -999), reverse=True)
            del master["top10"][10:]
            master["best"] = master["top10"][0]
        master["completed_tasks"] = index
        master["updated_at"] = now_kst().strftime("%Y-%m-%d %H:%M:%S KST")
        master["status"] = "running"
        write_master(out_dir, master)

    master["status"] = "stopped" if STOP_REQUESTED else "done_all_tasks"
    master["updated_at"] = now_kst().strftime("%Y-%m-%d %H:%M:%S KST")
    deliverables = export_final_reports(out_dir, Path(args.deliver_dir), master)
    master["deliverables"] = [str(path) for path in deliverables]
    write_master(out_dir, master)
    send_discord_complete(master, deliverables)
    for path in deliverables:
        print(f"[{now_kst():%Y-%m-%d %H:%M:%S}] delivered: {path}", flush=True)
    print(
        f"[{now_kst():%Y-%m-%d %H:%M:%S}] 3m daily trading search finished: {master['status']}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
