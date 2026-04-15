# Ops System Project Reference

이 문서는 `ops_system` 구축 작업을 다음 대화에서도 바로 이어가기 위한 기준 문서다.

## 1. 최종 목적

현재 단일 인스턴스 기반의 라이브 매매 시스템을, 아래 구조로 확장하는 것이 목적이다.

- 인스턴스 A: 라이브 실행 전용
  - 실제 주문 실행
  - 실시간 모니터링
  - 승인된 전략 설정 적용
  - 리스크 킬스위치
  - 디스코드 알림
- 인스턴스 B: 연구/검증 전용
  - 백테스트
  - OOS 재검증
  - 후보 전략 순위 산출
  - 승인 전략 설정 생성
  - 리포트 생성

핵심 원칙:

- `B가 결정하고 A가 실행`
- 실전에서 쓰는 비교 단위는 `전략 + 레짐 파라미터 + 핵심 운영 파라미터` 전체 세트
- 실전 전략은 감으로 바꾸지 않고, `IS 선정 -> OOS 검증 -> 승인 -> 적용 -> 감시 -> 강등` 루프로 운영

## 2. 현재 라이브 상태 기준

작업 당시 이 인스턴스는 A로 보는 것이 적절하다고 정리했다.

이유:

- 이미 `trading_bot`와 `dashboard`가 이 인스턴스에서 운영 중
- 라이브 상태 파일과 대시보드 이력이 여기 축적됨
- 이 인스턴스를 실행 서버(A)로 유지하고, 다른 동일 인스턴스를 연구/검증 서버(B)로 쓰는 것이 자연스러움

## 3. 전략 검증 관련 현재 판단

### 3-1. 2026-04-11 18:53 KST 완료 `3m daily search`

해당 러닝에서 실전 후보로 압축한 내용:

1. `변동성 기반/저변동성 필터 + ADX + 평균 회귀/켈트너 채널 반등`
2. `변동성 기반/저변동성 필터 + ADX + 평균 회귀/볼린저 밴드 반등`
3. `추세 추종/EMA 크로스오버 + 평균 회귀/켈트너 채널 반등`

### 3-2. 최근 OOS 재검증 결과

`4월 11일 이후`, `최근 7일`, `최근 14일` 기준 OOS 비교를 별도 수행했다.

결론:

- 최근 OOS에서는 `EMA 크로스오버 + 켈트너`가 가장 양호
- 기존 라이브였던 `슈퍼트렌드 + 켈트너`보다 최근 OOS 성과가 나았음
- 다만 모든 후보에서 최근 `Box trades = 0`
- 즉 최근 장세에서는 통합 전략이 사실상 추세 레그만 작동하는 구조적 문제가 여전히 존재

관련 산출물:

- `to_discord/oos_revalidation_daily_3m_candidates.md`
- `to_discord/oos_revalidation_daily_3m_candidates.json`
- `to_discord/oos_revalidation_daily_3m_candidates_summary.md`

## 4. 라이브 전략 적용 관련 현재 상태

작업 중 현재 라이브 전략은 아래로 교체되었다.

- `Integrated (T:EMA 크로스오버 + B:켈트너 채널 반등)`

핵심 반영값:

- `regime_rule=or_any_1`
- `indicator_period=30`
- `adx_threshold=40`
- `di_gap_threshold=0`
- `dx_threshold=70`
- `tr_multiplier=3.5`
- `trend_tp=0.012`
- `trend_sl=0.01`
- `box_min_tp_dist=0.006`
- `box_sl_buffer=0.05`
- `ema_short=8`
- `ema_long=34`
- `kc_multiplier=2.2`
- `use_candle_filter=True`
- `risk_percent=0.3`
- `leverage=12`

적용 확인 기준:

- `bot_config.json`
- `heartbeat.json`

중요:

- 이번 전략 교체는 터미널에서 직접 반영했기 때문에, 대시보드 경로에서 발송되는 “전략 변경 디스코드 알림”은 발송되지 않았다.
- 이유는 전략 변경 웹훅이 `dashboard.py`의 적용 버튼 경로에서만 나가고, `trading_bot.py`에는 전략 변경 알림 로직이 별도로 없기 때문.

## 5. 파라미터 전달/정규화 관련 완료 사항

이전에는 백테스트 결과 전체 파라미터가 저장되지만 실제 전략이 그중 일부만 쓰는 구조여서 혼선이 있었다.

이를 해결하기 위해 완료된 작업:

- 전략별 `effective param` 화이트리스트 추가
- `normalize_strategy_config()` 도입
- 백테스트/실거래/설정 저장이 같은 유효 파라미터 집합을 사용하도록 통일
- `bot_config.json`, `heartbeat.json`, 거래 로그에 유효 키/무시 키 기록
- 매매봇 재시작 후 새 형식 정상 반영 확인

의미:

- 이제 “전달 누락”보다는 “전략 구조 자체 문제”를 더 직접적으로 볼 수 있게 됨
- 사용하지 않는 파라미터는 `ignored_param_keys`로 노출됨

## 6. 대시보드 관련 완료 사항

완료된 기능:

- 자산 현황 기간 선택 기능 추가
  - `24시간`, `7일`, `30일`, `90일`, `전체`
- 전략 변경 시점 마커를 자산 그래프에 표시
- 그래프 옆에 전략 변경 이력 표 추가
- `balance_history` 보존량 확대 (`2000 -> 50000`)

주의:

- 기존에 잘려 나간 과거 자산 이력은 복구되지 않음
- 이후부터 더 긴 기간의 통합 자산 추적 가능

## 7. 새 운영 시스템 디렉터리(`ops_system`) 관련 현재 진행 상태

### 7-1. 이미 생성된 구조

생성 위치:

- `/home/ubuntu/crypto_bot/ops_system`

현재 구조:

- `app/`
- `state/`
- `shared/`
- `config/`
- `docs/`
- `scripts/`
- `reports/`

### 7-2. 이미 복사된 파일

`app/`에 복사된 베이스 코드:

- `trading_bot.py`
- `dashboard.py`
- `strategy_engine.py`
- `optimizer.py`
- `indicators.py`
- `oos_revalidate_daily_3m_candidates.py`
- `revalidate_three_top10.py`
- `run_daily_trading_3m_search.py`

`state/`에 복사된 상태 JSON:

- `bot_config.json`
- `heartbeat.json`
- `bot_stats.json`
- `trade_history.json`
- `balance_history.json`
- `active_trades.json`
- `strategy_analysis.json`
- `strategy_analysis_archive.json`
- `ui_state.json`
- 기타 progress/result JSON

`shared/`에 복사된 공통 파일:

- `strategy_presets.json`
- `requirements.txt`
- `docker-compose.yml`

### 7-3. 이미 추가된 문서/골격 파일

- `ops_system/README.md`
- `ops_system/config/instance_role.example.json`
- `ops_system/docs/system_layout.md`
- `ops_system/docs/A_SETUP_CHECKLIST.md`
- `ops_system/docs/B_SETUP_CHECKLIST.md`
- `ops_system/docs/DEPLOYMENT_PLAYBOOK.md`
- `ops_system/scripts/README.md`
- `ops_system/shared/approved_bot_config.json`
- `ops_system/shared/candidate_rankings.json`
- `ops_system/state/deployment_history.json`
- `ops_system/state/live_metrics_snapshot.json`

