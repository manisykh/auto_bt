from __future__ import annotations

import json
from datetime import datetime

try:
    from legacy_artifacts import manifest_entries
    from ops_paths import REPORTS_DIR
except ModuleNotFoundError:
    from .legacy_artifacts import manifest_entries
    from .ops_paths import REPORTS_DIR


OUT_FILE = REPORTS_DIR / "legacy_artifact_manifest.json"


def main() -> None:
    payload = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "generated",
        "entries": manifest_entries(),
    }
    OUT_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[LEGACY_MANIFEST] wrote {OUT_FILE}")


if __name__ == "__main__":
    main()
