# A/B 운영 구조 초안

## 인스턴스 A

- 역할: 라이브 실행
- 핵심 기능:
  - 승인된 전략 설정 감시
  - 매매봇 실행
  - 실시간 상태 기록
  - 디스코드 알림
  - 리스크 킬스위치

## 인스턴스 B

- 역할: 연구/검증
- 핵심 기능:
  - 후보 전략 OOS 재검증
  - 후보 순위 산출
  - 승인 전략 설정 생성
  - 리포트 생성

## 공유 파일

- `approved_bot_config.json`
- `candidate_rankings.json`

주의:

- `deployment_history.json`은 공유 파일이 아니라 A(live)의 로컬 상태 파일이다.
- `live_metrics_snapshot.json`도 A(live)의 로컬 상태 파일이다.
- 최신 기준 파일 계약은 `docs/AB_FILE_CONTRACT.md`를 따른다.

## 기본 흐름

1. B가 최신 데이터 기준으로 후보를 재검증
2. B가 승인 후보를 `approved_bot_config.json`으로 기록
3. A가 승인 파일을 감지해 전략 적용
4. A가 적용 이력과 라이브 상태를 다시 기록

## 현재 추가된 구성요소

- `app/approved_config_watcher.py`
  - A(live) 인스턴스 전용
  - `shared/approved_bot_config.json` 감시
  - `status=approved` 이고 신규 배포 토큰인 경우만 적용
  - 적용 결과를 `state/deployment_history.json`에 누적 기록
  - 상태를 `reports/approved_config_watcher_status.json`에 기록
- `app/generate_approved_config.py`
  - B(research) 인스턴스 전용 승인 생성기
  - OOS 리포트를 읽어 후보 순위를 계산
  - `shared/candidate_rankings.json` 생성
  - 승인 기준을 통과한 후보가 있으면 `shared/approved_bot_config.json`에 기록
- `config/approval_policy.json`
  - 점수 계산 가중치와 승인 기준을 조정하는 설정 파일
- `app/run_daily_research_pipeline.py`
  - B(research) 인스턴스 전용 일간 배치 실행기
  - OOS 재검증 -> 승인 생성 순서로 실행
  - 실행 요약을 `reports/daily_research_pipeline_summary.json`, `.md`로 기록
  - 배치 종료 후 디스코드로 결과 요약 발송
- `app/oos_revalidate_daily_candidates.py`
  - B(research) 일간 OOS generic 진입점
  - 공식 TF 집합 기준으로 primary/shadow 평가 수행
- `app/run_daily_strategy_search.py`
  - 후보군 탐색 generic 진입점
  - 내부 legacy 탐색기를 감싸고 generic candidate universe 산출물 계약을 맞춤
- `scripts/run_daily_research_pipeline.sh`
  - cron에서 호출할 셸 래퍼
- `scripts/research_crontab.example`
  - 한국시간 기준 `매일 01:00` 실행 예시
- `scripts/run_approved_config_watcher.sh`
  - A(live) 인스턴스에서 상시 감시기 실행용 셸 래퍼
- `scripts/live_crontab.example`
  - 부팅 시 A 감시기를 시작하는 cron 예시
- `app/discord_notify.py`
  - 역할별 디스코드 웹훅 선택 헬퍼
  - `DISCORD_WEBHOOK_URL_LIVE`, `DISCORD_WEBHOOK_URL_RESEARCH`, `DISCORD_WEBHOOK_URL` 순서로 사용
- `app/live_risk_monitor.py`
  - A(live) 인스턴스 리스크 감시기
  - 연속 손실, 당일 seed 손실, 적용 후 seed 손실 기준 점검
  - 기준 위반 시 이전 배포 설정으로 롤백 시도
- `config/live_risk_policy.json`
  - 리스크 감시 임계값 설정 파일
- `scripts/run_live_risk_monitor.sh`
  - A 리스크 감시 실행용 셸 래퍼
- `scripts/live_risk_crontab.example`
  - 5분마다 리스크 감시 실행 예시

## 기본 일정

- B(research) 일간 배치 실행 시각: `매일 01:00 KST`
- 목적:
  - 새벽에 OOS 재검증과 승인 판단을 끝내고
  - 사용자가 아침에 결과를 확인할 수 있게 함