### 7-4. 이번 턴에서 추가로 완료된 것

- `ops_system/app/ops_paths.py` 추가
  - `BASE_DIR`, `STATE_DIR`, `SHARED_DIR`, `REPORTS_DIR` 정의
  - 상태/공유/리포트 파일 절대경로 생성 함수 추가
- `ops_system/app/trading_bot.py`
  - 상태 파일 경로를 `ops_system/state` 기준으로 전환
  - `trading_bot.lock`도 `ops_system/state` 기준으로 분리
- `ops_system/app/dashboard.py`
  - 상태 파일 경로를 `ops_system/state` 기준으로 전환
  - `strategy_presets.json`은 `ops_system/shared` 기준으로 전환
  - optimizer 진행/결과 파일 경로를 `ops_system/state` 기준으로 전환
  - optimizer 로그 출력 경로를 `ops_system/reports` 기준으로 전환
  - 결과 파일 탐색 시 `ops_system/state`, `ops_system/reports`를 우선 탐색하도록 수정

### 7-5. 이번 턴에서 추가로 완료된 것

- `ops_system/app/instance_config.py` 추가
  - `instance_role.json`을 읽는 역할 설정 로더 추가
  - 기본값은 `live / A`
  - import 보정까지 반영되어 모듈/스크립트 양쪽 경로에서 로딩 가능
- `ops_system/config/instance_role.json` 추가
  - 현재 이 인스턴스를 A(live)로 두는 실제 설정 파일 생성
- `ops_system/config/instance_role.research.example.json` 추가
  - B(research) 인스턴스용 예시 설정 파일 생성
- `ops_system/app/oos_revalidate_daily_3m_candidates.py`
  - 출력 경로를 `ops_system/reports` 기준으로 전환
  - 현재 라이브 설정 입력을 `ops_system/state/bot_config.json` 기준으로 전환
  - 인스턴스 역할/이름 메타데이터를 결과에 포함하도록 수정
- `ops_system/app/approved_config_watcher.py` 추가
  - 현재 역할이 `live`일 때만 동작
  - `shared/approved_bot_config.json`에서 `status=approved` 설정을 감지
  - 신규 승인 토큰만 `state/bot_config.json`에 적용
  - 적용 이력을 `state/deployment_history.json`에 기록
  - 상태를 `reports/approved_config_watcher_status.json`에 기록
  - `--once` 모드 기본 동작 확인 완료
- `ops_system/app/generate_approved_config.py` 추가
  - OOS 리포트를 읽어 전략별 점수와 승인 가능 여부를 계산
  - `shared/candidate_rankings.json` 생성
  - 승인 조건을 만족하는 후보가 있으면 `shared/approved_bot_config.json`에 기록
  - 현재 상태에서는 `ops_system/state/bot_config.json`의 현재 전략이 이미 `EMA 크로스 + 켈트너`여서 `no_change` 결과 확인
- `ops_system/app/run_daily_research_pipeline.py` 추가
  - B(research) 인스턴스 전용 일간 배치 파이프라인
  - `oos_revalidate_daily_3m_candidates.py` -> `generate_approved_config.py` 순서 실행
  - 실행 요약을 `ops_system/reports/daily_research_pipeline_summary.json`, `.md`로 기록
- `ops_system/config/approval_policy.json` 추가
  - 승인 기준과 점수 계산 기준을 설정 파일로 분리
  - `generate_approved_config.py`가 이 정책을 읽어 점수/승인 판단 수행
- `ops_system/scripts/run_daily_research_pipeline.sh` 추가
  - cron에서 실행할 셸 래퍼
- `ops_system/scripts/research_crontab.example` 추가
  - `매일 01:00 KST` 실행 예시 포함
- `ops_system/scripts/run_approved_config_watcher.sh` 추가
  - A 인스턴스 상시 감시 실행용 셸 래퍼
- `ops_system/scripts/live_crontab.example` 추가
  - `@reboot` 시 A 감시기 실행 예시 포함
- `ops_system/app/discord_notify.py` 추가
  - 역할별 디스코드 웹훅 헬퍼
  - `DISCORD_WEBHOOK_URL_LIVE`, `DISCORD_WEBHOOK_URL_RESEARCH`, 없으면 `DISCORD_WEBHOOK_URL` fallback
- `ops_system/app/run_daily_research_pipeline.py`
  - 배치 종료 후 디스코드로 결과 요약 발송
- `ops_system/app/approved_config_watcher.py`
  - 실제 전략 적용 발생 시 디스코드 발송
  - 감시기 오류 발생 시 디스코드 발송
- `ops_system/app/live_risk_monitor.py` 추가
  - 연속 손실/일손실/적용 후 손실 기준 감시
  - 기준 위반 시 `deployment_history.json`의 이전 설정으로 롤백 시도
- `ops_system/config/live_risk_policy.json` 추가
  - 리스크 감시 임계값 설정
- `ops_system/scripts/run_live_risk_monitor.sh` 추가
  - 리스크 감시 실행 래퍼
- `ops_system/scripts/live_risk_crontab.example` 추가
  - 5분마다 실행 예시

검증 결과:

- `instance_config.load_instance_config()` 정상 동작 확인
- 현재 역할은 `live / A`로 읽힘

## 8.5. 운영 규칙: 진행 상황 기록 원칙

이 문서는 `ops_system` 구축 진행의 단일 기준 문서로 사용한다.

강제 원칙:

- 어떤 구축/수정/검증 과정이 끝나면 반드시 `ops_system/PROJECT_REFERENCE.md`를 먼저 업데이트한다.
- 다음 세션에서 이어갈 때도 이 문서를 먼저 읽고 시작한다.
- 대화 내용만 믿지 말고, 중요한 합의와 판정은 반드시 이 문서에 남긴다.
- 특히 아래 항목은 매번 누적 기록한다.
  - 무엇을 변경했는지
  - 무엇을 검증했는지
  - 결과가 `완료 / 부분완료 / 미완료` 중 무엇인지
  - 다음 우선순위가 무엇인지

의미:

- 대화 세션이 바뀌어도 구축 과정이 문서로 남는다.
- 이후 git 반영 전에도 현재 상태를 이 문서만 보고 복구할 수 있어야 한다.

## 8.6. 2026-04-14 진행 기록

### 추가 구현

- `ops_system/app/research_monitor.py` 추가
  - B 연구 인스턴스의 runtime 상태 파일과 schedule 상태 파일을 만들기 위한 모니터 모듈
- `ops_system/app/run_daily_research_pipeline.py` 수정
  - 실행 시작/heartbeat/종료 시 B runtime 상태를 기록하도록 연결
  - 종료 시 B schedule 상태를 다시 계산하도록 연결
- `ops_system/app/dashboard.py` 수정
  - `Ops Overview`에 B 일정 카드(`Daily / Weekly / Monthly`)와 B runtime 상태를 표시하도록 확장
  - B 일정 현황판 테이블과 runtime snapshot 섹션 추가
- `ops_system/scripts/research_crontab.example` 수정
  - 일간/주간/월간 연구 일정 개념을 문서상 명시
- `ops_system/docs/B_SETUP_CHECKLIST.md` 수정
  - 주간 재최적화, 월간 브라우저/파라미터 리프레시를 권장 일정으로 추가

### 생성/확인된 상태 파일

