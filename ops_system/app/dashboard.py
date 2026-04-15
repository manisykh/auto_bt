import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import plotly.express as px
import json, time, os, ccxt, sys, subprocess, shutil
from datetime import datetime, timedelta, date
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent.parent
for _path in (str(APP_DIR), str(ROOT_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from strategy_lab import (
    STRATEGY_LIBRARY, merge_params, get_all_strategy_keys, 
    get_visible_params, get_filtered_strategy_keys
)
from indicators import calc_indicators
import strategy_engine as _strategy_engine
try:
    from ops_paths import BASE_DIR, STATE_DIR, REPORTS_DIR, state_path, shared_path, report_path
    from research_schedule import load_research_schedule, save_research_schedule
except ModuleNotFoundError:
    from .ops_paths import BASE_DIR, STATE_DIR, REPORTS_DIR, state_path, shared_path, report_path
    from .research_schedule import load_research_schedule, save_research_schedule

get_signal = _strategy_engine.get_signal
REGIME_RULE_LABELS = getattr(_strategy_engine, "REGIME_RULE_LABELS", {})
REGIME_TIMEFRAME_DEFAULTS = getattr(
    _strategy_engine,
    "REGIME_TIMEFRAME_DEFAULTS",
    {
        "15m": {
            "regime_rule": "or_any_1",
            "adx_threshold": 45.0,
            "di_gap_threshold": 25.0,
            "dx_threshold": 40.0,
            "tr_multiplier": 1.5,
        }
    },
)
SUPPORTED_TRADING_TIMEFRAMES = tuple(
    getattr(
        _strategy_engine,
        "SUPPORTED_TRADING_TIMEFRAMES",
        tuple(REGIME_TIMEFRAME_DEFAULTS.keys()),
    )
)


def _fallback_classify_regime(curr, config):
    timeframe = (config or {}).get("timeframe", "15m")
    defaults = REGIME_TIMEFRAME_DEFAULTS.get(
        timeframe,
        REGIME_TIMEFRAME_DEFAULTS.get("15m", next(iter(REGIME_TIMEFRAME_DEFAULTS.values()))),
    )
    adx_threshold = float((config or {}).get("adx_threshold", defaults.get("adx_threshold", 25.0)))
    di_gap_threshold = float((config or {}).get("di_gap_threshold", defaults.get("di_gap_threshold", 10.0)))
    dx_threshold = float((config or {}).get("dx_threshold", defaults.get("dx_threshold", 20.0)))
    tr_multiplier = float((config or {}).get("tr_multiplier", defaults.get("tr_multiplier", 1.0)))

    def _read(key, default=0.0):
        try:
            return float(curr[key])
        except Exception:
            return float(default)

    adx = _read("adx")
    plus_di = _read("plus_di")
    minus_di = _read("minus_di")
    dx = _read("dx")
    atr = _read("atr")
    close = _read("close", 1.0)
    tr_pct = (atr / close) if close else 0.0
    di_gap = abs(plus_di - minus_di)

    is_trend = (
        adx >= adx_threshold
        and dx >= dx_threshold
        and di_gap >= di_gap_threshold
        and tr_pct >= tr_multiplier * 0.001
    )
    return ("TREND" if is_trend else "BOX"), {
        "rule_name": "fallback",
        "adx": adx,
        "dx": dx,
        "di_gap": di_gap,
        "tr_pct": tr_pct,
    }


def _fallback_normalize_strategy_config(config, *, include_metadata=True):
    cfg = dict(config or {})
    if not cfg.get("strategy_key") and not cfg.get("use_integrated_mode", False):
        cfg["strategy_key"] = cfg.get("trend_strategy_key") or cfg.get("box_strategy_key") or ""

    timeframe = cfg.get("timeframe", "15m")
    defaults = REGIME_TIMEFRAME_DEFAULTS.get(
        timeframe,
        REGIME_TIMEFRAME_DEFAULTS.get("15m", next(iter(REGIME_TIMEFRAME_DEFAULTS.values()))),
    )
    for key, value in defaults.items():
        cfg.setdefault(key, value)

    if include_metadata:
        cfg.setdefault(
            "effective_param_keys",
            sorted(key for key in cfg.keys() if key not in {"effective_param_keys", "ignored_param_keys"}),
        )
    else:
        cfg.pop("effective_param_keys", None)
        cfg.pop("ignored_param_keys", None)
    return cfg


classify_regime = getattr(_strategy_engine, "classify_regime", _fallback_classify_regime)
normalize_strategy_config = getattr(
    _strategy_engine,
    "normalize_strategy_config",
    _fallback_normalize_strategy_config,
)

# ----------------------------------------------------------------
# 1. 기본 설정 및 CSS
# ----------------------------------------------------------------
st.set_page_config(
    page_title="Ultra Quant Terminal",
    layout="wide",
    page_icon="🖥️"
)

st.markdown("""
    <style>
    .main { background-color: #0e1117; }
    .stMetric {
        background-color: #1f2937;
        padding: 15px;
        border-radius: 10px;
        border: 1px solid #374151;
    }
    [data-testid="stMetric"] {
        background-color: #1f2937;
        border: 1px solid #374151;
        border-radius: 10px;
        padding: 14px 16px;
    }
    [data-testid="stMetricLabel"] {
        color: #9ca3af !important;
    }
    [data-testid="stMetricLabel"] * {
        color: #9ca3af !important;
    }
    [data-testid="stMetricValue"] {
        color: #f9fafb !important;
    }
    [data-testid="stMetricValue"] * {
        color: #f9fafb !important;
    }
    [data-testid="stMetricDelta"] {
        color: #cbd5e1 !important;
    }
    [data-testid="stMetricDelta"] * {
        color: #cbd5e1 !important;
    }
    .eval-card {
        background: #1f2937;
        border-radius: 10px;
        padding: 16px 20px;
        border: 1px solid #374151;
        margin-bottom: 10px;
    }
    .bt-result-card {
        background: #1f2937;
        border-radius: 10px;
        padding: 18px 22px;
        border: 1px solid #374151;
        margin-bottom: 12px;
    }
    .bt-metric {
        text-align: center;
        padding: 12px 10px;
        background: #111827;
        border-radius: 10px;
        border: 1px solid #374151;
        min-height: 100px;
        display: flex;
        flex-direction: column;
        justify-content: center;
        margin-bottom: 10px;
    }
    .bt-metric-label { font-size: 13px; color: #9ca3af; margin-bottom: 6px; }
    .bt-metric-value { font-size: 22px; font-weight: 700; color: #e5e7eb; line-height: 1.2; word-break: break-word; }
    .bt-metric-sub { font-size: 13px; color: #6b7280; margin-top: 6px; }
    .bt-metric-delta { font-size: 11px; margin-top: 4px; padding: 2px 6px; border-radius: 4px; display: inline-block; }
    .delta-up { background: rgba(16,185,129,0.1); color: #10b981; }
    .delta-down { background: rgba(239,68,68,0.1); color: #ef4444; }
    </style>
""", unsafe_allow_html=True)

# ----------------------------------------------------------------
# 파일 경로
# ----------------------------------------------------------------
CONFIG_FILE = state_path('bot_config.json')
STATUS_FILE = state_path('heartbeat.json')
HISTORY_FILE = state_path('trade_history.json')
ACTIVE_TRADES_FILE = state_path('active_trades.json')
STATS_FILE = state_path('bot_stats.json')
BALANCE_HISTORY_FILE = state_path('balance_history.json')
ANALYSIS_FILE = state_path('strategy_analysis.json')
ANALYSIS_ARCHIVE_FILE = state_path('strategy_analysis_archive.json')
BACKTEST_FILE = state_path('backtest_results.json')
UI_STATE_FILE = state_path('ui_state.json')
PRESETS_FILE = shared_path('strategy_presets.json')

INDICATOR_PERIOD = 14 # 차트 라벨용 — 실제 계산은 config에서 읽음
MAX_POSITIONS = 1

CHART_TIMEFRAMES = ['1m', *SUPPORTED_TRADING_TIMEFRAMES]
DEFAULT_STRATEGY_TIMEFRAME = '15m'

# 전략 파라미터 표준 레퍼런스 (기본값)
STRATEGY_REFERENCE_DEFAULTS = {
    'leverage': 10,
    'risk_percent': 30,
    'indicator_period': 14,
    'trend_tp': 1.2,
    'trend_sl': 0.7,
    'box_min_tp_dist': 0.6,
    'box_sl_buffer': 20,
    'use_candle_filter': True,
    'adx_threshold': 25,
    'di_gap_threshold': 10,
    'dx_threshold': 20,
    'tr_multiplier': 1.0,
    'fee_rate': 0.0004,
    'slippage': 0.0005
}

# ----------------------------------------------------------------
# 2. 유틸리티 함수
# ----------------------------------------------------------------
def load_json(file, default):
    if os.path.exists(file):
        try:
            with open(file, 'r', encoding='utf-8') as f:
                return json.load(f)
        except:
            return default
    return default

def save_json(file, data):
    try:
        with open(file, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=4, ensure_ascii=False, default=str)
    except Exception as e:
        st.error(f"저장 오류: {e}")

PERCENT_PARAM_KEYS = {
    "trend_tp", "trend_sl", "box_min_tp_dist", "box_sl_buffer",
    "risk_percent", "fee_rate", "slippage"
}

BT_COMMON_PARAM_KEYS = {
    "indicator_period", "adx_threshold", "di_gap_threshold", "dx_threshold",
    "tr_multiplier", "trend_tp", "trend_sl", "box_min_tp_dist",
    "box_sl_buffer", "use_candle_filter", "risk_percent", "leverage",
    "fee_rate", "slippage"
}


def build_strategy_display_names(use_integrated, trend_key, box_key, single_mode_type):
    if use_integrated:
        return f"Integrated (T:{trend_key.split('/')[-1]} + B:{box_key.split('/')[-1]})"
    active_key = trend_key if single_mode_type == 'trend' else box_key
    mode_label = "Trend" if single_mode_type == 'trend' else "Box"
    return f"{mode_label} Mode Only ({active_key.split('/')[-1]})"


def push_params_to_single_backtest(params, source_label="", timeframe=None, days=None, capital=None):
    use_integrated = params.get("use_integrated_mode", False)
    trend_key = params.get("trend_strategy_key", st.session_state.get("bt_trend_strategy_key", ""))
    box_key = params.get("box_strategy_key", st.session_state.get("bt_box_strategy_key", ""))
    strategy_key = params.get("strategy_key", "")
    resolved_timeframe = timeframe or params.get("timeframe")

    if use_integrated:
        single_mode_type = st.session_state.get("bt_single_mode_type", "trend")
    else:
        if strategy_key and strategy_key == box_key:
            single_mode_type = "box"
        else:
            single_mode_type = "trend"

    transfer_payload = {
        "bt_use_integrated_mode": use_integrated,
        "bt_trend_strategy_key": trend_key,
        "bt_box_strategy_key": box_key,
        "bt_single_mode_type": single_mode_type,
        "_bt_strategy_signature": f"{use_integrated}|{trend_key}|{box_key}|{single_mode_type}",
    }

    if resolved_timeframe:
        transfer_payload["bt_tf"] = resolved_timeframe
        # Preserve imported regime parameters on first render; auto-sync should
        # only kick in when the user changes timeframe afterwards.
        transfer_payload["_bt_last_synced_tf"] = resolved_timeframe
    if days:
        transfer_payload["bt_days"] = int(days)
    source_capital = capital if capital is not None else params.get("initial_capital")
    if source_capital is not None:
        transfer_payload["bt_capital"] = int(source_capital)

    bt_key_map = {
        "regime_rule": "bt_regime_rule",
        "indicator_period": "bt_period",
        "adx_threshold": "bt_adx_threshold",
        "di_gap_threshold": "bt_di_gap_threshold",
        "dx_threshold": "bt_dx_threshold",
        "tr_multiplier": "bt_tr_multiplier",
        "trend_tp": "bt_trend_tp",
        "trend_sl": "bt_trend_sl",
        "box_min_tp_dist": "bt_box_min_tp_dist",
        "box_sl_buffer": "bt_box_sl_buffer",
        "use_candle_filter": "bt_use_candle_filter",
        "risk_percent": "bt_risk",
        "leverage": "bt_leverage",
        "fee_rate": "bt_fee",
        "slippage": "bt_slippage",
    }
    direct_param_keys = set(bt_key_map) | {
        "use_integrated_mode", "trend_strategy_key", "box_strategy_key",
        "strategy_key", "initial_capital", "timeframe",
    }

    for key, value in params.items():
        if key in bt_key_map:
            if key in PERCENT_PARAM_KEYS and isinstance(value, (int, float)):
                transfer_payload[bt_key_map[key]] = round(float(value) * 100, 2)
            else:
                transfer_payload[bt_key_map[key]] = value
        elif key not in direct_param_keys:
            transfer_payload[f"bt_u_{key}"] = value

    label = "최적화 결과" if not source_label else source_label
    st.session_state["_pending_bt_transfer"] = transfer_payload
    st.session_state["_bt_banner"] = f"{label} 파라미터를 단일 백테스트로 불러왔습니다."

def archive_strategy_analysis(previous_config):
    records = load_json(ANALYSIS_FILE, [])
    if not records:
        return

    archive = load_json(ANALYSIS_ARCHIVE_FILE, [])
    archive.append({
        "archived_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "strategy_names": previous_config.get("strategy_names", "기존 전략"),
        "applied_at": previous_config.get("applied_at", ""),
        "analysis_count": len(records),
        "last_snapshot": records[-1],
        "records": records,
    })
    save_json(ANALYSIS_ARCHIVE_FILE, archive[-20:])
    save_json(ANALYSIS_FILE, [])


def parse_dashboard_timestamp(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(value), fmt)
        except ValueError:
            continue
    return None


def filter_history_for_current_strategy(history, status, config):
    cutoff = (
        parse_dashboard_timestamp(status.get("tracking_started_at"))
        or parse_dashboard_timestamp(config.get("tracking_started_at"))
        or parse_dashboard_timestamp(status.get("applied_at"))
        or parse_dashboard_timestamp(config.get("applied_at"))
    )
    if cutoff is None or not history:
        return history

    filtered = []
    for item in history:
        ts = parse_dashboard_timestamp(item.get("timestamp"))
        if ts is None or ts >= cutoff:
            filtered.append(item)
    return filtered


def shorten_strategy_label(strategy_names, max_len=24):
    if not strategy_names:
        return "전략 변경"

    parts = []
    for raw_part in str(strategy_names).split(" + "):
        part = raw_part.strip()
        if "/" in part:
            part = part.split("/")[-1].strip()
        part = part.replace(" 채널", "")
        part = part.replace(" 반등", "")
        part = part.replace(" 추세 진입", "")
        parts.append(part)
    label = " + ".join(part for part in parts if part) or str(strategy_names)
    return label if len(label) <= max_len else f"{label[:max_len - 1]}..."


def load_strategy_change_markers(config, status=None):
    markers = []
    seen = set()

    for item in load_json(ANALYSIS_ARCHIVE_FILE, []):
        applied_at = parse_dashboard_timestamp(item.get("applied_at"))
        strategy_names = item.get("strategy_names", "이전 전략")
        if applied_at is None:
            continue
        key = (applied_at.isoformat(), strategy_names)
        if key in seen:
            continue
        seen.add(key)
        markers.append({
            "ts": applied_at,
            "label": shorten_strategy_label(strategy_names),
            "strategy_names": strategy_names,
            "source": "archive",
        })

    current_applied_at = None
    strategy_names = ""
    if status:
        current_applied_at = parse_dashboard_timestamp(status.get("applied_at"))
        strategy_names = status.get("strategy_names", "")
    if current_applied_at is None:
        current_applied_at = parse_dashboard_timestamp(config.get("applied_at"))
    if not strategy_names:
        strategy_names = config.get("strategy_names", "현재 전략")

    if current_applied_at is not None:
        key = (current_applied_at.isoformat(), strategy_names)
        if key not in seen:
            markers.append({
                "ts": current_applied_at,
                "label": shorten_strategy_label(strategy_names),
                "strategy_names": strategy_names,
                "source": "current",
            })

    markers.sort(key=lambda item: item["ts"])
    return markers


RECENT_TRADE_HISTORY_COLUMNS = [
    ("timestamp", "Time"),
    ("ticket_id", "Ticket"),
    ("action", "Action"),
    ("result", "Result"),
    ("side", "Side"),
    ("strategy_names", "Strategy"),
    ("regime", "Regime"),
    ("entry_reason", "Entry Reason"),
    ("entry_price", "Entry"),
    ("exit_price", "Exit"),
    ("price", "Event Price"),
    ("tp_price", "TP"),
    ("sl_price", "SL"),
    ("qty", "Qty BTC"),
    ("entry_notional", "Notional USDT"),
    ("roi_pct", "ROI %"),
    ("realized_pnl", "Realized PnL"),
    ("fee", "Fee"),
    ("seed_change_pct", "Seed %"),
    ("balance_total", "Balance"),
    ("hold_duration", "Held"),
    ("adx", "ADX"),
    ("rsi", "RSI"),
    ("leverage", "Lev"),
    ("target_win_rate", "BE Win %"),
    ("tp_pct", "TP %"),
    ("sl_pct", "SL %"),
    ("exit_price_source", "Exit Source"),
    ("tp_order_id", "TP Order"),
    ("sl_order_id", "SL Order"),
]


def build_recent_trade_history_frame(history):
    if not history:
        return pd.DataFrame()

    df = pd.DataFrame(history).copy()
    if "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
        df = df.sort_values("timestamp", ascending=False)
        df["timestamp"] = df["timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S")

    if "action" in df.columns:
        action_text = df["action"].astype(str)
        parsed_result = action_text.str.extract(r"EXIT_(WIN|LOSS)", expand=False)
        parsed_side = action_text.str.extract(r"ENTRY_(LONG|SHORT)", expand=False)
        if "result" not in df.columns:
            df["result"] = parsed_result
        else:
            df["result"] = df["result"].fillna(parsed_result)
        if "side" not in df.columns:
            df["side"] = parsed_side
        else:
            df["side"] = df["side"].fillna(parsed_side)

    # Legacy rows only have price/pnl. Keep them visible while richer rows use
    # the Discord-level fields written by trading_bot.py.
    if "roi_pct" not in df.columns and "pnl" in df.columns:
        df["roi_pct"] = pd.to_numeric(df["pnl"], errors="coerce") * 100
    elif "pnl" in df.columns:
        df["roi_pct"] = df["roi_pct"].fillna(pd.to_numeric(df["pnl"], errors="coerce") * 100)

    if "exit_price" not in df.columns and "action" in df.columns and "price" in df.columns:
        df["exit_price"] = np.where(df["action"].astype(str).str.startswith("EXIT"), df["price"], np.nan)
    elif "exit_price" in df.columns and "action" in df.columns and "price" in df.columns:
        df["exit_price"] = df["exit_price"].fillna(
            pd.Series(np.where(df["action"].astype(str).str.startswith("EXIT"), df["price"], np.nan), index=df.index)
        )

    if "entry_price" not in df.columns and "action" in df.columns and "price" in df.columns:
        df["entry_price"] = np.where(df["action"].astype(str).str.startswith("ENTRY"), df["price"], np.nan)
    elif "entry_price" in df.columns and "action" in df.columns and "price" in df.columns:
        df["entry_price"] = df["entry_price"].fillna(
            pd.Series(np.where(df["action"].astype(str).str.startswith("ENTRY"), df["price"], np.nan), index=df.index)
        )

    for key, _label in RECENT_TRADE_HISTORY_COLUMNS:
        if key not in df.columns:
            df[key] = None

    display = df[[key for key, _label in RECENT_TRADE_HISTORY_COLUMNS]].rename(
        columns=dict(RECENT_TRADE_HISTORY_COLUMNS)
    )
    numeric_columns = [
        "Entry", "Exit", "Event Price", "TP", "SL", "Qty BTC", "Notional USDT",
        "ROI %", "Realized PnL", "Fee", "Seed %", "Balance", "ADX", "RSI",
        "BE Win %", "TP %", "SL %"
    ]
    for col in numeric_columns:
        if col in display.columns:
            display[col] = pd.to_numeric(display[col], errors="coerce").round(4)
    return display


APPROVED_CONFIG_FILE = shared_path('approved_bot_config.json')
CANDIDATE_RANKINGS_FILE = shared_path('candidate_rankings.json')
RESEARCH_PIPELINE_SUMMARY_FILE = report_path('daily_research_pipeline_summary.json')
APPROVED_WATCHER_STATUS_FILE = report_path('approved_config_watcher_status.json')
LIVE_RISK_MONITOR_STATUS_FILE = report_path('live_risk_monitor_status.json')
B_RUNTIME_STATUS_FILE = report_path('b_runtime_status.json')
B_SCHEDULE_STATUS_FILE = report_path('b_schedule_status.json')
REGIME_VALIDATION_FILE = state_path('current_backtest_validation_result.json')
MULTI_TF_REGIME_AUDIT_FILE = state_path('multi_tf_regime_audit_result.json')


def render_ops_overview():
    approved = load_json(APPROVED_CONFIG_FILE, {})
    rankings = load_json(CANDIDATE_RANKINGS_FILE, {})
    pipeline = load_json(RESEARCH_PIPELINE_SUMMARY_FILE, {})
    watcher = load_json(APPROVED_WATCHER_STATUS_FILE, {})
    risk = load_json(LIVE_RISK_MONITOR_STATUS_FILE, {})
    b_runtime = load_json(B_RUNTIME_STATUS_FILE, {})
    b_schedule = load_json(B_SCHEDULE_STATUS_FILE, {})
    regime_validation = load_json(REGIME_VALIDATION_FILE, {})
    regime_audit = load_json(MULTI_TF_REGIME_AUDIT_FILE, {})
    live_cfg = load_json(CONFIG_FILE, {})
    live_status = load_json(STATUS_FILE, {})
    deployment_history = load_json(state_path('deployment_history.json'), [])

    def _file_age_minutes(path):
        try:
            return max(0.0, (time.time() - os.path.getmtime(path)) / 60.0)
        except Exception:
            return None

    def _freshness_label(age_minutes, warn_after=10.0):
        if age_minutes is None:
            return "MISSING"
        if age_minutes <= warn_after:
            return "FRESH"
        if age_minutes <= warn_after * 3:
            return "STALE"
        return "OLD"

    def _parse_dt(value):
        if not value:
            return None
        text = str(value).strip()
        if not text:
            return None
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00"))
        except Exception:
            pass
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(text, fmt)
            except Exception:
                pass
        return None

    def _mins_since(value):
        dt_value = _parse_dt(value)
        if not dt_value:
            return None
        return max(0.0, (datetime.now() - dt_value).total_seconds() / 60.0)

    def _fmt_elapsed(seconds):
        if seconds is None:
            return "-"
        try:
            total = int(float(seconds))
        except Exception:
            return "-"
        if total < 60:
            return f"{total}s"
        if total < 3600:
            return f"{total // 60}m"
        return f"{total // 3600}h {(total % 3600) // 60}m"

    def _task_by_key(task_key):
        for item in b_schedule.get("tasks", []):
            if item.get("task_key") == task_key:
                return item
        return {}

    def _fmt_pct_delta(new_value, old_value, digits=2):
        try:
            new_f = float(new_value)
            old_f = float(old_value)
        except Exception:
            return "-"
        delta = new_f - old_f
        return f"{new_f:+.{digits}f} ({delta:+.{digits}f})"

    def _fmt_num(value, digits=4):
        try:
            return f"{float(value):.{digits}f}"
        except Exception:
            return "-"

    def _fmt_param_set(data):
        if not isinstance(data, dict):
            return "-"
        return (
            f"rule={data.get('rule_name', data.get('regime_rule', '-'))}, "
            f"ADX={data.get('adx_threshold', '-')}, "
            f"DI={data.get('di_gap_threshold', '-')}, "
            f"DX={data.get('dx_threshold', '-')}, "
            f"TRx={data.get('tr_multiplier', '-')}"
        )

    def _norm_tf(value):
        return str(value).strip() if value is not None else ""

    def _tf_status(values):
        normalized = {key: _norm_tf(val) for key, val in values.items()}
        present = {key: val for key, val in normalized.items() if val}
        unique = sorted(set(present.values()))
        if not present:
            return "NO_DATA", normalized
        if len(unique) == 1:
            return ("CONSISTENT" if len(present) == len(normalized) else "PARTIAL"), normalized
        return "MISMATCH", normalized

    approved_cfg = approved.get("config", {}) if isinstance(approved.get("config"), dict) else {}
    approved_strategy = approved_cfg.get("strategy_names") or approved.get("strategy") or "-"
    live_strategy = live_cfg.get("strategy_names") or live_status.get("strategy_names") or "-"
    live_tf = live_cfg.get("timeframe") or live_status.get("timeframe") or "15m"
    config_in_sync = (
        approved.get("status") != "approved"
        or not approved_cfg
        or approved_strategy == live_strategy
    )
    last_deployment = deployment_history[-1] if deployment_history else {}
    heartbeat_age = _file_age_minutes(STATUS_FILE)
    rankings_age = _file_age_minutes(CANDIDATE_RANKINGS_FILE)
    approved_age = _file_age_minutes(APPROVED_CONFIG_FILE)
    heartbeat_ts = live_status.get("last_heartbeat")
    heartbeat_text = (
        datetime.fromtimestamp(float(heartbeat_ts)).strftime("%Y-%m-%d %H:%M:%S")
        if heartbeat_ts else "-"
    )
    kill_switch_state = "TRIGGERED" if risk.get("rolled_back") or risk.get("breach_reason") else "ARMED"
    daily_task = _task_by_key("daily_research_pipeline")
    weekly_task = _task_by_key("weekly_research_validation")
    monthly_task = _task_by_key("monthly_research_validation")
    b_runtime_state = str(b_runtime.get("live_state") or b_runtime.get("state") or "N/A").upper()
    b_runtime_sub = b_runtime.get("job_name") or b_runtime.get("last_success_job") or "-"
    b_last_seen = b_runtime.get("last_heartbeat_at") or "-"
    regime_validation_tf = (regime_validation.get("timeframes") or {}).get(live_tf, {})
    regime_old = regime_validation_tf.get("old_or", {})
    regime_current = regime_validation_tf.get("current", {})
    regime_audit_tf = (regime_audit.get("timeframes") or {}).get(live_tf, {})
    audit_best = regime_audit_tf.get("best", {})
    audit_current = regime_audit_tf.get("best_current_or", {})
    live_regime_params = {
        "regime_rule": live_cfg.get("regime_rule", live_status.get("regime_rule")),
        "adx_threshold": live_cfg.get("adx_threshold", live_status.get("adx_threshold")),
        "di_gap_threshold": live_cfg.get("di_gap_threshold", live_status.get("di_gap_threshold")),
        "dx_threshold": live_cfg.get("dx_threshold", live_status.get("dx_threshold")),
        "tr_multiplier": live_cfg.get("tr_multiplier", live_status.get("tr_multiplier")),
    }
    trade_history = load_json(HISTORY_FILE, [])
    last_trade = trade_history[-1] if trade_history else {}
    tf_values = {
        "approved": approved_cfg.get("timeframe") or approved.get("timeframe"),
        "bot_config": live_cfg.get("timeframe"),
        "heartbeat": live_status.get("timeframe"),
        "last_deployment": last_deployment.get("timeframe") or ((last_deployment.get("deployed_config") or {}).get("timeframe")),
        "last_trade": last_trade.get("timeframe"),
    }
    tf_integrity, tf_normalized = _tf_status(tf_values)

    st.markdown("### 🧭 Ops Overview")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        ui_metric(
            "B 승인 상태",
            str(approved.get("status", "N/A")).upper(),
            sub=approved.get("strategy", approved.get("reason", "")) or "-"
        )
    with c2:
        top_candidates = rankings.get("candidates", [])
        top_name = top_candidates[0]["strategy"] if top_candidates else "-"
        ui_metric(
            "B 최상위 후보",
            top_name,
            sub=rankings.get("generated_at", "-")
        )
    with c3:
        ui_metric(
            "A 감시기",
            str(watcher.get("status", "N/A")).upper(),
            sub=watcher.get("checked_at", "-")
        )
    with c4:
        risk_label = "ROLLBACK" if risk.get("rolled_back") else str(risk.get("status", "N/A")).upper()
        ui_metric(
            "A 리스크 상태",
            risk_label,
            sub=risk.get("breach_reason", "") or risk.get("checked_at", "-")
        )

    d1, d2, d3, d4 = st.columns(4)
    with d1:
        ui_metric(
            "전략 일치성",
            "IN SYNC" if config_in_sync else "MISMATCH",
            sub=live_strategy,
        )
    with d2:
        ui_metric(
            "최근 적용 시각",
            live_cfg.get("applied_at", "-") or "-",
            sub=last_deployment.get("action", "current"),
        )
    with d3:
        ui_metric(
            "Heartbeat",
            _freshness_label(heartbeat_age, warn_after=2.0),
            sub=heartbeat_text,
        )
    with d4:
        ui_metric(
            "킬스위치",
            kill_switch_state,
            sub=risk.get("breach_reason", "") or "policy armed",
        )

    st.caption(
        f"승인 파일 `{_freshness_label(approved_age)}`"
        f" · 후보 파일 `{_freshness_label(rankings_age)}`"
        f" · heartbeat `{_freshness_label(heartbeat_age, warn_after=2.0)}`"
    )

    st.markdown("#### B 일정 / 실시간 상태")
    b1, b2, b3, b4 = st.columns(4)
    with b1:
        ui_metric(
            "B Daily",
            daily_task.get("status", "NO_DATA"),
            sub=daily_task.get("last_success_at", daily_task.get("expected_schedule", "-")),
        )
    with b2:
        ui_metric(
            "B Weekly",
            weekly_task.get("status", "NO_DATA"),
            sub=weekly_task.get("last_success_at", weekly_task.get("expected_schedule", "-")),
        )
    with b3:
        ui_metric(
            "B Monthly",
            monthly_task.get("status", "NO_DATA"),
            sub=monthly_task.get("last_success_at", monthly_task.get("expected_schedule", "-")),
        )
    with b4:
        ui_metric(
            "B Runtime",
            b_runtime_state,
            sub=f"{b_runtime_sub} · {b_last_seen}",
        )

    runtime_left, runtime_right = st.columns((2, 3))
    with runtime_left:
        st.markdown("#### B Runtime Snapshot")
        st.write(f"- 상태: `{b_runtime_state}`")
        st.write(f"- 현재 작업: `{b_runtime.get('job_name', '-') or '-'}`")
        st.write(f"- 현재 단계: `{b_runtime.get('stage', '-') or '-'}`")
        st.write(f"- 마지막 heartbeat: `{b_last_seen}`")
        st.write(f"- PID: `{b_runtime.get('pid', '-')}`")
        st.write(f"- 프로세스 생존: `{'YES' if b_runtime.get('pid_alive') else 'NO'}`")
        runtime_age = _mins_since(b_runtime.get("last_heartbeat_at"))
        st.write(f"- heartbeat age: `{f'{runtime_age:.1f}m' if runtime_age is not None else '-'}`")
        st.write(f"- 마지막 성공: `{b_runtime.get('last_success_at', '-') or '-'}`")
        st.write(f"- 마지막 실패: `{b_runtime.get('last_failure_at', '-') or '-'}`")
    with runtime_right:
        st.markdown("#### B Schedule Board")
        schedule_rows = []
        for task in b_schedule.get("tasks", []):
            schedule_rows.append({
                "작업": task.get("label", task.get("task_key", "-")),
                "주기": task.get("cadence", "-"),
                "기대 일정": task.get("expected_schedule", "-"),
                "상태": task.get("status", "-"),
                "최근 성공": task.get("last_success_at", "-") or "-",
                "최근 실패": task.get("last_failure_at", "-") or "-",
                "다음 예정": task.get("next_due_at", "-") or "-",
                "실행 시간": _fmt_elapsed(task.get("last_duration_sec")),
                "비고": task.get("note", "-") or "-",
            })
        if schedule_rows:
            st.dataframe(pd.DataFrame(schedule_rows), use_container_width=True, hide_index=True)
        else:
            st.info("B 일정 상태 파일이 아직 없습니다.")

    st.markdown("#### Timeframe Integrity")
    tf1, tf2, tf3, tf4 = st.columns(4)
    with tf1:
        ui_metric("TF Integrity", tf_integrity, sub=tf_normalized.get("bot_config", "-") or "-")
    with tf2:
        ui_metric("Live TF", tf_normalized.get("heartbeat", "-") or "-", sub="heartbeat")
    with tf3:
        ui_metric("Approved TF", tf_normalized.get("approved", "-") or "-", sub="approved config")
    with tf4:
        ui_metric("Last Trade TF", tf_normalized.get("last_trade", "-") or "-", sub=last_trade.get("timestamp", "-") or "-")

    tf_rows = [{"소스": key, "timeframe": value or "(missing)"} for key, value in tf_normalized.items()]
    st.dataframe(pd.DataFrame(tf_rows), use_container_width=True, hide_index=True)
    if tf_integrity == "MISMATCH":
        st.warning("timeframe 정의가 승인/적용/실거래 체인에서 일치하지 않습니다.")
    elif tf_integrity == "PARTIAL":
        st.info("일부 체인에 timeframe 기록이 누락되어 있습니다. 신규 배포/거래부터 채워지도록 보강했습니다.")

    st.markdown("#### 레짐 검증 / 파라미터 변화")
    r1, r2, r3, r4 = st.columns(4)
    with r1:
        ui_metric(
            "Regime TF",
            live_tf,
            sub=regime_validation.get("generated_at", regime_audit.get("generated_at", "-")),
        )
    with r2:
        ui_metric(
            "분류 품질 Δ",
            _fmt_pct_delta(audit_best.get("balanced_accuracy", 0) * 100, audit_current.get("balanced_accuracy", 0) * 100),
            sub="balanced accuracy %",
        )
    with r3:
        ui_metric(
            "백테스트 ROI Δ",
            _fmt_pct_delta(regime_current.get("roi", 0), regime_old.get("roi", 0)),
            sub="current vs old_or",
        )
    with r4:
        ui_metric(
            "BOX Trade Share Δ",
            _fmt_pct_delta(regime_current.get("trade_box_share", 0) * 100, regime_old.get("trade_box_share", 0) * 100),
            sub="trade box share %",
        )

    regime_left, regime_right = st.columns((2, 3))
    with regime_left:
        st.markdown("#### 현재/권장 레짐 파라미터")
        st.write(f"- 현재 라이브: `{_fmt_param_set(live_regime_params)}`")
        st.write(f"- 감사 기준 current_or: `{_fmt_param_set(audit_current)}`")
        st.write(f"- 감사 기준 best: `{_fmt_param_set(audit_best)}`")
        st.write(f"- 레짐 검증 시각: `{regime_validation.get('generated_at', '-')}`")
        st.write(f"- 다중 TF 감사 시각: `{regime_audit.get('generated_at', '-')}`")
    with regime_right:
        st.markdown("#### 레짐 파라미터 변경 효과")
        effect_rows = []
        if audit_current or audit_best:
            effect_rows.append({
                "구분": "분류 품질",
                "비교": "current_or -> best",
                "지표": "Balanced Accuracy",
                "이전": _fmt_num(audit_current.get("balanced_accuracy", 0), 4),
                "현재": _fmt_num(audit_best.get("balanced_accuracy", 0), 4),
                "변화": _fmt_num(float(audit_best.get("balanced_accuracy", 0)) - float(audit_current.get("balanced_accuracy", 0)), 4),
            })
            effect_rows.append({
                "구분": "분류 품질",
                "비교": "current_or -> best",
                "지표": "Macro F1",
                "이전": _fmt_num(audit_current.get("macro_f1", 0), 4),
                "현재": _fmt_num(audit_best.get("macro_f1", 0), 4),
                "변화": _fmt_num(float(audit_best.get("macro_f1", 0)) - float(audit_current.get("macro_f1", 0)), 4),
            })
            effect_rows.append({
                "구분": "분류 품질",
                "비교": "current_or -> best",
                "지표": "Trend Recall",
                "이전": _fmt_num(audit_current.get("trend_recall", 0), 4),
                "현재": _fmt_num(audit_best.get("trend_recall", 0), 4),
                "변화": _fmt_num(float(audit_best.get("trend_recall", 0)) - float(audit_current.get("trend_recall", 0)), 4),
            })
            effect_rows.append({
                "구분": "분류 품질",
                "비교": "current_or -> best",
                "지표": "Box Recall",
                "이전": _fmt_num(audit_current.get("box_recall", 0), 4),
                "현재": _fmt_num(audit_best.get("box_recall", 0), 4),
                "변화": _fmt_num(float(audit_best.get("box_recall", 0)) - float(audit_current.get("box_recall", 0)), 4),
            })
        if regime_old or regime_current:
            effect_rows.append({
                "구분": "백테스트",
                "비교": "old_or -> current",
                "지표": "ROI %",
                "이전": _fmt_num(regime_old.get("roi", 0), 2),
                "현재": _fmt_num(regime_current.get("roi", 0), 2),
                "변화": _fmt_num(float(regime_current.get("roi", 0)) - float(regime_old.get("roi", 0)), 2),
            })
            effect_rows.append({
                "구분": "백테스트",
                "비교": "old_or -> current",
                "지표": "Win Rate %",
                "이전": _fmt_num(regime_old.get("win_rate", 0), 2),
                "현재": _fmt_num(regime_current.get("win_rate", 0), 2),
                "변화": _fmt_num(float(regime_current.get("win_rate", 0)) - float(regime_old.get("win_rate", 0)), 2),
            })
            effect_rows.append({
                "구분": "백테스트",
                "비교": "old_or -> current",
                "지표": "Trade Box Share %",
                "이전": _fmt_num(float(regime_old.get("trade_box_share", 0)) * 100, 2),
                "현재": _fmt_num(float(regime_current.get("trade_box_share", 0)) * 100, 2),
                "변화": _fmt_num(float(regime_current.get("trade_box_share", 0) - regime_old.get("trade_box_share", 0)) * 100, 2),
            })
            effect_rows.append({
                "구분": "백테스트",
                "비교": "old_or -> current",
                "지표": "Cand Box Share %",
                "이전": _fmt_num(float(regime_old.get("cand_box_share", 0)) * 100, 2),
                "현재": _fmt_num(float(regime_current.get("cand_box_share", 0)) * 100, 2),
                "변화": _fmt_num(float(regime_current.get("cand_box_share", 0) - regime_old.get("cand_box_share", 0)) * 100, 2),
            })
        if effect_rows:
            st.dataframe(pd.DataFrame(effect_rows), use_container_width=True, hide_index=True)
        else:
            st.info("레짐 검증 결과 파일이 아직 없습니다.")

    with st.expander("Ops 상세 상태", expanded=False):
        left, right = st.columns(2)
        with left:
            st.markdown("#### B 연구 결과")
            st.write(f"- 배치 상태: `{pipeline.get('status', 'N/A')}`")
            st.write(f"- 배치 시각: `{pipeline.get('generated_at', '-')}`")
            st.write(f"- 승인 상태: `{approved.get('status', 'N/A')}`")
            st.write(f"- 승인 사유: `{approved.get('reason', '-')}`")
            st.write(f"- 승인 전략: `{approved_strategy}`")
            st.write(f"- 현재 라이브 전략: `{live_strategy}`")
            candidates = rankings.get("candidates", [])[:5]
            if candidates:
                rows = []
                for item in candidates:
                    rows.append({
                        "전략": item.get("strategy"),
                        "점수": item.get("score"),
                        "사유": item.get("approval_reason", ""),
                    })
                st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
            else:
                st.info("후보 순위 데이터가 없습니다.")
        with right:
            st.markdown("#### A 운영 상태")
            st.write(f"- 감시기 상태: `{watcher.get('status', 'N/A')}`")
            st.write(f"- 감시기 메시지: `{watcher.get('message', '-')}`")
            st.write(f"- 리스크 상태: `{risk.get('status', 'N/A')}`")
            st.write(f"- 전략 일치성: `{'IN SYNC' if config_in_sync else 'MISMATCH'}`")
            st.write(f"- 마지막 heartbeat: `{heartbeat_text}`")
            st.write(f"- 연속 손실: `{risk.get('consecutive_losses', 0)}`")
            st.write(f"- 적용 후 seed 변화: `{risk.get('post_apply_seed_change_pct', 0):+.2f}%`")
            st.write(f"- 당일 seed 변화: `{risk.get('today_seed_change_pct', 0):+.2f}%`")
            if risk.get("rollback_message"):
                st.warning(f"롤백 메시지: {risk.get('rollback_message')}")

    st.markdown("#### 최근 배포/롤백 이력")
    if deployment_history:
        rows = []
        for item in reversed(deployment_history[-10:]):
            rows.append({
                "시각": item.get("deployed_at") or item.get("rolled_back_at") or item.get("timestamp", "-"),
                "동작": item.get("action", "-"),
                "TF": item.get("timeframe") or ((item.get("deployed_config") or {}).get("timeframe")) or "-",
                "전략": (
                    (item.get("deployed_config") or {}).get("strategy_names")
                    or (item.get("config") or {}).get("strategy_names")
                    or ((item.get("previous_config") or {}).get("strategy_names") if item.get("action") == "rollback" else "-")
                ),
                "승인 토큰": item.get("approval_token", "-"),
                "사유": item.get("reason", "-"),
            })
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    else:
        st.info("아직 기록된 배포/롤백 이력이 없습니다.")


def render_research_schedule_settings():
    cfg = load_research_schedule()
    weekday_options = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    timeframe_options = list(SUPPORTED_TRADING_TIMEFRAMES)

    st.markdown("### 🗓️ Research Schedule Settings")
    st.caption("일간/주간/월간 검증의 일정과 범위를 여기서 저장하면 research scheduler가 이 값을 읽어 실행합니다.")

    with st.form("research_schedule_form"):
        st.markdown("#### Daily")
        d1, d2, d3, d4 = st.columns(4)
        with d1:
            daily_enabled = st.toggle("Daily 활성화", value=cfg["daily"].get("enabled", True), key="rs_daily_enabled")
        with d2:
            daily_time = st.text_input("Daily 시각 (HH:MM)", value=cfg["daily"].get("time_kst", "01:00"), key="rs_daily_time")
        with d3:
            daily_allow_live = st.toggle("Live에서도 허용", value=cfg["daily"].get("allow_live", False), key="rs_daily_allow_live")
        with d4:
            daily_candidate_limit = st.number_input("Daily 후보 수", min_value=1, max_value=10, value=int(cfg["daily"].get("candidate_limit", 3)), key="rs_daily_candidate_limit")
        d5, d6, d7 = st.columns(3)
        with d5:
            daily_primary_tf = st.selectbox(
                "Daily Primary TF",
                timeframe_options,
                index=timeframe_options.index(cfg["daily"].get("primary_timeframe", "15m")) if cfg["daily"].get("primary_timeframe", "15m") in timeframe_options else 0,
                key="rs_daily_primary_tf",
            )
        with d6:
            daily_shadow_tfs = st.multiselect(
                "Daily Shadow TFs",
                timeframe_options,
                default=[tf for tf in cfg["daily"].get("shadow_timeframes", []) if tf in timeframe_options],
                key="rs_daily_shadow_tfs",
            )
        with d7:
            anchor_label = st.text_input("Anchor 라벨", value=cfg["daily"]["windows"].get("anchor_label", "since_manual_anchor"), key="rs_daily_anchor_label")
        d8, d9 = st.columns(2)
        with d8:
            anchor_timestamp = st.text_input("Anchor 시각", value=cfg["daily"]["windows"].get("anchor_timestamp", "2026-04-11 18:53:00"), key="rs_daily_anchor_timestamp")
        with d9:
            recent_days_csv = st.text_input(
                "최근 기간(일, CSV)",
                value=",".join(str(x) for x in cfg["daily"]["windows"].get("recent_days", [7, 14])),
                key="rs_daily_recent_days",
            )

        st.markdown("#### Weekly")
        w1, w2, w3 = st.columns(3)
        with w1:
            weekly_enabled = st.toggle("Weekly 활성화", value=cfg["weekly"].get("enabled", True), key="rs_weekly_enabled")
        with w2:
            weekly_day = st.selectbox("Weekly 요일", weekday_options, index=weekday_options.index(cfg["weekly"].get("day_of_week", "sun")), key="rs_weekly_day")
        with w3:
            weekly_time = st.text_input("Weekly 시각 (HH:MM)", value=cfg["weekly"].get("time_kst", "02:00"), key="rs_weekly_time")
        w4, w5 = st.columns(2)
        with w4:
            weekly_allow_live = st.toggle("Live에서도 허용", value=cfg["weekly"].get("allow_live", False), key="rs_weekly_allow_live")
        with w5:
            weekly_tfs = st.multiselect(
                "Weekly 타임프레임",
                timeframe_options,
                default=[tf for tf in cfg["weekly"].get("timeframes", timeframe_options) if tf in timeframe_options],
                key="rs_weekly_tfs",
            )
        ws1, ws2, ws3 = st.columns(3)
        with ws1:
            weekly_step_audit = st.toggle("Weekly: multi_tf_regime_audit", value=cfg["weekly"]["steps"].get("multi_tf_regime_audit", True), key="rs_weekly_step_audit")
        with ws2:
            weekly_step_bt = st.toggle("Weekly: current_backtest_validation", value=cfg["weekly"]["steps"].get("current_backtest_validation", True), key="rs_weekly_step_bt")
        with ws3:
            weekly_step_rule = st.toggle("Weekly: validate_regime_rule_structures", value=cfg["weekly"]["steps"].get("validate_regime_rule_structures", True), key="rs_weekly_step_rule")

        st.markdown("#### Monthly")
        m1, m2, m3 = st.columns(3)
        with m1:
            monthly_enabled = st.toggle("Monthly 활성화", value=cfg["monthly"].get("enabled", True), key="rs_monthly_enabled")
        with m2:
            monthly_dom = st.number_input("Monthly 일자", min_value=1, max_value=28, value=int(cfg["monthly"].get("day_of_month", 1)), key="rs_monthly_dom")
        with m3:
            monthly_time = st.text_input("Monthly 시각 (HH:MM)", value=cfg["monthly"].get("time_kst", "03:00"), key="rs_monthly_time")
        m4, m5, m6 = st.columns(3)
        with m4:
            monthly_allow_live = st.toggle("Live에서도 허용", value=cfg["monthly"].get("allow_live", False), key="rs_monthly_allow_live")
        with m5:
            monthly_tfs = st.multiselect(
                "Monthly 기준 TFs",
                timeframe_options,
                default=[tf for tf in cfg["monthly"].get("timeframes", ["3m", "5m", "15m", "30m", "1h", "4h", "1d"]) if tf in timeframe_options],
                key="rs_monthly_tf",
            )
        with m6:
            monthly_days = st.number_input("Monthly 기간(일)", min_value=30, max_value=1500, value=int(cfg["monthly"].get("days", 365)), key="rs_monthly_days")
        ms1, ms2, ms3, ms4, ms5 = st.columns(5)
        with ms1:
            monthly_step_candidates = st.toggle("Monthly: candidate_universe_refresh", value=cfg["monthly"]["steps"].get("candidate_universe_refresh", True), key="rs_monthly_step_candidates")
        with ms2:
            monthly_step_price = st.toggle("Monthly: price_action_regime_study", value=cfg["monthly"]["steps"].get("price_action_regime_study", True), key="rs_monthly_step_price")
        with ms3:
            monthly_step_audit = st.toggle("Monthly: multi_tf_regime_audit", value=cfg["monthly"]["steps"].get("multi_tf_regime_audit", True), key="rs_monthly_step_audit")
        with ms4:
            monthly_step_bt = st.toggle("Monthly: current_backtest_validation", value=cfg["monthly"]["steps"].get("current_backtest_validation", True), key="rs_monthly_step_bt")
        with ms5:
            monthly_step_rule = st.toggle("Monthly: validate_regime_rule_structures", value=cfg["monthly"]["steps"].get("validate_regime_rule_structures", True), key="rs_monthly_step_rule")

        submitted = st.form_submit_button("연구 스케줄 저장")
        if submitted:
            recent_days = []
            for item in recent_days_csv.split(","):
                item = item.strip()
                if item.isdigit():
                    recent_days.append(int(item))
            new_cfg = {
                "daily": {
                    "enabled": daily_enabled,
                    "time_kst": daily_time.strip(),
                    "allow_live": daily_allow_live,
                    "primary_timeframe": daily_primary_tf,
                    "shadow_timeframes": [tf for tf in daily_shadow_tfs if tf != daily_primary_tf],
                    "candidate_limit": int(daily_candidate_limit),
                    "windows": {
                        "anchor_label": anchor_label.strip(),
                        "anchor_timestamp": anchor_timestamp.strip(),
                        "recent_days": recent_days or [7, 14],
                    },
                },
                "weekly": {
                    "enabled": weekly_enabled,
                    "day_of_week": weekly_day,
                    "time_kst": weekly_time.strip(),
                    "allow_live": weekly_allow_live,
                    "timeframes": weekly_tfs or timeframe_options,
                    "steps": {
                        "multi_tf_regime_audit": weekly_step_audit,
                        "current_backtest_validation": weekly_step_bt,
                        "validate_regime_rule_structures": weekly_step_rule,
                    },
                },
                "monthly": {
                    "enabled": monthly_enabled,
                    "day_of_month": int(monthly_dom),
                    "time_kst": monthly_time.strip(),
                    "allow_live": monthly_allow_live,
                    "timeframes": monthly_tfs or [daily_primary_tf],
                    "days": int(monthly_days),
                    "steps": {
                        "candidate_universe_refresh": monthly_step_candidates,
                        "price_action_regime_study": monthly_step_price,
                        "multi_tf_regime_audit": monthly_step_audit,
                        "current_backtest_validation": monthly_step_bt,
                        "validate_regime_rule_structures": monthly_step_rule,
                    },
                },
            }
            save_research_schedule(new_cfg)
            st.success("연구 스케줄 설정을 저장했습니다.")
            st.rerun()


def apply_bot_config(final_params, use_integrated, trend_key, box_key, single_mode_type, applied_by):
    config_path = CONFIG_FILE
    if os.path.exists(config_path):
        shutil.copy2(config_path, config_path + ".bak")

    prev_cfg = load_json(CONFIG_FILE, {})
    archive_strategy_analysis(prev_cfg)

    active_key = trend_key if single_mode_type == "trend" else box_key
    display_names = build_strategy_display_names(use_integrated, trend_key, box_key, single_mode_type)

    prev_cfg = load_json(CONFIG_FILE, {})
    timeframe = final_params.get("timeframe", prev_cfg.get("timeframe", "15m"))
    final_params.setdefault(
        "regime_rule",
        REGIME_TIMEFRAME_DEFAULTS.get(timeframe, REGIME_TIMEFRAME_DEFAULTS["15m"])["regime_rule"],
    )
    bot_cfg = {
        **prev_cfg,
        **final_params,
        "strategy_key": active_key if not use_integrated else "INTEGRATED_MODE",
        "trend_strategy_key": trend_key,
        "box_strategy_key": box_key,
        "strategy_names": display_names,
        "applied_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "tracking_started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "applied_by": applied_by,
        "use_integrated_mode": use_integrated,
    }
    bot_cfg = normalize_strategy_config(bot_cfg, include_metadata=True)
    save_json(CONFIG_FILE, bot_cfg)
    live_status = load_json(STATUS_FILE, {})
    live_status.update({
        "strategy_key": bot_cfg.get("strategy_key"),
        "trend_strategy_key": trend_key,
        "box_strategy_key": box_key,
        "use_integrated_mode": use_integrated,
        "strategy_names": display_names,
        "applied_at": bot_cfg.get("applied_at"),
        "tracking_started_at": bot_cfg.get("tracking_started_at"),
        "regime_rule": bot_cfg.get("regime_rule", live_status.get("regime_rule")),
        "adx_threshold": bot_cfg.get("adx_threshold", live_status.get("adx_threshold")),
        "di_gap_threshold": bot_cfg.get("di_gap_threshold", live_status.get("di_gap_threshold")),
        "dx_threshold": bot_cfg.get("dx_threshold", live_status.get("dx_threshold")),
        "tr_multiplier": bot_cfg.get("tr_multiplier", live_status.get("tr_multiplier")),
        "leverage": bot_cfg.get("leverage", live_status.get("leverage")),
        "risk_percent": bot_cfg.get("risk_percent", live_status.get("risk_percent")),
        "effective_param_keys": bot_cfg.get("effective_param_keys", []),
        "ignored_param_keys": bot_cfg.get("ignored_param_keys", []),
    })
    save_json(STATUS_FILE, live_status)
    return display_names


def get_strategy_meta(strategy_key):
    if not strategy_key or "/" not in strategy_key:
        return None
    category, name = strategy_key.split("/", 1)
    cat = STRATEGY_LIBRARY.get(category, {})
    return cat.get("sub", {}).get(name)


def get_live_indicator_panels(status):
    panels = []
    trend_key = status.get("trend_strategy_key")
    box_key = status.get("box_strategy_key")
    strategy_key = status.get("strategy_key")

    key_sequence = [trend_key, box_key] if status.get("use_integrated_mode", False) else [strategy_key or trend_key or box_key]
    for key in key_sequence:
        meta = get_strategy_meta(key)
        if not meta:
            continue
        panels.append({
            "title": key.split("/")[-1],
            "indicators": meta.get("indicators", []),
        })
    while len(panels) < 2:
        panels.append({"title": "Core Indicators", "indicators": ["ADX", "RSI", "ATR"]})
    return panels[:2]


LIVE_INDICATOR_COLORS = {
    "adx": "#38bdf8",
    "plus_di": "#22c55e",
    "minus_di": "#ef4444",
    "ema_fast": "#f59e0b",
    "ema_mid": "#60a5fa",
    "ema_slow": "#fb7185",
    "rsi": "#a855f7",
    "macd": "#f97316",
    "macd_signal": "#06b6d4",
    "stoch_k": "#10b981",
    "stoch_d": "#f43f5e",
    "bb_band": "#94a3b8",
    "bb_mid": "#e2e8f0",
    "kc_band": "#fdba74",
    "kc_mid": "#f8fafc",
    "supertrend": "#14b8a6",
    "atr": "#f97316",
    "dc_upper": "#fde68a",
    "dc_lower": "#fca5a5",
    "price_ema": "#facc15",
}


def add_live_indicator_traces(fig, df, panel, row, col):
    panel_state = {
        "has_oscillator": False,
        "has_centered": False,
        "has_price_overlay": False,
        "primary_series": [],
        "secondary_series": [],
    }

    def add_series(series_name, trace_name, color, width=1.5, secondary=False):
        if series_name not in df.columns:
            return
        fig.add_trace(
            go.Scatter(
                x=df["ts"],
                y=df[series_name],
                line=dict(color=color, width=width),
                name=trace_name,
            ),
            row=row,
            col=col,
            secondary_y=secondary,
        )
        target = "secondary_series" if secondary else "primary_series"
        panel_state[target].append(series_name)

    indicators = panel.get("indicators", [])
    drawn = set()
    for name in indicators:
        lower = name.lower()
        if "adx" in lower and "adx" not in drawn and "adx" in df.columns:
            add_series("adx", f'{panel["title"]} ADX', LIVE_INDICATOR_COLORS["adx"], width=2, secondary=False)
            if "plus_di" in df.columns:
                add_series("plus_di", "+DI", LIVE_INDICATOR_COLORS["plus_di"], width=1, secondary=False)
                add_series("minus_di", "-DI", LIVE_INDICATOR_COLORS["minus_di"], width=1, secondary=False)
            panel_state["has_oscillator"] = True
            drawn.add("adx")
        elif "ema9" in lower and "ema9" in df.columns:
            add_series("ema9", "EMA9", LIVE_INDICATOR_COLORS["ema_fast"], secondary=True)
            panel_state["has_price_overlay"] = True
        elif "ema21" in lower and "ema21" in df.columns:
            add_series("ema21", "EMA21", LIVE_INDICATOR_COLORS["ema_mid"], secondary=True)
            panel_state["has_price_overlay"] = True
        elif "ema20" in lower and "ema20" in df.columns:
            add_series("ema20", "EMA20", LIVE_INDICATOR_COLORS["ema_mid"], secondary=True)
            panel_state["has_price_overlay"] = True
        elif "ema50" in lower and "ema50" in df.columns:
            add_series("ema50", "EMA50", LIVE_INDICATOR_COLORS["ema_slow"], secondary=True)
            panel_state["has_price_overlay"] = True
        elif "rsi" in lower and "rsi" not in drawn and "rsi" in df.columns:
            add_series("rsi", f'{panel["title"]} RSI', LIVE_INDICATOR_COLORS["rsi"], width=1.6, secondary=False)
            panel_state["has_oscillator"] = True
            drawn.add("rsi")
        elif "macd" in lower and "macd" in df.columns:
            add_series("macd", "MACD", LIVE_INDICATOR_COLORS["macd"], secondary=False)
            add_series("macd_signal", "MACD Signal", LIVE_INDICATOR_COLORS["macd_signal"], width=1.2, secondary=False)
            panel_state["has_centered"] = True
        elif "stoch" in lower and "stoch_k" in df.columns:
            add_series("stoch_k", "%K", LIVE_INDICATOR_COLORS["stoch_k"], width=1.4, secondary=False)
            add_series("stoch_d", "%D", LIVE_INDICATOR_COLORS["stoch_d"], width=1.2, secondary=False)
            panel_state["has_oscillator"] = True
        elif ("bb" in lower or "볼린저" in name) and "bb_upper" in df.columns:
            add_series("bb_upper", "BB Upper", LIVE_INDICATOR_COLORS["bb_band"], width=1, secondary=True)
            add_series("bb_mid", "BB Mid", LIVE_INDICATOR_COLORS["bb_mid"], width=1, secondary=True)
            add_series("bb_lower", "BB Lower", LIVE_INDICATOR_COLORS["bb_band"], width=1, secondary=True)
            panel_state["has_price_overlay"] = True
        elif ("kc" in lower or "켈트너" in name) and "kc_upper" in df.columns:
            add_series("kc_upper", "KC Upper", LIVE_INDICATOR_COLORS["kc_band"], width=1, secondary=True)
            add_series("kc_mid", "KC Mid", LIVE_INDICATOR_COLORS["kc_mid"], width=1, secondary=True)
            add_series("kc_lower", "KC Lower", LIVE_INDICATOR_COLORS["kc_band"], width=1, secondary=True)
            panel_state["has_price_overlay"] = True
        elif ("supertrend" in lower or "st_line" in lower or "슈퍼트렌드" in name) and "st_line" in df.columns:
            add_series("st_line", "Supertrend", LIVE_INDICATOR_COLORS["supertrend"], width=1.6, secondary=True)
            panel_state["has_price_overlay"] = True
        elif "atr" in lower and "atr" in df.columns:
            add_series("atr", "ATR", LIVE_INDICATOR_COLORS["atr"], secondary=False)
        elif ("donchian" in lower or "dc_" in lower) and "dc_upper" in df.columns:
            add_series("dc_upper", "DC Upper", LIVE_INDICATOR_COLORS["dc_upper"], width=1, secondary=True)
            add_series("dc_lower", "DC Lower", LIVE_INDICATOR_COLORS["dc_lower"], width=1, secondary=True)
            panel_state["has_price_overlay"] = True

    return panel_state


def set_live_panel_axis(fig, df, panel_state, row, col):
    if panel_state["primary_series"]:
        vals = pd.concat([df[s] for s in panel_state["primary_series"]], axis=1).stack().dropna()
        if not vals.empty:
            if panel_state["has_oscillator"]:
                fig.update_yaxes(range=[0, 100], row=row, col=col, secondary_y=False)
            elif panel_state["has_centered"]:
                lo, hi = float(vals.min()), float(vals.max())
                pad = max((hi - lo) * 0.15, 0.5)
                fig.update_yaxes(range=[lo - pad, hi + pad], row=row, col=col, secondary_y=False)
            else:
                lo, hi = float(vals.min()), float(vals.max())
                pad = max((hi - lo) * 0.15, 1e-6)
                fig.update_yaxes(range=[lo - pad, hi + pad], row=row, col=col, secondary_y=False)

    if panel_state["secondary_series"]:
        vals = pd.concat([df[s] for s in panel_state["secondary_series"]], axis=1).stack().dropna()
        if not vals.empty:
            lo, hi = float(vals.min()), float(vals.max())
            pad = max((hi - lo) * 0.03, max(abs(hi) * 0.002, 1e-6))
            fig.update_yaxes(range=[lo - pad, hi + pad], row=row, col=col, secondary_y=True)


def render_trade_candle_chart(df_bt, trades):
    if df_bt.empty:
        return
    fig = go.Figure()
    fig.add_trace(go.Candlestick(
        x=df_bt["ts"],
        open=df_bt["open"],
        high=df_bt["high"],
        low=df_bt["low"],
        close=df_bt["close"],
        name="Candle",
    ))

    if trades:
        t_df = pd.DataFrame(trades)
        for side, color, symbol, label in [
            ("LONG", "#22c55e", "triangle-up", "LONG Entry"),
            ("SHORT", "#ef4444", "triangle-down", "SHORT Entry"),
        ]:
            entries = t_df[t_df["side"] == side]
            if not entries.empty:
                fig.add_trace(go.Scatter(
                    x=entries["entry_time"],
                    y=entries["entry_price"],
                    mode="markers",
                    marker=dict(color=color, size=11, symbol=symbol, line=dict(color="white", width=1)),
                    name=label,
                ))

        win_df = t_df[t_df["result"] == "WIN"]
        loss_df = t_df[t_df["result"] == "LOSS"]
        if not win_df.empty:
            fig.add_trace(go.Scatter(
                x=win_df["exit_time"],
                y=win_df["exit_price"],
                mode="markers",
                marker=dict(color="#facc15", size=10, symbol="star", line=dict(color="white", width=1)),
                name="Take Profit",
            ))
        if not loss_df.empty:
            fig.add_trace(go.Scatter(
                x=loss_df["exit_time"],
                y=loss_df["exit_price"],
                mode="markers",
                marker=dict(color="#fb7185", size=10, symbol="x", line=dict(color="white", width=1)),
                name="Stop Loss",
            ))

    fig.update_layout(
        height=520,
        template="plotly_dark",
        margin=dict(l=20, r=20, t=40, b=20),
        xaxis_rangeslider_visible=False,
    )
    st.plotly_chart(fig, use_container_width=True)

def render_regime_help(timeframe, adx_threshold, di_gap_threshold, dx_threshold, tr_multiplier):
    defaults = REGIME_TIMEFRAME_DEFAULTS.get(timeframe, REGIME_TIMEFRAME_DEFAULTS['15m'])
    rule_name = defaults['regime_rule']
    rule_label = REGIME_RULE_LABELS.get(rule_name, rule_name)
    st.caption(
        f"현재 분봉 `{timeframe}`의 기본 국면 판정은 `{rule_label}` 기준입니다."
    )
    with st.expander("국면 판정 기준 설명", expanded=False):
        if rule_name == 'at_least_2':
            rule_desc = "- 아래 4개 조건 중 `2개 이상` 만족하면 `TREND`, 아니면 `BOX`"
        elif rule_name == 'at_least_3':
            rule_desc = "- 아래 4개 조건 중 `3개 이상` 만족하면 `TREND`, 아니면 `BOX`"
        elif rule_name == 'adx_dx_core':
            rule_desc = "- `ADX+DX`, `ADX+DI Gap`, 또는 `DI Gap+DX+TR` 조합이 맞으면 `TREND`, 아니면 `BOX`"
        else:
            rule_desc = "- 아래 4개 조건 중 `하나라도` 만족하면 `TREND`, 아니면 `BOX`"

        st.markdown(f"""
**현재 판정식**

{rule_desc}

- `ADX > {adx_threshold}` 이면 추세 강도가 충분하다고 보고 조건 `충족`
- `|DI+ - DI-| > {di_gap_threshold}` 이면 매수/매도 힘의 차이가 크다고 보고 조건 `충족`
- `DX > {dx_threshold}` 이면 방향성이 강하다고 보고 조건 `충족`
- `TR > ATR x {tr_multiplier}` 이면 평소보다 변동성이 급증한 돌파 구간으로 보고 조건 `충족`

**파라미터 해석**

- `ADX 임계값`: 높일수록 강한 추세에서만 TREND로 분류되고, 낮출수록 더 자주 TREND로 넘어갑니다.
- `DI Gap Threshold`: 높일수록 방향 우위가 아주 뚜렷할 때만 TREND로 인정하고, 낮출수록 작은 힘 차이도 추세로 봅니다.
- `DX Threshold`: 높일수록 방향성이 강한 구간만 TREND로 보고, 낮출수록 추세 초입도 빠르게 TREND로 분류합니다.
- `TR Stability Multiplier`: 높일수록 정말 큰 변동성 급증만 돌파로 인정하고, 낮출수록 작은 변동성 확대도 TREND 신호로 반영합니다.

**요약**

- 규칙 구조를 보수적으로 바꾸면 `BOX 판정이 늘고` 더 강한 추세만 잡습니다.
- 값을 전반적으로 높여도 비슷한 효과가 있지만, 최근 검증에서는 `구조 변경`이 `수치 변경`보다 더 중요했습니다.
- Integrated Mode에서는 이 판정 결과에 따라 `추세 전략` 또는 `박스 전략`이 자동 선택됩니다.
- Single Mode에서는 전략 전환은 하지 않지만, 같은 기준으로 시장 상태를 `TREND/BOX`로 라벨링해 결과 분석에 사용합니다.
        """)


def sync_backtest_regime_defaults(timeframe):
    defaults = REGIME_TIMEFRAME_DEFAULTS.get(timeframe, REGIME_TIMEFRAME_DEFAULTS["15m"])
    st.session_state["bt_regime_rule"] = defaults["regime_rule"]
    st.session_state["bt_adx_threshold"] = int(defaults["adx_threshold"])
    st.session_state["bt_di_gap_threshold"] = int(defaults["di_gap_threshold"])
    st.session_state["bt_dx_threshold"] = int(defaults["dx_threshold"])
    st.session_state["bt_tr_multiplier"] = float(defaults["tr_multiplier"])
    st.session_state["_bt_last_synced_tf"] = timeframe


def maybe_sync_backtest_regime_defaults(timeframe):
    auto_apply = st.session_state.get("bt_auto_regime_defaults", True)
    last_synced_tf = st.session_state.get("_bt_last_synced_tf")
    if auto_apply and last_synced_tf != timeframe:
        sync_backtest_regime_defaults(timeframe)


def render_backtest_regime_defaults_notice(timeframe):
    defaults = REGIME_TIMEFRAME_DEFAULTS.get(timeframe, REGIME_TIMEFRAME_DEFAULTS["15m"])
    rule_name = defaults["regime_rule"]
    rule_label = REGIME_RULE_LABELS.get(rule_name, rule_name)
    st.info(
        " / ".join([
            f"{timeframe} 권장 규칙: {rule_label}",
            f"ADX {defaults['adx_threshold']}",
            f"DI Gap {defaults['di_gap_threshold']}",
            f"DX {defaults['dx_threshold']}",
            f"TR x{defaults['tr_multiplier']}",
        ])
    )


def sync_optimizer_regime_defaults(prefix, timeframe):
    defaults = REGIME_TIMEFRAME_DEFAULTS.get(timeframe, REGIME_TIMEFRAME_DEFAULTS["15m"])
    rule_key = f"{prefix}_regime_rule"
    adx_key = "bg_adx" if prefix == "bg" else "opt_adx_range"
    di_key = "bg_di_gap" if prefix == "bg" else "opt_di_gap_range"
    dx_key = "bg_dx" if prefix == "bg" else "opt_dx_range"
    tr_key = "bg_tr_mult" if prefix == "bg" else "opt_tr_mult_range"

    st.session_state[rule_key] = defaults["regime_rule"]
    st.session_state[adx_key] = fmt_param_value(defaults["adx_threshold"])
    st.session_state[di_key] = fmt_param_value(defaults["di_gap_threshold"])
    st.session_state[dx_key] = fmt_param_value(defaults["dx_threshold"])
    st.session_state[tr_key] = fmt_param_value(defaults["tr_multiplier"])
    st.session_state[f"_{prefix}_last_synced_tf"] = timeframe


def maybe_sync_optimizer_regime_defaults(prefix, timeframe):
    auto_key = f"{prefix}_auto_regime_defaults"
    last_key = f"_{prefix}_last_synced_tf"
    if st.session_state.get(auto_key, True) and st.session_state.get(last_key) != timeframe:
        sync_optimizer_regime_defaults(prefix, timeframe)


def render_optimizer_regime_defaults_notice(prefix, timeframe):
    defaults = REGIME_TIMEFRAME_DEFAULTS.get(timeframe, REGIME_TIMEFRAME_DEFAULTS["15m"])
    rule_name = st.session_state.get(f"{prefix}_regime_rule", defaults["regime_rule"])
    rule_label = REGIME_RULE_LABELS.get(rule_name, rule_name)
    st.info(
        " / ".join([
            f"{timeframe} 권장 규칙: {rule_label}",
            f"ADX {defaults['adx_threshold']}",
            f"DI Gap {defaults['di_gap_threshold']}",
            f"DX {defaults['dx_threshold']}",
            f"TR x{defaults['tr_multiplier']}",
        ])
    )


def render_live_regime_panel(status):
    detail = status.get("regime_detail") or {}
    if not detail:
        st.info("국면 상세 정보가 아직 없습니다. 봇 heartbeat가 한 번 더 갱신되면 표시됩니다.")
        return

    regime = status.get("regime", "N/A")
    state = detail.get("state", "unknown")
    confidence = float(detail.get("confidence", 0) or 0)
    score = float(detail.get("score", 0) or 0)
    transition_risk = float(detail.get("transition_risk", 0) or 0)
    trigger_count = int(detail.get("count", 0) or 0)
    rule_name = detail.get("rule", status.get("regime_rule", ""))
    rule_label = detail.get("rule_label", REGIME_RULE_LABELS.get(rule_name, rule_name))

    regime_color = "#f59e0b" if regime == "TREND" else "#3b82f6"
    state_map = {
        "strong": ("확정 강함", "#10b981"),
        "confirmed": ("확정", "#38bdf8"),
        "transition": ("경계 구간", "#f59e0b"),
    }
    state_label, state_color = state_map.get(state, (state, "#9ca3af"))

    st.markdown("### 🧭 현재 국면 판정 상세")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        ui_metric("현재 국면", regime, sub=state_label)
    with c2:
        ui_metric("Regime Score", f"{score:.1f}/100", sub=f"Triggered {trigger_count}/4")
    with c3:
        ui_metric("Confidence", f"{confidence*100:.0f}%", sub=detail.get("confidence_label", "-"))
    with c4:
        ui_metric("Transition Risk", f"{transition_risk*100:.0f}%", sub=rule_label)

    st.progress(max(0.0, min(1.0, confidence)), text=f"{regime} confidence {confidence*100:.0f}%")
    st.markdown(
        f"""
        <div style="background:#111827;border:1px solid #374151;border-radius:12px;padding:16px 18px;margin:10px 0 14px 0">
            <div style="display:flex;justify-content:space-between;gap:12px;align-items:center;flex-wrap:wrap">
                <div>
                    <div style="font-size:12px;color:#9ca3af">판정 요약</div>
                    <div style="font-size:16px;font-weight:700;color:{regime_color}">{regime}</div>
                </div>
                <div style="padding:6px 10px;border-radius:999px;background:rgba(255,255,255,0.06);color:{state_color};font-size:12px;font-weight:700">
                    {state_label}
                </div>
            </div>
            <div style="font-size:13px;color:#d1d5db;margin-top:12px;line-height:1.5">
                {detail.get("summary", "요약 정보 없음")}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    active_conditions = detail.get("active_conditions", [])
    inactive_conditions = detail.get("inactive_conditions", [])
    matched_patterns = detail.get("matched_patterns", [])

    left, right = st.columns(2)
    with left:
        st.markdown("**활성 조건**")
        if active_conditions:
            st.caption(" | ".join(active_conditions))
        else:
            st.caption("없음")
        if matched_patterns:
            st.markdown("**매칭 패턴**")
            st.caption(" | ".join(matched_patterns))
    with right:
        st.markdown("**비활성 조건**")
        if inactive_conditions:
            st.caption(" | ".join(inactive_conditions))
        else:
            st.caption("없음")

    rows = []
    for key in ("adx", "di_gap", "dx", "tr"):
        item = (detail.get("condition_values") or {}).get(key, {})
        rows.append({
            "조건": item.get("label", key),
            "현재값": item.get("value", "-"),
            "임계값": item.get("threshold", "-"),
            "판정": "충족" if item.get("hit") else "미충족",
            "차이": item.get("gap", "-"),
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)


def get_strategy_context(use_integrated, trend_key, box_key, single_mode_type='trend'):
    active_key = trend_key if single_mode_type == 'trend' else box_key
    active_keys = [trend_key, box_key] if use_integrated else [active_key]
    if use_integrated:
        merged = merge_params(trend_key, box_key, True)
    else:
        merged = merge_params(active_key, active_key, False)
        if merged:
            merged["trend_strategy_key"] = trend_key
            merged["box_strategy_key"] = box_key
            merged["strategy_key"] = active_key
    return {
        "active_key": active_key,
        "active_keys": active_keys,
        "merged": merged,
    }


STRATEGY_PERCENT_KEYS = {
    "trend_tp", "trend_sl", "box_min_tp_dist", "box_sl_buffer",
    "risk_percent", "fee_rate", "slippage"
}

PREFIX_PARAM_BASE_KEYS = {
    "indicator_period", "adx_threshold", "di_gap_threshold", "dx_threshold", "tr_multiplier",
    "trend_tp", "trend_sl", "box_min_tp_dist", "box_sl_buffer",
    "use_candle_filter", "risk_percent", "leverage", "fee_rate", "slippage",
    "strategy_key", "trend_strategy_key", "box_strategy_key", "use_integrated_mode",
    "single_mode_type"
}


def _normalize_param_for_session(key, value):
    if key in STRATEGY_PERCENT_KEYS and isinstance(value, (int, float)):
        return round(float(value) * 100, 2) if float(value) <= 1 else float(value)
    if key == "use_candle_filter":
        return bool(value)
    return value


def sync_prefix_strategy_state(prefix, merged, signature, single_mode_type=None):
    """
    전략 변경 시 prefix별 파라미터 세션을 현재 전략 기본값으로 재동기화한다.
    데이터 설정(tf/days/capital) 같은 비전략 값은 건드리지 않는다.
    """
    sig_key = f"_{prefix}_strategy_signature"
    if st.session_state.get(sig_key) == signature:
        return

    for key in list(st.session_state.keys()):
        if key.startswith(f"{prefix}_u_"):
            del st.session_state[key]

    reset_keys = set(PREFIX_PARAM_BASE_KEYS)
    if merged:
        reset_keys.update(merged.keys())

    for raw_key in reset_keys:
        prefixed = f"{prefix}_{raw_key}"
        if prefixed in st.session_state:
            del st.session_state[prefixed]

    if merged:
        for raw_key, value in merged.items():
            st.session_state[f"{prefix}_{raw_key}"] = _normalize_param_for_session(raw_key, value)

    if single_mode_type is not None:
        st.session_state[f"{prefix}_single_mode_type"] = single_mode_type
    st.session_state[sig_key] = signature


def validate_strategy_params(params):
    errors = []
    strategy_key = params.get("strategy_key")
    trend_key = params.get("trend_strategy_key")
    box_key = params.get("box_strategy_key")
    active_key = trend_key if params.get("use_integrated_mode") else strategy_key or trend_key or box_key

    if params.get("trend_tp", 0) <= 0 or params.get("trend_sl", 0) <= 0:
        errors.append("추세 TP/SL은 0보다 커야 합니다.")
    if params.get("box_min_tp_dist", 0) <= 0 or params.get("box_sl_buffer", 0) <= 0:
        errors.append("박스 TP/SL 관련 값은 0보다 커야 합니다.")
    if params.get("fee_rate", 0) < 0 or params.get("slippage", 0) < 0:
        errors.append("수수료와 슬리피지는 음수가 될 수 없습니다.")
    if params.get("risk_percent", 0) <= 0 or params.get("leverage", 0) <= 0:
        errors.append("리스크 비율과 레버리지는 0보다 커야 합니다.")

    if active_key == "추세 추종/이중 이동평균 + ATR SL":
        ema_short = int(params.get("ema_short", 20))
        ema_long = int(params.get("ema_long", 50))
        if ema_short >= ema_long:
            errors.append("이중 이동평균 + ATR SL은 ema_short < ema_long 이어야 합니다.")

    return errors

def get_param_default(prefix, key, merged, fallback=None):
    ref_default = STRATEGY_REFERENCE_DEFAULTS.get(key, fallback if fallback is not None else 0.5)
    merged_default = merged.get(key, ref_default) if merged else ref_default
    if key in {"trend_tp", "trend_sl", "box_min_tp_dist", "box_sl_buffer", "risk_percent", "fee_rate", "slippage"} and isinstance(merged_default, (int, float)):
        merged_default = float(merged_default) * 100 if float(merged_default) <= 1 else merged_default
    return st.session_state.get(
        f"{prefix}_u_{key}",
        st.session_state.get(f"{prefix}_{key}", merged_default)
    )

def get_range_default(prefix, key, merged, fallback_text):
    raw = st.session_state.get(f"{prefix}_unique_{key}", st.session_state.get(f"{prefix}_{key}"))
    if raw not in (None, ""):
        return str(raw)
    if merged and key in merged:
        val = merged[key]
        if isinstance(val, bool):
            return "true" if val else "false"
        if key in {"trend_tp", "trend_sl", "box_min_tp_dist", "box_sl_buffer", "risk_percent", "fee_rate", "slippage"}:
            return str(round(float(val) * 100, 2))
        return str(val)
    return fallback_text

def render_strategy_cards(trend_key, box_key):
    card_c1, card_c2 = st.columns(2)

    def render_simple_card(key, col, title):
        if not key:
            return
        cat, name = key.split("/", 1)
        data = STRATEGY_LIBRARY[cat]["sub"][name]
        icon = STRATEGY_LIBRARY[cat]["icon"]
        with col:
            st.markdown(f"""
            <div style="background:#111827;border-radius:10px;padding:15px;border:1px solid #374151">
                <div style="font-size:11px;color:#6b7280">{title}</div>
                <div style="font-size:15px;font-weight:700;color:#e5e7eb;margin:4px 0">{icon} {name}</div>
                <div style="font-size:12px;color:#9ca3af;line-height:1.4">{data["description"]}</div>
            </div>
            """, unsafe_allow_html=True)

    render_simple_card(trend_key, card_c1, "CURRENT TREND STRATEGY")
    render_simple_card(box_key, card_c2, "CURRENT BOX STRATEGY")

def render_strategy_selector(prefix, use_integrated, title):
    st.markdown(title)
    all_trend_keys = get_filtered_strategy_keys("trend")
    all_box_keys = get_filtered_strategy_keys("box")
    trend_key = st.session_state.get(f"{prefix}_trend_strategy_key", st.session_state.get('trend_strategy_key', all_trend_keys[0] if all_trend_keys else ''))
    box_key = st.session_state.get(f"{prefix}_box_strategy_key", st.session_state.get('box_strategy_key', all_box_keys[0] if all_box_keys else ''))
    single_mode_type = st.radio(
        "Single Mode 전략 유형",
        options=["trend", "box"],
        format_func=lambda x: "추세 전략" if x == "trend" else "박스권 전략",
        horizontal=True,
        key=f'{prefix}_single_mode_type',
        disabled=use_integrated,
    )
    sel_c1, sel_c2 = st.columns(2)
    with sel_c1:
        trend_idx = all_trend_keys.index(trend_key) if trend_key in all_trend_keys else 0
        trend_key = st.selectbox(
            "추세 전략 선택",
            options=all_trend_keys,
            format_func=lambda x: f"📈 {x.split('/')[-1]}",
            index=trend_idx,
            key=f'{prefix}_trend_strategy_key',
            disabled=(not use_integrated and single_mode_type != 'trend')
        )
    with sel_c2:
        box_idx = all_box_keys.index(box_key) if box_key in all_box_keys else 0
        box_key = st.selectbox(
            "박스권 전략 선택",
            options=all_box_keys,
            format_func=lambda x: f"📦 {x.split('/')[-1]}",
            index=box_idx,
            key=f'{prefix}_box_strategy_key',
            disabled=(not use_integrated and single_mode_type != 'box')
        )
    ctx = get_strategy_context(use_integrated, trend_key, box_key, single_mode_type)
    strategy_signature = f"{use_integrated}|{trend_key}|{box_key}|{single_mode_type}"
    sync_prefix_strategy_state(prefix, ctx["merged"], strategy_signature, single_mode_type)
    if use_integrated:
        st.info(f"🤖 현재 연동 전략: [T: {trend_key.split('/')[-1]}] + [B: {box_key.split('/')[-1]}]")
    else:
        st.info(f"🔥 현재 단일 전략: {'추세 전략' if single_mode_type == 'trend' else '박스권 전략'} / {ctx['active_key'].split('/')[-1]}")
    render_strategy_cards(trend_key, box_key)
    return {
        "trend_key": trend_key,
        "box_key": box_key,
        "single_mode_type": single_mode_type,
        **ctx,
    }

# ── UI 상태 유지 관련 ──
PERSIST_KEYS = [
    'selected_tf', 'start_dt',
    '_bt_strategy_signature', '_bt_last_synced_tf',
    '_bg_strategy_signature', '_bg_last_synced_tf',
    '_opt_strategy_signature', '_opt_last_synced_tf',
    # ── 단일 백테스트 탭 ──
    'bt_tf', 'bt_days', 'bt_capital', 'bt_risk', 'bt_period',
    'bt_adx_threshold', 'bt_di_gap_threshold', 'bt_dx_threshold', 'bt_tr_multiplier',
    'bt_regime_rule', 'bt_auto_regime_defaults',
    'bt_use_candle_filter', 'bt_leverage', 'bt_trend_tp', 'bt_trend_sl',
    'bt_box_min_tp_dist', 'bt_box_sl_buffer', 'bt_fee', 'bt_slippage',
    'bt_use_integrated_mode', 'bt_single_mode_type', 'bt_trend_strategy_key', 'bt_box_strategy_key',
    # ── 백그라운드 최적화 탭 ──
    'bg_tf', 'bg_days', 'bg_capital', 'bg_criteria', 'bg_criteria_radio',
    'bg_use_integrated_mode', 'bg_single_mode_type', 'bg_trend_strategy_key', 'bg_box_strategy_key',
    'bg_period', 'bg_adx', 'bg_di_gap', 'bg_dx', 'bg_tr_mult',
    'bg_regime_rule', 'bg_auto_regime_defaults',
    'bg_trend_tp', 'bg_trend_sl', 'bg_leverage', 'bg_risk',
    # ── 브라우저 최적화 탭 ──
    'opt_tf', 'opt_days', 'opt_capital_box', 'opt_criteria', 'opt_br_criteria_radio',
    'opt_use_integrated_mode', 'opt_single_mode_type', 'opt_trend_strategy_key', 'opt_box_strategy_key',
    'opt_period_range', 'opt_adx_range', 'opt_di_gap_range', 'opt_dx_range', 'opt_tr_mult_range',
    'opt_regime_rule', 'opt_auto_regime_defaults',
    'opt_trend_tp_range', 'opt_trend_sl_range',
    'opt_leverage_range', 'opt_risk_range',
    'opt_box_sl_br', 'opt_box_min_tp_br', 'opt_candle_f_br',
    # ── 전략 연구소 탭 ──
    'lab_selected_keys', 'lab_applied', 'lab_strategy_names',
    'use_integrated_mode', 'trend_strategy_key', 'box_strategy_key', 'lab_single_mode_type',
    'lab_adx_threshold', 'lab_di_gap_threshold', 'lab_dx_threshold', 'lab_tr_multiplier',
    'lab_indicator_period', 'lab_risk_percent', 'lab_leverage',
    'lab_trend_tp', 'lab_trend_sl', 'lab_use_candle_filter',
    'lab_box_min_tp_dist', 'lab_box_sl_buffer',
]

TEXT_WIDGET_STATE_KEYS = {
    'bg_period', 'bg_adx', 'bg_di_gap', 'bg_dx', 'bg_tr_mult',
    'bg_trend_tp', 'bg_trend_sl', 'bg_leverage', 'bg_risk',
    'opt_period_range', 'opt_adx_range', 'opt_di_gap_range',
    'opt_dx_range', 'opt_tr_mult_range', 'opt_trend_tp_range',
    'opt_trend_sl_range', 'opt_leverage_range', 'opt_risk_range',
}

TEXT_WIDGET_STATE_PREFIXES = (
    'bg_unique_',
    'opt_ubr_range_',
)


def normalize_widget_state_value(key, value):
    if key in TEXT_WIDGET_STATE_KEYS or key.startswith(TEXT_WIDGET_STATE_PREFIXES):
        if value is None:
            return ""
        return str(value)
    return value


def safe_text_input(label, value="", key=None, **kwargs):
    if key is not None and key in st.session_state:
        st.session_state[key] = normalize_widget_state_value(key, st.session_state[key])
    return st.text_input(label, value, key=key, **kwargs)

def load_ui_state():
    state = load_json(UI_STATE_FILE, {})
    for k, v in state.items():
        if k not in st.session_state:
            # 날짜 객체 복원
            if k == 'start_dt' and isinstance(v, str):
                try: st.session_state[k] = datetime.strptime(v, '%Y-%m-%d').date()
                except: pass
            else:
                st.session_state[k] = normalize_widget_state_value(k, v)

def save_ui_state():
    """현재 세션의 모든 UI 상태를 파일에 영속화 (리프레시/재실행 시 복원용)"""
    state = {}

    # 1. 정적 PERSIST_KEYS 수집 (날짜 객체는 문자열로 변환)
    for k in PERSIST_KEYS:
        if k in st.session_state:
            v = normalize_widget_state_value(k, st.session_state[k])
            # date 객체는 JSON 직렬화 불가 → 문자열 변환
            if hasattr(v, 'strftime'):
                state[k] = v.strftime('%Y-%m-%d')
            else:
                state[k] = v

    # 2. 모든 탭의 동적 고유 파라미터 키 수집 (접두사 패턴 기반)
    _dyn_prefixes = (
        # 단일 백테스트
        'bt_u_', 'bt_unique_',
        # 전략 연구소
        'lab_u_', 'lab_single_', 'lab_opt_', 'lab_opt_unique_',
        # 백그라운드 최적화
        'bg_unique_',
        # 브라우저 최적화
        'opt_unique_', 'opt_ubr_range_',
    )
    for k in list(st.session_state.keys()):
        if k.startswith(_dyn_prefixes):
            v = normalize_widget_state_value(k, st.session_state[k])
            if hasattr(v, 'strftime'):
                state[k] = v.strftime('%Y-%m-%d')
            else:
                state[k] = v

    save_json(UI_STATE_FILE, state)

# ── 프리셋 관리 (명시적 저장/불러오기) ──
def _preset_key_belongs_to_prefix(prefix, key):
    if key == "_preset_meta":
        return False
    if key.startswith(f"{prefix}_"):
        return True
    if prefix == "lab" and key in {"use_integrated_mode", "trend_strategy_key", "box_strategy_key"}:
        return True
    return False


def _prepare_loaded_preset_state(prefix, data):
    use_integrated = data.get(f"{prefix}_use_integrated_mode")
    trend_key = data.get(f"{prefix}_trend_strategy_key")
    box_key = data.get(f"{prefix}_box_strategy_key")
    single_mode_type = data.get(f"{prefix}_single_mode_type", st.session_state.get(f"{prefix}_single_mode_type", "trend"))
    if use_integrated is not None and trend_key and box_key:
        st.session_state[f"_{prefix}_strategy_signature"] = f"{use_integrated}|{trend_key}|{box_key}|{single_mode_type}"

    tf = data.get(f"{prefix}_tf")
    if tf and data.get(f"{prefix}_auto_regime_defaults", False):
        st.session_state[f"_{prefix}_last_synced_tf"] = tf


def _collect_preset_data(prefix):
    """현재 세션에서 해당 탭의 모든 설정값을 수집"""
    current_config = {}
    
    # 1. 정적 PERSIST_KEYS 중 해당 탭 키 수집
    for k in PERSIST_KEYS:
        if k.startswith(f"{prefix}_") and k in st.session_state:
            current_config[k] = st.session_state[k]
    
    # 2. lab 탭이면 공용 전략 키도 포함
    if prefix == "lab":
        for extra in ['use_integrated_mode', 'trend_strategy_key', 'box_strategy_key',
                      'lab_adx_threshold', 'lab_di_gap_threshold', 'lab_dx_threshold', 'lab_tr_multiplier']:
            if extra in st.session_state:
                current_config[extra] = st.session_state[extra]
    
    # 3. 동적 고유 파라미터 키 수집 (접두사 패턴 매칭)
    dynamic_prefixes = [
        f'{prefix}_u_', f'{prefix}_unique_', f'{prefix}_single_',
        f'{prefix}_opt_',
    ]
    if prefix == "opt":
        dynamic_prefixes.append('opt_ubr_range_')
    for k in list(st.session_state.keys()):
        if k.startswith(tuple(dynamic_prefixes)):
            current_config[k] = st.session_state[k]
    
    return current_config


def render_preset_manager(prefix="lab"):
    """전략 및 파라미터 설정을 이름 붙여 저장/불러오기/삭제하는 UI 컴포넌트"""
    TAB_LABELS = {
        'lab': '전략 연구소', 'bt': '단일 백테스트',
        'bg': '백그라운드 최적화', 'opt': '브라우저 최적화'
    }
    tab_label = TAB_LABELS.get(prefix, prefix.upper())
    
    with st.expander(f"💾 설정 저장 / 불러오기 — {tab_label}", expanded=False):
        presets_all = load_json(PRESETS_FILE, {})
        # 해당 탭의 프리셋만 필터링 (prefix_ 로 시작하는 메타키 또는 전체 저장 형식)
        # 키 형식: "prefix__이름" 으로 탭별 분리
        prefix_header = f"{prefix}__"
        tab_presets = {k[len(prefix_header):]: v
                      for k, v in presets_all.items()
                      if k.startswith(prefix_header)}
        preset_names = list(tab_presets.keys())
        
        st.markdown(
            f'<div style="background:#111827;border-radius:8px;padding:10px 14px;'
            f'border:1px solid #374151;margin-bottom:10px">'
            f'<span style="font-size:12px;color:#6b7280">저장된 프리셋: '
            f'<b style="color:#e5e7eb">{len(preset_names)}개</b></span></div>',
            unsafe_allow_html=True
        )
        
        col_load, col_save = st.columns([3, 2])
        
        with col_load:
            st.markdown("**📂 저장된 설정 불러오기**")            
            if preset_names:
                sel = st.selectbox(
                    "프리셋 선택",
                    options=["-- 선택하세요 --"] + preset_names,
                    key=f"preset_sel_{prefix}",
                    label_visibility="collapsed"
                )
                btn_c1, btn_c2 = st.columns(2)
                with btn_c1:
                    if sel != "-- 선택하세요 --":
                        if st.button("📂 불러오기", key=f"preset_load_{prefix}",
                                     use_container_width=True, type="primary"):
                            data = tab_presets[sel]
                            _prepare_loaded_preset_state(prefix, data)
                            for k, v in data.items():
                                if _preset_key_belongs_to_prefix(prefix, k):
                                    st.session_state[k] = normalize_widget_state_value(k, v)
                            save_ui_state()  # 불러온 후 즉시 영속화
                            st.success(f"✅ '{sel}' 설정을 불러왔습니다!")
                            st.rerun()
                with btn_c2:
                    if sel != "-- 선택하세요 --":
                        if st.button("🗑️ 삭제", key=f"preset_del_{prefix}",
                                     use_container_width=True):
                            full_key = f"{prefix}__{sel}"
                            if full_key in presets_all:
                                del presets_all[full_key]
                                save_json(PRESETS_FILE, presets_all)
                                st.warning(f"'{sel}' 프리셋이 삭제되었습니다.")
                                st.rerun()
            else:
                st.caption("저장된 프리셋이 없습니다. 오른쪽에서 현재 설정을 저장하세요.")
        
        with col_save:
            st.markdown("**💾 현재 설정 저장하기**")
            new_name = st.text_input(
                "프리셋 이름",
                placeholder="예) 고수익_15m_30일",
                key=f"preset_name_{prefix}",
                label_visibility="collapsed"
            )
            overwrite = (new_name in preset_names) if new_name else False
            btn_label = "🔄 덮어쓰기" if overwrite else "💾 저장"
            
            if st.button(btn_label, key=f"preset_save_{prefix}",
                         use_container_width=True,
                         type="primary" if not overwrite else "secondary"):
                if not new_name.strip():
                    st.error("이름을 입력하세요.")
                else:
                    config_to_save = _collect_preset_data(prefix)
                    # 저장 메타데이터 추가
                    config_to_save['_preset_meta'] = {
                        'saved_at': datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        'tab': tab_label,
                        'prefix': prefix
                    }
                    full_key = f"{prefix}__{new_name.strip()}"
                    presets_all[full_key] = config_to_save
                    save_json(PRESETS_FILE, presets_all)
                    action = "덮어쓰기" if overwrite else "저장"
                    st.success(f"✅ '{new_name.strip()}' {action} 완료!")
                    st.rerun()
        
        # 현재 프리셋 목록 미리보기
        if preset_names:
            with st.expander(f"📋 전체 프리셋 목록 ({len(preset_names)}개)", expanded=False):
                for pn in preset_names:
                    meta = tab_presets[pn].get('_preset_meta', {})
                    saved_at = meta.get('saved_at', '날짜 미상')
                    st.markdown(
                        f'<div style="padding:6px 10px;border-left:2px solid #374151;'
                        f'margin-bottom:4px;font-size:12px">'
                        f'<b style="color:#e5e7eb">{pn}</b> '
                        f'<span style="color:#6b7280">— {saved_at}</span></div>',
                        unsafe_allow_html=True
                    )


def save_preset(name, data):
    """Legacy 호환용 — 직접 호출보다 render_preset_manager 사용 권장"""
    presets = load_json(PRESETS_FILE, {})
    presets[name] = data
    save_json(PRESETS_FILE, presets)


# 스크립트 시작 시 상태 로드
load_ui_state()

def ui_metric(label, value, sub=None, delta=None, delta_type='up'):
    """커스텀 HTML 메트릭 카드 렌더링 (인덴트 제거로 마크다운 오작동 방지)"""
    delta_html = f'<div class="bt-metric-delta {"delta-up" if delta_type=="up" else "delta-down"}">{delta}</div>' if delta else ""
    sub_html = f'<div class="bt-metric-sub">{sub}</div>' if sub else ""
    # 마크다운 엔진이 코드로 오해하지 않도록 줄바꿈/공백 최소화 및 인덴트 제거
    html = f'<div class="bt-metric"><div class="bt-metric-label">{label}</div><div class="bt-metric-value">{value}</div>{delta_html}{sub_html}</div>'
    st.markdown(html, unsafe_allow_html=True)

def format_duration(seconds):
    seconds = int(seconds)
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    parts = []
    if h > 0: parts.append(f"{h}시간")
    if m > 0: parts.append(f"{m}분")
    parts.append(f"{s}초")
    return " ".join(parts)

@st.cache_data(ttl=15)
def get_market_data(tf):
    ex = ccxt.binance({'options': {'defaultType': 'future'}})
    ex.set_sandbox_mode(True)
    ohlcv = ex.fetch_ohlcv('BTC/USDT', timeframe=tf, limit=120)
    df = pd.DataFrame(ohlcv, columns=['ts', 'open', 'high', 'low', 'close', 'vol'])
    df['ts'] = pd.to_datetime(df['ts'], unit='ms') + timedelta(hours=9)
    # bot_config.json에서 현재 파라미터 읽기 (없으면 기본값)
    cfg = load_json(CONFIG_FILE, {'indicator_period': INDICATOR_PERIOD})
    df = calc_indicators(df, cfg)
    return df

def _calc_indicators(df, period):
    """
    [DEPRECATED] indicators.py의 calc_indicators()로 대체됨.
    하위 호환성을 위해 유지 — 직접 호출 금지.
    """
    cfg = {'indicator_period': period}
    return calc_indicators(df.copy(), cfg)

@st.cache_data(ttl=300)
def fetch_backtest_data(tf, days):
    """
    백테스트용 과거 데이터 수집 — 페이징 방식.
    바이낸스 API 1회 최대 1,000개 제한을 페이징으로 우회하여
    어떤 타임프레임/기간이든 원하는 만큼 수집 가능.

    타임프레임별 예상 소요 시간 (days=90 기준):
      1분봉 → 약 90초 (API 130회)
      5분봉 → 약 30초 (API 26회)
      15분봉 → 약 15초 (API 9회)
      1시간봉 → 약 5초 (API 3회)
    """
    # 타임프레임 → 분 단위 변환
    tf_to_min = {
        '1m': 1, '3m': 3, '5m': 5, '15m': 15, '30m': 30,
        '1h': 60, '2h': 120, '4h': 240, '6h': 360, '12h': 720, '1d': 1440
    }
    tf_min = tf_to_min.get(tf, 15)
    tf_ms = tf_min * 60 * 1000 # 밀리초 단위

    ex = ccxt.binance({'options': {'defaultType': 'future'}})

    # 수집 범위 계산
    end_ts = ex.milliseconds()
    start_ts = end_ts - (days * 24 * 60 * 60 * 1000)
    total_expected = max(int((end_ts - start_ts) / tf_ms), 1)

    all_ohlcv = []
    since = start_ts
    max_iter = 500 # 안전 상한 (약 500회 = 500,000개 봉)
    iteration = 0

    progress_bar = st.progress(0, text="📡 백테스트 데이터 수집 중...")

    while since < end_ts and iteration < max_iter:
        try:
            ohlcv = ex.fetch_ohlcv(
                'BTC/USDT', timeframe=tf, since=since, limit=1000)
        except Exception as e:
            st.warning(f"데이터 수집 재시도 중 오류 발생: {e}")
            time.sleep(1)
            continue

        if not ohlcv:
            break

        all_ohlcv.extend(ohlcv)
        since = ohlcv[-1][0] + tf_ms
        iteration += 1

        # 진행률 업데이트
        collected = len(all_ohlcv)
        progress = min(collected / max(total_expected, 1), 1.0)
        progress_bar.progress(
            progress,
            text=f"📡 데이터 수집 중... {collected:,}개 / 예상 {total_expected:,}개"
        )

        # Rate Limit 대응
        time.sleep(0.1)

    progress_bar.empty()

    if not all_ohlcv:
        st.error("데이터 수집 실패 — 바이낸스 연결을 확인하세요.")
        return pd.DataFrame()

    df = pd.DataFrame(all_ohlcv, columns=['ts', 'open', 'high', 'low', 'close', 'vol'])
    df = df.drop_duplicates('ts').sort_values('ts').reset_index(drop=True)
    df['ts'] = pd.to_datetime(df['ts'], unit='ms') + timedelta(hours=9)

    return df

# ----------------------------------------------------------------
# 3. 백테스트 엔진
# ----------------------------------------------------------------
def resolve_intrabar_exit(position, candle, policy="conservative"):
    """OHLC 봉 내부에서 TP/SL 터치 여부를 판정한다."""
    side = position['side']
    tp_price = float(position['tp_price'])
    sl_price = float(position['sl_price'])
    bar_open = float(candle['open'])
    bar_high = float(candle['high'])
    bar_low = float(candle['low'])

    if side == 'LONG':
        tp_touched = bar_high >= tp_price
        sl_touched = bar_low <= sl_price
    else:
        tp_touched = bar_low <= tp_price
        sl_touched = bar_high >= sl_price

    if not tp_touched and not sl_touched:
        return None, None, None, False
    if tp_touched and not sl_touched:
        return 'WIN', tp_price, 'tp_intrabar', False
    if sl_touched and not tp_touched:
        return 'LOSS', sl_price, 'sl_intrabar', False

    # OHLC만으로 같은 봉 내부의 실제 선후관계는 알 수 없다.
    if policy == "optimistic":
        return 'WIN', tp_price, 'both_optimistic_tp_first', True
    if policy == "nearest_open":
        if abs(bar_open - tp_price) < abs(bar_open - sl_price):
            return 'WIN', tp_price, 'both_nearest_open_tp_first', True
        return 'LOSS', sl_price, 'both_nearest_open_sl_first', True

    # 기본값: 백테스트 과대평가 방지를 위해 SL 우선.
    return 'LOSS', sl_price, 'both_conservative_sl_first', True


def run_backtest(df, params):
    """
    전략 백테스트 엔진.
    strategy_engine.get_signal()을 통해 선택한 전략으로 시뮬레이션.

    params 필수 키:
      strategy_key — 사용할 전략 (없으면 ADX+EMA 기본값)
      indicator_period, adx_threshold,
      trend_tp, trend_sl, box_sl_buffer, box_min_tp_dist,
      rsi_long_entry, rsi_short_entry, use_candle_filter,
      fee_rate, slippage, initial_capital, risk_percent, leverage
    """
    p = normalize_strategy_config(dict(params), include_metadata=False)
    if not p.get('use_integrated_mode', False) and not p.get('strategy_key'):
        p['strategy_key'] = (
            p.get('trend_strategy_key')
            or p.get('box_strategy_key')
            or '추세 추종/ADX + EMA 추세 진입'
        )

    # indicators.py로 전체 지표 계산 (strategy_key에 맞는 지표 포함)
    df = calc_indicators(df.copy(), p)
    df = df.dropna().reset_index(drop=True)

    trades = []
    position = None # 현재 보유 포지션
    capital = p['initial_capital']
    equity_curve = []
    same_bar_exit_policy = p.get('same_bar_exit_policy', 'conservative')

    for i in range(2, len(df)):
        curr = df.iloc[i]
        prev = df.iloc[i - 1]

        curr_p = float(curr['close'])

        # ── 포지션 보유 중: TP/SL 체크 ───────────────────
        if position is not None:
            if position['side'] == 'LONG':
                close_roi = (curr_p / position['entry_price']) - 1
                adverse_roi = (float(curr['low']) / position['entry_price']) - 1
            else:
                close_roi = 1 - (curr_p / position['entry_price'])
                adverse_roi = 1 - (float(curr['high']) / position['entry_price'])
            equity_curve.append({'ts': curr['ts'], 'equity': capital + position['notional'] * adverse_roi})

            hit, exit_price, exit_reason, same_bar_tp_sl = resolve_intrabar_exit(
                position, curr, same_bar_exit_policy
            )

            if hit:
                roi = ((exit_price / position['entry_price']) - 1
                              if position['side'] == 'LONG'
                              else (1 - exit_price / position['entry_price']))
                gross_pnl = position['notional'] * roi
                fee = position['notional'] * (p['fee_rate'] + p['slippage']) * 2
                net_pnl = gross_pnl - fee

                capital += net_pnl

                position['exit_price'] = exit_price
                position['exit_time'] = curr['ts']
                position['roi'] = roi
                position['gross_pnl'] = gross_pnl
                position['net_pnl'] = net_pnl
                position['fee'] = fee
                position['result'] = hit
                position['exit_equity'] = capital
                position['hold_bars'] = i - position['entry_bar']
                position['exit_reason'] = exit_reason
                position['same_bar_tp_sl'] = same_bar_tp_sl
                position['exit_bar_high'] = float(curr['high'])
                position['exit_bar_low'] = float(curr['low'])
                position['exit_bar_close'] = curr_p

                trades.append(position)
                position = None
                equity_curve.append({'ts': curr['ts'], 'equity': capital})
            else:
                equity_curve.append({'ts': curr['ts'], 'equity': capital + position['notional'] * close_roi})
            continue # 포지션 보유 중엔 신규 진입 없음

        equity_curve.append({'ts': curr['ts'], 'equity': capital})

        # ── 신규 진입 판단 — strategy_engine 위임 ──────────
        sig = get_signal(curr, prev, p)
        signal = sig['signal']
        tp_val = sig['tp_val']
        sl_val = sig['sl_val']
        tp_p = sig['tp_p']
        sl_p = sig['sl_p']

        if signal is None:
            continue

        # 마진 체크
        notional = capital * p['risk_percent'] * p['leverage']
        qty = notional / curr_p

        # ── 레짐 레이블 결정 ──────────────────────────────────
        # Integrated Mode ON  → signal reason에 [TREND_MODE]/[BOX_MODE] 태그 포함
        # Integrated Mode OFF → ADX 단독 기준으로 폴백 (단일 전략이므로)
        _reason = sig.get('reason', '')
        if '[TREND_MODE]' in _reason:
            _regime = 'TREND'
        elif '[BOX_MODE]' in _reason:
            _regime = 'BOX'
        else:
            # 단일 전략 모드도 동일한 4개 국면 판정 기준으로 라벨링
            _regime, _ = classify_regime(curr, p)

        position = {
            'side': signal,
            'regime': _regime,
            'strategy_key': p.get('strategy_key', ''),
            'entry_price': curr_p,
            'entry_time': curr['ts'],
            'entry_bar': i,
            'tp_price': tp_val,
            'sl_price': sl_val,
            'tp_p': tp_p,
            'sl_p': sl_p,
            'notional': notional,
            'qty': qty,
            'entry_equity': capital,
        }

    # 마지막 미청산 포지션 처리 (현재가로 강제 청산)
    if position is not None:
        last_p = float(df.iloc[-1]['close'])
        roi = ((last_p / position['entry_price']) - 1
                      if position['side'] == 'LONG'
                      else (1 - last_p / position['entry_price']))
        gross_pnl = position['notional'] * roi
        fee = position['notional'] * (p['fee_rate'] + p['slippage']) * 2
        net_pnl = gross_pnl - fee
        capital += net_pnl

        position['exit_price'] = last_p
        position['exit_time'] = df.iloc[-1]['ts']
        position['roi'] = roi
        position['gross_pnl'] = gross_pnl
        position['net_pnl'] = net_pnl
        position['fee'] = fee
        position['result'] = 'WIN' if roi > 0 else 'LOSS'
        position['exit_equity'] = capital
        position['hold_bars'] = len(df) - 1 - position['entry_bar']
        position['exit_reason'] = 'forced_end_of_backtest'
        position['same_bar_tp_sl'] = False
        position['exit_bar_high'] = float(df.iloc[-1]['high'])
        position['exit_bar_low'] = float(df.iloc[-1]['low'])
        position['exit_bar_close'] = last_p
        trades.append(position)

    return trades, pd.DataFrame(equity_curve), capital

def calc_backtest_stats(trades, initial_capital, final_capital, equity_df, params):
    """백테스트 결과 통계 계산"""
    if not trades:
        # 거래가 없을 경우 기본값 반환하여 에러 방지
        return {
            'total': 0, 'win_cnt': 0, 'loss_cnt': 0, 'win_rate': 0,
            'total_net_pnl': 0, 'total_fee': 0, 'avg_win': 0, 'avg_loss': 0,
            'profit_factor': 0, 'max_drawdown': 0, 'total_roi': 0,
            'final_capital': initial_capital, 'avg_hold_bars': 0,
            'max_consec_win': 0, 'max_consec_loss': 0, 'cur_streak': 0,
            'cur_streak_type': '', 'breakeven_wr': 0,
            'same_bar_conflicts': 0, 'same_bar_conflict_pct': 0,
            'same_bar_exit_policy': params.get('same_bar_exit_policy', 'conservative'),
            'trend': {'total':0, 'win_rate':0}, 'box': {'total':0, 'win_rate':0}
        }

    df_t = pd.DataFrame(trades)
    wins = df_t[df_t['result'] == 'WIN']
    losses = df_t[df_t['result'] == 'LOSS']

    total = len(df_t)
    win_cnt = len(wins)
    loss_cnt = len(losses)
    win_rate = win_cnt / total * 100 if total > 0 else 0

    total_net = df_t['net_pnl'].sum()
    total_fee = df_t['fee'].sum()
    avg_win = wins['net_pnl'].mean() if win_cnt > 0 else 0
    avg_loss = losses['net_pnl'].mean() if loss_cnt > 0 else 0
    gross_profit = wins['net_pnl'].sum() if win_cnt > 0 else 0
    gross_loss = abs(losses['net_pnl'].sum()) if loss_cnt > 0 else 0
    pf = gross_profit / gross_loss if gross_loss > 0 else 0
    avg_profit_factor = abs(avg_win / avg_loss) if avg_loss != 0 else 0

    # 최대 드로우다운
    if not equity_df.empty:
        eq = equity_df['equity']
        peak = eq.cummax()
        dd = (eq - peak) / peak * 100
        max_dd = dd.min()
    else:
        max_dd = 0

    # 수익률
    total_roi = (final_capital - initial_capital) / initial_capital * 100

    # 평균 보유 봉 수
    avg_hold = df_t['hold_bars'].mean() if 'hold_bars' in df_t else 0

    # TREND / BOX 분류
    trend_t = df_t[df_t['regime'] == 'TREND']
    box_t = df_t[df_t['regime'] == 'BOX']

    def regime_stats(r_df):
        if r_df.empty:
            return {}
        r_wins = r_df[r_df['result'] == 'WIN']
        r_total = len(r_df)
        return {
            'total': r_total,
            'wins': len(r_wins),
            'losses': r_total - len(r_wins),
            'win_rate': len(r_wins) / r_total * 100 if r_total > 0 else 0,
            'net_pnl': r_df['net_pnl'].sum(),
            'avg_pnl': r_df['net_pnl'].mean(),
        }

    # 연속 최대 승수 / 패수
    max_consec_win = max_consec_loss = 0
    cur_win = cur_loss = 0
    for r in df_t['result']:
        if r == 'WIN':
            cur_win += 1
            cur_loss = 0
            max_consec_win = max(max_consec_win, cur_win)
        else:
            cur_loss += 1
            cur_win = 0
            max_consec_loss = max(max_consec_loss, cur_loss)

    # 현재 연속 승/패 (마지막 기준)
    cur_streak = 0
    streak_type = ''
    for r in reversed(df_t['result'].tolist()):
        if streak_type == '':
            streak_type = r
        if r == streak_type:
            cur_streak += 1
        else:
            break

    # 손익분기 승률 (수수료+슬리피지 반영)
    cost = (params['fee_rate'] + params['slippage']) * 2
    avg_tp = df_t['tp_p'].mean() if 'tp_p' in df_t else 0
    avg_sl = df_t['sl_p'].mean() if 'sl_p' in df_t else 0
    be_wr = ((avg_sl + cost) / (avg_tp + avg_sl)) * 100 if (avg_tp + avg_sl) > 0 else 0
    same_bar_conflicts = int(df_t.get('same_bar_tp_sl', pd.Series(dtype=bool)).fillna(False).sum())
    same_bar_conflict_pct = (same_bar_conflicts / total * 100) if total > 0 else 0

    return {
        'total': total,
        'win_cnt': win_cnt,
        'loss_cnt': loss_cnt,
        'win_rate': round(win_rate, 2),
        'total_net_pnl': round(total_net, 2),
        'total_fee': round(total_fee, 2),
        'avg_win': round(avg_win, 2),
        'avg_loss': round(avg_loss, 2),
        'gross_profit': round(gross_profit, 2),
        'gross_loss': round(gross_loss, 2),
        'profit_factor': round(pf, 3),
        'avg_profit_factor': round(avg_profit_factor, 3),
        'max_drawdown': round(max_dd, 2),
        'total_roi': round(total_roi, 2),
        'final_capital': round(final_capital, 2),
        'avg_hold_bars': round(avg_hold, 1),
        'max_consec_win': max_consec_win,
        'max_consec_loss': max_consec_loss,
        'cur_streak': cur_streak,
        'cur_streak_type': streak_type,
        'breakeven_wr': round(be_wr, 2),
        'same_bar_conflicts': same_bar_conflicts,
        'same_bar_conflict_pct': round(same_bar_conflict_pct, 2),
        'same_bar_exit_policy': params.get('same_bar_exit_policy', 'conservative'),
        'trend': regime_stats(trend_t),
        'box': regime_stats(box_t),
    }

def calc_stats(trades, equity_df, initial_capital, final_capital):
    summary = calc_backtest_stats(
        trades,
        initial_capital,
        final_capital,
        equity_df,
        {'fee_rate': 0.0004, 'slippage': 0.0005},
    )
    if not summary or summary.get('total', 0) == 0:
        return None
    return {
        'total': summary['total'],
        'win_rate': summary['win_rate'],
        'profit_factor': summary['profit_factor'],
        'max_drawdown': summary['max_drawdown'],
        'roi': summary['total_roi'],
        'net_pnl': summary['total_net_pnl'],
    }

# ----------------------------------------------------------------
# 4. 전략 평가 엔진
# ----------------------------------------------------------------
def analyze_strategy(history, active_trades, status):
    result = {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "metrics": {},
        "issues": [],
        "grade": "데이터 부족",
        "grade_color": "gray",
        "recommendations": []
    }
    if not history:
        result["issues"].append({"level": "info", "msg": "거래 내역 없음"})
        return result

    h_df = pd.DataFrame(history)
    h_df['timestamp'] = pd.to_datetime(h_df['timestamp'])
    exits = h_df[h_df['action'].str.startswith('EXIT')].copy()
    wins = exits[exits['action'] == 'EXIT_WIN']
    losses = exits[exits['action'] == 'EXIT_LOSS']
    total = len(exits)
    win_cnt = len(wins)
    loss_cnt= len(losses)
    win_rate= (win_cnt / total * 100) if total > 0 else 0
    total_pnl = exits['pnl'].sum() if total > 0 else 0
    avg_win = wins['pnl'].mean() if win_cnt > 0 else 0
    avg_loss = losses['pnl'].mean() if loss_cnt > 0 else 0
    gross_profit = wins['pnl'].sum() if win_cnt > 0 else 0
    gross_loss = abs(losses['pnl'].sum()) if loss_cnt > 0 else 0
    pf = gross_profit / gross_loss if gross_loss > 0 else 0

    if total > 0:
        cum_pnl = exits.sort_values('timestamp')['pnl'].cumsum()
        peak = cum_pnl.cummax()
        max_dd = (cum_pnl - peak).min()
    else:
        max_dd = 0

    consec = 0
    for r in reversed(list(exits.sort_values('timestamp').itertuples())):
        if r.action == 'EXIT_LOSS': consec += 1
        else: break

    today = datetime.now().date()
    today_exits = exits[exits['timestamp'].dt.date == today]
    today_pnl = today_exits['pnl'].sum()

    entries = h_df[h_df['action'].str.startswith('ENTRY')].copy()
    entries['minute'] = entries['timestamp'].dt.floor('T')
    entries['dir'] = entries['action'].apply(lambda x: 'LONG' if 'LONG' in x else 'SHORT')
    dup_check = entries.groupby(['minute','dir']).size()
    dup_entries = int((dup_check > 1).sum())

    result["metrics"] = {
        "total_trades": total, "win_count": win_cnt, "loss_count": loss_cnt,
        "win_rate": round(win_rate, 2), "total_pnl": round(float(total_pnl), 6),
        "avg_win": round(float(avg_win), 6), "avg_loss": round(float(avg_loss), 6),
        "gross_profit": round(float(gross_profit), 6), "gross_loss": round(float(gross_loss), 6),
        "profit_factor": round(float(pf), 3), "max_drawdown": round(float(max_dd), 6),
        "consecutive_loss": consec, "today_pnl": round(float(today_pnl), 6),
        "duplicate_entries": dup_entries, "active_positions": len(active_trades),
        "regime": status.get('regime','N/A'), "adx": round(status.get('adx',0),2),
        "rsi": round(status.get('rsi',0),2),
    }

    issues = []
    if total < 5:
        issues.append({"level":"info","msg":f"거래 횟수 {total}회 — 5회 이상 필요"})
    if win_rate < 35 and total >= 5:
        issues.append({"level":"critical","msg":f"승률 {win_rate:.1f}% — 손익분기(35%) 미달"})
    elif win_rate < 50 and total >= 5:
        issues.append({"level":"warning","msg":f"승률 {win_rate:.1f}% — 개선 여지 있음"})
    if pf < 1.0 and total >= 5:
        issues.append({"level":"critical","msg":f"손익비 {pf:.2f}:1 — 손실이 이익보다 큼"})
    if consec >= 5:
        issues.append({"level":"critical","msg":f"연속 손절 {consec}회 — 봇 점검 필요"})
    elif consec >= 3:
        issues.append({"level":"warning","msg":f"연속 손절 {consec}회 — 주의"})
    if dup_entries > 0:
        issues.append({"level":"critical","msg":f"중복 진입 {dup_entries}건 감지"})
    if not issues:
        issues.append({"level":"ok","msg":"탐지된 문제 없음 — 정상 작동 중"})
    result["issues"] = issues

    if total >= 5:
        score = 0
        if win_rate >= 50: score += 2
        elif win_rate >= 35: score += 1
        if pf >= 1.5: score += 2
        elif pf >= 1.0: score += 1
        if total_pnl > 0: score += 1
        if consec < 3: score += 1
        if dup_entries == 0: score += 1
        if score >= 6: result["grade"],result["grade_color"] = "우수 ⭐⭐⭐","#10b981"
        elif score >= 4: result["grade"],result["grade_color"] = "양호 ⭐⭐","#3b82f6"
        elif score >= 2: result["grade"],result["grade_color"] = "보통 ⭐","#f59e0b"
        else: result["grade"],result["grade_color"] = "위험 ⚠️","#ef4444"

    return result

def save_analysis_snapshot(analysis):
    records = load_json(ANALYSIS_FILE, [])
    records.append(analysis)
    save_json(ANALYSIS_FILE, records[-200:])

def get_analysis_summary_for_claude(records):
    if not records: return "분석 기록 없음"
    latest = records[-1]
    m = latest.get("metrics", {})
    issues = latest.get("issues", [])
    lines = [
        "=== Ultra Quant 전략 분석 리포트 ===",
        f"생성 시각: {latest.get('timestamp','N/A')}","",
        "[성과 지표]",
        f"- 총 거래: {m.get('total_trades',0)}회",
        f"- 승률: {m.get('win_rate',0):.1f}% ({m.get('win_count',0)}승 {m.get('loss_count',0)}패)",
        f"- 누적 손익: {m.get('total_pnl',0):+.6f} BTC",
        f"- 손익비: {m.get('profit_factor',0):.2f}:1",
        f"- 최대 드로우다운: {m.get('max_drawdown',0):.6f} BTC",
        f"- 연속 손절: {m.get('consecutive_loss',0)}회",
        f"- 오늘 손익: {m.get('today_pnl',0):+.6f} BTC",
        f"- 중복 진입: {m.get('duplicate_entries',0)}건","",
        "[탐지된 문제]",
    ]
    for issue in issues:
        _lvl = issue.get('level','')
        icon = {"critical":"[긴급]", "warning":"[경고]", "ok":"[정상]"}.get(_lvl, "[정보]")
        emoji = {"critical":"🚨", "warning":"⚠️", "ok":"✅"}.get(_lvl, "ℹ️")
        lines.append(f" {emoji} {icon} {issue['msg']}")
    lines.append(f"\n[종합 등급] {latest.get('grade','N/A')}")
    return "\n".join(lines)

# ================================================================
# 5. 메인 레이아웃
# ================================================================
st.title("🛡️ ULTRA QUANT REAL-TIME TERMINAL")

tab_live, tab_ops, tab_backtest, tab_lab, tab_guide = st.tabs([
    "📡 실시간 모니터링",
    "🧭 Ops Overview",
    "🔬 백테스트",
    "🧪 전략 연구소",
    "📚 가이드 & 도움말",
])

# ================================================================
# TAB 1: 실시간 모니터링 (기존 기능 전체 유지)
# ================================================================
with tab_live:
    # 30초마다 자동 새로고침 (heartbeat 갱신 주기에 맞춤)
    import streamlit.components.v1 as _components
    _components.html(
        "<script>setTimeout(function(){window.location.reload()}, 30000);</script>",
        height=0
    )
    st.sidebar.header("📊 관제 및 필터 설정")
    selected_tf = st.sidebar.selectbox(
        "차트 시간 단위 (TF)",
        CHART_TIMEFRAMES, index=CHART_TIMEFRAMES.index(DEFAULT_STRATEGY_TIMEFRAME))
    start_dt = st.sidebar.date_input(
        "승률 집계 시작 날짜",
        value=date.today() - timedelta(days=7))
    asset_period = st.sidebar.selectbox(
        "자산 현황 기간",
        ["24시간", "7일", "30일", "90일", "전체"],
        index=2,
    )
    st.sidebar.divider()
    st.sidebar.caption("⚙️ 현재 봇 설정")
    _live_status = load_json(STATUS_FILE, {})
    _live_cfg = load_json(CONFIG_FILE, {})
    st.sidebar.code(
        f"전략: {_live_status.get('strategy_names', _live_cfg.get('strategy_names', 'N/A'))}\n"
        f"적용: {_live_status.get('applied_at', _live_cfg.get('applied_at', '-'))}\n"
        f"TF: {_live_cfg.get('timeframe', '15m')}\n"
        f"ADX≥: {_live_status.get('adx_threshold', _live_cfg.get('adx_threshold', '?'))}\n"
        f"DI Gap≥: {_live_status.get('di_gap_threshold', _live_cfg.get('di_gap_threshold', '?'))}\n"
        f"DX≥: {_live_status.get('dx_threshold', _live_cfg.get('dx_threshold', '?'))}\n"
        f"TRx: {_live_status.get('tr_multiplier', _live_cfg.get('tr_multiplier', '?'))}\n"
        f"Lev: {_live_status.get('leverage', _live_cfg.get('leverage', '?'))}x\n"
        f"Risk: {_live_status.get('risk_percent', _live_cfg.get('risk_percent', 0))*100:.0f}%"
    )

    try:
        df = get_market_data(selected_tf)
        status = load_json(STATUS_FILE, {})
        active_trades = load_json(ACTIVE_TRADES_FILE, [])
        history = load_json(HISTORY_FILE, [])
        current_strategy_history = filter_history_for_current_strategy(history, status, _live_cfg)
        curr = df.iloc[-1]

        wins, losses, wr = 0, 0, 0.0
        if current_strategy_history:
            h_df = pd.DataFrame(current_strategy_history)
            h_df['timestamp'] = pd.to_datetime(h_df['timestamp'])
            filtered_h = h_df[h_df['timestamp'].dt.date >= start_dt]
            wins = len(filtered_h[filtered_h['action'] == 'EXIT_WIN'])
            losses = len(filtered_h[filtered_h['action'] == 'EXIT_LOSS'])
            wr = (wins / (wins + losses) * 100) if (wins + losses) > 0 else 0.0

        is_online = (time.time() - status.get('last_heartbeat', 0)) < 60

        # ── 1. 상단 핵심 지표 (메트릭 카드) ──────────────────
        r1_c1, r1_c2, r1_c3 = st.columns(3)
        with r1_c1:
            ui_metric("BTC Price", f"${curr['close']:,.1f}")
        with r1_c2:
            _conf = status.get('regime_confidence')
            _conf_sub = f"Confidence {float(_conf)*100:.0f}%" if _conf is not None else None
            ui_metric("Market Mode", status.get('regime','N/A'), sub=_conf_sub)
        with r1_c3:
            ui_metric(f"승률 (Since {start_dt})", f"{wr:.1f}%", sub=f"{wins}W {losses}L")
        
        r2_c1, r2_c2, r2_c3 = st.columns(3)
        with r2_c1:
            ui_metric("Active Positions", f"{len(active_trades)}/{MAX_POSITIONS}", sub=f"{MAX_POSITIONS-len(active_trades)} slots left")
        with r2_c2:
            elapsed = int(time.time() - status.get('last_heartbeat',0))
            _state = "🟢 ONLINE" if is_online else "🔴 OFFLINE"
            _color = 'up' if is_online else 'down'
            _delta = f"{elapsed}s ago" if is_online else "Timed out"
            ui_metric("Bot Status", _state, delta=_delta, delta_type=_color)
        with r2_c3:
            _strat_name = status.get('strategy_names', '—')
            _applied_at = status.get('applied_at', '')
            ui_metric("현재 운영 전략", _strat_name, sub=_applied_at if _applied_at else '기본값')

        st.divider()
        render_live_regime_panel(status)

        # ── 2. 총자산 변화 실시간 그래프 ─────────────────────
        _bal_history = load_json(BALANCE_HISTORY_FILE, [])
        if _bal_history and len(_bal_history) >= 2:
            _bal_df = pd.DataFrame(_bal_history)
            _bal_df['ts'] = pd.to_datetime(_bal_df['ts'], errors='coerce')
            _bal_df['total'] = pd.to_numeric(_bal_df['total'], errors='coerce')
            if 'used' in _bal_df.columns:
                _bal_df['used'] = pd.to_numeric(_bal_df['used'], errors='coerce').fillna(0)
            _bal_df = _bal_df.dropna(subset=['ts', 'total']).sort_values('ts').drop_duplicates(subset=['ts'], keep='last')
            period_cutoff = None
            if asset_period == "24시간":
                period_cutoff = datetime.now() - timedelta(hours=24)
            elif asset_period == "7일":
                period_cutoff = datetime.now() - timedelta(days=7)
            elif asset_period == "30일":
                period_cutoff = datetime.now() - timedelta(days=30)
            elif asset_period == "90일":
                period_cutoff = datetime.now() - timedelta(days=90)
            if period_cutoff is not None:
                _bal_df = _bal_df[_bal_df['ts'] >= period_cutoff]
            if len(_bal_df) < 2:
                st.warning(f"{asset_period} 기준 자산 변화 그래프를 그리기 위한 유효한 잔고 기록이 부족합니다.")
            else:
                _bal_first   = _bal_df['total'].iloc[0]
                _bal_last    = _bal_df['total'].iloc[-1]
                _bal_chg     = _bal_last - _bal_first
                _bal_chg_pct = (_bal_chg / _bal_first * 100) if _bal_first > 0 else 0.0
                _bal_color   = "#10b981" if _bal_chg >= 0 else "#ef4444"
                _fill_rgb    = "16,185,129" if _bal_chg >= 0 else "239,68,68"
                _bal_last_ts = _bal_df['ts'].iloc[-1]
                _bal_stale_sec = (datetime.now() - _bal_last_ts.to_pydatetime()).total_seconds()

                _bc1, _bc2, _bc3, _bc4 = st.columns(4)
                with _bc1:
                    _type = 'up' if _bal_chg >= 0 else 'down'
                    ui_metric(f"💰 현재 총자산 ({asset_period})", f"{_bal_last:,.2f} USDT", delta=f"{_bal_chg:+.2f} ({_bal_chg_pct:+.2f}%)", delta_type=_type)
                with _bc2:
                    ui_metric(f"📈 구간 최고 ({asset_period})", f"{_bal_df['total'].max():,.2f} USDT")
                with _bc3:
                    ui_metric(f"📉 구간 최저 ({asset_period})", f"{_bal_df['total'].min():,.2f} USDT")
                with _bc4:
                    _bal_used = _bal_df['used'].iloc[-1] if 'used' in _bal_df.columns else 0
                    ui_metric("🔒 사용 증거금", f"{_bal_used:,.2f} USDT")

                _range_start = _bal_df['ts'].iloc[0].strftime('%Y-%m-%d %H:%M:%S')
                _range_end = _bal_df['ts'].iloc[-1].strftime('%Y-%m-%d %H:%M:%S')
                _strategy_markers = [
                    marker
                    for marker in load_strategy_change_markers(_live_cfg, _live_status)
                    if _bal_df['ts'].iloc[0] <= marker['ts'] <= _bal_df['ts'].iloc[-1]
                ]
                st.caption(
                    f"선택 기간: `{asset_period}` | 집계 구간: `{_range_start}` ~ `{_range_end}` | "
                    "전략 변경 전 기록도 잔고 이력에 포함되어 통합 표시됩니다."
                )
                if _strategy_markers:
                    _marker_summary = ", ".join(
                        f"{marker['ts'].strftime('%m-%d %H:%M')} {marker['label']}"
                        for marker in _strategy_markers[-4:]
                    )
                    st.caption(f"전략 변경 마커 {len(_strategy_markers)}개 표시 중: `{_marker_summary}`")

                if _bal_stale_sec > 300:
                    st.warning(
                        f"자산 변화 그래프 데이터가 오래되었습니다. 마지막 기록: "
                        f"{_bal_last_ts.strftime('%Y-%m-%d %H:%M:%S')}"
                    )

                _fig_bal = go.Figure()
                _fig_bal.add_trace(go.Scatter(
                    x=_bal_df['ts'], y=_bal_df['total'],
                    mode='lines', line=dict(color=_bal_color, width=2),
                    fill='tozeroy', fillcolor=f"rgba({_fill_rgb},0.05)", name='Total Asset'
                ))
                if 'used' in _bal_df.columns:
                    _fig_bal.add_trace(go.Scatter(
                        x=_bal_df['ts'], y=_bal_df['used'],
                        mode='lines', line=dict(color='#f9e2af', width=1.5, dash='dot'),
                        name='Used Margin'
                    ))
                for marker in _strategy_markers:
                    _fig_bal.add_vline(
                        x=marker['ts'],
                        line_dash='dot',
                        line_color='rgba(245, 158, 11, 0.75)',
                        line_width=1,
                    )
                if _strategy_markers:
                    _label_markers = _strategy_markers[-6:]
                    _fig_bal.add_trace(go.Scatter(
                        x=[marker['ts'] for marker in _label_markers],
                        y=[_bal_df['total'].max()] * len(_label_markers),
                        mode='markers+text',
                        text=[f"전략 변경<br>{marker['label']}" for marker in _label_markers],
                        textposition='top center',
                        marker=dict(
                            color='rgba(245, 158, 11, 0.95)',
                            size=8,
                            symbol='diamond'
                        ),
                        textfont=dict(size=10, color='#f9e2af'),
                        hovertemplate="%{x|%Y-%m-%d %H:%M:%S}<br>%{text}<extra></extra>",
                        name='Strategy Changes'
                    ))
                _fig_bal.update_layout(
                    height=250,
                    template='plotly_dark',
                    margin=dict(l=40, r=20, t=20, b=20),
                    hovermode='x unified'
                )
                _chart_col, _marker_col = st.columns([4, 1.6])
                with _chart_col:
                    st.plotly_chart(_fig_bal, use_container_width=True)
                with _marker_col:
                    st.markdown("#### 전략 변경 이력")
                    if _strategy_markers:
                        _marker_rows = [
                            {
                                "적용 시각": marker["ts"].strftime("%m-%d %H:%M"),
                                "전략": marker["label"],
                                "구분": "현재" if marker["source"] == "current" else "보관",
                            }
                            for marker in reversed(_strategy_markers[-8:])
                        ]
                        st.dataframe(
                            pd.DataFrame(_marker_rows),
                            use_container_width=True,
                            hide_index=True,
                        )
                    else:
                        st.info("선택 기간에 표시할 전략 변경 이력이 없습니다.")
        else:
            st.info("자산 변화 그래프용 잔고 이력이 아직 충분하지 않습니다.")

        # ── 3. 활성화된 포지션 상세 ─────────────────────────
        if active_trades:
            st.subheader("🚩 Active Trading Positions")
            for t in active_trades:
                pnl_pct = (((curr['close']/t['entry_price'])-1)*100 if t['side']=="LONG" else (1-(curr['close']/t['entry_price']))*100)
                held = format_duration(time.time() - t.get('entry_time', time.time()))
                st.info(f"**ID: {t['ticket_id']}** | {t['side']} | Entry: ${t['entry_price']:,.1f} | TP: ${t['tp_price']:,.1f} | SL: ${t['sl_price']:,.1f} | **PNL: {pnl_pct:+.2f}%** | ⏱️ {held}")

        # ── 4. 4분할 실시간 모니터링 차트 (핵심 개선) ────────
        st.divider()
        st.markdown("### 🖥️ Real-time Market Oversight (4-Grid)")
        
        live_panels = get_live_indicator_panels(_live_cfg)
        # 2x2 서브플롯 생성
        fig_mon = make_subplots(
            rows=2, cols=2,
            shared_xaxes=True,
            vertical_spacing=0.1,
            horizontal_spacing=0.04,
            subplot_titles=(
                "📈 Main Chart (Price & S/R)",
                f"📊 {live_panels[0]['title']}",
                f"📦 {live_panels[1]['title']}",
                "🔧 Volatility & Flow (ATR/Vol)"
            ),
            specs=[[{"secondary_y": True}, {"secondary_y": True}],
                   [{"secondary_y": True}, {"secondary_y": True}]]
        )

        # (1,1) 메인 차트 (캔들 + EMA + S/R + Entry/Exit)
        fig_mon.add_trace(go.Candlestick(
            x=df['ts'], open=df['open'], high=df['high'], low=df['low'], close=df['close'],
            name='Price', showlegend=False
        ), row=1, col=1)
        fig_mon.add_trace(go.Scatter(x=df['ts'], y=df['ema20'], line=dict(color=LIVE_INDICATOR_COLORS['price_ema'], width=1.2), name='EMA20'), row=1, col=1)
        
        if 'dc_upper' in df.columns:
            fig_mon.add_trace(go.Scatter(x=df['ts'], y=df['dc_upper'], line=dict(color='rgba(100,200,255,0.3)', dash='dot'), name='Resist', showlegend=False), row=1, col=1)
            fig_mon.add_trace(go.Scatter(x=df['ts'], y=df['dc_lower'], line=dict(color='rgba(100,200,255,0.3)', dash='dot'), name='Support', showlegend=False), row=1, col=1)

        if active_trades:
            for t in active_trades:
                fig_mon.add_hline(y=t['tp_price'], line_dash="dash", line_color="#00e676", annotation_text="TP", row=1, col=1)
                fig_mon.add_hline(y=t['sl_price'], line_dash="dash", line_color="#ff5252", annotation_text="SL", row=1, col=1)

        if current_strategy_history:
            h_df = pd.DataFrame(current_strategy_history)
            h_df['timestamp'] = pd.to_datetime(h_df['timestamp'])
            pts = h_df[h_df['timestamp'] >= df['ts'].min()]
            for act, col, sym, lbl in [('ENTRY_LONG','#00e676','triangle-up','L'),('ENTRY_SHORT','#ff5252','triangle-down','S'),('EXIT_WIN','#FFD700','star','W'),('EXIT_LOSS','#ff1744','x','L')]:
                t_pts = pts[pts['action'] == act]
                if not t_pts.empty:
                    fig_mon.add_trace(go.Scatter(x=t_pts['timestamp'], y=t_pts['price'], mode='markers', marker=dict(symbol=sym, size=10, color=col, line=dict(width=1, color='white')), name=lbl), row=1, col=1)

        panel_state_1 = add_live_indicator_traces(fig_mon, df, live_panels[0], row=1, col=2)
        panel_state_2 = add_live_indicator_traces(fig_mon, df, live_panels[1], row=2, col=1)
        set_live_panel_axis(fig_mon, df, panel_state_1, row=1, col=2)
        set_live_panel_axis(fig_mon, df, panel_state_2, row=2, col=1)
        if 'adx' in df.columns:
            fig_mon.add_hline(y=status.get('adx_threshold', 25), line_dash="dash", line_color="rgba(255,255,255,0.5)", row=1, col=2)
        if 'rsi' in df.columns:
            fig_mon.add_hline(y=70, line_dash="dash", line_color="#ff5252", row=2, col=1)
            fig_mon.add_hline(y=30, line_dash="dash", line_color="#00e676", row=2, col=1)

        # (2,2) 변동성/기타 (ATR & Volume)
        if 'atr' in df.columns:
            fig_mon.add_trace(go.Scatter(x=df['ts'], y=df['atr'], line=dict(color='#ffa726', width=1.5), name='ATR'), row=2, col=2)
        fig_mon.add_trace(go.Bar(x=df['ts'], y=df['vol'], marker_color='rgba(255,255,255,0.1)', name='Volume', showlegend=False), row=2, col=2, secondary_y=True)

        fig_mon.update_layout(height=800, template='plotly_dark', margin=dict(l=10, r=10, t=50, b=10), xaxis_rangeslider_visible=False)
        st.plotly_chart(fig_mon, use_container_width=True)

        # ── 5. 하단 상세 분석 ──────────────────────────────
        st.divider()
        st.subheader("🔍 실시간 전략 평가 및 이슈 트래킹")
        analysis = analyze_strategy(current_strategy_history, active_trades, status)
        save_analysis_snapshot(analysis)
        
        c_an1, c_an2 = st.columns([1, 2])
        with c_an1:
            st.markdown(f"""
            <div class="eval-card" style="text-align:center">
                <div style="font-size:14px;color:#9ca3af">Comprehensive Grade</div>
                <div style="font-size:32px;font-weight:700;color:{analysis['grade_color']}">{analysis['grade']}</div>
            </div>
            """, unsafe_allow_html=True)
            
            m = analysis.get("metrics", {})
            st.metric("Win Rate", f"{m.get('win_rate',0):.1f}%", f"{m.get('total_pnl',0):+.4f} BTC")
        
        with c_an2:
            st.markdown("#### Alerts & Issues")
            for issue in analysis.get("issues", []):
                _ic = "[CRIT]" if issue['level']=='critical' else "[WARN]" if issue['level']=='warning' else "[OK]"
                st.write(f"{_ic} {issue['msg']}")

        archived_analysis = load_json(ANALYSIS_ARCHIVE_FILE, [])
        if archived_analysis:
            with st.expander("Archived Strategy Results", expanded=False):
                archive_rows = []
                for item in reversed(archived_analysis[-10:]):
                    snap = item.get('last_snapshot', {})
                    metrics = snap.get('metrics', {})
                    archive_rows.append({
                        'Strategy': item.get('strategy_names', 'Previous Strategy'),
                        'Applied At': item.get('applied_at', ''),
                        'Archived At': item.get('archived_at', ''),
                        'Trades': metrics.get('total_trades', 0),
                        'Win Rate (%)': metrics.get('win_rate', 0),
                        'Net PnL': metrics.get('total_pnl', 0),
                        'Grade': snap.get('grade', 'N/A'),
                    })
                st.dataframe(pd.DataFrame(archive_rows), use_container_width=True, hide_index=True)

        st.divider()
        st.subheader("Recent Trade History")
        if current_strategy_history:
            recent_history_df = build_recent_trade_history_frame(current_strategy_history).head(10)
            st.dataframe(recent_history_df, use_container_width=True, hide_index=True)
            st.caption("신규 기록은 디스코드 알림과 같은 수준의 티켓, 전략, 레짐, 진입 사유, TP/SL, 수량, 손익, 수수료, 보유시간 정보를 포함합니다.")
        else:
            st.info("아직 표시할 거래 이력이 없습니다.")

    except Exception as e:
        st.error(f"Dashboard update error: {e}")
        st.exception(e)

# ================================================================
# TAB 2: 운영 개요
# ================================================================
with tab_ops:
    render_ops_overview()
    st.divider()
    render_research_schedule_settings()

# ================================================================
# TAB 3: 백테스트
# ================================================================
with tab_backtest:
    sub_bt, sub_bg_opt, sub_browser_opt = st.tabs([
        "🔬 단일 백테스트",
        "🖥️ 백그라운드 최적화",
        "🤖 브라우저 최적화",
    ])

# ================================================================
# SUB TAB 1: 단일 백테스트
# ================================================================
with sub_bt:
    pending_bt_transfer = st.session_state.pop("_pending_bt_transfer", None)
    if pending_bt_transfer:
        for _k, _v in pending_bt_transfer.items():
            st.session_state[_k] = _v
    st.subheader("🔬 단일 백테스트 (Simulated Trading)")
    render_preset_manager("bt") # 💾 프리셋 관리 추가
    st.caption("전략 연구소에서 설정한 전략과 파라미터를 기반으로 과거 데이터를 통해 성과를 검증합니다.")
    if st.session_state.get('_bt_banner'):
        st.success(st.session_state.pop('_bt_banner'))

    # ── 1. 데이터 설정 ───────────────────────────
    st.markdown("### 📅 1. 데이터 설정")
    d1, d2, d3 = st.columns(3)
    with d1:
        bt_tf = st.selectbox(
            "타임프레임",
            list(SUPPORTED_TRADING_TIMEFRAMES),
            index=list(SUPPORTED_TRADING_TIMEFRAMES).index(DEFAULT_STRATEGY_TIMEFRAME),
            key='bt_tf',
        )
    with d2:
        bt_days = st.slider("데이터 기간 (일)", 7, 365, 30, key='bt_days')
    with d3:
        bt_capital = st.number_input("초기 자본 (USDT)", 100, 1000000, 5000, step=100, key='bt_capital')

    st.divider()

    # ── 2. 국면 및 가동 모드 설정 ───────────────────────────
    # 전략 연구소와 동일한 인터페이스 구성 (세션 키 공유)
    st.markdown("### 🚦 2. 국면 및 가동 모드 설정 (Regime Identification)")
    if "bt_auto_regime_defaults" not in st.session_state:
        st.session_state["bt_auto_regime_defaults"] = True
    maybe_sync_backtest_regime_defaults(bt_tf)
    render_backtest_regime_defaults_notice(bt_tf)
    auto_reg_c1, auto_reg_c2 = st.columns([1.4, 1.6])
    with auto_reg_c1:
        bt_auto_regime_defaults = st.toggle(
            "분봉별 권장값 자동 적용",
            key="bt_auto_regime_defaults",
            help="활성화하면 타임프레임이 바뀔 때 해당 분봉의 권장 국면 판정 값으로 자동 변경됩니다.",
        )
    with auto_reg_c2:
        if st.button("권장값 다시 불러오기", key="bt_reload_regime_defaults"):
            sync_backtest_regime_defaults(bt_tf)
            st.rerun()
    if bt_auto_regime_defaults:
        st.caption("자동 적용이 켜져 있어 타임프레임 변경 시 권장 국면값으로 즉시 동기화됩니다. 현재 화면에서는 직접 수정도 가능합니다.")
    else:
        st.caption("자동 적용이 꺼져 있어 현재 국면 파라미터를 수동으로 유지합니다.")

    reg_c1, reg_c2, reg_c3 = st.columns([1.2, 2.4, 2.4])
    with reg_c1:
        bt_rule_name = st.session_state.get(
            "bt_regime_rule",
            REGIME_TIMEFRAME_DEFAULTS.get(bt_tf, REGIME_TIMEFRAME_DEFAULTS["15m"])["regime_rule"],
        )
        st.caption(f"현재 규칙: {REGIME_RULE_LABELS.get(bt_rule_name, bt_rule_name)}")
    with reg_c2:
        bt_adx_th = st.slider("ADX 임계값 (Trend Strength)", 10, 50, value=int(st.session_state.get('bt_adx_threshold', 25)), key='bt_adx_threshold')
        bt_di_gap = st.slider("DI Gap Threshold (|DI+ - DI-|)", 0, 40, value=int(st.session_state.get('bt_di_gap_threshold', 10)), key='bt_di_gap_threshold')
    with reg_c3:
        bt_dx_th = st.slider("DX Threshold (Raw Trend)", 10, 70, value=int(st.session_state.get('bt_dx_threshold', 20)), key='bt_dx_threshold')
        bt_tr_mult = st.slider("TR Stability Multiplier", 0.5, 4.0, step=0.1, value=float(st.session_state.get('bt_tr_multiplier', 1.0)), key='bt_tr_multiplier')
    render_regime_help(bt_tf, bt_adx_th, bt_di_gap, bt_dx_th, bt_tr_mult)

    st.divider()

    use_integrated = st.toggle(
        "Integrated Mode",
        value=st.session_state.get('bt_use_integrated_mode', st.session_state.get('use_integrated_mode', True)),
        key='bt_use_integrated_mode',
        help="활성화하면 국면 판정에 따라 추세/박스 전략을 자동 스위칭합니다.",
    )
    bt_strategy = render_strategy_selector("bt", use_integrated, "### 3. 전략 선택")
    trend_key = bt_strategy["trend_key"]
    box_key = bt_strategy["box_key"]
    active_bt_key = bt_strategy["active_key"]
    bt_single_mode_type = bt_strategy["single_mode_type"]
    bt_merged = bt_strategy["merged"]

    st.markdown("### 4. 파라미터 설정 (단일 조합 입력)")

    # 랩에서 전달된 기본값 or 현재 세션값
    def _get_val(key, default=None):
        # 1. key 보정
        if key == 'risk': _raw_key = 'risk_percent'
        else: _raw_key = key
        
        # 2. 표준 레퍼런스값 확인 (default가 없으면 레퍼런스에서 가져옴)
        return get_param_default("bt", _raw_key, bt_merged or {}, default)

    # 위젯 그룹화를 위해 Expander 사용
    with st.expander("📍 그룹별 상세 파라미터 설정", expanded=True):
        g1, g2 = st.columns(2)
        
        with g1:
            st.markdown("**[기본 / 리스크]**")
            bt_leverage = st.slider("레버리지 (x)", 1, 125, int(_get_val('leverage', 10)), key='bt_leverage')
            bt_risk = st.slider("리스크 비율 (%)", 5, 50, int(_get_val('risk_percent', 30)), key='bt_risk')
            bt_fee = st.number_input(
                "수수료율 (%)", 0.0, 5.0, float(_get_val('fee_rate', 0.04)), step=0.01, key='bt_fee'
            )
            bt_slippage = st.number_input(
                "슬리피지 (%)", 0.0, 5.0, float(_get_val('slippage', 0.05)), step=0.01, key='bt_slippage'
            )
            
            st.markdown("**[Indicator 공통]**")
            bt_period = st.slider("지표 분석 기간", 7, 30, int(_get_val('indicator_period', 14)), key='bt_period')
            # ADX 임계값은 위 국면 설정에서 정의함

        with g2:
            st.markdown("**[추세 전략 용]**")
            bt_trend_tp = st.slider("TP (%)", 0.3, 5.0, float(_get_val('trend_tp', 1.2)), step=0.1, key='bt_trend_tp')
            bt_trend_sl = st.slider("SL (%)", 0.3, 3.0, float(_get_val('trend_sl', 0.7)), step=0.1, key='bt_trend_sl')
            bt_candle_f = st.checkbox("캔들 방향성 필터 적용", value=bool(_get_val('use_candle_filter', True)), key='bt_use_candle_filter')
            
            st.markdown("**[박스권 전략 용]**")
            bt_box_tp = st.slider("박스 최소 수익 (%)", 0.2, 2.0, float(_get_val('box_min_tp_dist', 0.6)), step=0.1, key='bt_box_min_tp_dist')
            bt_box_sl = st.slider("박스 손절 버퍼 (%)", 5, 50, int(_get_val('box_sl_buffer', 20)), key='bt_box_sl_buffer')

        # ── 고유 파라미터 (Duplicate 방지를 위해 u_ 접두사 사용) ──
        st.markdown("---")
        st.markdown("**[전략별 고유 파라미터]**")
        _vis_keys = get_visible_params([trend_key, box_key] if use_integrated else [active_bt_key])
        _common = {
            "indicator_period", "adx_threshold", "di_gap_threshold", "dx_threshold", "tr_multiplier",
            "use_integrated_mode", "trend_tp", "trend_sl", "box_min_tp_dist", "box_sl_buffer", 
            "use_candle_filter", "risk_percent", "leverage", "risk", "fee_rate", "slippage"
        }
        _unique_keys = [k for k in _vis_keys if k not in _common]
        
        if _unique_keys:
            ug_cols = st.columns(3)
            bt_unique_vals = {}
            for i, uk in enumerate(_unique_keys):
                if uk in _common: continue
                u_def = _get_val(uk, 0.5) 
                with ug_cols[i % 3]:
                    # 🛡️ 중복 방지를 위해 bt_u_ 접두사 사용
                    if isinstance(u_def, bool):
                        bt_unique_vals[uk] = st.checkbox(uk, value=u_def, key=f"bt_u_{uk}")
                    else:
                        bt_unique_vals[uk] = st.number_input(uk, value=float(u_def), key=f"bt_u_{uk}")
        else:
            st.caption("현재 선택된 전략에 고유 파라미터가 없습니다.")
            bt_unique_vals = {}

    bt_transferred_unique_vals = {}
    for _state_key, _state_val in st.session_state.items():
        if _state_key.startswith("bt_u_"):
            _param_key = _state_key[len("bt_u_"):]
            if _param_key not in {
                "use_integrated_mode", "trend_strategy_key", "box_strategy_key",
                "strategy_key", "initial_capital", "timeframe",
            }:
                bt_transferred_unique_vals[_param_key] = _state_val

    bt_final_params = {
        'use_integrated_mode': use_integrated,
        'strategy_key': active_bt_key if not use_integrated else 'INTEGRATED_MODE',
        'trend_strategy_key': trend_key,
        'box_strategy_key': box_key,
        'timeframe': bt_tf,
        'regime_rule': st.session_state.get('bt_regime_rule', REGIME_TIMEFRAME_DEFAULTS.get(bt_tf, REGIME_TIMEFRAME_DEFAULTS['15m'])['regime_rule']),
        'adx_threshold': bt_adx_th,
        'di_gap_threshold': bt_di_gap,
        'dx_threshold': bt_dx_th,
        'tr_multiplier': bt_tr_mult,
        'indicator_period': bt_period,
        'trend_tp': bt_trend_tp / 100.0,
        'trend_sl': bt_trend_sl / 100.0,
        'box_min_tp_dist': bt_box_tp / 100.0,
        'box_sl_buffer': bt_box_sl / 100.0,
        'use_candle_filter': bt_candle_f,
        'risk_percent': bt_risk / 100.0,
        'leverage': bt_leverage,
        'fee_rate': bt_fee / 100.0,
        'slippage': bt_slippage / 100.0,
        'initial_capital': bt_capital,
        **bt_transferred_unique_vals,
        **bt_unique_vals
    }

    st.divider()
    st.markdown("### 5. Bot 반영 준비")
    bt_display_names = build_strategy_display_names(use_integrated, trend_key, box_key, bt_single_mode_type)
    action_c1, action_c2 = st.columns(2)
    with action_c1:
        if st.button("🚀 실시간 Bot에 즉시 적용", type="secondary", use_container_width=True, key="bt_apply_to_bot"):
            validation_errors = validate_strategy_params(bt_final_params)
            if validation_errors:
                for msg in validation_errors:
                    st.error(msg)
                st.stop()
            applied_name = apply_bot_config(bt_final_params, use_integrated, trend_key, box_key, bt_single_mode_type, "single_backtest_tab")
            wh_url = os.getenv('DISCORD_WEBHOOK_URL')
            if wh_url:
                try:
                    from discord_webhook import DiscordWebhook, DiscordEmbed
                    webhook = DiscordWebhook(url=wh_url)
                    embed = DiscordEmbed(title="전략 즉시 적용", color="00ff00")
                    embed.add_embed_field(name="모드", value="통합" if use_integrated else ("추세 전용" if bt_single_mode_type == "trend" else "박스 전용"))
                    embed.add_embed_field(name="전략", value=applied_name)
                    webhook.add_embed(embed)
                    webhook.execute()
                except:
                    pass
            st.success("단일 백테스트 설정을 bot_config.json에 반영했습니다.")
            st.info("실시간 모니터링은 새 전략 기준으로 그래프와 평가를 다시 누적합니다.")
    with action_c2:
        st.markdown(f"**적용 대상 전략**: `{bt_display_names}`")
        with st.expander("📝 현재 적용 예정 설정 (JSON)", expanded=False):
            st.json(bt_final_params)

    # ── 백테스트 실행 ──
    st.divider()
    if st.button("🚀 백테스트 실행", type="primary", use_container_width=True):
        validation_errors = validate_strategy_params(bt_final_params)
        if validation_errors:
            for msg in validation_errors:
                st.error(msg)
            st.stop()
        test_params = dict(bt_final_params)
        test_params['same_bar_exit_policy'] = 'conservative'
        
        # 데이터 수집
        with st.spinner(f"📡 데이터 수집 중... ({bt_days}일분 / {bt_tf})"):
            df_bt = fetch_backtest_data(bt_tf, bt_days)
            
        if df_bt.empty:
            st.error("데이터 수집 실패")
        else:
            with st.spinner("⚙️ 시뮬레이션 실행 중..."):
                trades, equity_df, final_cap = run_backtest(df_bt, test_params)
                stats = calc_backtest_stats(trades, bt_capital, final_cap, equity_df, test_params)
            
                if not trades:
                    st.warning("발생한 거래가 없습니다. 파라미터를 조정해보세요.")
                else:
                    # ── 결과 저장 ───────────────────────
                    st.session_state['last_bt_result'] = {
                        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "params": test_params,
                        "stats": stats,
                        "timeframe": bt_tf,
                        "days": bt_days
                    }
                    bt_records = load_json(BACKTEST_FILE, [])
                    bt_records.append(st.session_state['last_bt_result'])
                    save_json(BACKTEST_FILE, bt_records[-50:])

                    # ── 핵심 결과 카드 (이동됨) ─────────────────
                    st.markdown("### 📊 핵심 성과 지표")
                    r1c1, r1c2, r1c3, r1c4, r1c5, r1c6, r1c7, r1c8 = st.columns(8)
                    roi_color = "#10b981" if stats['total_roi'] >= 0 else "#ef4444"
                    pnl_color = "#10b981" if stats['total_net_pnl']>= 0 else "#ef4444"
                    wr_color = "#10b981" if stats['win_rate'] >= 35 else "#ef4444"
                    pf_color = "#10b981" if stats['profit_factor']>= 1 else "#ef4444"

                    with r1c1:
                        st.markdown(f"""<div class="bt-metric">
                            <div class="bt-metric-label">총 수익률</div>
                            <div class="bt-metric-value" style="color:{roi_color}">
                                {stats['total_roi']:+.2f}%</div>
                            <div class="bt-metric-sub">${stats['final_capital']:,.0f} USDT</div>
                        </div>""", unsafe_allow_html=True)
                    with r1c2:
                        st.markdown(f"""<div class="bt-metric">
                            <div class="bt-metric-label">순 손익</div>
                            <div class="bt-metric-value" style="color:{pnl_color}">
                                ${stats['total_net_pnl']:+,.2f}</div>
                            <div class="bt-metric-sub">수수료 ${stats['total_fee']:,.2f}</div>
                        </div>""", unsafe_allow_html=True)
                    with r1c3:
                        st.markdown(f"""<div class="bt-metric">
                            <div class="bt-metric-label">승률</div>
                            <div class="bt-metric-value" style="color:{wr_color}">
                                {stats['win_rate']:.1f}%</div>
                            <div class="bt-metric-sub">{stats['win_cnt']}승 {stats['loss_cnt']}패 / {stats['total']}회</div>
                        </div>""", unsafe_allow_html=True)
                    with r1c4:
                        st.markdown(f"""<div class="bt-metric">
                            <div class="bt-metric-label">손익비</div>
                            <div class="bt-metric-value" style="color:{pf_color}">
                                {stats['profit_factor']:.2f}:1</div>
                            <div class="bt-metric-sub">분기 {stats['breakeven_wr']:.1f}%</div>
                        </div>""", unsafe_allow_html=True)
                    with r1c5:
                        dd_color = "#10b981" if stats['max_drawdown'] > -10 else "#ef4444"
                        st.markdown(f"""<div class="bt-metric">
                            <div class="bt-metric-label">최대 DD</div>
                            <div class="bt-metric-value" style="color:{dd_color}">
                                {stats['max_drawdown']:.2f}%</div>
                            <div class="bt-metric-sub">계좌 낙폭</div>
                        </div>""", unsafe_allow_html=True)
                    with r1c6:
                        st.markdown(f"""<div class="bt-metric">
                            <div class="bt-metric-label">연속 승</div>
                            <div class="bt-metric-value" style="color:#10b981">
                                {stats['max_consec_win']}회</div>
                        </div>""", unsafe_allow_html=True)
                    with r1c7:
                        st.markdown(f"""<div class="bt-metric">
                            <div class="bt-metric-label">연속 패</div>
                            <div class="bt-metric-value" style="color:#ef4444">
                                {stats['max_consec_loss']}회</div>
                        </div>""", unsafe_allow_html=True)
                    with r1c8:
                        st.markdown(f"""<div class="bt-metric">
                            <div class="bt-metric-label">보유 시간</div>
                            <div class="bt-metric-value">{stats['avg_hold_bars']:.1f}봉</div>
                        </div>""", unsafe_allow_html=True)

                    conflict_msg = (
                        f"동일 봉 TP/SL 동시 터치 {stats['same_bar_conflicts']}건 "
                        f"({stats['same_bar_conflict_pct']:.1f}%) — "
                        f"정책: {stats['same_bar_exit_policy']} / 기본 SL 우선"
                    )
                    if stats['same_bar_conflicts'] > 0:
                        st.warning(conflict_msg)
                    else:
                        st.caption(conflict_msg)

                    st.divider()

                    # ── TREND / BOX 분류 결과 ────────────────────────
                    st.markdown("### 📦🔥 TREND vs BOX 모드 분류 분석")
                    tc1, tc2 = st.columns(2)
                    trend = stats.get('trend', {})
                    box = stats.get('box', {})

                    def regime_card(label, icon, data, color):
                        if not data:
                            return f"""<div class="bt-result-card"><div style="color:#6b7280">{icon} {label} - 거래 없음</div></div>"""
                        wr_c = "#10b981" if data.get('win_rate',0) >= 35 else "#ef4444"
                        pnl_c= "#10b981" if data.get('net_pnl',0) >= 0 else "#ef4444"
                        return f"""<div class="bt-result-card">
                            <div style="font-size:15px;font-weight:700;color:{color};margin-bottom:14px">{icon} {label}</div>
                            <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:10px;text-align:center">
                                <div><div style="font-size:11px;color:#9ca3af">총 거래</div>
                                     <div style="font-size:18px;font-weight:700">{data.get('total',0)}회</div></div>
                                <div><div style="font-size:11px;color:#9ca3af">승률</div>
                                     <div style="font-size:18px;font-weight:700;color:{wr_c}">
                                         {data.get('win_rate',0):.1f}%</div></div>
                                <div><div style="font-size:11px;color:#9ca3af">순 손익</div>
                                     <div style="font-size:18px;font-weight:700;color:{pnl_c}">
                                         ${data.get('net_pnl',0):+,.2f}</div></div>
                            </div></div>"""

                    with tc1: st.markdown(regime_card("TREND 모드", "🔥", trend, "#f59e0b"), unsafe_allow_html=True)
                    with tc2: st.markdown(regime_card("BOX 모드", "📦", box, "#3b82f6"), unsafe_allow_html=True)

                    st.divider()

                    # ── 자본 곡선 차트 ───────────────────────────────
                    st.markdown("### 📈 자본 곡선 & 드로우다운")
                    if not equity_df.empty:
                        eq_fig = make_subplots(rows=2, cols=1, shared_xaxes=True,
                                               vertical_spacing=0.05, row_heights=[0.65, 0.35])
                        eq_fig.add_trace(go.Scatter(
                            x=equity_df['ts'], y=equity_df['equity'],
                            mode='lines', line=dict(color='#89b4fa', width=2),
                            fill='tozeroy', fillcolor='rgba(137,180,250,0.08)',
                            name='자본'), row=1, col=1)
                        eq_fig.add_hline(y=bt_capital, line_dash='dash', line_color='rgba(255,255,255,0.3)', row=1, col=1)
                        # 드로우다운
                        eq = equity_df['equity']
                        peak = eq.cummax()
                        dd_series= (eq - peak) / peak * 100
                        eq_fig.add_trace(go.Scatter(
                            x=equity_df['ts'], y=dd_series,
                            mode='lines', line=dict(color='#f38ba8', width=1.5),
                            fill='tozeroy', fillcolor='rgba(243,139,168,0.1)',
                            name='드로우다운(%)'), row=2, col=1)
                        eq_fig.add_hline(y=0, line_dash='dash', line_color='rgba(255,255,255,0.3)', row=2, col=1)
                        # (차트는 아래 마커 추가 후 한 번만 출력함)
                        # 거래 마커
                        if trades:
                            t_df = pd.DataFrame(trades)
                            if not t_df.empty:
                                w_df = t_df[t_df['result'] == 'WIN']
                                l_df = t_df[t_df['result'] == 'LOSS']

                                if not w_df.empty:
                                    eq_fig.add_trace(go.Scatter(
                                        x=w_df['exit_time'], y=w_df['exit_equity'],
                                        mode='markers',
                                        marker=dict(symbol='triangle-up', size=9,
                                                    color='#a6e3a1', line=dict(width=1, color='white')),
                                        name='익절'), row=1, col=1)
                                if not l_df.empty:
                                    eq_fig.add_trace(go.Scatter(
                                        x=l_df['exit_time'], y=l_df['exit_equity'],
                                        mode='markers',
                                        marker=dict(symbol='triangle-down', size=9,
                                                    color='#f38ba8', line=dict(width=1, color='white')),
                                        name='손절'), row=1, col=1)

                        eq_fig.update_layout(
                            height=550, template='plotly_dark',
                            margin=dict(l=50,r=50,t=30,b=30)
                        )
                        st.plotly_chart(eq_fig, use_container_width=True)

                    st.markdown("### 🕯️ 체결을 보는 캔들 + 진입/청산 마커")
                    render_trade_candle_chart(df_bt, trades)

        # ── 거래별 손익 분포 ─────────────────────────────
        st.markdown("### 📊 거래 상세 분석")
        ch1, ch2 = st.columns(2)

        t_df = pd.DataFrame(trades)

        with ch1:
            # 손익 히스토그램
            hist_fig = go.Figure()
            hist_fig.add_trace(go.Histogram(
                x=t_df['net_pnl'], nbinsx=30,
                marker_color=['#a6e3a1' if v >= 0 else '#f38ba8'
                              for v in t_df['net_pnl']],
                name='손익 분포'
            ))
            hist_fig.add_vline(x=0, line_dash='dash',
                               line_color='white', line_width=1)
            hist_fig.update_layout(
                title='거래별 손익 분포',
                template='plotly_dark', height=320,
                margin=dict(l=30,r=30,t=40,b=30))
            st.plotly_chart(hist_fig, use_container_width=True)

        with ch2:
            # TREND/BOX 파이 차트
            regime_counts = t_df['regime'].value_counts()
            pie_fig = go.Figure(go.Pie(
                labels=regime_counts.index,
                values=regime_counts.values,
                marker_colors=['#f59e0b','#3b82f6'],
                hole=0.4,
                textinfo='label+percent+value'
            ))
            pie_fig.update_layout(
                title='TREND / BOX 거래 비중',
                template='plotly_dark', height=320,
                margin=dict(l=30,r=30,t=40,b=30))
            st.plotly_chart(pie_fig, use_container_width=True)

        # ── 전체 거래 내역 테이블 ────────────────────────
        st.markdown("### 📋 전체 거래 내역")

        display_trades = t_df[[
            'entry_time','exit_time','side','regime',
            'entry_price','exit_price','tp_p','sl_p',
            'net_pnl','result','hold_bars','exit_reason','same_bar_tp_sl',
            'exit_bar_high','exit_bar_low'
        ]].copy()

        display_trades.columns = [
            '진입시각','청산시각','방향','모드',
            '진입가','청산가','TP%','SL%',
            '순손익($)','결과','보유봉수','청산사유','동일봉충돌',
            '청산봉고가','청산봉저가'
        ]
        display_trades['TP%'] = (display_trades['TP%'] * 100).round(2)
        display_trades['SL%'] = (display_trades['SL%'] * 100).round(2)
        display_trades['순손익($)'] = display_trades['순손익($)'].round(2)
        display_trades['진입가'] = display_trades['진입가'].round(1)
        display_trades['청산가'] = display_trades['청산가'].round(1)
        display_trades['청산봉고가'] = display_trades['청산봉고가'].round(1)
        display_trades['청산봉저가'] = display_trades['청산봉저가'].round(1)

        st.dataframe(display_trades, use_container_width=True, hide_index=True)

        # ── 백테스트 결과 다운로드 ───────────────────────
        st.divider()
        dl1, dl2 = st.columns(2)
        with dl1:
            bt_csv = display_trades.to_csv(index=False, encoding='utf-8-sig')
            st.download_button(
                "📥 거래 내역 CSV 다운로드",
                data=bt_csv,
                file_name=f"backtest_{bt_tf}_{bt_days}d_{datetime.now().strftime('%Y%m%d_%H%M')}.csv",
                mime="text/csv",
                use_container_width=True
            )
        with dl2:
            _bt_res = st.session_state.get('last_bt_result', {})
            bt_summary = json.dumps(_bt_res, indent=2, ensure_ascii=False, default=str)
            st.download_button(
                "📊 결과 요약 JSON (Claude용)",
                data=bt_summary,
                file_name=f"backtest_summary_{datetime.now().strftime('%Y%m%d_%H%M')}.json",
                mime="application/json",
                use_container_width=True
            )

    # 이전 백테스트 이력
    with st.expander("🗂️ 이전 백테스트 결과 이력"):
        bt_records = load_json(BACKTEST_FILE, [])
        if bt_records:
            hist_data = []
            for r in reversed(bt_records[-20:]):
                _r_strat = r.get('strategy_name', r.get('strategy_key','N/A').split('/')[-1] if r.get('strategy_key') else 'N/A')
                s = r.get('stats', {})
                p = r.get('params', {})
                hist_data.append({
                    '시각': r.get('timestamp',''),
                    'TF': p.get('indicator_period',''),
                    '총거래': s.get('total', 0),
                    '승률(%)': s.get('win_rate', 0),
                    '손익비': s.get('profit_factor', 0),
                    '총수익률(%)': s.get('total_roi', 0),
                    '순손익($)': s.get('total_net_pnl', 0),
                    '최대DD(%)': s.get('max_drawdown', 0),
                })
            st.dataframe(pd.DataFrame(hist_data),
                         use_container_width=True, hide_index=True)
        else:
            st.info("백테스트 이력이 없습니다.")

# ================================================================
# SUB TAB 3: 백그라운드 최적화
# ================================================================
BROWSER_OPT_RESULT_FILE = state_path('browser_optimizer_result.json')
BROWSER_OPT_PROGRESS_FILE = state_path('browser_optimizer_progress.json')
BG_LOADED_RESULT_STATE_KEY = 'bg_loaded_optimizer_result'
BG_LOADED_RESULT_LABEL_STATE_KEY = 'bg_loaded_optimizer_result_label'


def parse_range_text(text):
    try:
        return [float(x.strip()) for x in str(text).split(',') if x.strip()]
    except Exception:
        return []


def combo_count_from_lists(*value_lists):
    total = 1
    for values in value_lists:
        total *= max(len(values), 1)
    return total


def fmt_param_value(value):
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:.6f}".rstrip('0').rstrip('.')
    if isinstance(value, bool):
        return 'True' if value else 'False'
    return str(value)


def render_optimizer_progress_panel(progress_file, empty_message):
    prog = load_json(progress_file, {})
    if not prog:
        st.info(empty_message)
        return {}

    status = prog.get('status', 'idle')
    done_n = prog.get('done', 0)
    total_n = max(prog.get('total', 1), 1)
    pct = prog.get('pct', 0)
    best_roi = prog.get('best_roi', 0)
    best_wr = prog.get('best_wr', 0)
    elapsed = prog.get('elapsed_sec', 0)
    updated = prog.get('updated_at', '')

    updated_dt = parse_dashboard_timestamp(updated)
    if status == 'running' and updated_dt is not None:
        if (datetime.now() - updated_dt).total_seconds() > 120:
            status = 'error'

    status_map = {
        'running': ('실행 중', '#f59e0b'),
        'done': ('완료', '#10b981'),
        'error': ('오류', '#ef4444'),
        'idle': ('대기', '#6b7280'),
    }
    status_label, status_color = status_map.get(status, status_map['idle'])

    sc1, sc2, sc3, sc4 = st.columns(4)
    with sc1:
        st.markdown(
            f'<div class="bt-metric"><div class="bt-metric-label">상태</div>'
            f'<div class="bt-metric-value" style="color:{status_color}">{status_label}</div></div>',
            unsafe_allow_html=True,
        )
    with sc2:
        st.markdown(
            f'<div class="bt-metric"><div class="bt-metric-label">진행률</div>'
            f'<div class="bt-metric-value">{pct:.1f}%</div>'
            f'<div class="bt-metric-sub">{done_n:,}/{total_n:,}</div></div>',
            unsafe_allow_html=True,
        )
    with sc3:
        roi_color = '#10b981' if best_roi >= 0 else '#ef4444'
        st.markdown(
            f'<div class="bt-metric"><div class="bt-metric-label">최고 ROI</div>'
            f'<div class="bt-metric-value" style="color:{roi_color}">{best_roi:+.2f}%</div></div>',
            unsafe_allow_html=True,
        )
    with sc4:
        st.markdown(
            f'<div class="bt-metric"><div class="bt-metric-label">최고 승률</div>'
            f'<div class="bt-metric-value">{best_wr:.1f}%</div>'
            f'<div class="bt-metric-sub">경과 {elapsed//60:.0f}분 {elapsed%60:.0f}초</div></div>',
            unsafe_allow_html=True,
        )

    if updated:
        st.caption(f"마지막 업데이트: {updated}")
    if status == 'running':
        st.progress(min(max(pct / 100.0, 0.0), 1.0), text=f"최적화 진행 중... {pct:.1f}%")
    return prog


def render_optimizer_top_rankings(result_payload, source_label, button_prefix, default_tf=None, default_days=None):
    if not result_payload:
        st.info("아직 저장된 최적 파라미터 Top 10이 없습니다.")
        return

    top10 = result_payload.get('top10') or []
    if not top10 and result_payload.get('best'):
        top10 = [result_payload.get('best')]
    if not top10:
        st.info("조건을 만족하는 저장 결과가 없습니다.")
        return

    completed_at = result_payload.get('completed_at', '')
    criteria = result_payload.get('criteria', '')
    total_tested = result_payload.get('total_tested', 0)
    elapsed_sec = result_payload.get('elapsed_sec', 0)
    if completed_at or criteria or total_tested:
        st.caption(
            f"기준: {criteria} | 완료: {completed_at} | 테스트: {total_tested:,}개 | 소요: {elapsed_sec//60:.0f}분 {elapsed_sec%60:.0f}초"
        )

    st.subheader("최적 파라미터 Top 10")
    for i, item in enumerate(top10[:10], start=1):
        stats = item.get('stats', {})
        params = item.get('params', {})
        labels = item.get('labels', {})
        score = item.get('score', 0)
        title = (
            f"RANK #{i} | Score {score:.4f} | ROI {stats.get('roi', 0):+.2f}% | "
            f"WR {stats.get('win_rate', 0):.1f}% | PF {stats.get('profit_factor', 0):.2f}"
        )
        with st.expander(title, expanded=(i == 1)):
            mc1, mc2, mc3, mc4 = st.columns(4)
            mc1.metric('ROI', f"{stats.get('roi', 0):+.2f}%")
            mc2.metric('승률', f"{stats.get('win_rate', 0):.1f}%")
            mc3.metric('PF', f"{stats.get('profit_factor', 0):.2f}")
            mc4.metric('MDD', f"{stats.get('max_drawdown', 0):.2f}%")

            if labels:
                st.markdown(
                    "**주요 파라미터 요약**: " +
                    " | ".join([f"`{k}`={v}" for k, v in labels.items()])
                )

            param_rows = [
                {'파라미터': k, '값': fmt_param_value(v)}
                for k, v in sorted(params.items())
            ]
            if param_rows:
                st.dataframe(pd.DataFrame(param_rows), use_container_width=True, hide_index=True)

            if st.button(
                f"단일 백테스트에 적용 (Rank #{i})",
                key=f"{button_prefix}_apply_{i}",
                use_container_width=True,
            ):
                push_params_to_single_backtest(
                    params,
                    source_label=f"{source_label} Rank #{i}",
                    timeframe=result_payload.get('data_tf', default_tf),
                    days=result_payload.get('data_days', default_days),
                    capital=params.get('initial_capital'),
                )
                st.rerun()


def normalize_optimizer_result_payload(payload, source_path=None):
    if not isinstance(payload, dict):
        return {}

    top10 = payload.get('top10') or payload.get('top') or payload.get('results') or []
    if not top10 and payload.get('best'):
        top10 = [payload.get('best')]
    if not top10:
        return {}

    normalized_top10 = []
    for item in top10[:10]:
        if not isinstance(item, dict):
            continue
        normalized_item = dict(item.get('best', item))
        if 'stats' not in normalized_item and isinstance(normalized_item.get('base_stats'), dict):
            normalized_item['stats'] = normalized_item['base_stats']
        if 'score' not in normalized_item and 'robust_score' in normalized_item:
            normalized_item['score'] = normalized_item.get('robust_score', 0)
        labels = dict(normalized_item.get('labels') or {})
        if 'original_rank' in normalized_item:
            labels.setdefault('원본순위', normalized_item.get('original_rank'))
        if 'pass_count' in normalized_item or 'valid_scenarios' in normalized_item:
            labels.setdefault(
                'Pass',
                f"{normalized_item.get('pass_count', 0)}/{normalized_item.get('valid_scenarios', 0)}",
            )
        if 'avg_roi' in normalized_item:
            labels.setdefault('Avg ROI', f"{normalized_item.get('avg_roi', 0):+.2f}%")
        if 'min_roi' in normalized_item:
            labels.setdefault('Min ROI', f"{normalized_item.get('min_roi', 0):+.2f}%")
        if 'worst_mdd' in normalized_item:
            labels.setdefault('Worst MDD', f"{normalized_item.get('worst_mdd', 0):+.2f}%")
        if labels:
            normalized_item['labels'] = labels
        normalized_top10.append(normalized_item)
    if not normalized_top10:
        return {}

    normalized = dict(payload)
    normalized['top10'] = normalized_top10
    normalized['best'] = payload.get('best') or normalized_top10[0]
    normalized['completed_at'] = (
        payload.get('completed_at')
        or payload.get('updated_at')
        or payload.get('started_at')
        or ''
    )
    normalized['criteria'] = payload.get('criteria') or payload.get('criteria_key') or payload.get('status') or ''
    normalized['total_tested'] = payload.get(
        'total_tested',
        payload.get('tested', payload.get('valid', payload.get('completed_scenarios', 0))),
    )
    normalized['elapsed_sec'] = int(payload.get('elapsed_sec', 0) or 0)
    normalized['data_tf'] = payload.get('data_tf') or payload.get('tf') or payload.get('timeframe')
    data_days = payload.get('data_days') or payload.get('days')
    window_days = payload.get('window_days')
    if not data_days and isinstance(window_days, list):
        data_days = 80 if 80 in window_days else (window_days[0] if window_days else None)
        normalized['validation_windows'] = window_days
    normalized['data_days'] = data_days
    if source_path:
        normalized['_source_path'] = source_path
    return normalized


def discover_optimizer_result_files():
    cwd = str(BASE_DIR)
    search_dirs = [
        cwd,
        str(STATE_DIR),
        str(REPORTS_DIR),
        os.path.join(cwd, 'uncovered_strategy_work'),
        os.path.join(cwd, 'uncovered_strategy_3m_work'),
        os.path.join(cwd, 'revalidation_top50_3m_work'),
        os.path.join(cwd, 'revalidation_work'),
    ]
    try:
        for dirname in os.listdir(cwd):
            path = os.path.join(cwd, dirname)
            if (
                dirname.startswith('backtest_work_')
                or dirname.endswith('_work')
            ) and os.path.isdir(path):
                search_dirs.append(path)
    except OSError:
        pass

    names = (
        'optimizer_result.json',
        'browser_optimizer_result.json',
        'backtest_results_until_',
        'strategy_combo_backtest_results_until_',
        'strategy_combo_backtest_results_',
        'uncovered_strategy_validation_',
        'revalidation_',
    )
    seen = set()
    results = []
    for directory in search_dirs:
        if not os.path.isdir(directory):
            continue
        try:
            filenames = os.listdir(directory)
        except OSError:
            continue
        for filename in filenames:
            if not filename.endswith('.json'):
                continue
            if not (filename in names or any(filename.startswith(prefix) for prefix in names)):
                continue
            if 'progress' in filename:
                continue
            path = os.path.abspath(os.path.join(directory, filename))
            if path in seen:
                continue
            seen.add(path)
            payload = normalize_optimizer_result_payload(load_json(path, {}), path)
            if not payload:
                continue
            try:
                mtime = os.path.getmtime(path)
            except OSError:
                mtime = 0
            results.append({
                'path': path,
                'filename': filename,
                'payload': payload,
                'mtime': mtime,
            })
    return sorted(results, key=lambda item: item['mtime'], reverse=True)


def format_optimizer_result_option(item):
    payload = item['payload']
    completed = payload.get('completed_at') or '완료시각 없음'
    tf = payload.get('data_tf') or '-'
    days = payload.get('data_days') or '-'
    tested = payload.get('total_tested', 0)
    source = item.get('path', item['filename'])
    try:
        source = os.path.relpath(source, str(BASE_DIR))
    except ValueError:
        pass
    return f"{source} | {completed} | {tf}/{days}일 | {tested:,}개"


def render_saved_optimizer_result_loader():
    with st.expander("📁 저장된 백그라운드 최적화 결과 불러오기", expanded=False):
        result_files = discover_optimizer_result_files()
        if not result_files:
            st.info("불러올 수 있는 저장 결과 JSON이 없습니다.")
            return

        labels = [format_optimizer_result_option(item) for item in result_files]
        selected_label = st.selectbox(
            "저장 결과 선택",
            options=labels,
            key='bg_saved_result_select',
        )
        selected_idx = labels.index(selected_label)
        selected = result_files[selected_idx]
        st.caption(selected['path'])
        if st.button("선택한 결과 불러오기", key="bg_saved_result_load", use_container_width=True, type="primary"):
            st.session_state[BG_LOADED_RESULT_STATE_KEY] = selected['payload']
            st.session_state[BG_LOADED_RESULT_LABEL_STATE_KEY] = selected_label
            st.success("저장된 Top 10 결과를 불러왔습니다.")
            st.rerun()

    loaded_payload = st.session_state.get(BG_LOADED_RESULT_STATE_KEY)
    if loaded_payload:
        loaded_label = st.session_state.get(BG_LOADED_RESULT_LABEL_STATE_KEY, '저장된 결과')
        st.markdown("### 불러온 저장 결과 Top 10")
        st.caption(loaded_label)
        render_optimizer_top_rankings(
            loaded_payload,
            '저장된 백그라운드 최적화 결과',
            'bg_loaded_rank',
            default_tf=loaded_payload.get('data_tf'),
            default_days=loaded_payload.get('data_days'),
        )


# ================================================================
# SUB TAB 3: 백그라운드 최적화
# ================================================================
with sub_bg_opt:
    st.subheader("🖥️ 백그라운드 최적화")
    render_preset_manager("bg")
    st.caption(
        "브라우저를 닫아도 서버에서 독립 실행됩니다. "
        "완료 시 최적 결과를 다시 열어 확인할 수 있습니다."
    )
    bg_refresh_c1, bg_refresh_c2 = st.columns([1, 4])
    with bg_refresh_c1:
        if st.button("새로고침", key="bg_manual_refresh", use_container_width=True):
            st.rerun()
    with bg_refresh_c2:
        st.caption("진행률, 로그 파일 기반 상태, Top 10 결과를 즉시 다시 불러옵니다.")

    @st.fragment(run_every=1)
    def render_bg_progress_fragment():
        render_optimizer_progress_panel(state_path('optimizer_progress.json'), '아직 백그라운드 최적화 기록이 없습니다.')

    render_bg_progress_fragment()

    st.divider()
    st.markdown("### 백그라운드 최적화 실행 설정")
    st.caption("설정한 범위를 서버에서 전수 검사하며, 결과는 아래 Top 10에 저장됩니다.")

    bg_use_integrated = st.toggle(
        "Integrated Mode",
        value=st.session_state.get('bg_use_integrated_mode', st.session_state.get('use_integrated_mode', True)),
        key='bg_use_integrated_mode',
        help='켜두면 추세/박스 전략 조합을 함께 테스트합니다.',
    )
    bg_strategy = render_strategy_selector("bg", bg_use_integrated, "### 1. 전략 선택")
    bg_trend_key = bg_strategy["trend_key"]
    bg_box_key = bg_strategy["box_key"]
    bg_active_key = bg_strategy["active_key"]
    bg_merged = bg_strategy["merged"] or {}
    _bg_vis = get_visible_params(bg_strategy["active_keys"])

    bg_data_c1, bg_data_c2, bg_data_c3 = st.columns(3)
    with bg_data_c1:
        bg_tf = st.selectbox(
            "타임프레임",
            list(SUPPORTED_TRADING_TIMEFRAMES),
            index=list(SUPPORTED_TRADING_TIMEFRAMES).index(DEFAULT_STRATEGY_TIMEFRAME),
            key='bg_tf',
        )
    with bg_data_c2:
        bg_days = st.slider("데이터 기간(일)", 7, 365, 30, key='bg_days')
    with bg_data_c3:
        bg_capital = st.number_input("초기 자본($)", 100, 100000, 5000, key='bg_capital')

    if "bg_auto_regime_defaults" not in st.session_state:
        st.session_state["bg_auto_regime_defaults"] = True
    maybe_sync_optimizer_regime_defaults("bg", bg_tf)
    render_optimizer_regime_defaults_notice("bg", bg_tf)
    bg_auto_c1, bg_auto_c2 = st.columns([1.4, 1.6])
    with bg_auto_c1:
        bg_auto_regime_defaults = st.toggle(
            "분봉별 권장값 자동 적용",
            key="bg_auto_regime_defaults",
            help="활성화하면 타임프레임이 바뀔 때 권장 국면 파라미터 범위가 기본값으로 자동 반영됩니다.",
        )
    with bg_auto_c2:
        if st.button("권장값 다시 불러오기", key="bg_reload_regime_defaults"):
            sync_optimizer_regime_defaults("bg", bg_tf)
            st.rerun()
    if bg_auto_regime_defaults:
        st.caption("자동 적용이 켜져 있어 타임프레임 변경 시 권장 국면 범위가 자동으로 채워집니다. 이후 직접 수정도 가능합니다.")
    else:
        st.caption("자동 적용이 꺼져 있어 현재 입력한 국면 범위를 유지합니다.")

    def _bgv(key, default=None):
        ref_def = STRATEGY_REFERENCE_DEFAULTS.get(key, default if default is not None else "10, 20")
        return get_range_default('bg', key, bg_merged, str(ref_def))

    st.markdown("**2. 국면 판정 조건 범위**")
    bgr_c1, bgr_c2 = st.columns(2)
    with bgr_c1:
        bg_adx = safe_text_input("ADX 임계값 범위", _bgv('adx_threshold', "20, 25, 30"), key='bg_adx')
        bg_di_gap = safe_text_input("DI Gap 범위", _bgv('di_gap_threshold', "5, 10, 15"), key='bg_di_gap')
    with bgr_c2:
        bg_dx = safe_text_input("DX 임계값 범위", _bgv('dx_threshold', "15, 20, 25"), key='bg_dx')
        bg_tr_mult = safe_text_input("TR 배수 범위", _bgv('tr_multiplier', "0.8, 1.0, 1.2"), key='bg_tr_mult')
    st.caption(f"현재 규칙: {REGIME_RULE_LABELS.get(st.session_state.get('bg_regime_rule', ''), st.session_state.get('bg_regime_rule', ''))}")

    st.divider()
    st.markdown("**3. 전략 파라미터 범위**")
    bg1, bg2 = st.columns(2)
    with bg1:
        st.caption(f"데이터 설정: {bg_tf} / {bg_days}일 / ${bg_capital:,.0f}")
    with bg2:
        bg_period = safe_text_input("지표 기간", _bgv('indicator_period', "14"), key='bg_period')
        if "trend_tp" in _bg_vis:
            bg_trend_tp = safe_text_input("TREND TP (%)", _bgv('trend_tp', "1.2, 1.5, 1.8"), key='bg_trend_tp')
        else:
            bg_trend_tp = "1.2"
        if "trend_sl" in _bg_vis:
            bg_trend_sl = safe_text_input("TREND SL (%)", _bgv('trend_sl', "0.6, 0.7, 0.8"), key='bg_trend_sl')
        else:
            bg_trend_sl = "0.7"
        bg_leverage = safe_text_input("레버리지", _bgv('leverage', "10"), key='bg_leverage')
        bg_risk = safe_text_input("리스크 비중 (%)", _bgv('risk_percent', "20, 25, 30"), key='bg_risk')

        _bg_common = {
            'indicator_period', 'risk_percent', 'leverage', 'use_candle_filter',
            'trend_tp', 'trend_sl', 'box_min_tp_dist', 'box_sl_buffer',
            'adx_threshold', 'di_gap_threshold', 'dx_threshold', 'tr_multiplier',
            'use_integrated_mode', 'trend_strategy_key', 'box_strategy_key',
            'strategy_names', 'strategy_key', 'risk', 'fee_rate', 'slippage'
        }
        _bg_ukeys = [k for k in bg_merged.keys() if k not in _bg_common]
        _UNIQUE_LABEL = {
            'kc_multiplier': '켈트너 채널 배수',
            'st_multiplier': '슈퍼트렌드 ATR 배수',
            'ema_short': '단기 EMA 기간',
            'ema_long': '장기 EMA 기간',
            'atr_sl_mult': 'ATR SL 배수',
            'macd_fast': 'MACD Fast',
            'macd_slow': 'MACD Slow',
            'macd_signal_period': 'MACD Signal',
            'stoch_k': 'Stoch %K',
            'stoch_d': 'Stoch %D',
            'stoch_ob': 'Stoch 과매수',
            'stoch_os': 'Stoch 과매도',
            'vb_k': '변동성 파괴 K',
            'atr_ch_mult': 'ATR 채널 배수',
            'atr_low_pct': 'ATR 하단 기준',
            'dc_period': 'Donchian 기간',
            'vol_mult': '거래량 필터 배수',
            'bb_multiplier': '볼린저 폭 배수',
            'div_swing_order': '스윙 감도',
            'div_lookback': '다이버전스 비교 구간',
            'div_cooldown': '연속 신호 방지(분)',
        }
        _bg_unique_vals = {}
        if _bg_ukeys:
            st.divider()
            st.markdown("**전략 고유 파라미터**")
            for _k in _bg_ukeys:
                _lbl = _UNIQUE_LABEL.get(_k, _k)
                _def = get_range_default('bg', _k, bg_merged, "")
                _bg_unique_vals[_k] = safe_text_input(_lbl, _def, key=f'bg_unique_{_k}')

    st.divider()
    st.markdown("**3-1. 고정 적용 파라미터**")
    bgf1, bgf2, bgf3 = st.columns(3)
    with bgf1:
        bg_box_sl_buf = st.slider(
            "BOX SL 버퍼 (%)", 5, 50,
            int(get_param_default("bg", "box_sl_buffer", bg_merged or {}, 20)),
            key='bg_box_sl_buffer'
        ) / 100.0
    with bgf2:
        bg_box_min_tp = st.slider(
            "BOX 최소 TP 거리 (%)", 0.2, 2.0,
            float(get_param_default("bg", "box_min_tp_dist", bg_merged or {}, 0.6)),
            step=0.1,
            key='bg_box_min_tp_dist'
        ) / 100.0
    with bgf3:
        bg_candle_filter = st.checkbox(
            "캔들 방향 필터 적용",
            value=bool(get_param_default("bg", "use_candle_filter", bg_merged or {}, True)),
            key='bg_use_candle_filter_fixed'
        )

    bgc1, bgc2 = st.columns(2)
    _bg_fee_default = bg_merged.get('fee_rate', STRATEGY_REFERENCE_DEFAULTS.get('fee_rate', 0.04))
    _bg_slippage_default = bg_merged.get('slippage', STRATEGY_REFERENCE_DEFAULTS.get('slippage', 0.05))
    if isinstance(_bg_fee_default, (int, float)) and float(_bg_fee_default) < 0.01:
        _bg_fee_default = float(_bg_fee_default) * 100
    if isinstance(_bg_slippage_default, (int, float)) and float(_bg_slippage_default) < 0.01:
        _bg_slippage_default = float(_bg_slippage_default) * 100
    with bgc1:
        bg_fee = st.number_input(
            "수수료율 (%)", 0.01, 0.10,
            float(_bg_fee_default),
            step=0.01,
            key='bg_fee_rate'
        ) / 100.0
    with bgc2:
        bg_slippage = st.number_input(
            "슬리피지 (%)", 0.01, 0.20,
            float(_bg_slippage_default),
            step=0.01,
            key='bg_slippage'
        ) / 100.0

    st.divider()
    st.markdown("**4. 최적화 기준**")
    BG_CRITERIA_MAP = {
        '최대 수익률': 'roi',
        '최대 승률': 'wr',
        '최대 수익비': 'pf',
        '최소 드로우다운': 'dd',
        '복합 점수': 'composite',
        '안전 복합': 'safe',
    }
    bg_criteria_label = st.radio(
        '순위 결정 기준',
        options=list(BG_CRITERIA_MAP.keys()),
        index=4,
        horizontal=True,
        key='bg_criteria_radio',
    )
    bg_criteria = BG_CRITERIA_MAP[bg_criteria_label]

    p_bg_period = parse_range_text(bg_period)
    p_bg_adx = parse_range_text(bg_adx)
    p_bg_di_gap = parse_range_text(bg_di_gap)
    p_bg_dx = parse_range_text(bg_dx)
    p_bg_tr = parse_range_text(bg_tr_mult)
    p_bg_tp = parse_range_text(bg_trend_tp)
    p_bg_sl = parse_range_text(bg_trend_sl)
    p_bg_lev = parse_range_text(bg_leverage)
    p_bg_risk = parse_range_text(bg_risk)

    bg_unique_combo_factor = 1
    for _v_str in _bg_unique_vals.values():
        bg_unique_combo_factor *= max(len(parse_range_text(_v_str)), 1)

    bg_combos = combo_count_from_lists(
        p_bg_period, p_bg_adx, p_bg_di_gap, p_bg_dx, p_bg_tr,
        p_bg_tp, p_bg_sl, p_bg_lev, p_bg_risk,
    ) * bg_unique_combo_factor
    bg_est = bg_combos * 0.3
    st.info(f"총 **{bg_combos:,}개** 조합 | 예상 소요 **{bg_est/60:.1f}분**")

    if st.button('백그라운드 최적화 시작', type='primary', use_container_width=True, key='bg_run'):
        _bg_unique_ranges = {}
        for _k, _v_str in _bg_unique_vals.items():
            _parsed = parse_range_text(_v_str) if _v_str else []
            if _parsed:
                _bg_unique_ranges[f'r_unique_{_k}'] = _parsed
            else:
                _sv = bg_merged.get(_k)
                if _sv is not None:
                    _bg_unique_ranges[f'r_unique_{_k}'] = [_sv]

        bg_params = {
            'use_integrated_mode': bg_use_integrated,
            'strategy_key': bg_active_key if not bg_use_integrated else 'INTEGRATED_MODE',
            'trend_strategy_key': bg_trend_key,
            'box_strategy_key': bg_box_key,
            'regime_rule': st.session_state.get('bg_regime_rule', REGIME_TIMEFRAME_DEFAULTS.get(bg_tf, REGIME_TIMEFRAME_DEFAULTS['15m'])['regime_rule']),
            'tf': bg_tf,
            'days': bg_days,
            'initial_capital': bg_capital,
            'criteria': bg_criteria,
            'r_indicator_period': p_bg_period,
            'r_adx_threshold': p_bg_adx,
            'r_di_gap_threshold': p_bg_di_gap,
            'r_dx_threshold': p_bg_dx,
            'r_tr_multiplier': p_bg_tr,
            'r_trend_tp': p_bg_tp,
            'r_trend_sl': p_bg_sl,
            'r_leverage': p_bg_lev,
            'r_risk_percent': p_bg_risk,
            'box_sl_buffer': bg_box_sl_buf,
            'box_min_tp_dist': bg_box_min_tp,
            'use_candle_filter': bg_candle_filter,
            'fee_rate': bg_fee,
            'slippage': bg_slippage,
            **_bg_unique_ranges,
        }
        save_json('optimizer_params.json', bg_params)

        try:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/F', '/FI', 'WINDOWTITLE eq optimizer.py*', '/T'], capture_output=True, shell=True)
            else:
                subprocess.run(['pkill', '-f', 'optimizer.py'], capture_output=True)
            time.sleep(1)
        except Exception:
            pass

        log_path = report_path('optimizer.log')
        py_path = str(BASE_DIR / 'app' / 'optimizer.py')
        proc = subprocess.Popen(
            [sys.executable, py_path],
            stdout=open(log_path, 'w', encoding='utf-8'),
            stderr=subprocess.STDOUT,
            start_new_session=True if os.name != 'nt' else False,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0,
        )

        save_json(state_path('optimizer_progress.json'), {
            'status': 'running',
            'done': 0,
            'total': bg_combos,
            'pct': 0,
            'best_roi': 0,
            'best_wr': 0,
            'updated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'elapsed_sec': 0,
        })
        st.success(f"백그라운드 최적화를 시작했습니다. (PID: {proc.pid})")

    st.divider()
    render_saved_optimizer_result_loader()

    st.divider()
    bg_result_payload = load_json(state_path('optimizer_result.json'), {})
    st.markdown("### 최신 백그라운드 최적화 결과")
    render_optimizer_top_rankings(
        bg_result_payload,
        '백그라운드 최적화',
        'bg_rank',
        default_tf=st.session_state.get('bg_tf'),
        default_days=st.session_state.get('bg_days'),
    )
    if bg_result_payload:
        st.download_button(
            '최적화 결과 JSON 다운로드',
            data=json.dumps(bg_result_payload, indent=2, ensure_ascii=False, default=str),
            file_name=f"bg_optimizer_result_{datetime.now().strftime('%Y%m%d_%H%M')}.json",
            mime='application/json',
            use_container_width=True,
        )


with sub_browser_opt:
    st.subheader("🤖 브라우저 최적화")
    render_preset_manager("opt")
    st.caption(
        "브라우저가 열려 있는 동안 전수 검사를 실행하고, "
        "결과 Top 10을 저장해 다음 접속에서도 다시 볼 수 있게 합니다."
    )

    @st.fragment(run_every=1)
    def render_browser_progress_fragment():
        render_optimizer_progress_panel(BROWSER_OPT_PROGRESS_FILE, '아직 브라우저 최적화 기록이 없습니다.')

    render_browser_progress_fragment()

    st.divider()
    st.markdown("### 브라우저 최적화 실행 설정")
    st.caption("설정한 범위를 현재 세션에서 전수 검사하고, 새 실행 시 Top 10이 최신 결과로 교체됩니다.")

    opt_use_int = st.toggle(
        "Integrated Mode",
        value=st.session_state.get('opt_use_integrated_mode', st.session_state.get('use_integrated_mode', True)),
        key='opt_use_integrated_mode',
        help='켜두면 추세/박스 전략 조합을 함께 테스트합니다.',
    )
    opt_strategy = render_strategy_selector("opt", opt_use_int, "### 1. 전략 선택")
    opt_trend_key = opt_strategy['trend_key']
    opt_box_key = opt_strategy['box_key']
    _opt_active_key = opt_strategy['active_key']
    _opt_active_keys = opt_strategy['active_keys']
    _opt_merged = opt_strategy['merged'] or {}
    _opt_vis = get_visible_params(_opt_active_keys)

    st.markdown("**2. 데이터 설정**")
    od1, od2, od3 = st.columns(3)
    with od1:
        opt_tf = st.selectbox(
            "타임프레임",
            list(SUPPORTED_TRADING_TIMEFRAMES),
            index=list(SUPPORTED_TRADING_TIMEFRAMES).index(DEFAULT_STRATEGY_TIMEFRAME),
            key='opt_tf',
        )
    with od2:
        opt_days = st.slider("데이터 기간(일)", 7, 365, 30, key='opt_days')
    with od3:
        opt_capital = st.number_input("초기 자본($)", 100, 100000, 5000, step=100, key='opt_capital_box')

    if "opt_auto_regime_defaults" not in st.session_state:
        st.session_state["opt_auto_regime_defaults"] = True
    maybe_sync_optimizer_regime_defaults("opt", opt_tf)
    render_optimizer_regime_defaults_notice("opt", opt_tf)
    opt_auto_c1, opt_auto_c2 = st.columns([1.4, 1.6])
    with opt_auto_c1:
        opt_auto_regime_defaults = st.toggle(
            "분봉별 권장값 자동 적용",
            key="opt_auto_regime_defaults",
            help="활성화하면 타임프레임이 바뀔 때 권장 국면 파라미터 범위가 기본값으로 자동 반영됩니다.",
        )
    with opt_auto_c2:
        if st.button("권장값 다시 불러오기", key="opt_reload_regime_defaults"):
            sync_optimizer_regime_defaults("opt", opt_tf)
            st.rerun()
    if opt_auto_regime_defaults:
        st.caption("자동 적용이 켜져 있어 타임프레임 변경 시 권장 국면 범위가 자동으로 채워집니다. 이후 직접 수정도 가능합니다.")
    else:
        st.caption("자동 적용이 꺼져 있어 현재 입력한 국면 범위를 유지합니다.")

    def _optv_mapped(key, default=None):
        ref_def = STRATEGY_REFERENCE_DEFAULTS.get(key, default if default is not None else "10, 20")
        return get_range_default('opt', key, _opt_merged, str(ref_def))

    st.divider()
    st.markdown("**3. 국면 판정 조건 범위**")
    or_c1, or_c2 = st.columns(2)
    with or_c1:
        opt_adx_range = safe_text_input("ADX 임계값 범위", _optv_mapped('adx_threshold', "20, 25, 30"), key='opt_adx_range')
        opt_di_gap_range = safe_text_input("DI Gap 범위", _optv_mapped('di_gap_threshold', "5, 10, 15"), key='opt_di_gap_range')
    with or_c2:
        opt_dx_range = safe_text_input("DX 임계값 범위", _optv_mapped('dx_threshold', "15, 20, 25"), key='opt_dx_range')
        opt_tr_mult_range = safe_text_input("TR 배수 범위", _optv_mapped('tr_multiplier', "0.8, 1.0, 1.2"), key='opt_tr_mult_range')
    st.caption(f"현재 규칙: {REGIME_RULE_LABELS.get(st.session_state.get('opt_regime_rule', ''), st.session_state.get('opt_regime_rule', ''))}")

    st.divider()
    st.markdown("**4. 전략 파라미터 범위**")
    oc1, oc2 = st.columns(2)
    with oc1:
        opt_period_str = safe_text_input("지표 기간", _optv_mapped('indicator_period', "14"), key='opt_period_range')
        opt_leverage_str = safe_text_input("레버리지", _optv_mapped('leverage', "10"), key='opt_leverage_range')
        opt_risk_str = safe_text_input("리스크 비중 (%)", _optv_mapped('risk_percent', "20, 25, 30"), key='opt_risk_range')
    with oc2:
        if 'trend_tp' in _opt_vis:
            opt_trend_tp_str = safe_text_input("TREND TP (%)", _optv_mapped('trend_tp', "1.2, 1.5"), key='opt_trend_tp_range')
        else:
            opt_trend_tp_str = '1.2'
        if 'trend_sl' in _opt_vis:
            opt_trend_sl_str = safe_text_input("TREND SL (%)", _optv_mapped('trend_sl', "0.6, 0.7"), key='opt_trend_sl_range')
        else:
            opt_trend_sl_str = '0.7'

    _opt_common = {
        'indicator_period', 'risk_percent', 'leverage', 'use_candle_filter',
        'trend_tp', 'trend_sl', 'box_min_tp_dist', 'box_sl_buffer',
        'adx_threshold', 'di_gap_threshold', 'dx_threshold', 'tr_multiplier',
        'use_integrated_mode', 'trend_strategy_key', 'box_strategy_key',
        'strategy_names', 'strategy_key', 'risk', 'fee_rate', 'slippage'
    }
    _opt_ukeys = [k for k in _opt_merged.keys() if k not in _opt_common]
    _CH_OPT_UNIQUE_LABELS = {
        'kc_multiplier': '켈트너 채널 배수',
        'st_multiplier': '슈퍼트렌드 ATR 배수',
        'ema_short': '단기 EMA 기간',
        'ema_long': '장기 EMA 기간',
        'atr_sl_mult': 'ATR SL 배수',
        'macd_fast': 'MACD Fast',
        'macd_slow': 'MACD Slow',
        'macd_signal_period': 'MACD Signal',
        'stoch_k': 'Stoch %K',
        'stoch_d': 'Stoch %D',
        'stoch_ob': 'Stoch 과매수',
        'stoch_os': 'Stoch 과매도',
        'vb_k': '변동성 파괴 K',
        'atr_ch_mult': 'ATR 채널 배수',
        'atr_low_pct': 'ATR 하단 기준',
        'dc_period': 'Donchian 기간',
        'vol_mult': '거래량 필터 배수',
        'div_swing_order': '스윙 감도',
        'div_lookback': '다이버전스 비교 구간',
        'div_cooldown': '연속 신호 방지(분)',
    }
    _opt_unique_vals = {}
    if _opt_ukeys:
        st.divider()
        st.markdown("**전략 고유 파라미터 범위**")
        u_cols = st.columns(2)
        for i, _k in enumerate(_opt_ukeys):
            _lbl = _CH_OPT_UNIQUE_LABELS.get(_k, _k)
            _def = get_range_default('opt', _k, _opt_merged, "")
            with u_cols[i % 2]:
                _opt_unique_vals[_k] = safe_text_input(_lbl, _def, key=f'opt_ubr_range_{_k}')

    st.divider()
    st.markdown("**5. 고정 파라미터 및 최적화 기준**")
    fx1, fx2, fx3 = st.columns(3)
    with fx1:
        opt_f_box_sl_buf = st.slider("BOX SL 버퍼 (%)", 5, 40, 20, key='opt_box_sl_br') / 100
    with fx2:
        opt_f_box_min_tp = st.slider("BOX 최소 TP 거리 (%)", 0.2, 1.5, 0.6, step=0.1, key='opt_box_min_tp_br') / 100
    with fx3:
        opt_f_candle_f = st.checkbox("캔들 방향 필터 적용", value=True, key='opt_candle_f_br')
    ff1, ff2 = st.columns(2)
    with ff1:
        opt_fee_rate = st.number_input("수수료율 (%)", 0.01, 0.10, 0.04, step=0.01, key='opt_fee_rate_br') / 100
    with ff2:
        opt_slippage = st.number_input("슬리피지 (%)", 0.01, 0.20, 0.05, step=0.01, key='opt_slippage_br') / 100

    OPT_BR_CRITERIA_MAP = {
        '최대 수익률': 'roi',
        '최대 승률': 'wr',
        '최대 수익비': 'pf',
        '최소 드로우다운': 'dd',
        '복합 점수': 'composite',
        '안전 복합': 'safe',
    }
    opt_br_criteria_label = st.radio(
        '순위 결정 기준',
        options=list(OPT_BR_CRITERIA_MAP.keys()),
        index=4,
        horizontal=True,
        key='opt_br_criteria_radio',
    )
    opt_br_criteria_key = OPT_BR_CRITERIA_MAP[opt_br_criteria_label]

    cr_period = parse_range_text(opt_period_str)
    cr_leverage = parse_range_text(opt_leverage_str)
    cr_risk = parse_range_text(opt_risk_str)
    cr_tp = parse_range_text(opt_trend_tp_str)
    cr_sl = parse_range_text(opt_trend_sl_str)
    cr_adx = parse_range_text(opt_adx_range)
    cr_di = parse_range_text(opt_di_gap_range)
    cr_dx = parse_range_text(opt_dx_range)
    cr_tr = parse_range_text(opt_tr_mult_range)
    cr_unique = {uk: parse_range_text(uv) for uk, uv in _opt_unique_vals.items()}
    unique_keys = sorted(cr_unique.keys())
    browser_combo_inputs = [cr_period, cr_leverage, cr_risk, cr_tp, cr_sl, cr_adx, cr_di, cr_dx, cr_tr] + [cr_unique[uk] for uk in unique_keys]
    total_br_combos = combo_count_from_lists(*browser_combo_inputs) if all(len(r) > 0 for r in browser_combo_inputs) else 0
    est_br_time = total_br_combos * 0.25
    st.info(f"총 **{total_br_combos:,}개** 조합 | 예상 소요 **{est_br_time/60:.1f}분**")

    run_br_opt = st.button(
        '브라우저 최적화 시작',
        type='primary',
        use_container_width=True,
        disabled=(total_br_combos == 0),
        key='btn_run_br_opt',
    )

    browser_result_payload = load_json(BROWSER_OPT_RESULT_FILE, {})

    if run_br_opt and total_br_combos > 0:
        save_json(BROWSER_OPT_PROGRESS_FILE, {
            'status': 'running',
            'done': 0,
            'total': total_br_combos,
            'pct': 0,
            'best_roi': 0,
            'best_wr': 0,
            'updated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'elapsed_sec': 0,
        })
        st.info(f"{opt_tf} / {opt_days}일 데이터를 수집하는 중입니다...")
        started_at = time.time()
        try:
            br_raw_df = fetch_backtest_data(opt_tf, opt_days)
            if br_raw_df.empty:
                save_json(BROWSER_OPT_PROGRESS_FILE, {
                    'status': 'error', 'done': 0, 'total': total_br_combos, 'pct': 0,
                    'best_roi': 0, 'best_wr': 0,
                    'updated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    'elapsed_sec': int(time.time() - started_at),
                })
                st.stop()

            import itertools
            all_ranges = [cr_period, cr_leverage, cr_risk, cr_tp, cr_sl, cr_adx, cr_di, cr_dx, cr_tr]
            for uk in unique_keys:
                all_ranges.append(cr_unique[uk])
            all_br_combos = list(itertools.product(*all_ranges))

            progress_bar = st.progress(0, text='브라우저 최적화 진행 중...')
            results = []
            done = 0
            error_count = 0
            first_error = None
            best_roi_seen = 0
            best_wr_seen = 0

            for combo in all_br_combos:
                c_period, c_lev, c_risk, c_tp, c_sl, c_adx, c_di, c_dx, c_tr = combo[:9]
                c_unique_vals = combo[9:]
                c_unique_p = {uk: c_unique_vals[i] for i, uk in enumerate(unique_keys)}

                test_p = {
                    'use_integrated_mode': opt_use_int,
                    'strategy_key': _opt_active_key if not opt_use_int else 'INTEGRATED_MODE',
                    'trend_strategy_key': opt_trend_key,
                    'box_strategy_key': opt_box_key,
                    'timeframe': opt_tf,
                    'regime_rule': st.session_state.get('opt_regime_rule', REGIME_TIMEFRAME_DEFAULTS.get(opt_tf, REGIME_TIMEFRAME_DEFAULTS['15m'])['regime_rule']),
                    'indicator_period': int(c_period),
                    'leverage': int(c_lev),
                    'risk_percent': c_risk / 100.0,
                    'trend_tp': c_tp / 100.0,
                    'trend_sl': c_sl / 100.0,
                    'adx_threshold': c_adx,
                    'di_gap_threshold': c_di,
                    'dx_threshold': c_dx,
                    'tr_multiplier': c_tr,
                    'box_sl_buffer': opt_f_box_sl_buf,
                    'box_min_tp_dist': opt_f_box_min_tp,
                    'use_candle_filter': opt_f_candle_f,
                    'fee_rate': opt_fee_rate,
                    'slippage': opt_slippage,
                    'initial_capital': opt_capital,
                    **c_unique_p,
                }

                try:
                    trades, equity, final_cap = run_backtest(br_raw_df, test_p)
                    stats = calc_stats(trades, equity, test_p['initial_capital'], final_cap)
                    if stats:
                        roi_n = min(max(stats['roi'], -100), 200) / 200
                        wr_n = stats['win_rate'] / 100
                        pf_n = min(stats['profit_factor'], 3) / 3
                        dd_n = max(0, 1 - abs(stats.get('max_drawdown', 0)) / 100)

                        if opt_br_criteria_key == 'roi':
                            score = roi_n
                        elif opt_br_criteria_key == 'wr':
                            score = wr_n
                        elif opt_br_criteria_key == 'pf':
                            score = pf_n
                        elif opt_br_criteria_key == 'dd':
                            score = dd_n
                        elif opt_br_criteria_key == 'safe':
                            score = roi_n * 0.4 + wr_n * 0.3 + pf_n * 0.2 - (1 - dd_n) * 0.1
                        else:
                            score = roi_n * 0.5 + wr_n * 0.3 + pf_n * 0.2

                        results.append({'score': score, 'params': test_p, 'stats': stats})
                        best_roi_seen = max(best_roi_seen, stats.get('roi', 0))
                        best_wr_seen = max(best_wr_seen, stats.get('win_rate', 0))
                except Exception as e:
                    error_count += 1
                    if first_error is None:
                        first_error = str(e)

                done += 1
                if done % 10 == 0 or done == total_br_combos:
                    pct = done / total_br_combos * 100
                    elapsed = int(time.time() - started_at)
                    progress_bar.progress(done / total_br_combos, text=f'브라우저 최적화 진행 중... ({done}/{total_br_combos})')
                    save_json(BROWSER_OPT_PROGRESS_FILE, {
                        'status': 'running',
                        'done': done,
                        'total': total_br_combos,
                        'pct': pct,
                        'best_roi': best_roi_seen,
                        'best_wr': best_wr_seen,
                        'updated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                        'elapsed_sec': elapsed,
                    })

            results.sort(key=lambda x: x['score'], reverse=True)
            elapsed = int(time.time() - started_at)
            browser_result_payload = {
                'completed_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                'criteria': opt_br_criteria_label,
                'criteria_key': opt_br_criteria_key,
                'total_tested': total_br_combos,
                'elapsed_sec': elapsed,
                'data_tf': opt_tf,
                'data_days': opt_days,
                'best': results[0] if results else {},
                'top10': results[:10],
                'error_count': error_count,
                'first_error': first_error,
            }
            save_json(BROWSER_OPT_RESULT_FILE, browser_result_payload)
            save_json(BROWSER_OPT_PROGRESS_FILE, {
                'status': 'done' if results else 'error',
                'done': total_br_combos,
                'total': total_br_combos,
                'pct': 100,
                'best_roi': browser_result_payload.get('best', {}).get('stats', {}).get('roi', 0),
                'best_wr': browser_result_payload.get('best', {}).get('stats', {}).get('win_rate', 0),
                'updated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                'elapsed_sec': elapsed,
            })
            if results:
                st.success(f"브라우저 최적화가 완료되었습니다. Top 10을 저장했습니다. (예외 {error_count}개)")
            else:
                st.error("조건을 만족하는 결과가 없어 Top 10이 갱신되지 않았습니다.")
        except Exception as e:
            save_json(BROWSER_OPT_PROGRESS_FILE, {
                'status': 'error',
                'done': 0,
                'total': total_br_combos,
                'pct': 0,
                'best_roi': 0,
                'best_wr': 0,
                'updated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                'elapsed_sec': int(time.time() - started_at),
                'message': str(e),
            })
            st.error(f"브라우저 최적화 중 오류가 발생했습니다: {e}")

    st.divider()
    render_optimizer_top_rankings(
        browser_result_payload,
        '브라우저 최적화',
        'browser_rank',
        default_tf=st.session_state.get('opt_tf'),
        default_days=st.session_state.get('opt_days'),
    )
    if browser_result_payload:
        st.download_button(
            '브라우저 최적화 결과 JSON 다운로드',
            data=json.dumps(browser_result_payload, indent=2, ensure_ascii=False, default=str),
            file_name=f"browser_optimizer_result_{datetime.now().strftime('%Y%m%d_%H%M')}.json",
            mime='application/json',
            use_container_width=True,
        )


with tab_lab:
    st.subheader("🧪 전략 연구소 (Dual Mode)")
    render_preset_manager("lab") # 💾 프리셋 관리 추가
    
    if st.session_state.get('_lab_banner'):
        st.success(st.session_state.pop('_lab_banner'))

    # ── 0. 국면 및 가동 모드 설정 변수 선행 처리 ────────────────
    all_trend_keys = get_filtered_strategy_keys("trend")
    all_box_keys = get_filtered_strategy_keys("box")
    
    # 위젯이 렌더링되기 전에 세션에서 현재 값을 미리 가져옴
    use_int = st.session_state.get('use_integrated_mode', True)
    t_key = st.session_state.get('trend_strategy_key', all_trend_keys[0] if all_trend_keys else '')
    b_key = st.session_state.get('box_strategy_key', all_box_keys[0] if all_box_keys else '')
    
    # 파라미터 병합 및 동기화 수행 (충돌 방지)
    merged = merge_params(t_key, b_key, use_int)
    # 현재 선택된 전략들을 'lab_selected_keys'로 저장 (최적화 탭 연동용)
    _lab_single_mode_type = st.session_state.get('lab_single_mode_type', 'trend')
    st.session_state['lab_selected_keys'] = [t_key, b_key] if use_int else ([t_key] if _lab_single_mode_type == 'trend' else [b_key])
    if merged:
        keys_sum = f"{t_key}|{b_key}|{use_int}|{_lab_single_mode_type}"
        sync_prefix_strategy_state("lab", merged, keys_sum, _lab_single_mode_type)

    st.markdown("전략 연구소에서는 **시장 국면(Regime)**을 먼저 설정하고, 각 국면에 최적화된 전략을 개별적으로 선택하여 통합할 수 있습니다.")
    
    # ── 1. 국면 및 가동 모드 설정 ───────────────────────────
    st.markdown("### 1️⃣ 국면 및 가동 모드 설정 (Regime Identification)")
    reg_c1, reg_c2, reg_c3 = st.columns([1.2, 2.4, 2.4])
    with reg_c1:
        use_integrated = st.toggle("Integrated Mode", 
                                   value=st.session_state.get('use_integrated_mode', True),
                                   key='use_integrated_mode',
                                   help="활성화하면 아래 지표들에 따라 추세/박스 전략을 자동 스위칭합니다.")
    with reg_c2:
        lab_adx_th = st.slider("ADX 임계값 (Trend Strength)", 10, 50, key='lab_adx_threshold')
        lab_di_gap = st.slider("DI Gap Threshold (|DI+ - DI-|)", 0, 40, key='lab_di_gap_threshold')
    with reg_c3:
        lab_dx_th = st.slider("DX Threshold (Raw Trend)", 10, 60, key='lab_dx_threshold')
        lab_tr_mult = st.slider("TR Stability Multiplier", 0.5, 3.0, step=0.1, key='lab_tr_multiplier')
    render_regime_help(st.session_state.get('timeframe', '15m'), lab_adx_th, lab_di_gap, lab_dx_th, lab_tr_mult)
    
    st.divider()

    # ── 2. 전략 선택 ───────────────────────────────────────
    st.markdown("### 2️⃣ 추세/박스 개별 전략 선택")
    
    sel_c1, sel_c2 = st.columns(2)
    
    # 전략 선택용 보조 함수
    def get_pretty_strategy_names(keys):
        return [k.split("/")[-1] for k in keys]

    # 현재 선택된 전략 키들
    all_trend_keys = get_filtered_strategy_keys("trend")
    all_box_keys = get_filtered_strategy_keys("box")
    
    single_mode_type = st.radio(
        "Single Mode 전략 유형",
        options=["trend", "box"],
        format_func=lambda x: "추세 전략" if x == "trend" else "박스권 전략",
        horizontal=True,
        key='lab_single_mode_type',
        disabled=use_integrated,
    )

    with sel_c1:
        st.markdown("**🔥 추세 국면 전략 (Trend)**")
        trend_idx = all_trend_keys.index(t_key) if t_key in all_trend_keys else 0
        trend_key = st.selectbox("추세 전략 선택", options=all_trend_keys, 
                                 format_func=lambda x: f"📈 {x.split('/')[-1]}",
                                 index=trend_idx, key='trend_strategy_key',
                                 disabled=(not use_integrated and single_mode_type != 'trend'))
        
    with sel_c2:
        st.markdown("**📦 박스권 전략 (Box)**")
        box_idx = all_box_keys.index(b_key) if b_key in all_box_keys else 0
        box_key = st.selectbox("박스권 전략 선택", options=all_box_keys, 
                                format_func=lambda x: f"📦 {x.split('/')[-1]}",
                                index=box_idx, key='box_strategy_key',
                                disabled=(not use_integrated and single_mode_type != 'box'))

    # 전략간 카드 표시
    card_c1, card_c2 = st.columns(2)
    
    def render_simple_card(key, col, title):
        if not key: return
        cat, name = key.split("/", 1)
        data = STRATEGY_LIBRARY[cat]["sub"][name]
        icon = STRATEGY_LIBRARY[cat]["icon"]
        with col:
            st.markdown(f"""
            <div style="background:#111827;border-radius:10px;padding:15px;border:1px solid #374151">
                <div style="font-size:11px;color:#6b7280">{title}</div>
                <div style="font-size:15px;font-weight:700;color:#e5e7eb;margin:4px 0">{icon} {name}</div>
                <div style="font-size:12px;color:#9ca3af;line-height:1.4">{data["description"]}</div>
            </div>
            """, unsafe_allow_html=True)

    render_simple_card(trend_key, card_c1, "CURRENT TREND STRATEGY")
    render_simple_card(box_key, card_c2, "CURRENT BOX STRATEGY")

    st.divider()

    # ── 3. 파라미터 통합 및 조정 ──────────────────────────
    st.markdown("### 3️⃣ 파라미터 통합 뷰 및 조정")
    
    # 병합된 파라미터 계산
    merged = merge_params(trend_key, box_key, use_integrated)
    
    if not merged:
        st.error("파라미터 병합 실패")
        st.stop()

    # (위에서 이미 처리함)

    with st.expander("⚙️ 파라미터 상세 조정", expanded=True):
        pc1, pc2, pc3 = st.columns(3)
        with pc1:
            st.markdown("**기반 설정**")
            lab_period = st.slider("지표 분석 기간", 7, 30, key="lab_indicator_period")
            lab_risk = st.slider("리스크 (%)", 5, 50, key="lab_risk_percent")
            lab_leverage = st.slider("레버리지 (x)", 1, 20, key="lab_leverage")
            
        with pc2:
            st.markdown("**추세 파라미터**")
            lab_trend_tp = st.slider("추세 익절 (%)", 0.3, 5.0, step=0.1, key="lab_trend_tp")
            lab_trend_sl = st.slider("추세 손절 (%)", 0.3, 3.0, step=0.1, key="lab_trend_sl")
            lab_candle = st.checkbox("캔들 방향 필터 적용", key="lab_use_candle_filter")

        with pc3:
            st.markdown("**박스권 파라미터**")
            lab_box_tp = st.slider("박스 최소 수익 (%)", 0.2, 2.0, step=0.1, key="lab_box_min_tp_dist")
            lab_box_sl = st.slider("박스 손절 버퍼 (%)", 5, 50, key="lab_box_sl_buffer")
            
        # 고유 파라미터 영역 (Duplicate 방지를 위해 lab_u_ 접두사 사용)
        st.markdown("---")
        st.markdown("**🔧 개별 전략 고유 설정**")
        _common = {
            "indicator_period", "risk_percent", "leverage", "use_candle_filter", 
            "trend_tp", "trend_sl", "box_min_tp_dist", "box_sl_buffer", 
            "adx_threshold", "di_gap_threshold", "dx_threshold", "tr_multiplier", 
            "use_integrated_mode", "trend_strategy_key", "box_strategy_key", 
            "strategy_names", "strategy_key", "risk", "fee_rate", "slippage"
        }
        _unique_keys = [k for k in merged if k not in _common]
        st.session_state['lab_opt_unique_keys'] = _unique_keys
        
        if _unique_keys:
            u_cols = st.columns(3)
            for idx, uk in enumerate(_unique_keys):
                if uk in _common: continue
                target_key = f"lab_u_{uk}" # 🛡️ lab_ 접두사 대신 lab_u_ 사용으로 충돌 원천 차단
                u_val = merged[uk]
                _LBL = {
                    "rsi_long_entry": "RSI 롱 진입 기준",
                    "rsi_short_entry": "RSI 숏 진입 기준",
                    "bb_multiplier": "볼린저 밴드 폭 배수 (std)",
                }
                label = _LBL.get(uk, uk)
                
                with u_cols[idx % 3]:
                    if isinstance(u_val, bool):
                        st.checkbox(f"{label}", key=target_key)
                    elif isinstance(u_val, int):
                        st.number_input(f"{label}", step=1, key=target_key)
                    elif isinstance(u_val, float):
                        st.number_input(f"{label}", step=0.1, format="%.2f", key=target_key)
                    else:
                        st.text_input(f"{label}", key=target_key)
        else:
            st.caption("선택한 전략에 추가 고유 설정이 없습니다.")

    # ── 4. 봇 적용 및 저장 ───────────────────────────────
    st.divider()
    st.markdown("### 4️⃣ 봇 가동 설정 업데이트")
    
    # 최종 파라미터 빌드
    final_params = {}
    for k in merged.keys():
        # u_ 접두사 적용된 세션 키 우선 확인
        val = st.session_state.get(f"lab_u_{k}", st.session_state.get(f"lab_{k}", merged[k]))
        if k in ("trend_tp", "trend_sl", "box_min_tp_dist", "box_sl_buffer", "risk_percent"):
            final_params[k] = val / 100.0
        else:
            final_params[k] = val
    
    # 국면 설정 추가
    final_params["adx_threshold"] = lab_adx_th
    final_params["di_gap_threshold"] = lab_di_gap
    final_params["dx_threshold"] = lab_dx_th
    final_params["tr_multiplier"] = lab_tr_mult
    final_params["use_integrated_mode"] = use_integrated
    final_params["trend_strategy_key"] = trend_key
    final_params["box_strategy_key"] = box_key
    active_lab_key = trend_key if single_mode_type == 'trend' else box_key
    
    # 표시용 전략 이름
    if use_integrated:
        display_names = f"Integrated (T:{trend_key.split('/')[-1]} + B:{box_key.split('/')[-1]})"
    else:
        # 단일 모드인 경우 (현재 UI상으론 둘 다 선택하게 되어있으나, 로직상 trend_key가 우선순위일 수 있음. 
        # 여기서는 integrated mode가 꺼져있으면 trend_key만 쓴다고 가정하거나, UI를 더 세분화해야 함.
        # 일단 통합 모드 기준 UI이므로 integrated가 꺼져있으면 Trend 전략만 쓰는 것으로 함.)
        display_names = f"{'Trend' if single_mode_type == 'trend' else 'Box'} Mode Only ({active_lab_key.split('/')[-1]})"

    act_c1, act_c2 = st.columns(2)
    with act_c1:
        if st.button("🚀 실시간 봇에 즉시 적용", type="primary", use_container_width=True):
            validation_errors = validate_strategy_params(final_params)
            if validation_errors:
                for msg in validation_errors:
                    st.error(msg)
                st.stop()

            apply_bot_config(
                final_params, use_integrated, trend_key, box_key,
                single_mode_type, "dashboard_overhaul"
            )
            
            # 디스코드 알림
            wh_url = os.getenv('DISCORD_WEBHOOK_URL')
            if wh_url:
                try:
                    from discord_webhook import DiscordWebhook, DiscordEmbed
                    webhook = DiscordWebhook(url=wh_url)
                    embed = DiscordEmbed(title="⚙️ 전략 실시간 변경 적용", color="00ff00")
                    embed.add_embed_field(name="상태", value="성공")
                    embed.add_embed_field(name="모드", value="통합" if use_integrated else "추세전용")
                    embed.add_embed_field(name="전략", value=display_names)
                    webhook.add_embed(embed)
                    webhook.execute()
                except: pass
            
            st.toast("✅ 봇 설정이 업데이트되었습니다. (10초 이내 반영)", icon="✅")
            st.success("새로운 전략과 파라미터가 `bot_config.json`에 저장되었습니다.")
            st.info("실행 중인 `trading_bot.py`는 재시작 없이 다음 루프에서 이를 자동 감지합니다.")

    with act_c2:
        # 백테스트 탭으로 파라미터 전달 로직 (간소화)
        if st.button("🔗 백테스트 탭으로 전달", use_container_width=True):
            # session_state 동기화 (기존 lab_single_* 키 등 활용)
            st.session_state['bt_strategy_key'] = active_lab_key if not use_integrated else trend_key
            st.session_state['bt_single_mode_type'] = single_mode_type
            st.session_state['lab_applied'] = True
            st.session_state['lab_selected_keys'] = [trend_key, box_key] if use_integrated else [active_lab_key]
            
            # 개별 필드 동기화
            for k, v in final_params.items():
                st.session_state[f"lab_single_{k}"] = v
            
            st.toast("🧪 백테스트 탭으로 파라미터가 복사되었습니다.", icon="🔬")

    # ── 5. 파라미터 미리보기 ─────────────────────────────
    with st.expander("📝 현재 적용 예정 설정 (JSON)", expanded=False):
        st.json(final_params)

# ================================================================
# TAB 4: 가이드 & 도움말
# ================================================================
with tab_guide:
    st.header("📚 전술 운용 및 파라미터 백과사전")
    st.info("이 가이드는 시스템의 모든 전략과 파라미터를 상세히 설명하며, 실전에 활용 가능한 권장 설정 범위를 제공합니다.")

    g_tab1, g_tab2, g_tab3, g_tab4 = st.tabs([
        "🚦 국면/레짐 시스템", "🧠 전략 라이브러리 (All)", "⚙️ 파라미터 사전 (All)", "🏁 추천 설정 & 팁"
    ])

    # 1. 국면/레짐 시스템
    with g_tab1:
        st.markdown("""
        ### 🚦 통합 레짐(Integrated Regime) 제어 시스템
        본 봇의 핵심은 시장이 **추세(Trend)**인지 **박스(Box)**인지를 실시간으로 판단하여 최적의 전략으로 자동 전환하는 것입니다.
        
        #### 🔍 국면 판단 지표와 권장값
        | 파라미터 | 설명 | 권장 설정 범위 | 기대 효과 |
        | :--- | :--- | :--- | :--- |
        | **ADX 임계값** | 추세 강도 기준점. 높을수록 확실한 추세만 잡습니다. | **20 ~ 30** | 잦은 손절 방지, 강한 추세 포착 |
        | **DI Gap** | 매수(+DI)와 매도(-DI) 세력의 균형 차이. | **10 ~ 20** | 방향성 쏠림 현상 감지 |
        | **DX 임계값** | 가공되지 않은 추세 지수. 노이즈가 적습니다. | **20 ~ 30** | 추세 시작점 조기 발견 |
        | **TR 배수** | 변동성(ATR) 대비 현재 캔들의 크기 배수. | **0.8 ~ 1.5** | 박스권 돌파(Breakout) 감지 |

        > **💡 운영 전략**: 변동성이 적은 하락장/횡보장에서는 ADX 임계값을 **25 이상**으로 높여 박스권 전략이 더 많이 가동되게 하는 것이 안전합니다.
        """)

    # 2. 모든 전략 상세 설명
    with g_tab2:
        st.markdown("### 🧠 전체 전략 라이브러리 상세 카달로그")
        
        st.subheader("🔥 추세 추종 (Trend Following)")
        st.markdown("""
        *   **ADX + EMA**: 추세 강도가 확인된 상태에서 이평선 지지를 확인하고 진입. **(권장: 15m~1h봉)**
        *   **EMA 크로스오버**: 9일선이 21일선을 뚫을 때 진입. 가장 정직한 추세 추적. **(권장: 1h~4h봉)**
        *   **슈퍼트렌드**: 변동성 채널을 돌파할 때 색상이 변하며 추세 전환을 알림. **(추천수치: Mult 3.0)**
        *   **이중 EMA + ATR SL**: 추세 진입 후 손절을 ATR 변동성에 맡겨 유연하게 대응. **(추천수치: ATR Mult 2.0)**

        st.subheader("📦 평균 회귀 (Mean Reversion)")
        *   **볼린저 밴드 반등**: 밴드 하단 터치 후 중앙선으로 복귀할 때 청산. **(추천수치: BB Mult 2.0)**
        *   **켈트너 채널 반등**: ATR 기반 채널로 노이즈가 많은 시장에서 BB보다 안정적. **(추천수치: KC Mult 2.0)**
        *   **RSI 다이버전스**: 가격과 지표의 역전 현상을 포착하여 추세의 끝을 공략. **(난이도 높음)**

        st.subheader("⚡ 모멘텀 및 변동성")
        *   **변동성 돌파 (Larry Williams)**: 전일 변동폭의 K% 돌파 시 강력한 관성으로 추격. **(추천수치: K 0.5)**
        *   **ATR 채널 브레이크아웃**: 채널 상단 돌파 시 새로운 추세의 시작으로 간주. **(추천수치: Mult 1.5)**
        *   **MACD/RSI/Stochastic**: 전통적인 지표 크로스로 관성 매매.
        """)

    # 3. 모든 파라미터 사전 및 추천값
    with g_tab3:
        st.markdown("### ⚙️ 시스템 전체 파라미터 정의 및 추천값")
        
        st.info("💡 파라미터 옆의 [Reference]는 시스템이 제안하는 표준 수치입니다.")
        
        cat1, cat2 = st.columns(2)
        with cat1:
            st.markdown("""
            #### 🏢 자본 및 운영 (Default)
            *   **레버리지 (Leverage)**: [Reference: 10]
                *   추천: **5x (안전) ~ 15x (공격)**
            *   **리스크 비율 (Risk %)**: [Reference: 30]
                *   한 거래당 투입 비중. 추천: **10 ~ 20%**
            *   **분석 기간 (Indicator Period)**: [Reference: 14]
                *   지표 계산의 기본 캔들 수. 추천: **14 ~ 20**

            #### 📈 추세 설정 (Trend Params)
            *   **TREND TP (수익)**: [Reference: 1.2%]
                *   추세 지속 시 기대 수익. 추천: **1.0 ~ 2.5%**
            *   **TREND SL (손절)**: [Reference: 0.7%]
                *   추세 붕괴 시 차단선. 추천: **0.7 ~ 1.0%**
            *   **캔들 필터 (Candle Filter)**: [Reference: True]
                *   진입 방향과 캔들 색 통일. 추천: **True (강력 권장)**
            """)

        with cat2:
            st.markdown("""
            #### 📦 박스 설정 (Box Params)
            *   **BOX SL 버퍼**: [Reference: 20%]
                *   밴드 하단 이탈 시 추가 대기 공간. 추천: **15 ~ 25%**
            *   **BOX 최소 TP 거리**: [Reference: 0.6%]
                *   수익 마진 확보 하한선. 추천: **0.5 ~ 0.8%**
            
            #### 🛠️ 특수 파라미터 (Unique)
            *   **BB Multiplier**: 볼린저 밴드 너비. 추천: **2.0**
            *   **KC Multiplier**: 켈트너 채널 너비. 추천: **2.0 ~ 2.5**
            *   **VB K값**: 변동성 돌파 계수. 추천: **0.5 ~ 0.7**
            *   **ATR SL Mult**: ATR 기반 손절 배수. 추천: **2.0**
            *   **ST Multiplier**: 슈퍼트렌드 감도. 추천: **3.0**
            """)

    # 4. 퀵스타트 및 추천 조합
    with g_tab4:
        st.markdown("### 🏁 실전 추천 조합 (Best Combinations)")
        
        col_s1, col_s2 = st.columns(2)
        with col_s1:
            st.success("#### 🛡️ 안정 추구형 (Low Risk)")
            st.markdown("""
            *   **국면**: ADX 25 / DI Gap 15
            *   **TREND**: EMA 크로스오버 (1h봉)
            *   **BOX**: 켈트너 채널 반등 (1h봉)
            *   **세팅**: 레버리지 5배, 리스크 15%
            *   **특징**: 승률은 높지 않으나 큰 추세를 놓치지 않고 손실을 극소화함.
            """)
        
        with col_s2:
            st.warning("#### 🚀 수익 극대화형 (High Return)")
            st.markdown("""
            *   **국면**: ADX 18 / DI Gap 8
            *   **TREND**: ADX+EMA (15m봉)
            *   **BOX**: 볼린저 밴드 반등 (15m봉)
            *   **세팅**: 레버리지 15배, 리스크 30%
            *   **특징**: 잦은 매매와 빠른 대응으로 복리 효과를 노림. 높은 집중도 필요.
            """)

        st.divider()
        st.markdown("""
        ### 🧪 파라미터 튜닝 노하우
        1.  **MDD를 먼저 보세요**: 최대 수익률보다 더 중요한 것은 '얼마나 버틸 수 있는가(Drawdown)'입니다. MDD가 -10%를 넘으면 리스크를 줄이세요.
        2.  **타임프레임의 마법**: 1분봉은 노이즈가 너무 많습니다. 봇 운영이 처음이라면 **15분봉 또는 1시간봉**을 강력 추천합니다.
        3.  **수수료를 무시하지 마세요**: 짧은 단타(TP 0.5% 미만)는 바이낸스 수수료와 슬리피지에 의해 수익이 모두 깎일 수 있습니다.
        """)

# 스크립트 종료 시 상태 저장
save_ui_state()
