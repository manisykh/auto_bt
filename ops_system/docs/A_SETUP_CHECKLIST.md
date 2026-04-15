# A Setup Checklist

대상: 라이브 실행 인스턴스(A)

파일 계약 기준:

- `docs/AB_FILE_CONTRACT.md`

## 역할

- 실제 주문 실행
- 승인된 전략 설정 적용
- 실시간 모니터링
- 리스크 감시 및 필요 시 롤백

## 1. 코드 배치

- 레포를 `/home/ubuntu/crypto_bot`에 clone 또는 pull
- `ops_system` 디렉터리가 포함돼 있는지 확인

## 2. 역할 설정

- `ops_system/config/instance_role.json` 확인
- 값이 아래와 같은지 확인
  - `instance_role = live`
  - `instance_name = A`

## 3. 환경 변수

필수:

- `DISCORD_WEBHOOK_URL_LIVE` 또는 공통 `DISCORD_WEBHOOK_URL`

기존 라이브 봇용:

- `BINANCE_API_KEY`
- `BINANCE_SECRET_KEY`
- `DASHBOARD_URL`

권장:

- A와 B의 디스코드 웹훅 분리

## 4. 상태 파일 점검

확인 대상:

- `ops_system/state/bot_config.json`
- `ops_system/state/deployment_history.json`
- `ops_system/shared/approved_bot_config.json`

주의:

- `deployment_history.json`은 A 로컬 상태 파일이다.
- shared 경로와 state 경로를 혼동하지 않는다.

초기 상태:

- `approved_bot_config.json`은 비어 있어도 됨
- `deployment_history.json`은 빈 리스트여도 됨

## 5. 감시기 실행

상시 실행:

```bash
/bin/bash /home/ubuntu/crypto_bot/ops_system/scripts/run_approved_config_watcher.sh
```

부팅 자동 시작:

- `ops_system/scripts/live_crontab.example` 참고

## 6. 리스크 감시 실행

주기 실행:

```bash
/bin/bash /home/ubuntu/crypto_bot/ops_system/scripts/run_live_risk_monitor.sh
```

권장 주기:

- 5분마다

cron 예시:

- `ops_system/scripts/live_risk_crontab.example`

## 7. 검증 포인트

- `ops_system/reports/approved_config_watcher_status.json` 생성 여부
- `ops_system/reports/live_risk_monitor_status.json` 생성 여부
- 전략 적용 시 `ops_system/state/deployment_history.json`에 기록되는지 확인
- 실제 적용 알림이 디스코드로 오는지 확인

## 8. 운영 중 주의

- A에서는 연구용 배치를 돌리지 않는다
- A는 승인된 전략만 집행한다
- A의 `ops_system/state`는 B와 직접 공유하지 않는다