- `ops_system/reports/b_schedule_status.json` 생성 확인
- `ops_system/reports/b_runtime_status.json`은 아직 실제 B 배치가 완주하지 않아 기준 상태가 충분히 쌓이지 않은 상태

### 실제 검증 시도 결과

- 정적 검증:
  - `approved_config_watcher.py`, `live_risk_monitor.py`, `generate_approved_config.py`, `oos_revalidate_daily_3m_candidates.py`, `run_daily_research_pipeline.py`, `research_monitor.py`, `dashboard.py`
  - `py_compile` 통과
- A 승인 감시기 단발 검증:
  - `python3 ops_system/app/approved_config_watcher.py --once`
  - 결과: `approved config status is no_change`
- A 리스크 모니터 단발 검증:
  - `python3 ops_system/app/live_risk_monitor.py --once`
  - 결과: `status=ok`, `rolled_back=false`
- B 일간 배치 전체 검증:
  - 사용자가 중간에 중단시켜 최종 판정 미확정
  - 따라서 end-to-end 완주 확인은 아직 안 됨

### 현재 판정

- `ops_system 골격 구축`: 완료
- `A 감시/리스크 기본 구성`: 완료
- `B 일정/실시간 상태 모니터링 UI 연결`: 1차 완료
- `ops_system 완전 구축 완료 판정`: 미완료
- `end-to-end 실제 완주 검증`: 미완료

### 2026-04-14 대시보드 항목 점검 결과

사용자가 `Ops Overview`에 필요하다고 요청한 항목 기준으로 코드와 상태 파일을 대조 점검했다.

점검 기준:

- B의 일간 / 주간 / 월간 일정이 보이는가
- 일정별 정상 동작 여부를 현황판에서 볼 수 있는가
- B가 지금 실제로 살아 있는지 확인 가능한가
- 현재 어떤 작업을 마지막으로 수행했는지 보이는가

판정:

- `B Daily / Weekly / Monthly 카드`: 완료
  - `ops_system/app/dashboard.py`에 `B Daily`, `B Weekly`, `B Monthly` metric 추가됨
  - 데이터 소스는 `ops_system/reports/b_schedule_status.json`
- `일정별 현황판 테이블`: 완료
  - 작업명, 주기, 기대 일정, 상태, 최근 성공, 최근 실패, 다음 예정, 실행 시간, 비고 표시
- `B Runtime 카드`: 완료
  - `B Runtime` metric 추가됨
  - 데이터 소스는 `ops_system/reports/b_runtime_status.json`
- `B Runtime Snapshot`: 완료
  - 상태, 현재 작업, 현재 단계, 마지막 heartbeat, PID, 프로세스 생존, heartbeat age, 마지막 성공/실패 표시
- `B가 실제로 돌고 있는지 실시간 확인`: 부분완료
  - 화면 항목과 상태 파일은 존재함
  - 다만 현재는 실제 B 전용 인스턴스가 아니라 A(live)에서 `--allow-live` 검증으로 생성된 상태라, 진짜 B 상시 운영 상태를 본 것은 아님
- `일정별 실제 운영 검증`: 부분완료
  - 일간 배치는 2026-04-14 09:13:18 기준 성공적으로 1회 완주 기록 확인
  - 주간/월간은 기존 progress 파일 시각을 바탕으로 상태 판정만 하고 있으며, 별도 스케줄러/배치 파이프라인은 아직 없음

현재 결론:

- 사용자가 요구한 대시보드 항목의 `UI와 데이터 연결`은 대부분 들어갔다.
- 하지만 `실제 B 인스턴스 운영 기준의 완전 검증`은 아직 아니다.
- 따라서 대시보드 항목 구축 상태는 `구축 완료, 운영 검증 부분완료`로 본다.

### 2026-04-14 레짐 검증 대시보드 확장

사용자 요청에 따라 `Ops Overview`에 레짐 관련 운영 정보도 포함하도록 확장했다.

추가된 내용:

- `레짐 검증 / 파라미터 변화` 섹션 추가
- 현재 라이브 timeframe 기준으로 아래 항목을 표시
  - 현재 라이브 레짐 파라미터
  - 감사 기준 `current_or`
  - 감사 기준 `best`
  - 분류 품질 변화
    - `Balanced Accuracy`
    - `Macro F1`
    - `Trend Recall`
    - `Box Recall`
  - 백테스트 변화
    - `ROI`
    - `Win Rate`
    - `Trade Box Share`
    - `Cand Box Share`

데이터 소스:

- `ops_system/state/multi_tf_regime_audit_result.json`
- `ops_system/state/current_backtest_validation_result.json`
- `ops_system/state/bot_config.json`
- `ops_system/state/heartbeat.json`

의미:

- 이제 대시보드에서 `현재 레짐 판정`만 보는 것이 아니라
- `레짐 파라미터가 바뀌면 분류 품질과 백테스트 성능이 어떻게 달라졌는지`까지 같이 볼 수 있다.

### 2026-04-14 연구 스케줄 설정/실행 구조 추가

사용자 요청에 따라 `일간 / 주간 / 월간` 검증의 일정과 범위를 대시보드에서 직접 설정하고, 시스템이 그 설정을 읽어 움직이도록 구조를 추가했다.

추가된 구성:

- `ops_system/config/research_schedule.json`
  - 연구 스케줄 단일 설정 파일
- `ops_system/app/research_schedule.py`
  - 스케줄 설정 로더/세이버
- `ops_system/app/research_scheduler.py`
  - 설정 파일을 주기적으로 읽고 due 된 작업을 실행하는 스케줄러
- `ops_system/app/run_weekly_research_validation.py`
  - 주간 검증 실행기
- `ops_system/app/run_monthly_research_validation.py`
  - 월간 검증 실행기
- `ops_system/scripts/run_research_scheduler.sh`
  - 스케줄러 상시 실행용 래퍼

대시보드에서 설정 가능한 항목:

- Daily
  - 활성화 여부
  - 실행 시각
  - anchor label / anchor timestamp
  - 최근 비교 일수 목록
  - live 인스턴스 허용 여부
- Weekly
  - 활성화 여부
  - 실행 요일 / 시각
  - 검증 대상 timeframes
  - 실행 step 선택
    - `multi_tf_regime_audit`
    - `current_backtest_validation`
    - `validate_regime_rule_structures`
- Monthly
  - 활성화 여부
  - 실행 일자 / 시각
  - 기준 timeframe / days
  - 실행 step 선택
    - `price_action_regime_study`
    - `multi_tf_regime_audit`
    - `current_backtest_validation`
    - `validate_regime_rule_structures`

현재 의미:

- 예전처럼 cron 예시를 수동으로 각각 따로 맞추는 구조가 아니라
- 하나의 research scheduler를 올려두고
- 대시보드에서 저장한 일정/범위에 맞춰 일간/주간/월간 검증이 움직이는 구조로 바뀌었다.

기본 검증 결과:

- `research_schedule` 설정 로더 동작 확인
- `research_scheduler.py --once --allow-live` 기본 실행 확인
- `b_schedule_status.json` 재생성 확인
  - Daily: 기존 성공 이력 기준 `ON_TRACK`
  - Weekly: 새 summary 파일이 아직 없어 `NO_DATA`
  - Monthly: 새 summary 파일이 아직 없어 `NO_DATA`
