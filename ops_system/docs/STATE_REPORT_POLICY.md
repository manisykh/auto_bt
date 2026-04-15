# State / Report Policy

목적: `ops_system`의 `state/`와 `reports/` 파일을 Git baseline에 어떻게 포함하거나 제외할지 고정한다.

## 1. 원칙

- Git baseline의 중심은 코드와 계약 문서다
- 운영 중 실시간으로 변하는 상태 파일은 기본적으로 baseline 포함 대상이 아니다
- 예외적으로 구조 예시나 빈 템플릿이 필요한 파일만 별도 결정해 포함한다

## 2. 기본 제외 대상

### A 로컬 상태

다음 파일은 실운영 흔적이므로 baseline에서 기본 제외한다.

- `state/heartbeat.json`
- `state/trade_history.json`
- `state/active_trades.json`
- `state/balance_history.json`
- `state/bot_stats.json`
- `state/live_metrics_snapshot.json`
- `state/deployment_history.json`

### A/B 공용이지만 운영 흔적이 강한 파일

- `shared/approved_bot_config.json`
- `shared/candidate_rankings.json`

원칙:

- 예시 템플릿이 필요하면 별도 `.example.json` 또는 빈 구조 파일로 분리한다
- 운영 중 생성된 실제 내용은 baseline에서 제외한다

현재 권장 shared 템플릿:

- `shared/approved_bot_config.example.json`
- `shared/candidate_rankings.example.json`

### B 실행 결과 리포트

- `reports/daily_research_pipeline_summary.json`
- `reports/daily_research_pipeline_summary.md`
- `reports/oos_revalidation_daily_candidates.json`
- `reports/oos_revalidation_daily_candidates.md`
- `reports/oos_revalidation_daily_candidates_summary.md`
- `reports/candidate_universe_refresh_<tf>.json`
- `reports/candidate_universe_refresh_<tf>.log`
- `reports/candidate_universe_refresh_all.json`
- `reports/candidate_universe_refresh_all.log`
- `reports/b_runtime_status.json`
- `reports/b_schedule_status.json`
- `reports/research_scheduler_state.json`
- `reports/research_scheduler.log`

기본 정책:

- 최근 실행 결과는 baseline에서 제외
- 필요 시 문서 캡처용 샘플은 별도 예시 파일로 분리

## 3. 조건부 포함 대상

다음은 “빈 초기 구조” 또는 “템플릿화된 예시”로 포함 가능하다.

- `state/bot_config.json`
  - 단, 민감정보/실계정 설정 제거 필요
- `config/instance_role.example.json`
- `config/instance_role.research.example.json`
- `config/research_schedule.json`
- `config/approval_policy.json`
- `config/live_risk_policy.json`

## 4. legacy / archive 정책

- stale legacy artifact는 `docs/LEGACY_ARTIFACT_POLICY.md`를 따른다
- legacy 산출물 자체는 baseline에 포함하지 않는 쪽이 기본
- 필요 시 manifest만 남긴다

## 5. 권장 저장소 방식

권장:

- 코드/문서/설정만 Git 관리
- 실운영 state/report/log는 `.gitignore`로 제외
- 필요 시 `examples/` 또는 `.example.json` 형태로만 구조 샘플 제공

## 6. 최종 판정

Git baseline 직전에는 아래를 확인한다.

1. 실운영 흔적 파일이 포함되지 않았는지
2. 공유 파일이 실제 운영 결과가 아닌 템플릿 또는 제외 정책으로 정리됐는지
3. 문서가 현재 포함/제외 정책을 설명할 수 있는지
