#!/usr/bin/env bash
set -euo pipefail

BASE_DIR="/home/ubuntu/crypto_bot/ops_system"
APP_DIR="${BASE_DIR}/app"
REPORTS_DIR="${BASE_DIR}/reports"
LOG_FILE="${REPORTS_DIR}/daily_research_pipeline.log"

mkdir -p "${REPORTS_DIR}"

cd /home/ubuntu/crypto_bot
python3 "${APP_DIR}/run_daily_research_pipeline.py" >> "${LOG_FILE}" 2>&1
