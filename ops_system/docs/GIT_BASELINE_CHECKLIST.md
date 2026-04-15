# Git Baseline Checklist

목적: `ops_system`을 Git repository 기준선으로 올리기 전에, 시스템 구축 완료 상태를 점검한다.

## 1. 기준 문서 최신화

- `PROJECT_REFERENCE.md`가 최신 진행 상태를 반영하는지
- `docs/AB_FILE_CONTRACT.md`가 현재 파일 계약과 일치하는지
- `docs/A_SETUP_CHECKLIST.md`
- `docs/B_SETUP_CHECKLIST.md`
- `docs/DEPLOYMENT_PLAYBOOK.md`
- `docs/system_layout.md`

## 2. 공식 타임프레임 집합 일치

공식 공통 TF는 아래 7개다.

- `3m`
- `5m`
- `15m`
- `30m`
- `1h`
- `4h`
- `1d`

확인 대상:

- `app/research_schedule.py`
- `config/research_schedule.json`
- `app/candidate_universe.py`
- `app/run_weekly_research_validation.py`
- `app/run_monthly_research_validation.py`
- `dashboard.py` 스케줄 설정 기본값

## 3. Generic 파일 계약 확인

일간 OOS:

- `app/oos_revalidate_daily_candidates.py`
- `reports/oos_revalidation_daily_candidates.json`
- `reports/oos_revalidation_daily_candidates.md`
- `reports/oos_revalidation_daily_candidates_summary.md`

후보군:

- `app/run_daily_strategy_search.py`
- `app/run_full_candidate_universe_refresh.py`
- `state/candidate_universes/<tf>/candidate_universe_master.json`
- `state/candidate_universes/<tf>/candidate_universe_<tf>.json`
- `reports/candidate_universe_refresh_<tf>.json`
- `reports/candidate_universe_refresh_<tf>.log`
- `reports/candidate_universe_refresh_all.json`
- `reports/candidate_universe_refresh_all.log`

원칙:

- 레거시 `3m` 이름 파일은 내부 호환용으로 남을 수 있다.
- 하지만 `ops_system`의 공식 계약은 generic 이름 기준이어야 한다.

## 4. A/B 파일 계약 확인

공유 파일:

- `shared/approved_bot_config.json`
- `shared/candidate_rankings.json`

A 로컬 상태:

- `state/bot_config.json`
- `state/deployment_history.json`
- `state/heartbeat.json`
- `state/trade_history.json`
- `state/active_trades.json`
- `state/bot_stats.json`
- `state/balance_history.json`
- `state/live_metrics_snapshot.json`

B 리포트:

- `reports/daily_research_pipeline_summary.json`
- `reports/weekly_research_validation_summary.json`
- `reports/monthly_research_validation_summary.json`

## 5. Alias 진입점 확인

- `app/oos_revalidate_daily_candidates.py`
- `app/run_daily_strategy_search.py`

목적:

- 시스템 외부에서 3m 전용 명칭을 직접 참조하지 않도록 하기 위함

## 6. 스케줄/대시보드 연결 확인

- 대시보드에서 `daily / weekly / monthly` 스케줄 저장 가능
- 저장 결과가 `config/research_schedule.json`에 반영되는지
- monthly에서 `candidate_universe_refresh`를 제어할 수 있는지
- Ops Overview에서 B schedule/runtime, regime info, timeframe integrity가 보이는지

## 7. 민감정보/환경 점검

- API 키/웹훅이 repo에 하드코딩되지 않았는지
- `.env` 또는 서버 로컬 설정 파일이 실수로 추적 대상이 아닌지
- 실제 운영 상태 JSON을 그대로 Git에 올릴지 정책을 결정했는지

## 8. 저장소 기준선 판정

아래가 모두 만족되면 Git 기준선 저장 준비가 된 것으로 본다.

- 문서 계약이 최신 상태다
- 공식 TF 집합이 코드/설정/UI에서 일치한다
- generic 이름 계약이 시스템 경계에서 사용된다
- A/B 공유 파일과 로컬 상태 파일이 분리돼 있다
- 구축 완료 우선순위 기준으로 남은 작업이 명확히 적혀 있다
- `docs/REPO_BASELINE_MANIFEST.md` 기준으로 기준선 패키지 범위를 설명할 수 있다
- `docs/LEGACY_ARTIFACT_POLICY.md` 기준으로 stale legacy artifact 처리 방침을 설명할 수 있다
- `docs/STATE_REPORT_POLICY.md` 기준으로 state/report 포함-제외 방침을 설명할 수 있다
