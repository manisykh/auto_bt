from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

try:
    from instance_config import DEFAULT_INSTANCE_CONFIG
    from ops_paths import REPORTS_DIR, SHARED_DIR, STATE_DIR
except ModuleNotFoundError:
    from .instance_config import DEFAULT_INSTANCE_CONFIG
    from .ops_paths import REPORTS_DIR, SHARED_DIR, STATE_DIR


OUT_FILE = REPORTS_DIR / "ab_contract_audit.json"


def audit() -> dict:
    expected = {
        "shared": {
            "approved_bot_config": str(SHARED_DIR / "approved_bot_config.json"),
            "candidate_rankings": str(SHARED_DIR / "candidate_rankings.json"),
        },
        "a_local_state": {
            "bot_config": str(STATE_DIR / "bot_config.json"),
            "deployment_history": str(STATE_DIR / "deployment_history.json"),
            "heartbeat": str(STATE_DIR / "heartbeat.json"),
            "trade_history": str(STATE_DIR / "trade_history.json"),
            "active_trades": str(STATE_DIR / "active_trades.json"),
            "bot_stats": str(STATE_DIR / "bot_stats.json"),
            "balance_history": str(STATE_DIR / "balance_history.json"),
            "live_metrics_snapshot": str(STATE_DIR / "live_metrics_snapshot.json"),
        },
    }
    checks = {
        "approved_config_file_matches_shared": DEFAULT_INSTANCE_CONFIG["approved_config_file"] == expected["shared"]["approved_bot_config"],
        "candidate_rankings_file_matches_shared": DEFAULT_INSTANCE_CONFIG["candidate_rankings_file"] == expected["shared"]["candidate_rankings"],
        "deployment_history_file_matches_state": DEFAULT_INSTANCE_CONFIG["deployment_history_file"] == expected["a_local_state"]["deployment_history"],
        "live_metrics_file_matches_state": DEFAULT_INSTANCE_CONFIG["live_metrics_file"] == expected["a_local_state"]["live_metrics_snapshot"],
    }
    status = "ok" if all(checks.values()) else "mismatch"
    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": status,
        "expected": expected,
        "default_instance_config": DEFAULT_INSTANCE_CONFIG,
        "checks": checks,
    }


def main() -> None:
    payload = audit()
    OUT_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[AB_CONTRACT_AUDIT] wrote {OUT_FILE}")


if __name__ == "__main__":
    main()
