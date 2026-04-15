from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime
from pathlib import Path

try:
    from candidate_universe import TARGET_TIMEFRAMES, canonical_master_path, master_metadata, universe_dir
    from ops_paths import LEGACY_DIR, REPORTS_DIR
except ModuleNotFoundError:
    from .candidate_universe import TARGET_TIMEFRAMES, canonical_master_path, master_metadata, universe_dir
    from .ops_paths import LEGACY_DIR, REPORTS_DIR


def now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Archive partial candidate universe artifacts without deleting them.")
    parser.add_argument("--timeframes", default="", help="comma-separated subset")
    return parser.parse_args(argv)


def selected_timeframes(raw: str) -> list[str]:
    requested = [item.strip() for item in str(raw).split(",") if item.strip()]
    if requested:
        return [tf for tf in TARGET_TIMEFRAMES if tf in requested]
    return list(TARGET_TIMEFRAMES)


def has_usable_canonical(timeframe: str) -> bool:
    path = canonical_master_path(timeframe)
    if not path.exists():
        return False
    return bool(master_metadata(path, timeframe).get("usable"))


def archive_timeframe(timeframe: str) -> dict:
    src_dir = universe_dir(timeframe)
    archived = []
    status = "skipped"
    reason = "missing_dir"
    target_dir = ""

    if not src_dir.exists():
        return {"timeframe": timeframe, "status": status, "reason": reason, "archived_files": archived, "archive_dir": target_dir}
    if has_usable_canonical(timeframe):
        return {
            "timeframe": timeframe,
            "status": "skipped",
            "reason": "usable_canonical_exists",
            "archived_files": archived,
            "archive_dir": target_dir,
        }

    files = [path for path in src_dir.iterdir() if path.is_file()]
    if not files:
        return {
            "timeframe": timeframe,
            "status": "skipped",
            "reason": "no_files",
            "archived_files": archived,
            "archive_dir": target_dir,
        }

    target = LEGACY_DIR / "candidate_universes" / timeframe / now_stamp()
    target.mkdir(parents=True, exist_ok=True)
    for path in files:
        dst = target / path.name
        shutil.move(str(path), str(dst))
        archived.append(str(dst))

    status = "archived"
    reason = "partial_or_invalid_universe"
    target_dir = str(target)
    return {
        "timeframe": timeframe,
        "status": status,
        "reason": reason,
        "archived_files": archived,
        "archive_dir": target_dir,
    }


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    entries = [archive_timeframe(tf) for tf in selected_timeframes(args.timeframes)]
    payload = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "generated",
        "entries": entries,
    }
    out_file = REPORTS_DIR / "candidate_universe_archive_manifest.json"
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[CANDIDATE_UNIVERSE_ARCHIVE] wrote {out_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
