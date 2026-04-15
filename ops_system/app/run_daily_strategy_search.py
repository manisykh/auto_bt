from __future__ import annotations

import shutil
import sys
from pathlib import Path

from run_daily_trading_3m_search import main as legacy_main


def _extract_out_dir(argv: list[str]) -> Path | None:
    for idx, token in enumerate(argv):
        if token == "--out-dir" and idx + 1 < len(argv):
            return Path(argv[idx + 1])
    return None


def main() -> int:
    out_dir = _extract_out_dir(sys.argv[1:])
    rc = legacy_main()
    if out_dir:
        legacy_master = out_dir / "uncovered_strategy_validation_daily_3m_master.json"
        generic_master = out_dir / "candidate_universe_master.json"
        if legacy_master.exists():
            shutil.copy2(legacy_master, generic_master)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
