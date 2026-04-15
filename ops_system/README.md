# Ops System Bootstrap

이 디렉터리는 기존 라이브 시스템을 바로 건드리지 않고, A/B 2인스턴스 운영 구조를 별도로 구축하기 위한 작업 영역이다.

## 목적

- 기존 루트 시스템과 분리된 운영 골격 확보
- `A=live`, `B=research` 역할 분리 준비
- 승인 파일 기반 배포/롤백 구조 설계 시작점 제공

## 현재 구성

- `app/`: 베이스 코드 복사본
- `state/`: 운영 상태 JSON 복사본
- `shared/`: 공통 참조 파일
- `config/`: 역할/경로 설정용 파일
- `scripts/`: 향후 배치/동기화 스크립트
- `docs/`: 운영 설계 문서
- `reports/`: 새 운영체계 산출물 저장 위치

## 현재 상태

현재는 1차 분리와 주요 앱의 1차 경로 독립화가 끝난 상태다.

- 베이스 코드와 상태 JSON은 복사됨
- `ops_system/app/trading_bot.py`, `ops_system/app/dashboard.py`는 상태 파일을 `ops_system/state` 기준으로 읽도록 변경됨
- 아직 일부 스크립트와 데이터 소스는 루트 경로(`/home/ubuntu/crypto_bot`)를 직접 참조함
- 즉시 실전 사용 가능한 완전 독립 시스템은 아니고, 다음 단계에서 나머지 스크립트 경로 독립화가 필요함

## 다음 단계

1. 나머지 앱/배치 스크립트 경로를 `ops_system` 기준으로 전환
2. `instance_role`에 따라 A/B 동작 분기
3. A 적용기 / B 재검증기 스크립트 분리
4. 승인 파일(`approved_bot_config.json`) 실제 생성/적용 연결
5. 디스코드 알림, 롤백, 헬스체크 추가

## 운영 문서

- `docs/A_SETUP_CHECKLIST.md`
- `docs/B_SETUP_CHECKLIST.md`
- `docs/DEPLOYMENT_PLAYBOOK.md`
- `docs/AB_FILE_CONTRACT.md`
- `docs/GIT_BASELINE_CHECKLIST.md`
- `docs/LEGACY_ARTIFACT_POLICY.md`
- `docs/STATE_REPORT_POLICY.md`
- `docs/GITIGNORE_RECOMMENDATION.md`
- `docs/REPO_BASELINE_MANIFEST.md`
- `PROJECT_REFERENCE.md`

후보군 전체 갱신 표준 진입점:

- `app/run_full_candidate_universe_refresh.py`
- `scripts/run_candidate_universe_refresh.sh`

## 원칙

- 루트 시스템은 운영 중 자산을 다루는 현재 라이브 기준선으로 유지
- `ops_system`은 병행 구축 및 검증 전용
- 충분히 검증되기 전에는 루트 시스템 대체 금지
