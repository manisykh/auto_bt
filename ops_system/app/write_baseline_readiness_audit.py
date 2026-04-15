from __future__ import annotations

import json
import py_compile
from datetime import datetime
from pathlib import Path

try:
    from candidate_universe import TARGET_TIMEFRAMES
    from ops_paths import APP_DIR, BASE_DIR, CONFIG_DIR, DOCS_DIR, REPORTS_DIR, SCRIPTS_DIR, SHARED_DIR
except ModuleNotFoundError:
    from .candidate_universe import TARGET_TIMEFRAMES
    from .ops_paths import APP_DIR, BASE_DIR, CONFIG_DIR, DOCS_DIR, REPORTS_DIR, SCRIPTS_DIR, SHARED_DIR


OUT_FILE = REPORTS_DIR / "baseline_readiness_audit.json"

REQUIRED_DOCS = (
    DOCS_DIR / "AB_FILE_CONTRACT.md",
    DOCS_DIR / "A_SETUP_CHECKLIST.md",
    DOCS_DIR / "B_SETUP_CHECKLIST.md",
    DOCS_DIR / "DEPLOYMENT_PLAYBOOK.md",
    DOCS_DIR / "GIT_BASELINE_CHECKLIST.md",
    DOCS_DIR / "GITIGNORE_RECOMMENDATION.md",
    DOCS_DIR / "LEGACY_ARTIFACT_POLICY.md",
    DOCS_DIR / "REPO_BASELINE_MANIFEST.md",
    DOCS_DIR / "STATE_REPORT_POLICY.md",
    DOCS_DIR / "system_layout.md",
    BASE_DIR / "PROJECT_REFERENCE.md",
    BASE_DIR / "README.md",
)

REQUIRED_SCRIPTS = (
    SCRIPTS_DIR / "run_daily_research_pipeline.sh",
    SCRIPTS_DIR / "run_research_scheduler.sh",
    SCRIPTS_DIR / "run_candidate_universe_refresh.sh",
    SCRIPTS_DIR / "run_approved_config_watcher.sh",
    SCRIPTS_DIR / "run_live_risk_monitor.sh",
    SCRIPTS_DIR / "archive_partial_candidate_universe.sh",
    SCRIPTS_DIR / "write_ab_contract_audit.sh",
    SCRIPTS_DIR / "write_candidate_universe_registry.sh",
    SCRIPTS_DIR / "write_legacy_artifact_manifest.sh",
)

REQUIRED_CONFIGS = (
    CONFIG_DIR / "approval_policy.json",
    CONFIG_DIR / "instance_role.example.json",
    CONFIG_DIR / "instance_role.research.example.json",
    CONFIG_DIR / "live_risk_policy.json",
    CONFIG_DIR / "research_schedule.json",
)

REQUIRED_SHARED_TEMPLATES = (
    SHARED_DIR / "approved_bot_config.example.json",
    SHARED_DIR / "candidate_rankings.example.json",
)


def load_json(path: Path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default
    return default


def exists_map(paths):
    return [{"path": str(path), "exists": path.exists()} for path in paths]


def compile_apps() -> dict:
    failures = []
    checked = 0
    for path in sorted(APP_DIR.glob("*.py")):
        checked += 1
        try:
            py_compile.compile(str(path), doraise=True)
        except Exception as exc:
            failures.append({"path": str(path), "error": str(exc)})
    return {"checked": checked, "ok": not failures, "failures": failures}


def timeframe_readiness() -> dict:
    registry = load_json(REPORTS_DIR / "candidate_universe_registry.json", {})
    entries = registry.get("entries", [])
    ready = [item.get("timeframe") for item in entries if item.get("status") == "ready"]
    pending = [item.get("timeframe") for item in entries if item.get("status") != "ready"]
    return {
        "official_timeframes": list(TARGET_TIMEFRAMES),
        "ready": ready,
        "pending": pending,
        "all_ready": len(pending) == 0 and len(ready) == len(TARGET_TIMEFRAMES),
    }


def main() -> None:
    compile_result = compile_apps()
    tf_status = timeframe_readiness()

    payload = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "ok" if compile_result["ok"] else "error",
        "docs": exists_map(REQUIRED_DOCS),
        "scripts": exists_map(REQUIRED_SCRIPTS),
        "configs": exists_map(REQUIRED_CONFIGS),
        "shared_templates": exists_map(REQUIRED_SHARED_TEMPLATES),
        "app_compile": compile_result,
        "candidate_universe": tf_status,
    }
    OUT_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[BASELINE_READINESS_AUDIT] wrote {OUT_FILE}")


if __name__ == "__main__":
    main()
