#!/usr/bin/env bash
set -euo pipefail

BASE_DIR="/home/ubuntu/crypto_bot/ops_system"
APP_DIR="${BASE_DIR}/app"
REPORTS_DIR="${BASE_DIR}/reports"
LOG_FILE="${REPORTS_DIR}/approved_config_watcher.log"
POLL_SECONDS="${POLL_SECONDS:-30}"

mkdir -p "${REPORTS_DIR}"

cd /home/ubuntu/crypto_bot
python3 "${APP_DIR}/approved_config_watcher.py" --poll-seconds "${POLL_SECONDS}" >> "${LOG_FILE}" 2>&1
