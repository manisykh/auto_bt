#!/usr/bin/env bash
set -euo pipefail

BASE_DIR="/home/ubuntu/crypto_bot/ops_system"
APP_DIR="${BASE_DIR}/app"
REPORTS_DIR="${BASE_DIR}/reports"
LOG_FILE="${REPORTS_DIR}/research_scheduler.log"
POLL_SECONDS="${POLL_SECONDS:-60}"

mkdir -p "${REPORTS_DIR}"

cd /home/ubuntu/crypto_bot
python3 "${APP_DIR}/research_scheduler.py" --poll-seconds "${POLL_SECONDS}" >> "${LOG_FILE}" 2>&1
