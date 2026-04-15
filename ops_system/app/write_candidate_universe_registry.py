from __future__ import annotations

import json
from datetime import datetime

try:
    from candidate_universe import (
        TARGET_TIMEFRAMES,
        canonical_master_path,
        legacy_raw_master_path,
        master_metadata,
        raw_master_path,
        resolve_master_path,
    )
    from ops_paths import REPORTS_DIR
except ModuleNotFoundError:
    from .candidate_universe import (
        TARGET_TIMEFRAMES,
        canonical_master_path,
        legacy_raw_master_path,
        master_metadata,
        raw_master_path,
        resolve_master_path,
    )
    from .ops_paths import REPORTS_DIR


OUT_FILE = REPORTS_DIR / "candidate_universe_registry.json"


def main() -> None:
    entries = []
    for timeframe in TARGET_TIMEFRAMES:
        candidates = [
            ("canonical", canonical_master_path(timeframe)),
            ("raw", raw_master_path(timeframe)),
            ("legacy_raw", legacy_raw_master_path(timeframe)),
        ]
        sources = []
        for label, path in candidates:
            if path.exists():
                meta = master_metadata(path, timeframe)
                meta["source_kind"] = label
                sources.append(meta)
        resolved = resolve_master_path(timeframe)
        entries.append(
            {
                "timeframe": timeframe,
                "resolved_master": str(resolved) if resolved else "",
                "status": "ready" if resolved else "missing_or_invalid",
                "sources": sources,
            }
        )

    payload = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "generated",
        "entries": entries,
    }
    OUT_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[CANDIDATE_UNIVERSE_REGISTRY] wrote {OUT_FILE}")


if __name__ == "__main__":
    main()
