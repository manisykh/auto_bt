from __future__ import annotations

import json
from pathlib import Path

try:
    from ops_paths import APP_DIR, REPORTS_DIR, ROOT_DIR, STATE_DIR
except ModuleNotFoundError:
    from .ops_paths import APP_DIR, REPORTS_DIR, ROOT_DIR, STATE_DIR


SEARCH_SCRIPT_NAME = "run_daily_strategy_search.py"
SEARCH_SCRIPT_PATH = APP_DIR / SEARCH_SCRIPT_NAME
RAW_MASTER_NAME = "candidate_universe_master.json"
LEGACY_RAW_MASTER_NAME = "uncovered_strategy_validation_daily_3m_master.json"
TARGET_TIMEFRAMES = ("3m", "5m", "15m", "30m", "1h", "4h", "1d")

SEARCH_SPECS = {
    "3m": {"search_days": 90, "validate_days": 30, "stability_days": 180, "per_combo_target": 80},
    "5m": {"search_days": 90, "validate_days": 30, "stability_days": 180, "per_combo_target": 80},
    "15m": {"search_days": 90, "validate_days": 30, "stability_days": 365, "per_combo_target": 80},
    "30m": {"search_days": 120, "validate_days": 45, "stability_days": 400, "per_combo_target": 80},
    "1h": {"search_days": 180, "validate_days": 60, "stability_days": 540, "per_combo_target": 80},
    "4h": {"search_days": 240, "validate_days": 90, "stability_days": 720, "per_combo_target": 80},
    "1d": {"search_days": 365, "validate_days": 120, "stability_days": 900, "per_combo_target": 80},
}

LEGACY_MASTER_BY_TF = {
    "3m": ROOT_DIR / "daily_trading_3m_work" / "uncovered_strategy_validation_daily_3m_master.json",
    "5m": ROOT_DIR / "uncovered_strategy_work" / "uncovered_strategy_validation_master.json",
    "1h": ROOT_DIR / "uncovered_strategy_work" / "uncovered_strategy_validation_master.json",
    "4h": ROOT_DIR / "uncovered_strategy_work" / "uncovered_strategy_validation_master.json",
}
VALID_MASTER_STATUSES = {"done_all_tasks"}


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


def master_metadata(path: Path, timeframe: str) -> dict:
    payload = load_json(path, {})
    results = payload.get("results", []) or []
    supported_timeframes = set()
    for item in results:
        best = (item or {}).get("best") or {}
        params = best.get("params") or {}
        tf = params.get("timeframe") or (item or {}).get("tf") or payload.get("timeframe") or payload.get("data_tf")
        if tf:
            supported_timeframes.add(str(tf))
    status = str(payload.get("status", "")).lower()
    return {
        "path": str(path),
        "status": status,
        "result_count": len(results),
        "supported_timeframes": sorted(supported_timeframes),
        "usable": status in VALID_MASTER_STATUSES and timeframe in supported_timeframes and len(results) > 0,
    }


def usable_master_path(path: Path | None, timeframe: str) -> Path | None:
    if not path or not path.exists():
        return None
    meta = master_metadata(path, timeframe)
    return path if meta["usable"] else None


def universe_dir(timeframe: str) -> Path:
    return STATE_DIR / "candidate_universes" / timeframe


def raw_master_path(timeframe: str) -> Path:
    return universe_dir(timeframe) / RAW_MASTER_NAME


def legacy_raw_master_path(timeframe: str) -> Path:
    return universe_dir(timeframe) / LEGACY_RAW_MASTER_NAME


def canonical_master_path(timeframe: str) -> Path:
    return universe_dir(timeframe) / f"candidate_universe_{timeframe}.json"


def summary_path(timeframe: str) -> Path:
    return REPORTS_DIR / f"candidate_universe_refresh_{timeframe}.json"


def log_path(timeframe: str) -> Path:
    return REPORTS_DIR / f"candidate_universe_refresh_{timeframe}.log"


def resolve_master_path(timeframe: str) -> Path | None:
    canonical = canonical_master_path(timeframe)
    if usable_master_path(canonical, timeframe):
        return canonical
    raw = raw_master_path(timeframe)
    if usable_master_path(raw, timeframe):
        return raw
    legacy_raw = legacy_raw_master_path(timeframe)
    if usable_master_path(legacy_raw, timeframe):
        return legacy_raw
    legacy = LEGACY_MASTER_BY_TF.get(timeframe)
    if usable_master_path(legacy, timeframe):
        return legacy
    return None


def search_spec(timeframe: str) -> dict:
    base = {"search_days": 90, "validate_days": 30, "stability_days": 365, "per_combo_target": 80}
    return {**base, **SEARCH_SPECS.get(timeframe, {})}