- 즉 스케줄러/설정 구조는 들어갔고, 주간/월간은 첫 실실행 이력이 아직 없는 상태다.

### 2026-04-14 research scheduler 상시 실행 시작

실행 내용:

- `tmux` 세션 `ops_research_scheduler` 생성
- 실행 명령:
  - `/bin/bash /home/ubuntu/crypto_bot/ops_system/scripts/run_research_scheduler.sh`

확인 결과:

- `tmux ls`에서 `ops_research_scheduler` 세션 존재 확인
- `ops_system/reports/research_scheduler_state.json` 생성 유지 확인
- `ops_system/reports/b_schedule_status.json` 갱신 확인

현재 주의사항:

- 이 인스턴스는 현재 `live / A` 역할이다.
- `research_schedule.json`에서 기본값은 `allow_live=false` 이므로, 상시 스케줄러가 떠 있어도 일간/주간/월간 연구 작업을 실제 실행하지는 않는다.
- 즉 현재 상태는 `설정 기반 스케줄러 상시 실행 구조는 올라감`, 하지만 `실제 연구 작업 자동 수행은 B 인스턴스 또는 allow_live=true 설정이 필요`한 상태다.

### 2026-04-14 timeframe integrity 보강

사용자 요청에 따라 `timeframe` 정의가 승인/적용/실거래까지 정확히 이어지는지 확인하는 체크를 추가했다.

추가된 내용:

- `Ops Overview`에 `Timeframe Integrity` 섹션 추가
  - approved config TF
  - bot_config TF
  - heartbeat TF
  - last deployment TF
  - last trade TF
  - 위 값들의 일치 여부를 `CONSISTENT / PARTIAL / MISMATCH / NO_DATA`로 판정
- `approved_config_watcher.py`
  - deployment history에 `timeframe` 명시 저장
- `trading_bot.py`
  - 신규 진입 기록에 `timeframe` 저장
  - 신규 청산 기록에 `timeframe` 저장
  - 동기화로 복구한 포지션에도 `timeframe` 저장

현재 의미:

- 기존 과거 거래 로그에는 `timeframe`이 비어 있을 수 있다.
- 하지만 이번 보강 이후 생성되는 신규 배포/거래 기록부터는 timeframe 추적이 가능해진다.
- 대시보드에서 승인/적용/실거래 체인의 timeframe 불일치를 즉시 확인할 수 있다.

### 2026-04-14 핵심 구조 개편 진행

남은 핵심 과제 중 코드로 바로 처리 가능한 부분을 우선 수행했다.

변경 내용:

- 일간 OOS 파이프라인을 `3m 고정`에서 `primary timeframe + shadow timeframes` 구조로 일반화 시작
  - daily 설정에 `primary_timeframe`, `shadow_timeframes`, `candidate_limit` 추가
  - 일간 OOS 결과 파일은 primary/shadow TF를 함께 담는 구조로 변경
- 승인 생성 로직을 primary timeframe 기준으로 읽도록 보강
- daily window 이름이 바뀌어도 승인 로직이 동적으로 해석하도록 보강
- monthly 설정을 단일 timeframe에서 `timeframes` 다중 선택 구조로 변경
- 월간 검증 러너가 선택된 각 timeframe에 대해 `price_action_regime_study`를 돌리도록 변경

현재 의미:

- 이제 daily OPS는 운영 TF와 shadow TF를 분리해서 다룰 수 있는 방향으로 바뀌고 있다.
- weekly/monthly에서 `5m`, `15m` 등이 더 낫다고 판단될 때, daily 구조도 그 운영 TF를 받아들일 수 있도록 기반을 깔기 시작했다.
- 아직 TF별 후보군 저장/표시/승인 체인을 완전히 마친 것은 아니므로, 이 개편은 `진행 중` 상태다.

### 다음 우선순위

1. `ops_system` end-to-end 체크리스트 기반 실제 검증 완료
2. B 일간 배치 완주 확인
3. B runtime/status 파일이 실제 실행 중 정상 갱신되는지 확인
4. A/B 분리 관점에서 남은 루트 경로 의존성 정리

## 9. 현재 시점에서 가장 중요한 미완료 작업

이 작업이 다음 대화의 최우선이다.

### 최우선 1: `ops_system` 경로 독립화 마무리

현재 `trading_bot.py`, `dashboard.py`의 상태 파일은 분리됐지만, 일부 배치/검증 스크립트는 아직 루트 기준 경로를 직접 참조한다.

예:

- `regime_audit_cache`
- `daily_trading_3m_work`
- `uncovered_strategy_work`
- `revalidation_work`
- `run_daily_trading_3m_search.py`
- `revalidate_three_top10.py`

다음 단계 목표:

- `ops_system/app`의 나머지 스크립트도 `ops_system/state`, `ops_system/shared`, `ops_system/reports`를 기준으로 동작하도록 수정

### 최우선 2: A/B 역할 분기

같은 코드베이스가 역할 설정에 따라 다르게 동작하도록 만들어야 한다.

예:

- `instance_role=live`
- `instance_role=research`

필요 기능:

- live는 승인 설정 감시/적용
- research는 OOS 재검증/후보 생성

### 최우선 3: 승인 파일 기반 적용 흐름

필요 파일:

- `approved_bot_config.json`
- `candidate_rankings.json`
- `deployment_history.json`
- `live_metrics_snapshot.json`

기본 흐름:

1. B가 후보 전략 재검증
2. B가 승인 전략을 `approved_bot_config.json`에 기록
3. A가 `approved_config_watcher.py`로 이를 감지해 적용
4. A가 적용 이력 기록

현재 상태:

- A 측 감시기(`approved_config_watcher.py`)는 생성됨
- A 측 상시 실행 래퍼(`run_approved_config_watcher.sh`)도 생성됨
- B 측 승인 생성기(`generate_approved_config.py`)도 생성됨
- B 측 일간 배치 실행기(`run_daily_research_pipeline.py`)도 생성됨
- 승인 기준은 이제 코드 하드코딩이 아니라 `approval_policy.json`으로 조정 가능
- A/B 디스코드 알림 골격도 추가됨
- A 리스크 모니터/롤백 골격도 추가됨
- `ops_system/app/dashboard.py`에 Ops Overview 패널 추가
  - B 승인 상태
  - B 후보 순위 상위
  - A 승인 감시기 상태
  - A 리스크 모니터 상태
  를 대시보드에서 직접 확인 가능
- 현재는 테스트 실행 결과 `approved_bot_config.json = no_change`
- 이유: 현재 전략이 이미 후보 비교 기준에서 최상위라 더 나은 새 후보가 없었음

### 최우선 4: 디스코드 알림 분리

향후 필요:

- 후보 승인 알림
- 실제 적용 알림
- 롤백 알림
- 킬스위치 발동 알림

## 9. 권장 구현 순서

다음 대화에서 이어갈 추천 순서:

1. `ops_system/app` 경로 독립화
2. 공통 경로/설정 로더 확대 적용
3. `instance_role` 읽는 구조를 나머지 앱/배치에 확대 적용
4. B용 `daily OOS revalidation` 스크립트 자동 실행 흐름 정리
5. 승인 파일 생성 기준 고도화
6. 디스코드 알림 연결
7. 롤백 및 킬스위치 연결

현재 확인:

