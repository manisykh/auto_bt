# Deployment Playbook

## 목적

A/B 2인스턴스 기반 운영에서 전략 검증, 승인, 적용, 롤백 흐름을 표준화한다.

## 일간 흐름

### 01:00 KST - B 실행

1. `run_daily_research_pipeline.sh`
2. `oos_revalidate_daily_candidates.py`
3. `generate_approved_config.py`
4. 결과:
   - `candidate_rankings.json`
   - `approved_bot_config.json`
   - `daily_research_pipeline_summary.json`

기본 공식 평가 TF 집합:

- `3m`
- `5m`
- `15m`
- `30m`
- `1h`
- `4h`
- `1d`

### 새벽 이후 - A 감시

1. `run_approved_config_watcher.sh`
2. `approved_config_watcher.py`
3. `status=approved` 이고 신규 토큰이면 `bot_config.json` 반영
4. `deployment_history.json` 누적

### 상시 - A 리스크 감시

1. `run_live_risk_monitor.sh`
2. `live_risk_monitor.py`
3. 연속 손실/일손실/적용 후 손실 기준 점검
4. 필요 시 이전 설정으로 롤백

## 장애 대응

### B 배치 실패

- 영향: 새 승인 전략이 생성되지 않음
- 대응:
  - A는 기존 전략 유지
  - B 로그와 `daily_research_pipeline_summary.json` 확인

### A 감시기 실패

- 영향: 승인 전략이 있어도 자동 적용되지 않을 수 있음
- 대응:
  - `approved_config_watcher_status.json` 확인
  - 감시기 수동 재실행

### A 리스크 감시 위반

- 영향: 자동 롤백 또는 경고 발생
- 대응:
  - `live_risk_monitor_status.json` 확인
  - `deployment_history.json` 확인
  - 롤백 전략이 적절한지 검토

## 수동 개입 포인트

- 승인 정책 조정:
  - `config/approval_policy.json`
- 리스크 기준 조정:
  - `config/live_risk_policy.json`
- 전략 강제 적용/보류:
  - `shared/approved_bot_config.json`

## git 반영 전 최종 점검

- `PROJECT_REFERENCE.md` 최신 상태 반영
- A/B 체크리스트 최신 상태 반영
- 경로 독립화가 끝난 파일과 남은 파일 구분 명시
- `.env` 관련 민감정보가 repo에 포함되지 않았는지 확인
