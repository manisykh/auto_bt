#!/usr/bin/env bash
set -euo pipefail

BASE_DIR="/home/ubuntu/crypto_bot/ops_system"
APP_DIR="${BASE_DIR}/app"
REPORTS_DIR="${BASE_DIR}/reports"
LOG_FILE="${REPORTS_DIR}/legacy_artifact_manifest.log"

mkdir -p "${REPORTS_DIR}"

cd /home/ubuntu/crypto_bot
python3 "${APP_DIR}/write_legacy_artifact_manifest.py" >> "${LOG_FILE}" 2>&1