- `live_risk_monitor.py --once` 실행 정상
- 현재 전략 적용 이후 종료 거래가 없어 `breach_reason=""`, `rolled_back=false` 상태 확인

## 10. 배치 시각

- B 인스턴스 연구 배치는 `매일 01:00 KST` 시작을 기준으로 한다.
- 이유:
  - 새벽 시간대에 검증을 끝내고
  - 아침에 결과를 확인할 수 있게 하기 위함
## 11. 운영 철학

실전에서 중요한 건 “더 좋은 단일 전략 찾기”가 아니라 다음을 시스템화하는 것이다.

- 전략 풀 운영
- IS/OOS 분리 검증
- 최근 장세 적응성 확인
- 리스크 엔진 별도 운용
- 실전 적용 자동화
- 성과 이탈 시 강등/중지

즉 최종 목표는:

`연구(B) -> 승인 -> 실행(A) -> 감시 -> 강등/교체`

를 한 루프로 만드는 것이다.
- 2026-04-13: User requested running the separate ops_system dashboard for manual verification on port 8502; launch support/status should be kept updated here.
- 2026-04-13: ops_system dashboard on 8502 exposed a missing import path issue for root modules like `strategy_lab`; path bootstrap needs to include both ops app and repo root.
- 2026-04-13: Fixed `ops_system/app/dashboard.py` import bootstrap so root modules like `strategy_lab` resolve correctly when Streamlit launches the separated ops dashboard on port 8502.
- 2026-04-13: ops_system dashboard still contains leftover variable-name mismatches from root-dashboard copy; live monitoring tab errors must be cleaned up and the ops dashboard should likely be pared down to operation-focused tabs.
- 2026-04-13: Fixed ops_system dashboard live-tab NameError by moving approved/ranking/watcher/risk path constants above `render_ops_overview()` so the ops panel can render during top-level tab execution.
- 2026-04-13: Decided to separate `Ops Overview` into its own tab in the ops dashboard while keeping the real-time monitoring tab behavior closer to the existing dashboard.
- 2026-04-13: Split `Ops Overview` into its own tab in `ops_system/app/dashboard.py`; the real-time monitoring tab no longer renders the ops panel inline.
- 2026-04-13: Enhanced `Ops Overview` with live-vs-approved strategy sync status, last deployment time, heartbeat/file freshness, kill-switch state, and recent deployment/rollback history table.
- 2026-04-14 13:59 KST: Continued the remaining core OPS task to remove the daily pipeline's hard 3m assumption and make timeframe selection flow through research/approval more cleanly.
- 2026-04-14 13:59 KST: `ops_system/app/oos_revalidate_daily_3m_candidates.py` was generalized in behavior even though the filename remains old. It now reads `daily.primary_timeframe`, `daily.shadow_timeframes`, and `daily.candidate_limit` from `ops_system/config/research_schedule.json` and writes `ops_system/reports/oos_revalidation_daily_candidates.json`.
- 2026-04-14 13:59 KST: Daily OOS now evaluates the current live strategy on every selected timeframe by adapting the current config's `timeframe` before backtesting. This prevents approval logic from breaking when the primary evaluation timeframe changes from `3m` to `5m` / `15m`.
- 2026-04-14 13:59 KST: Verified daily OOS output after the refactor. Result snapshot:
  - primary timeframe: `3m`
  - shadow timeframes: `5m`, `15m`
  - `3m`: status `ok`, 12 rows
  - `5m`: status `ok`, 12 rows
  - `15m`: status `ok`, 3 rows
- 2026-04-14 13:59 KST: `ops_system/app/generate_approved_config.py` now reads the generalized daily OOS output, checks the selected primary timeframe block, and keeps writing `timeframe` into approval/ranking payloads. Validation run result: `no eligible candidate`, but the approval path itself completed successfully.
- 2026-04-14 13:59 KST: `ops_system/app/run_daily_research_pipeline.py` now records `primary_timeframe` and `shadow_timeframes` in `ops_system/reports/daily_research_pipeline_summary.json`. Validation run at `2026-04-14 13:59:14 KST` completed with `status=ok`.
- 2026-04-14 13:59 KST: `ops_system/app/run_monthly_research_validation.py` now passes the dashboard-selected monthly timeframe set to both `multi_tf_regime_audit.py` and `current_backtest_validation.py` via `--timeframes`, so monthly multi-TF selection now reaches the downstream validation scripts instead of only affecting `price_action_regime_study.py`.
- 2026-04-14 13:59 KST: `ops_system/app/dashboard.py` research schedule form was adjusted so Daily has:
  - `primary timeframe`
  - `shadow timeframes`
  - `candidate limit`
  - anchor / recent-window fields
  and Monthly now stores multi-select timeframe values rather than a single timeframe.
- 2026-04-14 13:59 KST: Current core-task status after this refactor:
  - completed: daily primary/shadow timeframe evaluation path
  - completed: approval payload timeframe continuity
  - completed: monthly multi-timeframe propagation to downstream validators
  - completed: dashboard schedule inputs for daily/monthly multi-TF control
  - remaining: replace the legacy `oos_revalidate_daily_3m_candidates.py` filename with a generic name and clean old 3m-only references in docs/UI
  - remaining: build stronger candidate-master support for `15m/30m/1d` so non-3m/non-5m paths are backed by dedicated candidate universes instead of only the adapted current-live baseline
  - remaining: end-to-end B-instance validation with scheduler actually executing weekly/monthly jobs on a research instance
- 2026-04-14 14:00 KST: User clarified the intended OPS operating timeframe set is `15m`, `30m`, `1h`, `4h`, `1d` rather than `3m/5m`.
- 2026-04-14 14:00 KST: Updated OPS research schedule defaults to the new operating timeframe set.
  - Daily primary timeframe default: `15m`
  - Daily shadow timeframes default: `30m`, `1h`, `4h`, `1d`
  - Weekly default timeframe set: `15m`, `30m`, `1h`, `4h`, `1d`
  - Monthly default timeframe set: `15m`, `30m`, `1h`, `4h`, `1d`
- 2026-04-14 14:00 KST: Updated the following files to align with the new operating timeframe defaults:
  - `ops_system/app/research_schedule.py`
  - `ops_system/config/research_schedule.json`
  - `ops_system/app/run_weekly_research_validation.py`
  - `ops_system/app/run_monthly_research_validation.py`
  - `ops_system/app/oos_revalidate_daily_3m_candidates.py`
  - `ops_system/app/dashboard.py`
- 2026-04-14 14:00 KST: Validation after the timeframe-default refactor:
  - Daily OOS output primary timeframe: `15m`
  - Daily shadow timeframes: `30m`, `1h`, `4h`, `1d`
  - block status summary:
    - `15m`: `ok`, 3 rows
    - `30m`: `ok`, 3 rows
    - `1h`: `ok`, 12 rows
    - `4h`: `ok`, 12 rows
    - `1d`: `ok`, 3 rows
  - `generate_approved_config.py --allow-live`: completed, result `no eligible candidate`
  - `run_daily_research_pipeline.py --allow-live`: completed, summary status `ok`
- 2026-04-14 14:00 KST: Important limitation after this refactor:
  - dedicated candidate master sources currently exist only for `1h` and `4h` in the new target timeframe set
  - `15m`, `30m`, `1d` daily OOS blocks currently run with the adapted current-live baseline only, so they are valid as monitoring/comparison scaffolding but not yet full candidate-selection universes
