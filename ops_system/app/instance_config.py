from __future__ import annotations

import json
from pathlib import Path

try:
    from ops_paths import BASE_DIR, CONFIG_DIR, STATE_DIR, SHARED_DIR, REPORTS_DIR
except ModuleNotFoundError:
    from .ops_paths import BASE_DIR, CONFIG_DIR, STATE_DIR, SHARED_DIR, REPORTS_DIR


DEFAULT_INSTANCE_CONFIG = {
    "instance_role": "live",
    "instance_name": "A",
    "base_dir": str(BASE_DIR),
    "state_dir": str(STATE_DIR),
    "reports_dir": str(REPORTS_DIR),
    "shared_dir": str(SHARED_DIR),
    "approved_config_file": str(SHARED_DIR / "approved_bot_config.json"),
    "candidate_rankings_file": str(SHARED_DIR / "candidate_rankings.json"),
    "deployment_history_file": str(STATE_DIR / "deployment_history.json"),
    "live_metrics_file": str(STATE_DIR / "live_metrics_snapshot.json"),
}


def load_instance_config() -> dict:
    config_path = CONFIG_DIR / "instance_role.json"
    if config_path.exists():
        try:
            loaded = json.loads(config_path.read_text(encoding="utf-8"))
            return {**DEFAULT_INSTANCE_CONFIG, **loaded}
        except Exception:
            pass
    return dict(DEFAULT_INSTANCE_CONFIG)


def save_instance_config(config: dict) -> Path:
    config_path = CONFIG_DIR / "instance_role.json"
    config_path.write_text(
        json.dumps({**DEFAULT_INSTANCE_CONFIG, **config}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return config_path


def current_role() -> str:
    return str(load_instance_config().get("instance_role", "live"))
