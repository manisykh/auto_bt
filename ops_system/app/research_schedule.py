from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

try:
    from ops_paths import CONFIG_DIR, REPORTS_DIR
except ModuleNotFoundError:
    from .ops_paths import CONFIG_DIR, REPORTS_DIR


CONFIG_FILE = CONFIG_DIR / "research_schedule.json"
RUN_STATE_FILE = REPORTS_DIR / "research_scheduler_state.json"
DATETIME_FMT = "%Y-%m-%d %H:%M:%S"


DEFAULT_RESEARCH_SCHEDULE = {
    "timezone": "Asia/Seoul",
    "daily": {
        "enabled": True,
        "time_kst": "01:00",
        "primary_timeframe": "15m",
        "shadow_timeframes": ["3m", "5m", "30m", "1h", "4h", "1d"],
        "candidate_limit": 3,
        "windows": {
            "anchor_label": "since_manual_anchor",
            "anchor_timestamp": "2026-04-11 18:53:00",
            "recent_days": [7, 14],
        },
        "allow_live": False,
    },
    "weekly": {
        "enabled": True,
        "day_of_week": "sun",
        "time_kst": "02:00",
        "timeframes": ["3m", "5m", "15m", "30m", "1h", "4h", "1d"],
        "steps": {
            "multi_tf_regime_audit": True,
            "current_backtest_validation": True,
            "validate_regime_rule_structures": True,
        },
        "allow_live": False,
    },
    "monthly": {
        "enabled": True,
        "day_of_month": 1,
        "time_kst": "03:00",
        "timeframes": ["3m", "5m", "15m", "30m", "1h", "4h", "1d"],
        "days": 365,
        "steps": {
            "candidate_universe_refresh": True,
            "price_action_regime_study": True,
            "multi_tf_regime_audit": True,
            "current_backtest_validation": True,
            "validate_regime_rule_structures": True,
        },
        "allow_live": False,
    },
}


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


def _merge_dict(base: dict, override: dict) -> dict:
    merged = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge_dict(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_research_schedule() -> dict:
    loaded = load_json(CONFIG_FILE, {})
    return _merge_dict(DEFAULT_RESEARCH_SCHEDULE, loaded)


def save_research_schedule(config: dict) -> Path:
    merged = _merge_dict(DEFAULT_RESEARCH_SCHEDULE, config or {})
    save_json(CONFIG_FILE, merged)
    return CONFIG_FILE


def load_scheduler_state() -> dict:
    return load_json(RUN_STATE_FILE, {"last_runs": {}})


def save_scheduler_state(payload: dict) -> None:
    save_json(RUN_STATE_FILE, payload)


def now_str() -> str:
    return datetime.now().strftime(DATETIME_FMT)