- 2026-04-14 14:00 KST: Updated interpretation of remaining core tasks:
  - highest priority next: create or integrate dedicated candidate-universe generation for `15m`, `30m`, `1d`
  - then: rename legacy `3m`-named scripts/files and clean documentation/UI leftovers
  - then: perform true B-instance end-to-end schedule execution validation on weekly/monthly jobs
- 2026-04-14 14:01 KST: Built the official OPS-side candidate-universe refresh path for the new target timeframes.
  - added `ops_system/app/candidate_universe.py`
  - added `ops_system/app/run_candidate_universe_search.py`
  - purpose: create timeframe-specific candidate master files for `15m`, `30m`, `1h`, `4h`, `1d` using the existing generic search runner behind a stable OPS path contract
- 2026-04-14 14:01 KST: Candidate-universe storage contract introduced:
  - raw search output per timeframe: `ops_system/state/candidate_universes/<tf>/uncovered_strategy_validation_daily_3m_master.json`
  - canonical OPS master per timeframe: `ops_system/state/candidate_universes/<tf>/candidate_universe_<tf>.json`
  - refresh summary per timeframe: `ops_system/reports/candidate_universe_refresh_<tf>.json`
- 2026-04-14 14:01 KST: Daily OOS now resolves candidate master files through the new candidate-universe resolver rather than a fixed hardcoded map. Resolution order:
  1. canonical OPS candidate universe
  2. raw timeframe search output in OPS state
  3. legacy master fallback (currently only available for `1h`, `4h`)
- 2026-04-14 14:01 KST: Monthly research validation now has a new step toggle `candidate_universe_refresh` and, when enabled, it will call `run_candidate_universe_search.py --timeframe <tf>` for each selected monthly timeframe before the other validation steps.
- 2026-04-14 14:01 KST: Dashboard research schedule settings were updated so the Monthly section can now control `candidate_universe_refresh` in addition to the regime study / audit / backtest / rule validation steps.
- 2026-04-14 14:01 KST: Validation after the candidate-universe integration:
  - `python -m py_compile` passed for the new candidate-universe modules and the updated monthly / daily / dashboard code
  - `resolve_master_path()` result snapshot:
    - `15m`: none yet
    - `30m`: none yet
    - `1h`: legacy uncovered strategy master available
    - `4h`: legacy uncovered strategy master available
    - `1d`: none yet
  - Daily OOS still runs successfully under the new resolver path
- 2026-04-14 14:01 KST: Current interpretation:
  - the OPS system now has a formal way to generate and store dedicated candidate universes for `15m/30m/1d`
  - however, those universes have not yet been actually generated in this workspace, so those timeframe blocks remain baseline-only until the new refresh script is executed
- 2026-04-14 14:17 KST: User clarified that OPS should not split "operating timeframes" and "code-supported timeframes". The final system target is a single common official timeframe set:
  - `3m`, `5m`, `15m`, `30m`, `1h`, `4h`, `1d`
- 2026-04-14 14:17 KST: Adjusted system defaults back to the full 7-timeframe set.
  - `daily.primary_timeframe`: kept at `15m`
  - `daily.shadow_timeframes`: now `3m`, `5m`, `30m`, `1h`, `4h`, `1d`
  - `weekly.timeframes`: now `3m`, `5m`, `15m`, `30m`, `1h`, `4h`, `1d`
  - `monthly.timeframes`: now `3m`, `5m`, `15m`, `30m`, `1h`, `4h`, `1d`
- 2026-04-14 14:17 KST: Expanded candidate-universe scope from the temporary `15m/30m/1h/4h/1d` set back to the full official timeframe set:
  - `TARGET_TIMEFRAMES = (3m, 5m, 15m, 30m, 1h, 4h, 1d)`
  - legacy candidate master fallback added for:
    - `3m` -> `daily_trading_3m_work/uncovered_strategy_validation_daily_3m_master.json`
    - `5m` -> `uncovered_strategy_work/uncovered_strategy_validation_master.json`
    - `1h` -> `uncovered_strategy_work/uncovered_strategy_validation_master.json`
    - `4h` -> `uncovered_strategy_work/uncovered_strategy_validation_master.json`
- 2026-04-14 14:17 KST: Added generic alias entrypoints to reduce remaining 3m-only naming at the system boundary:
  - `ops_system/app/oos_revalidate_daily_candidates.py` -> wraps legacy `oos_revalidate_daily_3m_candidates.py`
  - `ops_system/app/run_daily_strategy_search.py` -> wraps legacy `run_daily_trading_3m_search.py`
  - `run_daily_research_pipeline.py` now calls the generic daily OOS entrypoint instead of the old 3m-named file
  - `candidate_universe.py` now points at the generic strategy-search alias instead of directly pointing at the old 3m-named file
- 2026-04-14 14:17 KST: Validation after the build-only refactor:
  - `py_compile` passed for the updated schedule, candidate-universe, pipeline, dashboard, and new alias entrypoint files
  - default research schedule and candidate-universe scope now agree on the same final official timeframe set
- 2026-04-14 14:17 KST: Build-completion interpretation was also clarified with the user:
  - priority is system construction completion first
  - then A/B connection hardening
  - then repository baseline capture
  - only after that should real operating validation be treated as the main phase
- 2026-04-14 14:18 KST: Continued the build-only cleanup by reducing legacy `3m` naming at the OPS system boundary.
- 2026-04-14 14:18 KST: Candidate-universe file contract was generalized:
  - new generic raw name: `candidate_universe_master.json`
  - legacy raw name still supported: `uncovered_strategy_validation_daily_3m_master.json`
  - canonical name remains: `candidate_universe_<tf>.json`
- 2026-04-14 14:18 KST: `candidate_universe.py` now resolves master files in this order:
  1. `candidate_universe_<tf>.json`
  2. `candidate_universe_master.json`
  3. `uncovered_strategy_validation_daily_3m_master.json`
  4. legacy external fallback masters in the repo root
- 2026-04-14 14:18 KST: `run_daily_strategy_search.py` was upgraded from a thin import alias into a real wrapper that:
  - runs the legacy `run_daily_trading_3m_search.py`
  - then copies the legacy raw master to the new generic raw master filename in the chosen output directory
- 2026-04-14 14:18 KST: `run_candidate_universe_search.py` now:
  - runs the generic strategy-search wrapper
  - copies legacy raw output -> generic raw output
  - copies generic raw output -> canonical timeframe master
  This means future candidate-universe refreshes will leave behind generic OPS-managed filenames even if the inner search implementation still uses old 3m naming.
- 2026-04-14 14:18 KST: Validation after the naming cleanup:
  - `py_compile` passed for `candidate_universe.py`, `run_candidate_universe_search.py`, `run_daily_strategy_search.py`
  - confirmed generic raw candidate-universe path shape:
    - `ops_system/state/candidate_universes/15m/candidate_universe_master.json`
  - confirmed legacy raw path is still retained for backward compatibility:
    - `ops_system/state/candidate_universes/15m/uncovered_strategy_validation_daily_3m_master.json`
- 2026-04-14 14:19 KST: Continued build-only documentation cleanup and A/B contract consolidation.
- 2026-04-14 14:19 KST: Updated docs to use the generic daily OOS naming and candidate-universe contract where applicable.
  - `docs/DEPLOYMENT_PLAYBOOK.md`
  - `docs/B_SETUP_CHECKLIST.md`
  - `README.md`
  - `docs/system_layout.md`
