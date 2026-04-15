from __future__ import annotations

from pathlib import Path


APP_DIR = Path(__file__).resolve().parent
BASE_DIR = APP_DIR.parent
ROOT_DIR = BASE_DIR.parent
STATE_DIR = BASE_DIR / "state"
SHARED_DIR = BASE_DIR / "shared"
REPORTS_DIR = BASE_DIR / "reports"
DOCS_DIR = BASE_DIR / "docs"
CONFIG_DIR = BASE_DIR / "config"
SCRIPTS_DIR = BASE_DIR / "scripts"
LEGACY_DIR = BASE_DIR / "legacy"


def state_path(name: str) -> str:
    return str(STATE_DIR / name)


def shared_path(name: str) -> str:
    return str(SHARED_DIR / name)


def report_path(name: str) -> str:
    return str(REPORTS_DIR / name)


def root_path(*parts: str) -> str:
    return str(ROOT_DIR.joinpath(*parts))
