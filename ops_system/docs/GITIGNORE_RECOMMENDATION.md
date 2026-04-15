# Gitignore Recommendation

목적: `ops_system`을 Git repository에 올릴 때, 어떤 운영 산출물을 ignore하는 것이 안전한지 제안한다.

## 권장 패턴

```gitignore
# ops_system live/research runtime state
ops_system/state/heartbeat.json
ops_system/state/trade_history.json
ops_system/state/active_trades.json
ops_system/state/balance_history.json
ops_system/state/bot_stats.json
ops_system/state/live_metrics_snapshot.json
ops_system/state/deployment_history.json
ops_system/state/strategy_analysis.json
ops_system/state/strategy_analysis_archive.json
ops_system/state/ui_state.json

# generated state results
ops_system/state/optimizer_progress.json
ops_system/state/optimizer_result.json
ops_system/state/browser_optimizer_progress.json
ops_system/state/browser_optimizer_result.json
ops_system/state/current_backtest_validation_result.json
ops_system/state/multi_tf_regime_audit_result.json
ops_system/state/candidate_universes/

# shared runtime outputs
ops_system/shared/approved_bot_config.json
ops_system/shared/candidate_rankings.json

# generated reports and logs
ops_system/reports/*.json
ops_system/reports/*.md
ops_system/reports/*.log

# keep docs and static structure
!ops_system/reports/.gitkeep
```

## 주의

- 위 패턴은 “코드/문서 중심 baseline” 기준 제안이다
- 실제로 일부 JSON/MD 리포트를 baseline 샘플로 포함하고 싶으면 해당 파일만 예외로 다시 열어야 한다
- `ops_system/reports/legacy_artifact_manifest.json`도 보통은 생성 산출물이므로 ignore하는 쪽이 자연스럽다