- 2026-04-14 14:19 KST: Added `docs/AB_FILE_CONTRACT.md` as the new file-contract source of truth for A/B linkage.
  - shared files:
    - `shared/approved_bot_config.json`
    - `shared/candidate_rankings.json`
  - A-local state files:
    - `state/bot_config.json`
    - `state/deployment_history.json`
    - `state/heartbeat.json`
    - `state/trade_history.json`
    - `state/active_trades.json`
    - `state/bot_stats.json`
    - `state/balance_history.json`
    - `state/live_metrics_snapshot.json`
  - B reports / candidate-universe files:
    - `reports/oos_revalidation_daily_candidates.json`
    - `reports/daily_research_pipeline_summary.json`
    - `reports/weekly_research_validation_summary.json`
    - `reports/monthly_research_validation_summary.json`
    - `reports/candidate_universe_refresh_<tf>.json`
    - `state/candidate_universes/<tf>/candidate_universe_master.json`
    - `state/candidate_universes/<tf>/candidate_universe_<tf>.json`
- 2026-04-14 14:19 KST: Corrected old documentation that incorrectly implied `deployment_history.json` and `live_metrics_snapshot.json` were shared files. They are now explicitly documented as A-local state.
- 2026-04-14 14:19 KST: Current build-completion priority after the contract cleanup:
  1. finish candidate-universe generation path for all 7 official timeframes
  2. complete A/B file-contract alignment in remaining scripts/docs
  3. prepare a clean repository baseline package for Git capture
- 2026-04-14 14:20 KST: Added `docs/GIT_BASELINE_CHECKLIST.md` to serve as the repository-baseline gate before Git capture.
  - scope includes:
    - final official timeframe set consistency
    - generic file naming at the ops-system boundary
    - A/B file contract separation
    - dashboard/schedule linkage
    - secret/state hygiene before repository upload
- 2026-04-14 14:20 KST: `docs/A_SETUP_CHECKLIST.md` was also updated to explicitly point readers to `docs/AB_FILE_CONTRACT.md` and to restate that `deployment_history.json` is A-local state, not a shared file.
- 2026-04-14 14:21 KST: Added a standard bulk candidate-universe refresh entrypoint so the full 7-timeframe universe can be treated as one official build artifact set.
  - new app entrypoint: `ops_system/app/run_full_candidate_universe_refresh.py`
  - new shell wrapper: `ops_system/scripts/run_candidate_universe_refresh.sh`
  - aggregate summary output: `ops_system/reports/candidate_universe_refresh_all.json`
- 2026-04-14 14:21 KST: The bulk refresh entrypoint uses the full official timeframe set by default:
  - `3m`, `5m`, `15m`, `30m`, `1h`, `4h`, `1d`
  - also supports subset execution via `--timeframes`
- 2026-04-14 14:21 KST: Related documentation updated to include the bulk candidate-universe path:
  - `README.md`
  - `docs/B_SETUP_CHECKLIST.md`
  - `docs/AB_FILE_CONTRACT.md`
  - `docs/GIT_BASELINE_CHECKLIST.md`
- 2026-04-14 14:21 KST: Validation after the bulk-refresh path addition:
  - `py_compile` passed for `run_full_candidate_universe_refresh.py`, `run_candidate_universe_search.py`, `run_daily_strategy_search.py`
  - default selection for the bulk refresh entrypoint resolves to the full official 7-timeframe set
- 2026-04-14 14:21 KST: Current build-only priority now reads:
  1. make the candidate-universe generation outputs succeed cleanly for the remaining official timeframes
  2. finish remaining legacy-name cleanup in docs/reports/examples
  3. walk the Git baseline checklist and prepare the repository capture package
- 2026-04-14 14:22 KST: Improved the candidate-universe refresh path so it now behaves like a real long-running batch rather than a fire-and-forget wrapper.
  - per-timeframe refresh now writes:
    - `candidate_universe_refresh_<tf>.json`
    - `candidate_universe_refresh_<tf>.log`
  - bulk refresh now writes:
    - `candidate_universe_refresh_all.json`
    - `candidate_universe_refresh_all.log`
- 2026-04-14 14:22 KST: Summary files for candidate-universe refresh now transition through `status=running` before finalizing as `ok/error`, and they carry `pid`, `started_at`, `finished_at`, and `log_file`.
- 2026-04-14 14:22 KST: `run_candidate_universe_search.py` and `run_full_candidate_universe_refresh.py` were changed to stream subprocess output into log files instead of only keeping tail snippets in memory. This makes long-running universe generation easier to audit and more suitable for future B-scheduler integration.
- 2026-04-14 14:22 KST: Documentation updated so the log-file side of the candidate-universe contract is now explicit in:
  - `docs/AB_FILE_CONTRACT.md`
  - `docs/B_SETUP_CHECKLIST.md`
  - `docs/GIT_BASELINE_CHECKLIST.md`
- 2026-04-14 14:23 KST: Added `docs/REPO_BASELINE_MANIFEST.md` to define the exact baseline package scope for Git capture.
  - includes:
    - baseline document set
    - core app entrypoints
    - config contract files
    - shell/cron entrypoints
    - shared file contract
    - state/report handling policy
- 2026-04-14 14:23 KST: `README.md` and `docs/GIT_BASELINE_CHECKLIST.md` were updated to point to the new repo baseline manifest so the Git capture phase now has:
  - a checklist (`GIT_BASELINE_CHECKLIST.md`)
  - a package manifest (`REPO_BASELINE_MANIFEST.md`)
- 2026-04-14 14:23 KST: Current remaining build-only work is now narrowed to:
  1. finishing clean candidate-universe generation behavior for the remaining official timeframes
  2. removing or quarantining stale legacy-named report artifacts that still confuse the current file contract
  3. walking the baseline checklist/manifest and deciding which live state files are excluded from the Git baseline
- 2026-04-14 15:29 KST: Added a non-destructive legacy-artifact quarantine policy instead of deleting old files in-place.
  - new policy doc: `docs/LEGACY_ARTIFACT_POLICY.md`
  - new manifest writer: `app/write_legacy_artifact_manifest.py`
  - new shell wrapper: `scripts/write_legacy_artifact_manifest.sh`
  - new manifest output: `reports/legacy_artifact_manifest.json`
- 2026-04-14 15:29 KST: The initial legacy-artifact manifest was generated successfully and currently flags the old 3m-named daily OOS report set as outside the active generic contract:
  - `reports/oos_revalidation_daily_3m_candidates.json`
  - `reports/oos_revalidation_daily_3m_candidates.md`
  - `reports/oos_revalidation_daily_3m_candidates_summary.md`
  Each entry now includes a proposed archive target under `ops_system/legacy/reports/`.
- 2026-04-14 15:29 KST: `ops_system/app/ops_paths.py` now defines `LEGACY_DIR`, so future archive/quarantine steps can move stale artifacts under `ops_system/legacy/` without mixing them back into active state/report paths.
- 2026-04-14 15:29 KST: `README.md` and `docs/GIT_BASELINE_CHECKLIST.md` were updated so the Git baseline phase now explicitly includes a stale-artifact policy, not just a baseline checklist/manifest.
- 2026-04-14 15:30 KST: Added explicit Git-baseline policy documents for runtime state/report inclusion.
  - new policy doc: `docs/STATE_REPORT_POLICY.md`
  - new recommendation doc: `docs/GITIGNORE_RECOMMENDATION.md`
