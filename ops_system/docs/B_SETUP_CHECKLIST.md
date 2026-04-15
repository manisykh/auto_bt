# B Setup Checklist

대상: 연구/검증 인스턴스(B)

## 역할

- OOS 재검증
- 후보 전략 순위 산출
- 승인 전략 생성
- 결과 리포트 생성

## 1. 코드 배치

- 레포를 `/home/ubuntu/crypto_bot`에 clone 또는 pull
- `ops_system` 디렉터리가 포함돼 있는지 확인

## 2. 역할 설정

- `ops_system/config/instance_role.json`을 B용으로 수정

예:

```json
{
  "instance_role": "research",
  "instance_name": "B"
}
```

전체 예시는:

- `ops_system/config/instance_role.research.example.json`

## 3. 환경 변수

필수:

- `DISCORD_WEBHOOK_URL_RESEARCH` 또는 공통 `DISCORD_WEBHOOK_URL`

선택:

- 공개 데이터 수집만 쓴다면 거래소 API 키는 없어도 될 수 있음
- 단, Binance 공개 데이터에 접근 가능한 네트워크는 필요

## 4. 정책 파일 점검

확인 대상:

- `ops_system/config/approval_policy.json`
- `ops_system/config/live_risk_policy.json`

주의:

- B는 주로 `approval_policy.json`을 사용
- `live_risk_policy.json`은 A용이므로 수정 대상이 아님

## 5. 일간 연구 배치 실행

수동 실행:

```bash
/bin/bash /home/ubuntu/crypto_bot/ops_system/scripts/run_daily_research_pipeline.sh
```

정기 실행:

- `ops_system/scripts/research_crontab.example`

기준 시각:

- 매일 `01:00 KST`

권장 추가 일정:

- 주간 재최적화: `주 1회`
- 월간 브라우저/파라미터 리프레시: `월 1회`

## 6. 산출물 확인

배치 후 확인:

- `ops_system/reports/oos_revalidation_daily_candidates.json`
- `ops_system/reports/daily_research_pipeline_summary.json`
- `ops_system/shared/candidate_rankings.json`
- `ops_system/shared/approved_bot_config.json`

후보군 리프레시를 쓰는 경우 추가 확인:

- `ops_system/reports/candidate_universe_refresh_<tf>.json`
- `ops_system/reports/candidate_universe_refresh_<tf>.log`
- `ops_system/reports/candidate_universe_refresh_all.json`
- `ops_system/reports/candidate_universe_refresh_all.log`
- `ops_system/state/candidate_universes/<tf>/candidate_universe_master.json`
- `ops_system/state/candidate_universes/<tf>/candidate_universe_<tf>.json`

공식 평가 TF 집합:

- `3m`
- `5m`
- `15m`
- `30m`
- `1h`
- `4h`
- `1d`

## 7. A로 전달할 항목

최소 전달 대상:

- `ops_system/shared/approved_bot_config.json`

권장 추가 전달:

- `ops_system/shared/candidate_rankings.json`
- `ops_system/reports/daily_research_pipeline_summary.md`

## 8. 운영 중 주의

- B에서는 실주문을 실행하지 않는다
- B는 승인 후보 생성까지만 담당한다
- B의 역할은 판단이지 집행이 아니다
