# A/B File Contract

목적: `ops_system`에서 A(live)와 B(research)가 어떤 파일을 공유하고, 어떤 파일은 각자 로컬 상태로 유지해야 하는지 고정한다.

## 1. 역할 구분

- `A (live)`: 승인된 설정 적용, 실거래 실행, 리스크 감시, 실행 상태 기록
- `B (research)`: 후보군 생성, 일간/주간/월간 검증, 승인 후보 생성, 연구 리포트 기록

## 2. 공식 타임프레임 집합

시스템 전체의 공식 공통 TF는 아래 7개다.

- `3m`
- `5m`
- `15m`
- `30m`
- `1h`
- `4h`
- `1d`

`ops_system`의 운영 기준 TF와 코드 지원 TF를 분리하지 않는다.

## 3. 공유 파일

위치: `ops_system/shared`

- `approved_bot_config.json`
  - 작성자: B
  - 소비자: A
  - 의미: 승인된 다음 적용 후보
- `candidate_rankings.json`
  - 작성자: B
  - 소비자: A, Dashboard
  - 의미: 현재 평가 기준 후보 순위

## 4. A 전용 상태 파일

위치: `ops_system/state`

- `bot_config.json`
- `deployment_history.json`
- `heartbeat.json`
- `trade_history.json`
- `active_trades.json`
- `bot_stats.json`
- `balance_history.json`
- `live_metrics_snapshot.json`

원칙:

- A의 `state`는 B와 직접 공유하지 않는다.
- A의 상태는 A 인스턴스 로컬 사실(source of truth)이다.

## 5. B 전용 상태/산출물

위치:

- `ops_system/reports`
- `ops_system/state/candidate_universes`

주요 파일:

- `oos_revalidation_daily_candidates.json`
- `daily_research_pipeline_summary.json`
- `weekly_research_validation_summary.json`
- `monthly_research_validation_summary.json`
- `candidate_universe_refresh_<tf>.json`
- `candidate_universe_refresh_<tf>.log`
- `candidate_universe_refresh_all.json`
- `candidate_universe_refresh_all.log`
- `candidate_universe_registry.json`
- `candidate_universes/<tf>/candidate_universe_master.json`
- `candidate_universes/<tf>/candidate_universe_<tf>.json`

원칙:

- B 리포트는 B의 판단 근거다.
- A는 B 리포트를 직접 실행 상태로 간주하지 않는다.
- A가 실제로 따르는 파일은 `approved_bot_config.json`이다.

## 6. 적용 체인

1. B가 후보군/검증을 수행한다.
2. B가 `candidate_rankings.json`을 쓴다.
3. B가 승인 조건을 만족하면 `approved_bot_config.json`을 쓴다.
4. A가 `approved_config_watcher.py`로 `approved_bot_config.json`을 감시한다.
5. A가 새 승인 토큰을 감지하면 `bot_config.json`에 반영한다.
6. A가 `deployment_history.json`에 적용 이력을 남긴다.
7. A가 `heartbeat.json`, `trade_history.json` 등 실거래 상태를 갱신한다.

## 7. 타임프레임 계약

다음 파일에는 `timeframe`이 명시적으로 이어져야 한다.

- `shared/approved_bot_config.json`
- `shared/candidate_rankings.json`
- `state/bot_config.json`
- `state/deployment_history.json`
- `state/heartbeat.json`
- `state/trade_history.json`

Dashboard는 위 체인을 읽어 `Timeframe Integrity`를 판정한다.

계약 점검 산출물:

- `reports/ab_contract_audit.json`

## 8. Git 기준선 전 확인 항목

- 공유 파일과 로컬 상태 파일이 혼동되지 않았는지
- `approved_bot_config.json`과 `candidate_rankings.json`이 shared 경로를 기준으로 쓰이는지
- A 상태 파일이 shared로 잘못 흘러가지 않는지
- B 리포트 파일명이 generic 계약(`oos_revalidation_daily_candidates.json`, `candidate_universe_master.json`)을 따르는지