- 2026-04-14 15:30 KST: The repository baseline phase now has four distinct control documents:
  - checklist: `docs/GIT_BASELINE_CHECKLIST.md`
  - package scope: `docs/REPO_BASELINE_MANIFEST.md`
  - legacy handling: `docs/LEGACY_ARTIFACT_POLICY.md`
  - state/report include-exclude policy: `docs/STATE_REPORT_POLICY.md`
- 2026-04-14 15:30 KST: Current recommended baseline stance is:
  - commit code, docs, static config, and example files
  - do not commit live/research runtime state, generated reports, or runtime logs by default
  - use templates/examples instead of committing real `shared/approved_bot_config.json` and `shared/candidate_rankings.json` contents
- 2026-04-14 15:30 KST: A gitignore recommendation was documented rather than applied directly because the workspace is not yet a Git repository and the include/exclude decision should remain explicit until repository capture begins.
- 2026-04-14 15:38 KST: Candidate-universe resolver was hardened so partial or stale master files are no longer treated as valid just because the file exists.
  - `candidate_universe.py` now checks:
    - master `status`
    - result count
    - whether the requested timeframe is actually present in the master
  - only `status=done_all_tasks` with matching timeframe support is considered usable
- 2026-04-14 15:38 KST: Added `app/write_candidate_universe_registry.py` and `scripts/write_candidate_universe_registry.sh`.
  - output: `reports/candidate_universe_registry.json`
  - purpose: summarize which official timeframes are actually `ready` vs `missing_or_invalid`
- 2026-04-14 15:38 KST: Initial registry result snapshot:
  - `ready`: `3m`, `5m`, `1h`, `4h`, `1d`
  - `missing_or_invalid`: `15m`, `30m`
  - `15m` currently has only a `starting` legacy raw master, so it is correctly excluded from active resolution
  - `30m` currently has a `running` legacy raw master, so it is also correctly excluded from active resolution
- 2026-04-14 15:38 KST: `run_candidate_universe_search.py` now validates the generated canonical master before closing with `status=ok`.
  - even if the subprocess itself exits `0`, the refresh now ends as `error` unless the canonical output is actually usable
  - summary fields added:
    - `subprocess_returncode`
    - `output_valid`
    - `canonical_master_meta`
- 2026-04-14 15:45 KST: Added a non-destructive cleanup path for partial candidate universes and used it on `15m`, `30m`.
  - new app entrypoint: `app/archive_partial_candidate_universe.py`
  - new shell wrapper: `scripts/archive_partial_candidate_universe.sh`
  - manifest output: `reports/candidate_universe_archive_manifest.json`
- 2026-04-14 15:45 KST: Partial candidate-universe artifacts for `15m` and `30m` were archived under `ops_system/legacy/candidate_universes/...` before clean reruns were started.
- 2026-04-14 15:45 KST: Added an A/B contract audit report:
  - new app entrypoint: `app/write_ab_contract_audit.py`
  - new shell wrapper: `scripts/write_ab_contract_audit.sh`
  - output: `reports/ab_contract_audit.json`
  - current audit result: `status=ok`
- 2026-04-14 15:45 KST: Clean candidate-universe reruns are now active for:
  - `15m` -> tmux session `ops_candidate_15m_clean`
  - `30m` -> tmux session `ops_candidate_30m_clean`
  - both refresh summaries currently show `status=running` with log-file targets set
- 2026-04-14 15:45 KST: The old ambiguous `ops_candidate_30m` tmux session was removed so only the clean rerun path remains active.
- 2026-04-14 15:45 KST: Updated interpretation of the user's requested step list:
  - step 4 (stale legacy artifact handling): structurally completed via policy + manifest + archive path
  - step 5 (remaining legacy-name cleanup): mostly completed at the ops-system boundary; old internal names remain only as compatibility implementation details and historical references
  - step 6 (A/B file contract final audit): completed with `reports/ab_contract_audit.json = ok`
  - steps 1-3: in progress until `15m`, `30m` candidate universes move to `ready`
- 2026-04-14 16:59 KST: Added unattended completion monitoring so the user can disconnect the terminal while the remaining candidate-universe work continues.
  - new app entrypoint: `app/monitor_candidate_universe_completion.py`
  - new shell wrapper: `scripts/run_candidate_universe_completion_monitor.sh`
  - tmux session started: `ops_candidate_completion_monitor`
  - monitor target: `15m`, `30m`
  - monitor actions on completion:
    - rerun `write_candidate_universe_registry.py`
    - rerun `write_baseline_readiness_audit.py`
    - send Discord notification with per-timeframe result and registry/baseline summary
- 2026-04-15 00:33 KST: The remaining official candidate-universe clean reruns completed successfully.
  - `30m` refresh finished `2026-04-14 21:09:06` with `status=ok`
  - `15m` refresh finished `2026-04-15 00:33:00` with `status=ok`
  - both now have canonical masters:
    - `state/candidate_universes/15m/candidate_universe_15m.json`
    - `state/candidate_universes/30m/candidate_universe_30m.json`
- 2026-04-15 00:33 KST: Completion monitor finished its post-run actions successfully.
  - `reports/candidate_universe_completion_monitor.json` = `status=ok`
  - `reports/candidate_universe_registry.json` now marks all official TFs as `ready`
  - `reports/baseline_readiness_audit.json` now exists and reports `status=ok`
- 2026-04-15 00:33 KST: Official common timeframe set is now fully ready at the candidate-universe level:
  - `3m`, `5m`, `15m`, `30m`, `1h`, `4h`, `1d`
- 2026-04-15 00:33 KST: Git baseline preparation was converted from recommendation-only to concrete repository files.
  - added root `.gitignore` using the documented runtime-state/report exclusion policy
  - added `ops_system/reports/.gitkeep` so the reports directory structure survives baseline capture
  - added `docs/GIT_BASELINE_STATUS.md` as a fixed baseline-readiness snapshot document
- 2026-04-15 00:33 KST: Build-only phase conclusion at this checkpoint:
  - candidate-universe readiness for all official TFs: completed
  - A/B file contract audit: completed (`ok`)
  - baseline readiness audit: completed (`ok`)
  - Git baseline capture: ready to proceed next
  - post-baseline work should move to A/B deployment alignment and end-to-end build validation, not further candidate selection
- 2026-04-15: Local Git baseline capture was started from `/home/ubuntu/crypto_bot`.
  - repository initialized with branch `main`
  - current intended first baseline scope: root `.gitignore` plus `ops_system/`
  - runtime state/report outputs remain excluded by policy
  - remote target provided by user: `https://github.com/manisykh/auto_bt.git`
- 2026-04-15: Local Git baseline capture completed.
  - first baseline commit created: `9aab811` (`Add ops_system baseline`)
  - remote `origin` configured to `https://github.com/manisykh/auto_bt.git`
  - push attempt failed because HTTPS GitHub credentials were not available in the current environment:
    - `fatal: could not read Username for 'https://github.com': No such device or address`
  - next step is not more build work; it is authenticating GitHub access and rerunning `git push -u origin main`
