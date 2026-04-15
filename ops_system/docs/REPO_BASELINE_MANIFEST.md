# Repo Baseline Manifest

목적: `ops_system`을 Git repository 기준선으로 올릴 때, 어떤 파일과 문서 묶음을 “시스템 구축 완료 기준 패키지”로 볼지 고정한다.

## 1. 기준 문서 묶음

반드시 포함:

- `PROJECT_REFERENCE.md`
- `docs/GIT_BASELINE_STATUS.md`
- `docs/AB_FILE_CONTRACT.md`
- `docs/GIT_BASELINE_CHECKLIST.md`
- `docs/A_SETUP_CHECKLIST.md`
- `docs/B_SETUP_CHECKLIST.md`
- `docs/DEPLOYMENT_PLAYBOOK.md`
- `docs/system_layout.md`
- `README.md`

## 2. 핵심 앱 진입점

반드시 포함:

- `app/trading_bot.py`
- `app/dashboard.py`
- `app/approved_config_watcher.py`
- `app/live_risk_monitor.py`
- `app/run_daily_research_pipeline.py`
- `app/run_weekly_research_validation.py`
- `app/run_monthly_research_validation.py`
- `app/oos_revalidate_daily_candidates.py`
- `app/generate_approved_config.py`
- `app/research_scheduler.py`
- `app/research_monitor.py`
- `app/candidate_universe.py`
- `app/run_candidate_universe_search.py`
- `app/run_full_candidate_universe_refresh.py`
- `app/monitor_candidate_universe_completion.py`
- `app/run_daily_strategy_search.py`

## 3. 설정 계약

반드시 포함:

- `config/instance_role.example.json`
- `config/instance_role.research.example.json`
- `config/research_schedule.json`
- `config/approval_policy.json`
- `config/live_risk_policy.json`

주의:

- 실제 `config/instance_role.json`은 환경 의존 상태이므로 Git 포함 여부를 정책으로 결정해야 한다.

## 4. 스크립트 진입점

반드시 포함:

- `scripts/run_daily_research_pipeline.sh`
- `scripts/run_research_scheduler.sh`
- `scripts/run_candidate_universe_refresh.sh`
- `scripts/run_candidate_universe_completion_monitor.sh`
- `scripts/run_approved_config_watcher.sh`
- `scripts/run_live_risk_monitor.sh`
- `scripts/research_crontab.example`
- `scripts/live_crontab.example`
- `scripts/live_risk_crontab.example`

## 5. 공유 파일 계약

기준선에 파일 구조는 포함하되, 실제 운영 내용은 비우거나 예시화 여부를 결정해야 한다.

대상:

- `shared/approved_bot_config.json`
- `shared/candidate_rankings.json`

권장 템플릿:

- `shared/approved_bot_config.example.json`
- `shared/candidate_rankings.example.json`

## 6. 상태/리포트 정책

다음은 “구조 예시”로 둘지, 실제 최근 상태를 함께 커밋할지 정책을 먼저 정해야 한다.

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
- `reports/oos_revalidation_daily_candidates.json`
- `reports/candidate_universe_refresh_<tf>.json`
- `reports/candidate_universe_refresh_<tf>.log`
- `reports/candidate_universe_refresh_all.json`
- `reports/candidate_universe_refresh_all.log`

원칙:

- 민감정보나 운영 흔적을 그대로 올릴지 여부는 별도 결정
- Git 기준선의 핵심은 “구조와 계약”이지, 특정 시점의 운영 결과가 아니다

## 7. 최종 판정 기준

다음이 만족되면 baseline capture 준비 완료로 본다.

1. 공식 TF 집합이 문서/설정/코드에서 일치한다
2. generic 파일 이름 계약이 시스템 경계에서 사용된다
3. A/B 파일 계약 문서가 최신이다
4. bulk candidate universe refresh 경로가 존재한다
5. Git baseline checklist의 각 항목을 설명할 수 있다
6. `docs/GIT_BASELINE_STATUS.md` 기준으로 현재 baseline readiness를 요약할 수 있다
