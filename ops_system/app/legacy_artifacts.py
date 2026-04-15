from __future__ import annotations

from pathlib import Path

try:
    from ops_paths import LEGACY_DIR, REPORTS_DIR
except ModuleNotFoundError:
    from .ops_paths import LEGACY_DIR, REPORTS_DIR


LEGACY_REPORT_FILES = (
    REPORTS_DIR / "oos_revalidation_daily_3m_candidates.json",
    REPORTS_DIR / "oos_revalidation_daily_3m_candidates.md",
    REPORTS_DIR / "oos_revalidation_daily_3m_candidates_summary.md",
)

LEGACY_NOTE = (
    "These files are legacy artifacts kept only for backward compatibility or historical traceability. "
    "They are outside the current generic ops-system file contract."
)


def manifest_entries() -> list[dict]:
    entries = []
    for path in LEGACY_REPORT_FILES:
        entries.append(
            {
                "path": str(path),
                "exists": path.exists(),
                "category": "legacy_report",
                "archive_target": str(LEGACY_DIR / "reports" / path.name),
                "note": LEGACY_NOTE,
            }
        )
    return entries
