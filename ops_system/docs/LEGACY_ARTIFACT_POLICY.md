# Legacy Artifact Policy

목적: 현재 `ops_system`의 공식 generic 파일 계약 바깥에 있는 과거 산출물을 어떻게 다룰지 고정한다.

## 1. 원칙

- legacy artifact는 즉시 삭제하지 않는다
- 현재 시스템 계약에서 사용하지 않는다는 사실을 먼저 명시한다
- 필요하면 별도 `legacy/` 경로로 보관한다

## 2. 현재 legacy 대상으로 보는 항목

대표 예시:

- `reports/oos_revalidation_daily_3m_candidates.json`
- `reports/oos_revalidation_daily_3m_candidates.md`
- `reports/oos_revalidation_daily_3m_candidates_summary.md`

이 파일들은 과거 3m 중심 일간 OOS 결과물이며, 현재 공식 계약은 아래 generic 이름을 사용한다.

- `reports/oos_revalidation_daily_candidates.json`
- `reports/oos_revalidation_daily_candidates.md`
- `reports/oos_revalidation_daily_candidates_summary.md`

## 3. 관리 방식

- `app/write_legacy_artifact_manifest.py`
- `scripts/write_legacy_artifact_manifest.sh`

산출물:

- `reports/legacy_artifact_manifest.json`
- `reports/legacy_artifact_manifest.log`

## 4. archive 원칙

- legacy artifact를 실제 이동할 때는 `ops_system/legacy/` 아래로 보관한다
- archive 전에 current contract consumer가 해당 파일을 더 이상 읽지 않는지 확인한다
- Git baseline에는 legacy artifact 자체보다 policy와 manifest가 우선이다
