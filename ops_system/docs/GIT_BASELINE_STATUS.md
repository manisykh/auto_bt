# Git Baseline Status

기준 시각: `2026-04-15 00:33 KST`

## 현재 판정

`ops_system`은 Git baseline capture 준비 상태로 본다.

핵심 근거:

- `reports/baseline_readiness_audit.json` = `status=ok`
- `reports/ab_contract_audit.json` = `status=ok`
- `reports/candidate_universe_registry.json` 기준 공식 7개 TF 전부 `ready`
- 기준 문서 묶음, 핵심 앱 진입점, 설정 파일, 스크립트 진입점이 모두 존재
- 주요 앱 파일 compile audit = `ok`

## 공식 공통 타임프레임

- `3m`
- `5m`
- `15m`
- `30m`
- `1h`
- `4h`
- `1d`

## candidate universe 준비 상태

모든 공식 TF가 `ready`다.

- `3m`
- `5m`
- `15m`
- `30m`
- `1h`
- `4h`
- `1d`

신규 canonical master가 확인된 TF:

- `15m`
- `30m`
- `1d`

## Git 포함 원칙

포함:

- 코드
- 문서
- 정적 설정
- example/template 파일
- `.gitignore`

기본 제외:

- live/research runtime state
- generated reports/logs
- shared runtime outputs
- legacy generated artifacts

세부 원칙은 아래 문서를 따른다.

- `docs/GIT_BASELINE_CHECKLIST.md`
- `docs/REPO_BASELINE_MANIFEST.md`
- `docs/STATE_REPORT_POLICY.md`
- `docs/LEGACY_ARTIFACT_POLICY.md`

## 다음 단계

1. Git repository 기준선 캡처
2. A/B 인스턴스에 동일 baseline 배포
3. shared state 경로 연결
4. end-to-end 구축 검증 수행
