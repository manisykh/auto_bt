"""
strategy_engine.py — 통합 전략 시그널 엔진
============================================
모든 전략의 진입 시그널 판단을 담당합니다.
run_backtest(), execute_strategy() 모두 이 파일을 import 합니다.

사용법:
    from strategy_engine import get_signal

    result = get_signal(curr, prev, config)
    # result = {
    #   'signal':  'LONG' | 'SHORT' | None
    #   'tp_val':  float   목표가
    #   'sl_val':  float   손절가
    #   'tp_p':    float   TP 비율 (0.007 = 0.7%)
    #   'sl_p':    float   SL 비율
    #   'reason':  str     진입 사유 (로그/Discord용)
    #   'skip_reason': str  진입 안 한 이유 (디버그용, signal=None일 때)
    # }

config 필수 키:
    strategy_key   : str  '대분류/소분류' 형태
                          예) '추세 추종/ADX + EMA 추세 진입'
    adx_threshold  : float  ADX TREND 판단 임계값
    trend_tp       : float  TREND 고정 TP 비율 (0.007)
    trend_sl       : float  TREND 고정 SL 비율 (0.007)
    box_min_tp_dist: float  BOX 최소 TP 거리 (0.006)
    box_sl_buffer  : float  BOX SL 버퍼 비율 (0.05)
    rsi_long_entry : float  롱 진입 RSI 기준 (30)
    rsi_short_entry: float  숏 진입 RSI 기준 (65)
    use_candle_filter: bool 캔들 방향 필터 사용 여부

config 선택 키 (없으면 기본값):
    kc_multiplier   : float = 2.0
    st_multiplier   : float = 3.0  (indicators.py에서 사전 계산됨)
    ema_short       : int   = 9
    ema_long        : int   = 21
    atr_sl_mult     : float = 2.0
    macd_fast/slow/signal_period: int (indicators.py에서 사전 계산됨)
    stoch_ob        : int   = 80
    stoch_os        : int   = 20
    vb_k            : float = 0.5
    atr_ch_mult     : float = 1.5
    atr_low_pct     : float = 0.3
    dc_period       : int   = 20   (indicators.py에서 사전 계산됨)
    vol_mult        : float = 1.5
"""

from __future__ import annotations
from typing import Any


REGIME_RULE_LABELS = {
    'or_any_1': '기존 OR 1개 만족',
    'at_least_2': '4개 중 2개 이상',
    'at_least_3': '4개 중 3개 이상',
    'core_2_of_3_plus_tr_support': '핵심 3개 중 2개 또는 핵심+TR 보조',
    'tr_cannot_be_alone': 'TR 단독 추세 금지',
    'box_bias_strict': 'BOX 우선 엄격형',
    'adx_dx_only': 'ADX+DX 동시 충족형',
    'adx_dx_core': 'ADX/DX 핵심 조합형',
}

SUPPORTED_TRADING_TIMEFRAMES = (
    '3m',
    '5m',
    '15m',
    '30m',
    '1h',
    '4h',
    '1d',
)

REGIME_TIMEFRAME_DEFAULTS = {
    '3m': {
        'regime_rule': 'at_least_3',
        'adx_threshold': 45.0,
        'di_gap_threshold': 30.0,
        'dx_threshold': 65.0,
        'tr_multiplier': 3.5,
    },
    '5m': {
        'regime_rule': 'core_2_of_3_plus_tr_support',
        'adx_threshold': 45.0,
        'di_gap_threshold': 10.0,
        'dx_threshold': 20.0,
        'tr_multiplier': 3.5,
    },
    '15m': {
        'regime_rule': 'or_any_1',
        'adx_threshold': 45.0,
        'di_gap_threshold': 25.0,
        'dx_threshold': 40.0,
        'tr_multiplier': 1.5,
    },
    '30m': {
        'regime_rule': 'core_2_of_3_plus_tr_support',
        'adx_threshold': 20.0,
        'di_gap_threshold': 25.0,
        'dx_threshold': 65.0,
        'tr_multiplier': 1.5,
    },
    '1h': {
        'regime_rule': 'or_any_1',
        'adx_threshold': 45.0,
        'di_gap_threshold': 20.0,
        'dx_threshold': 56.0,
        'tr_multiplier': 1.0,
    },
    '4h': {
        'regime_rule': 'or_any_1',
        'adx_threshold': 45.0,
        'di_gap_threshold': 20.0,
        'dx_threshold': 56.0,
        'tr_multiplier': 1.25,
    },
    '1d': {
        'regime_rule': 'at_least_2',
        'adx_threshold': 45.0,
        'di_gap_threshold': 10.0,
        'dx_threshold': 40.0,
        'tr_multiplier': 1.0,
    },
}

# Backward-compatible aliases for older dashboard/import code paths.
regime_rule_labels = REGIME_RULE_LABELS
regime_timeframe_defaults = REGIME_TIMEFRAME_DEFAULTS

COMMON_CONFIG_KEYS = {
    'strategy_key',
    'strategy_names',
    'symbol',
    'timeframe',
    'risk_percent',
    'leverage',
    'fee_rate',
    'slippage',
    'max_positions',
    'initial_capital',
    'use_integrated_mode',
    'trend_strategy_key',
    'box_strategy_key',
    'same_bar_exit_policy',
}

REGIME_CONFIG_KEYS = {
    'regime_rule',
    'adx_threshold',
    'di_gap_threshold',
    'dx_threshold',
    'tr_multiplier',
    'invert_trend_signal',
}

CONFIG_METADATA_KEYS = {
    'applied_at',
    'tracking_started_at',
    'applied_by',
    'effective_param_keys',
    'ignored_param_keys',
}


# ──────────────────────────────────────────────────────────────
# 전략 키 상수 — strategy_lab.STRATEGY_LIBRARY 키와 완전히 일치
# ──────────────────────────────────────────────────────────────
K_ADX_EMA        = '추세 추종/ADX + EMA 추세 진입'
K_EMA_CROSS      = '추세 추종/EMA 크로스오버'
K_SUPERTREND     = '추세 추종/슈퍼트렌드'
K_DUAL_EMA_ATR   = '추세 추종/이중 이동평균 + ATR SL'

K_BB_BOUNCE      = '평균 회귀/볼린저 밴드 반등'
K_RSI_DIV        = '평균 회귀/RSI 다이버전스'
K_KELTNER        = '평균 회귀/켈트너 채널 반등'

K_MACD           = '모멘텀/MACD 크로스'
K_RSI_MOM        = '모멘텀/RSI 모멘텀'
K_STOCH          = '모멘텀/스토캐스틱 모멘텀'

K_VOL_BREAKOUT   = '변동성 기반/변동성 돌파 (래리 윌리엄스)'
K_ATR_CHANNEL    = '변동성 기반/ATR 채널 브레이크아웃'
K_LOW_VOL_ADX    = '변동성 기반/저변동성 필터 + ADX'

K_SR_BREAKOUT    = '시장 구조/지지/저항 브레이크아웃'
K_VOL_CONFIRM    = '시장 구조/거래량 확인 진입'
K_MULTI_TF       = '시장 구조/멀티 타임프레임 확인'

STRATEGY_EFFECTIVE_PARAM_KEYS = {
    K_ADX_EMA: {
        'indicator_period',
        'adx_threshold',
        'trend_tp',
        'trend_sl',
        'rsi_long_entry',
        'rsi_short_entry',
        'use_candle_filter',
    },
    K_EMA_CROSS: {
        'indicator_period',
        'adx_threshold',
        'trend_tp',
        'trend_sl',
        'ema_short',
        'ema_long',
    },
    K_SUPERTREND: {
        'indicator_period',
        'trend_tp',
        'trend_sl',
        'st_multiplier',
    },
    K_DUAL_EMA_ATR: {
        'indicator_period',
        'trend_tp',
        'ema_short',
        'ema_long',
        'atr_sl_mult',
        'use_candle_filter',
    },
    K_BB_BOUNCE: {
        'indicator_period',
        'rsi_long_entry',
        'rsi_short_entry',
        'use_candle_filter',
        'box_sl_buffer',
        'box_min_tp_dist',
        'bb_multiplier',
    },
    K_RSI_DIV: {
        'indicator_period',
        'trend_tp',
        'trend_sl',
        'div_swing_order',
        'div_lookback',
        'div_cooldown',
    },
    K_KELTNER: {
        'indicator_period',
        'rsi_long_entry',
        'rsi_short_entry',
        'use_candle_filter',
        'box_sl_buffer',
        'box_min_tp_dist',
        'kc_multiplier',
    },
    K_MACD: {
        'indicator_period',
        'adx_threshold',
        'trend_tp',
        'trend_sl',
        'macd_fast',
        'macd_slow',
        'macd_signal_period',
    },
    K_RSI_MOM: {
        'indicator_period',
        'adx_threshold',
        'trend_tp',
        'trend_sl',
    },
    K_STOCH: {
        'indicator_period',
        'trend_tp',
        'trend_sl',
        'stoch_k',
        'stoch_d',
        'stoch_ob',
        'stoch_os',
    },
    K_VOL_BREAKOUT: {
        'indicator_period',
        'trend_tp',
        'trend_sl',
        'vb_k',
    },
    K_ATR_CHANNEL: {
        'indicator_period',
        'trend_tp',
        'trend_sl',
        'atr_ch_mult',
    },
    K_LOW_VOL_ADX: {
        'indicator_period',
        'trend_tp',
        'trend_sl',
        'use_candle_filter',
        'atr_low_pct',
    },
    K_SR_BREAKOUT: {
        'indicator_period',
        'adx_threshold',
        'trend_tp',
        'trend_sl',
        'dc_period',
    },
    K_VOL_CONFIRM: {
        'indicator_period',
        'adx_threshold',
        'trend_tp',
        'trend_sl',
        'rsi_long_entry',
        'rsi_short_entry',
        'use_candle_filter',
        'vol_mult',
    },
}


def get_strategy_effective_param_keys(strategy_key: str) -> set[str]:
    return set(STRATEGY_EFFECTIVE_PARAM_KEYS.get(strategy_key, set()))


def get_effective_config_keys(config: dict) -> set[str]:
    cfg = dict(config or {})
    keys = set(COMMON_CONFIG_KEYS) | set(CONFIG_METADATA_KEYS)
    if cfg.get('use_integrated_mode', False) or cfg.get('strategy_key') == 'INTEGRATED_MODE':
        keys |= REGIME_CONFIG_KEYS
        keys |= get_strategy_effective_param_keys(cfg.get('trend_strategy_key', ''))
        keys |= get_strategy_effective_param_keys(cfg.get('box_strategy_key', ''))
    else:
        strategy_key = (
            cfg.get('strategy_key')
            or cfg.get('trend_strategy_key')
            or cfg.get('box_strategy_key')
            or K_ADX_EMA
        )
        keys |= get_strategy_effective_param_keys(strategy_key)
    return keys


def normalize_strategy_config(config: dict, *, include_metadata: bool = True) -> dict:
    cfg = dict(config or {})
    raw_input_keys = set(cfg.keys())

    if not cfg.get('strategy_key') and not cfg.get('use_integrated_mode', False):
        cfg['strategy_key'] = (
            cfg.get('trend_strategy_key')
            or cfg.get('box_strategy_key')
            or K_ADX_EMA
        )

    timeframe = cfg.get('timeframe', '15m')
    defaults = REGIME_TIMEFRAME_DEFAULTS.get(timeframe, REGIME_TIMEFRAME_DEFAULTS['15m'])
    for key, value in defaults.items():
        cfg.setdefault(key, value)

    effective_keys = get_effective_config_keys(cfg)
    if not include_metadata:
        effective_keys -= CONFIG_METADATA_KEYS

    normalized = {key: cfg[key] for key in effective_keys if key in cfg}
    normalized['effective_param_keys'] = sorted(
        key for key in normalized.keys()
        if key not in CONFIG_METADATA_KEYS and key not in {'effective_param_keys', 'ignored_param_keys'}
    )

    ignored_keys = sorted(
        key for key in raw_input_keys
        if key not in effective_keys and key not in CONFIG_METADATA_KEYS
    )
    if include_metadata and ignored_keys:
        normalized['ignored_param_keys'] = ignored_keys
    elif include_metadata and 'ignored_param_keys' in cfg:
        normalized['ignored_param_keys'] = cfg['ignored_param_keys']

    return normalized


# ──────────────────────────────────────────────────────────────
# 공개 인터페이스
# ──────────────────────────────────────────────────────────────

def get_signal(curr: Any, prev: Any, config: dict) -> dict:
    """
    단일 캔들 시점의 진입 시그널을 반환한다.

    Parameters
    ----------
    curr   : 현재 캔들 (pandas Series 또는 dict — indicators.py 컬럼 포함)
    prev   : 직전 캔들 (캔들 방향 필터용)
    config : bot_config.json 또는 백테스트 params dict

    Returns
    -------
    dict with keys: signal, tp_val, sl_val, tp_p, sl_p, reason, skip_reason
    """
    strategy_key = config.get('strategy_key', K_ADX_EMA)
    regime, _ = classify_regime(curr, config)
    tag = '[TREND_MODE]' if regime == 'TREND' else '[BOX_MODE]'

    if config.get('use_integrated_mode', False) or strategy_key == 'INTEGRATED_MODE':
        return _integrated_mode(curr, prev, config)

    # 전략별 함수 디스패치 테이블
    _dispatch = {
        K_ADX_EMA:      _adx_ema,
        K_EMA_CROSS:    _ema_cross,
        K_SUPERTREND:   _supertrend,
        K_DUAL_EMA_ATR: _dual_ema_atr,
        K_BB_BOUNCE:    _bb_bounce,
        K_KELTNER:      _keltner,
        K_RSI_MOM:      _rsi_momentum,
        K_MACD:         _macd_cross,
        K_STOCH:        _stochastic,
        K_VOL_BREAKOUT: _vol_breakout,
        K_ATR_CHANNEL:  _atr_channel,
        K_LOW_VOL_ADX:  _low_vol_adx,
        K_SR_BREAKOUT:  _sr_breakout,
        K_VOL_CONFIRM:  _vol_confirm,
        K_RSI_DIV:      _rsi_divergence,   # ✅ 구현 완료
        # K_MULTI_TF — 별도 API 호출 필요, 미구현
    }

    fn = _dispatch.get(strategy_key)
    if fn is None:
        return _no_signal(f'미구현 전략: {strategy_key}')

    result = fn(curr, prev, config)
    result['regime'] = regime
    if result.get('signal'):
        reason = result.get('reason', '')
        if tag not in reason:
            result['reason'] = f'{tag} {reason}'.strip()
    elif result.get('skip_reason'):
        result['skip_reason'] = f'{tag} {result["skip_reason"]}'
    return result


def classify_regime(curr: Any, config: dict) -> tuple[str, dict]:
    """
    타임프레임별 기본 규칙과 임계값을 사용해 레짐을 판정한다.
    사용 가능한 규칙:
      - or_any_1: 4개 조건 중 하나라도 만족하면 TREND
      - at_least_2: 4개 조건 중 2개 이상 만족하면 TREND
      - at_least_3: 4개 조건 중 3개 이상 만족하면 TREND
      - box_bias_strict: ADX/DX 또는 핵심 3개 조합일 때만 TREND
      - adx_dx_only: ADX와 DX가 동시에 강할 때만 TREND
      - adx_dx_core: ADX/DX 핵심 조합 중심으로 TREND
    """
    adx = _g(curr, 'adx')
    di_gap = _g(curr, 'di_gap')
    dx = _g(curr, 'dx')
    tr = _g(curr, 'tr')
    atr = _g(curr, 'atr')

    resolved = _resolve_regime_config(config)
    adx_threshold = resolved['adx_threshold']
    di_gap_threshold = resolved['di_gap_threshold']
    dx_threshold = resolved['dx_threshold']
    tr_multiplier = resolved['tr_multiplier']
    regime_rule = resolved['regime_rule']

    reasons = {
        'adx': adx > adx_threshold,
        'di_gap': di_gap > di_gap_threshold,
        'dx': dx > dx_threshold,
        'tr': tr > atr * tr_multiplier if atr == atr else False,
    }
    reason_count = sum(int(hit) for hit in reasons.values())

    if regime_rule == 'at_least_2':
        is_trend = reason_count >= 2
    elif regime_rule == 'at_least_3':
        is_trend = reason_count >= 3
    elif regime_rule == 'core_2_of_3_plus_tr_support':
        core_count = int(reasons['adx']) + int(reasons['di_gap']) + int(reasons['dx'])
        is_trend = core_count >= 2 or ((reasons['adx'] or reasons['dx']) and reasons['tr'])
    elif regime_rule == 'tr_cannot_be_alone':
        is_trend = reasons['adx'] or reasons['di_gap'] or reasons['dx']
    elif regime_rule == 'box_bias_strict':
        core_count = int(reasons['adx']) + int(reasons['di_gap']) + int(reasons['dx'])
        is_trend = (
            (reasons['adx'] and reasons['dx'])
            or core_count >= 3
            or ((reasons['adx'] or reasons['dx']) and reasons['di_gap'] and reasons['tr'])
        )
    elif regime_rule == 'adx_dx_only':
        is_trend = reasons['adx'] and reasons['dx']
    elif regime_rule == 'adx_dx_core':
        is_trend = (
            (reasons['adx'] and reasons['dx'])
            or (reasons['adx'] and reasons['di_gap'])
            or (reasons['di_gap'] and reasons['dx'] and reasons['tr'])
        )
    else:
        regime_rule = 'or_any_1'
        is_trend = any(reasons.values())

    regime = 'TREND' if is_trend else 'BOX'
    detail = _build_regime_detail(
        adx=adx,
        di_gap=di_gap,
        dx=dx,
        tr=tr,
        atr=atr,
        resolved=resolved,
        reasons=reasons,
        reason_count=reason_count,
        regime=regime,
    )
    reasons['count'] = reason_count
    reasons['rule'] = regime_rule
    reasons['rule_label'] = REGIME_RULE_LABELS.get(regime_rule, regime_rule)
    reasons.update(detail)
    return regime, reasons


def _resolve_regime_config(config: dict) -> dict:
    timeframe = config.get('timeframe', '15m')
    defaults = REGIME_TIMEFRAME_DEFAULTS.get(timeframe, REGIME_TIMEFRAME_DEFAULTS['15m'])
    return {
        'regime_rule': str(config.get('regime_rule', defaults['regime_rule'])),
        'adx_threshold': float(config.get('adx_threshold', defaults['adx_threshold'])),
        'di_gap_threshold': float(config.get('di_gap_threshold', defaults['di_gap_threshold'])),
        'dx_threshold': float(config.get('dx_threshold', defaults['dx_threshold'])),
        'tr_multiplier': float(config.get('tr_multiplier', defaults['tr_multiplier'])),
    }


def _build_regime_detail(
    *,
    adx: float,
    di_gap: float,
    dx: float,
    tr: float,
    atr: float,
    resolved: dict,
    reasons: dict,
    reason_count: int,
    regime: str,
) -> dict:
    rule = resolved['regime_rule']
    tr_threshold = atr * resolved['tr_multiplier'] if atr == atr else float('nan')

    condition_meta = {
        'adx': {
            'label': 'ADX',
            'value': _round_or_none(adx),
            'threshold': _round_or_none(resolved['adx_threshold']),
            'hit': bool(reasons['adx']),
            'gap': _round_or_none(adx - resolved['adx_threshold']),
        },
        'di_gap': {
            'label': 'DI Gap',
            'value': _round_or_none(di_gap),
            'threshold': _round_or_none(resolved['di_gap_threshold']),
            'hit': bool(reasons['di_gap']),
            'gap': _round_or_none(di_gap - resolved['di_gap_threshold']),
        },
        'dx': {
            'label': 'DX',
            'value': _round_or_none(dx),
            'threshold': _round_or_none(resolved['dx_threshold']),
            'hit': bool(reasons['dx']),
            'gap': _round_or_none(dx - resolved['dx_threshold']),
        },
        'tr': {
            'label': 'TR',
            'value': _round_or_none(tr),
            'threshold': _round_or_none(tr_threshold),
            'hit': bool(reasons['tr']),
            'gap': _round_or_none(tr - tr_threshold) if tr_threshold == tr_threshold else None,
        },
    }

    active_conditions = [
        meta['label'] for meta in condition_meta.values() if meta['hit']
    ]
    inactive_conditions = [
        meta['label'] for meta in condition_meta.values() if not meta['hit']
    ]

    matched_patterns = []
    if reasons['adx'] and reasons['dx']:
        matched_patterns.append('ADX + DX')
    if reasons['adx'] and reasons['di_gap']:
        matched_patterns.append('ADX + DI Gap')
    if reasons['di_gap'] and reasons['dx'] and reasons['tr']:
        matched_patterns.append('DI Gap + DX + TR')

    score = _compute_regime_score(rule, reason_count, matched_patterns)
    confidence, confidence_label, state = _compute_regime_state(
        rule=rule,
        reason_count=reason_count,
        regime=regime,
        matched_patterns=matched_patterns,
    )

    if active_conditions:
        summary = f"{', '.join(active_conditions)} 조건이 활성화되어 {regime}로 판정"
    else:
        summary = f"활성 조건이 없어 {regime}로 판정"

    if state == 'transition':
        summary += ' (경계 구간)'

    return {
        'score': score,
        'confidence': confidence,
        'confidence_label': confidence_label,
        'state': state,
        'summary': summary,
        'transition_risk': round(1.0 - confidence, 2),
        'active_conditions': active_conditions,
        'inactive_conditions': inactive_conditions,
        'matched_patterns': matched_patterns,
        'condition_values': condition_meta,
    }


def _compute_regime_score(rule: str, reason_count: int, matched_patterns: list[str]) -> float:
    base_score = float(reason_count) / 4.0 * 100.0
    if rule in {'adx_dx_core', 'core_2_of_3_plus_tr_support', 'box_bias_strict', 'adx_dx_only'}:
        base_score += min(len(matched_patterns), 2) * 12.5
    return round(max(0.0, min(100.0, base_score)), 1)


def _compute_regime_state(
    *,
    rule: str,
    reason_count: int,
    regime: str,
    matched_patterns: list[str],
) -> tuple[float, str, str]:
    if rule == 'at_least_2':
        if reason_count in (1, 2):
            state = 'transition'
        elif reason_count == 4 or (reason_count == 0 and regime == 'BOX'):
            state = 'strong'
        else:
            state = 'confirmed'
    elif rule == 'at_least_3':
        if reason_count in (2, 3):
            state = 'transition'
        elif reason_count == 4 or (reason_count <= 1 and regime == 'BOX'):
            state = 'strong'
        else:
            state = 'confirmed'
    elif rule == 'core_2_of_3_plus_tr_support':
        if regime == 'TREND':
            state = 'strong' if reason_count >= 3 or len(matched_patterns) >= 2 else 'confirmed'
        elif reason_count >= 2:
            state = 'transition'
        else:
            state = 'confirmed'
    elif rule == 'tr_cannot_be_alone':
        if regime == 'BOX':
            state = 'strong' if reason_count <= 1 else 'confirmed'
        elif reason_count == 1:
            state = 'transition'
        elif reason_count >= 3:
            state = 'strong'
        else:
            state = 'confirmed'
    elif rule == 'box_bias_strict':
        if regime == 'TREND':
            state = 'strong' if reason_count >= 3 or len(matched_patterns) >= 2 else 'confirmed'
        elif reason_count >= 2:
            state = 'transition'
        else:
            state = 'strong' if reason_count <= 1 else 'confirmed'
    elif rule == 'adx_dx_only':
        if regime == 'TREND':
            state = 'strong' if reason_count >= 3 else 'confirmed'
        elif reason_count >= 1:
            state = 'transition'
        else:
            state = 'strong'
    elif rule == 'adx_dx_core':
        if regime == 'TREND':
            state = 'strong' if reason_count >= 3 or len(matched_patterns) >= 2 else 'confirmed'
        elif reason_count >= 2:
            state = 'transition'
        else:
            state = 'confirmed'
    else:
        if regime == 'BOX':
            state = 'strong' if reason_count == 0 else 'confirmed'
        elif reason_count == 1:
            state = 'transition'
        elif reason_count >= 3:
            state = 'strong'
        else:
            state = 'confirmed'

    confidence_map = {
        'transition': (0.55, 'Low'),
        'confirmed': (0.75, 'Medium'),
        'strong': (0.9, 'High'),
    }
    confidence, label = confidence_map[state]
    return confidence, label, state


def _integrated_mode(curr: Any, prev: Any, config: dict) -> dict:
    """
    통합 모드:
    ADX 임계값 기준으로 현재 캔들의 레짐을 판정한 뒤,
    TREND/BOX 각각에 연결된 전략으로 진입 시그널을 위임한다.
    """
    regime, _ = classify_regime(curr, config)
    is_trend = regime == 'TREND'

    strategy_key = (
        config.get('trend_strategy_key', K_ADX_EMA)
        if is_trend else
        config.get('box_strategy_key', K_BB_BOUNCE)
    )

    tag = '[TREND_MODE]' if is_trend else '[BOX_MODE]'
    fn = {
        K_ADX_EMA:      _adx_ema,
        K_EMA_CROSS:    _ema_cross,
        K_SUPERTREND:   _supertrend,
        K_DUAL_EMA_ATR: _dual_ema_atr,
        K_BB_BOUNCE:    _bb_bounce,
        K_KELTNER:      _keltner,
        K_RSI_MOM:      _rsi_momentum,
        K_MACD:         _macd_cross,
        K_STOCH:        _stochastic,
        K_VOL_BREAKOUT: _vol_breakout,
        K_ATR_CHANNEL:  _atr_channel,
        K_LOW_VOL_ADX:  _low_vol_adx,
        K_SR_BREAKOUT:  _sr_breakout,
        K_VOL_CONFIRM:  _vol_confirm,
        K_RSI_DIV:      _rsi_divergence,
    }.get(strategy_key)

    if fn is None:
        return _no_signal(f'{tag} 미구현 전략: {strategy_key}')

    sub_config = dict(config)
    sub_config['strategy_key'] = strategy_key
    result = fn(curr, prev, sub_config)
    if is_trend and config.get('invert_trend_signal', False):
        result = _invert_fixed_trend_signal(curr, result, config)
    result['regime'] = regime

    if result.get('signal'):
        reason = result.get('reason', '')
        if tag not in reason:
            result['reason'] = f'{tag} {reason}'.strip()
    elif result.get('skip_reason'):
        result['skip_reason'] = f'{tag} {result["skip_reason"]}'

    return result


# ──────────────────────────────────────────────────────────────
# 공통 헬퍼
# ──────────────────────────────────────────────────────────────

def _g(row: Any, key: str) -> float:
    """pandas Series와 dict 모두에서 float 값 추출"""
    try:
        return float(row[key])
    except (KeyError, TypeError):
        return float('nan')


def _round_or_none(value: float, digits: int = 2) -> float | None:
    if value != value:
        return None
    return round(float(value), digits)


def _result(signal, tp_val, sl_val, reason, curr_p=None) -> dict:
    """
    정상 진입 시그널 결과 딕셔너리 생성.
    tp_p / sl_p는 entry(curr_p) 기준 비율이다.
    BOX 전략처럼 tp_val이 entry에서 반대 방향에 있는 경우도 올바르게 계산한다.
    """
    if curr_p is None or curr_p == 0:
        tp_p = sl_p = 0.0
    else:
        # tp_p: entry → tp 방향의 가격 변화율 (항상 양수)
        # sl_p: entry → sl 방향의 가격 변화율 (항상 양수)
        tp_p = abs(tp_val - curr_p) / curr_p
        sl_p = abs(sl_val - curr_p) / curr_p

    return {
        'signal': signal, 'tp_val': tp_val, 'sl_val': sl_val,
        'tp_p': tp_p, 'sl_p': sl_p,
        'reason': reason, 'skip_reason': '',
    }


def _no_signal(reason: str = '') -> dict:
    """시그널 없음"""
    return {
        'signal': None, 'tp_val': 0.0, 'sl_val': 0.0,
        'tp_p': 0.0, 'sl_p': 0.0,
        'reason': '', 'skip_reason': reason,
    }


def _candle_ok(prev: Any, direction: str, use_filter: bool) -> bool:
    """캔들 방향 필터: use_filter=False면 항상 통과"""
    if not use_filter:
        return True
    prev_close = _g(prev, 'close')
    prev_open  = _g(prev, 'open')
    if direction == 'LONG':
        return prev_close > prev_open   # 양봉
    else:
        return prev_close < prev_open   # 음봉


def _fixed_tp_sl(curr_p: float, tp_rate: float, sl_rate: float,
                 signal: str) -> tuple[float, float]:
    """고정 비율 TP/SL 계산"""
    if signal == 'LONG':
        return curr_p * (1 + tp_rate), curr_p * (1 - sl_rate)
    else:
        return curr_p * (1 - tp_rate), curr_p * (1 + sl_rate)


def _invert_fixed_trend_signal(curr: Any, result: dict, config: dict) -> dict:
    """실험용: TREND 신호의 방향만 반전하고 기존 trend TP/SL 비율을 유지한다."""
    signal = result.get('signal')
    if signal not in {'LONG', 'SHORT'}:
        return result

    curr_p = _g(curr, 'close')
    inverted = 'SHORT' if signal == 'LONG' else 'LONG'
    tp_r = float(config.get('trend_tp', 0.015))
    sl_r = float(config.get('trend_sl', 0.007))
    tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, inverted)
    reason = result.get('reason', '')
    return _result(
        inverted,
        tp,
        sl,
        f'[INVERTED_TREND] {signal}->{inverted} {reason}'.strip(),
        curr_p,
    )


# ──────────────────────────────────────────────────────────────
# 1. ADX + EMA 추세 진입  (기존 봇 TREND 모드)
# ──────────────────────────────────────────────────────────────

def _adx_ema(curr, prev, cfg) -> dict:
    curr_p     = _g(curr, 'close')
    adx        = _g(curr, 'adx')
    rsi        = _g(curr, 'rsi')
    ema20      = _g(curr, 'ema20')
    threshold  = float(cfg.get('adx_threshold',   20))
    rsi_long   = float(cfg.get('rsi_long_entry',  30))
    rsi_short  = float(cfg.get('rsi_short_entry', 65))
    tp_r       = float(cfg.get('trend_tp', 0.007))
    sl_r       = float(cfg.get('trend_sl', 0.007))
    use_cf     = bool(cfg.get('use_candle_filter', True))

    if adx <= threshold:
        return _no_signal(f'ADX {adx:.1f} ≤ {threshold} (BOX 레짐)')

    if curr_p > ema20 and rsi > rsi_long and _candle_ok(prev, 'LONG', use_cf):
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'LONG')
        return _result('LONG', tp, sl,
                       f'[ADX+EMA] 상승 추세 | ADX={adx:.1f} RSI={rsi:.1f}', curr_p)

    if curr_p < ema20 and rsi < rsi_short and _candle_ok(prev, 'SHORT', use_cf):
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'SHORT')
        return _result('SHORT', tp, sl,
                       f'[ADX+EMA] 하락 추세 | ADX={adx:.1f} RSI={rsi:.1f}', curr_p)

    return _no_signal()


# ──────────────────────────────────────────────────────────────
# 2. EMA 크로스오버
# ──────────────────────────────────────────────────────────────

def _ema_cross(curr, prev, cfg) -> dict:
    curr_p    = _g(curr, 'close')
    adx       = _g(curr, 'adx')
    rsi       = _g(curr, 'rsi')
    cross_up  = bool(_g(curr, 'ema_cross_up'))
    cross_dn  = bool(_g(curr, 'ema_cross_down'))
    threshold = float(cfg.get('adx_threshold', 20))
    tp_r      = float(cfg.get('trend_tp', 0.020))
    sl_r      = float(cfg.get('trend_sl', 0.008))

    if adx <= threshold:
        return _no_signal(f'ADX {adx:.1f} ≤ {threshold}')

    if cross_up and rsi > 50:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'LONG')
        return _result('LONG', tp, sl,
                       f'[EMA크로스] 골든크로스 | ADX={adx:.1f} RSI={rsi:.1f}', curr_p)

    if cross_dn and rsi < 50:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'SHORT')
        return _result('SHORT', tp, sl,
                       f'[EMA크로스] 데드크로스 | ADX={adx:.1f} RSI={rsi:.1f}', curr_p)

    return _no_signal()


# ──────────────────────────────────────────────────────────────
# 3. 슈퍼트렌드
# ──────────────────────────────────────────────────────────────

def _supertrend(curr, prev, cfg) -> dict:
    curr_p   = _g(curr, 'close')
    rsi      = _g(curr, 'rsi')
    cross_up = bool(_g(curr, 'st_cross_up'))
    cross_dn = bool(_g(curr, 'st_cross_down'))
    tp_r     = float(cfg.get('trend_tp', 0.018))
    sl_r     = float(cfg.get('trend_sl', 0.008))

    if cross_up and rsi > 50:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'LONG')
        return _result('LONG', tp, sl,
                       f'[슈퍼트렌드] 상승 전환 | RSI={rsi:.1f}', curr_p)

    if cross_dn and rsi < 50:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'SHORT')
        return _result('SHORT', tp, sl,
                       f'[슈퍼트렌드] 하락 전환 | RSI={rsi:.1f}', curr_p)

    return _no_signal()


# ──────────────────────────────────────────────────────────────
# 4. 이중 이동평균 + ATR SL  (동적 SL)
# ──────────────────────────────────────────────────────────────

def _dual_ema_atr(curr, prev, cfg) -> dict:
    curr_p   = _g(curr, 'close')
    ema_short_p = int(cfg.get('ema_short', 20))
    ema_long_p  = int(cfg.get('ema_long', 50))
    ema_short_v = _g(curr, f'ema{ema_short_p}')
    ema_long_v  = _g(curr, f'ema{ema_long_p}')
    atr      = _g(curr, 'atr')
    tp_r     = float(cfg.get('trend_tp',    0.020))
    atr_mult = float(cfg.get('atr_sl_mult', 2.0))
    use_cf   = bool(cfg.get('use_candle_filter', True))

    if ema_short_v != ema_short_v or ema_long_v != ema_long_v:
        return _no_signal('EMA 계산값 없음')

    if ema_short_p >= ema_long_p:
        return _no_signal(f'EMA 기간 오류: short({ema_short_p}) >= long({ema_long_p})')

    if ema_short_v > ema_long_v and curr_p > ema_short_v and _candle_ok(prev, 'LONG', use_cf):
        tp = curr_p * (1 + tp_r)
        sl = curr_p - atr * atr_mult          # 동적 SL
        if sl >= curr_p:                       # ATR 이상치 방어
            return _no_signal('ATR SL 계산 오류')
        return _result('LONG', tp, sl,
                       f'[이중EMA+ATR] 상승 | EMA{ema_short_p}>{ema_short_v:.0f} > EMA{ema_long_p}', curr_p)

    if ema_short_v < ema_long_v and curr_p < ema_short_v and _candle_ok(prev, 'SHORT', use_cf):
        tp = curr_p * (1 - tp_r)
        sl = curr_p + atr * atr_mult
        if sl <= curr_p:
            return _no_signal('ATR SL 계산 오류')
        return _result('SHORT', tp, sl,
                       f'[이중EMA+ATR] 하락 | EMA{ema_short_p}<{ema_short_v:.0f} < EMA{ema_long_p}', curr_p)

    return _no_signal()


# ──────────────────────────────────────────────────────────────
# 5. 볼린저 밴드 반등  (기존 봇 BOX 모드)
# ──────────────────────────────────────────────────────────────

def _bb_bounce(curr, prev, cfg) -> dict:
    curr_p    = _g(curr, 'close')
    rsi       = _g(curr, 'rsi')
    bb_upper  = _g(curr, 'bb_upper')
    bb_lower  = _g(curr, 'bb_lower')
    bb_mid    = _g(curr, 'bb_mid')
    bb_w      = bb_upper - bb_lower
    rsi_long  = float(cfg.get('rsi_long_entry',   30))
    rsi_short = float(cfg.get('rsi_short_entry',  65))
    sl_buf    = float(cfg.get('box_sl_buffer',    0.05))
    min_dist  = float(cfg.get('box_min_tp_dist',  0.006))
    use_cf    = bool(cfg.get('use_candle_filter', True))

    tp_dist = abs(bb_mid - curr_p) / curr_p if curr_p > 0 else 0
    if tp_dist < min_dist:
        return _no_signal(f'BB TP 거리 {tp_dist*100:.2f}% < {min_dist*100:.1f}%')

    if curr_p < bb_lower and rsi < rsi_long and _candle_ok(prev, 'LONG', use_cf):
        tp = bb_mid
        sl = bb_lower - bb_w * sl_buf
        if sl >= curr_p:   # SL이 entry보다 위 → 버퍼가 너무 작음, 기각
            return _no_signal(f'BB LONG SL({sl:.0f}) ≥ entry({curr_p:.0f}), box_sl_buffer 너무 작음')
        return _result('LONG', tp, sl,
                       f'[BB반등] 하단 이탈+과매도 | RSI={rsi:.1f}', curr_p)

    if curr_p > bb_upper and rsi > rsi_short and _candle_ok(prev, 'SHORT', use_cf):
        tp = bb_mid
        sl = bb_upper + bb_w * sl_buf
        if sl <= curr_p:   # SL이 entry보다 아래 → 기각
            return _no_signal(f'BB SHORT SL({sl:.0f}) ≤ entry({curr_p:.0f}), box_sl_buffer 너무 작음')
        return _result('SHORT', tp, sl,
                       f'[BB반등] 상단 이탈+과매수 | RSI={rsi:.1f}', curr_p)

    return _no_signal()


# ──────────────────────────────────────────────────────────────
# 6. 켈트너 채널 반등
# ──────────────────────────────────────────────────────────────

def _keltner(curr, prev, cfg) -> dict:
    curr_p    = _g(curr, 'close')
    rsi       = _g(curr, 'rsi')
    kc_upper  = _g(curr, 'kc_upper')
    kc_lower  = _g(curr, 'kc_lower')
    kc_mid    = _g(curr, 'kc_mid')    # = ema20
    atr       = _g(curr, 'atr')
    rsi_long  = float(cfg.get('rsi_long_entry',  30))
    rsi_short = float(cfg.get('rsi_short_entry', 65))
    sl_buf    = float(cfg.get('box_sl_buffer',   0.05))
    min_dist  = float(cfg.get('box_min_tp_dist', 0.005))
    use_cf    = bool(cfg.get('use_candle_filter', True))

    tp_dist = abs(kc_mid - curr_p) / curr_p if curr_p > 0 else 0
    if tp_dist < min_dist:
        return _no_signal(f'KC TP 거리 {tp_dist*100:.2f}% < {min_dist*100:.1f}%')

    if curr_p < kc_lower and rsi < rsi_long and _candle_ok(prev, 'LONG', use_cf):
        tp = kc_mid
        sl = kc_lower - atr * sl_buf
        if sl >= curr_p:
            return _no_signal(f'KC LONG SL({sl:.0f}) ≥ entry({curr_p:.0f}), box_sl_buffer 너무 작음')
        return _result('LONG', tp, sl,
                       f'[켈트너] 하단 이탈 | RSI={rsi:.1f}', curr_p)

    if curr_p > kc_upper and rsi > rsi_short and _candle_ok(prev, 'SHORT', use_cf):
        tp = kc_mid
        sl = kc_upper + atr * sl_buf
        if sl <= curr_p:
            return _no_signal(f'KC SHORT SL({sl:.0f}) ≤ entry({curr_p:.0f}), box_sl_buffer 너무 작음')
        return _result('SHORT', tp, sl,
                       f'[켈트너] 상단 이탈 | RSI={rsi:.1f}', curr_p)

    return _no_signal()


# ──────────────────────────────────────────────────────────────
# 7. RSI 모멘텀  (RSI 50 돌파)
# ──────────────────────────────────────────────────────────────

def _rsi_momentum(curr, prev, cfg) -> dict:
    curr_p    = _g(curr, 'close')
    adx       = _g(curr, 'adx')
    rsi       = _g(curr, 'rsi')
    rsi_prev  = _g(prev, 'rsi')
    ema20     = _g(curr, 'ema20')
    threshold = float(cfg.get('adx_threshold', 22))
    tp_r      = float(cfg.get('trend_tp', 0.015))
    sl_r      = float(cfg.get('trend_sl', 0.007))

    if adx <= threshold:
        return _no_signal(f'ADX {adx:.1f} ≤ {threshold}')

    # RSI 50 상향 돌파: 이전 봉 RSI < 50, 현재 봉 RSI >= 50
    rsi_cross_up   = rsi >= 50 and rsi_prev < 50
    rsi_cross_down = rsi <= 50 and rsi_prev > 50

    if rsi_cross_up and curr_p > ema20:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'LONG')
        return _result('LONG', tp, sl,
                       f'[RSI모멘텀] RSI 50 상향 돌파 | ADX={adx:.1f}', curr_p)

    if rsi_cross_down and curr_p < ema20:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'SHORT')
        return _result('SHORT', tp, sl,
                       f'[RSI모멘텀] RSI 50 하향 돌파 | ADX={adx:.1f}', curr_p)

    return _no_signal()


# ──────────────────────────────────────────────────────────────
# 8. MACD 크로스
# ──────────────────────────────────────────────────────────────

def _macd_cross(curr, prev, cfg) -> dict:
    curr_p   = _g(curr, 'close')
    adx      = _g(curr, 'adx')
    macd     = _g(curr, 'macd')
    cross_up = bool(_g(curr, 'macd_cross_up'))
    cross_dn = bool(_g(curr, 'macd_cross_down'))
    threshold= float(cfg.get('adx_threshold', 20))
    tp_r     = float(cfg.get('trend_tp', 0.018))
    sl_r     = float(cfg.get('trend_sl', 0.008))

    if adx <= threshold:
        return _no_signal(f'ADX {adx:.1f} ≤ {threshold}')

    if cross_up and macd > 0:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'LONG')
        return _result('LONG', tp, sl,
                       f'[MACD] 골든크로스 (MACD>0) | ADX={adx:.1f}', curr_p)

    if cross_dn and macd < 0:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'SHORT')
        return _result('SHORT', tp, sl,
                       f'[MACD] 데드크로스 (MACD<0) | ADX={adx:.1f}', curr_p)

    return _no_signal()


# ──────────────────────────────────────────────────────────────
# 9. 스토캐스틱 모멘텀
# ──────────────────────────────────────────────────────────────

def _stochastic(curr, prev, cfg) -> dict:
    curr_p   = _g(curr, 'close')
    stoch_k  = _g(curr, 'stoch_k')
    cross_up = bool(_g(curr, 'stoch_cross_up'))
    cross_dn = bool(_g(curr, 'stoch_cross_down'))
    ob       = float(cfg.get('stoch_ob', 80))
    os_      = float(cfg.get('stoch_os', 20))
    tp_r     = float(cfg.get('trend_tp', 0.012))
    sl_r     = float(cfg.get('trend_sl', 0.006))

    if cross_up and stoch_k < os_:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'LONG')
        return _result('LONG', tp, sl,
                       f'[스토캐스틱] %K 과매도 탈출 | K={stoch_k:.1f}', curr_p)

    if cross_dn and stoch_k > ob:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'SHORT')
        return _result('SHORT', tp, sl,
                       f'[스토캐스틱] %K 과매수 이탈 | K={stoch_k:.1f}', curr_p)

    return _no_signal()


# ──────────────────────────────────────────────────────────────
# 10. 변동성 돌파 (래리 윌리엄스)
# ──────────────────────────────────────────────────────────────

def _vol_breakout(curr, prev, cfg) -> dict:
    curr_p = _g(curr, 'close')
    open_  = _g(curr, 'open')
    atr    = _g(curr, 'atr')
    vb_k   = float(cfg.get('vb_k',     0.5))
    tp_r   = float(cfg.get('trend_tp', 0.020))
    sl_r   = float(cfg.get('trend_sl', 0.010))

    target_up   = open_ + atr * vb_k
    target_down = open_ - atr * vb_k

    if curr_p > target_up:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'LONG')
        return _result('LONG', tp, sl,
                       f'[변동성돌파] 상방 | 기준={target_up:.0f}', curr_p)

    if curr_p < target_down:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'SHORT')
        return _result('SHORT', tp, sl,
                       f'[변동성돌파] 하방 | 기준={target_down:.0f}', curr_p)

    return _no_signal()


# ──────────────────────────────────────────────────────────────
# 11. ATR 채널 브레이크아웃
# ──────────────────────────────────────────────────────────────

def _atr_channel(curr, prev, cfg) -> dict:
    curr_p   = _g(curr, 'close')
    ema20    = _g(curr, 'ema20')
    atr      = _g(curr, 'atr')
    mult     = float(cfg.get('atr_ch_mult', 1.5))
    tp_r     = float(cfg.get('trend_tp',    0.018))
    sl_r     = float(cfg.get('trend_sl',    0.008))

    ch_upper = ema20 + atr * mult
    ch_lower = ema20 - atr * mult

    if curr_p > ch_upper:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'LONG')
        return _result('LONG', tp, sl,
                       f'[ATR채널] 상단 돌파 | 채널={ch_upper:.0f}', curr_p)

    if curr_p < ch_lower:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'SHORT')
        return _result('SHORT', tp, sl,
                       f'[ATR채널] 하단 돌파 | 채널={ch_lower:.0f}', curr_p)

    return _no_signal()


# ──────────────────────────────────────────────────────────────
# 12. 저변동성 필터 + ADX
# ATR이 20봉 평균보다 낮은 '수축 구간' 이후 ADX가 상승 전환할 때 진입
# ──────────────────────────────────────────────────────────────

def _low_vol_adx(curr, prev, cfg) -> dict:
    curr_p      = _g(curr, 'close')
    atr         = _g(curr, 'atr')
    atr_prev    = _g(prev, 'atr')
    atr_sma20   = _g(curr, 'atr_sma20')
    adx         = _g(curr, 'adx')
    adx_prev    = _g(prev, 'adx')
    ema20       = _g(curr, 'ema20')
    atr_low_pct = float(cfg.get('atr_low_pct', 0.3))
    tp_r        = float(cfg.get('trend_tp',    0.022))
    sl_r        = float(cfg.get('trend_sl',    0.008))
    use_cf      = bool(cfg.get('use_candle_filter', True))

    if atr_sma20 != atr_sma20 or atr_sma20 <= 0:
        return _no_signal('ATR 기준선 부족')

    atr_contracted = atr <= atr_sma20 * max(0.0, (1 - atr_low_pct))
    atr_contracting = atr < atr_prev
    adx_rising      = adx > adx_prev

    if not (atr_contracted and atr_contracting and adx_rising):
        return _no_signal(
            f'ATR 수축 + ADX 반전 조건 미충족 '
            f'(atr={atr:.2f}, 기준≤{atr_sma20 * (1 - atr_low_pct):.2f})'
        )

    if curr_p > ema20 and _candle_ok(prev, 'LONG', use_cf):
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'LONG')
        return _result('LONG', tp, sl,
                       f'[저변동성+ADX] 상승 전환 | ADX={adx:.1f}↑', curr_p)

    if curr_p < ema20 and _candle_ok(prev, 'SHORT', use_cf):
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'SHORT')
        return _result('SHORT', tp, sl,
                       f'[저변동성+ADX] 하락 전환 | ADX={adx:.1f}↑', curr_p)

    return _no_signal()


# ──────────────────────────────────────────────────────────────
# 13. 지지/저항 브레이크아웃 (Donchian Channel)
# ──────────────────────────────────────────────────────────────

def _sr_breakout(curr, prev, cfg) -> dict:
    curr_p    = _g(curr, 'close')
    adx       = _g(curr, 'adx')
    dc_upper  = _g(curr, 'dc_upper')
    dc_lower  = _g(curr, 'dc_lower')
    threshold = float(cfg.get('adx_threshold', 20))
    tp_r      = float(cfg.get('trend_tp',      0.020))
    sl_r      = float(cfg.get('trend_sl',      0.008))

    if adx <= threshold:
        return _no_signal(f'ADX {adx:.1f} ≤ {threshold}')

    if curr_p > dc_upper:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'LONG')
        return _result('LONG', tp, sl,
                       f'[지지저항] {dc_upper:.0f} 상향 돌파 | ADX={adx:.1f}', curr_p)

    if curr_p < dc_lower:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'SHORT')
        return _result('SHORT', tp, sl,
                       f'[지지저항] {dc_lower:.0f} 하향 돌파 | ADX={adx:.1f}', curr_p)

    return _no_signal()


# ──────────────────────────────────────────────────────────────
# 14. 거래량 확인 진입  (ADX+EMA 조건 + 거래량 필터)
# ──────────────────────────────────────────────────────────────

def _vol_confirm(curr, prev, cfg) -> dict:
    vol     = _g(curr, 'vol')
    vol_ema = _g(curr, 'vol_ema')
    mult    = float(cfg.get('vol_mult', 1.5))

    if vol < vol_ema * mult:
        return _no_signal(f'거래량 {vol:.0f} < EMA×{mult} ({vol_ema*mult:.0f})')

    # 거래량 조건 통과 → ADX+EMA 조건 위임
    result = _adx_ema(curr, prev, cfg)
    if result['signal']:
        # reason에 거래량 정보 추가
        result['reason'] = result['reason'].replace(
            '[ADX+EMA]', f'[거래량확인] vol={vol:.0f}>{vol_ema*mult:.0f}')
    return result


# ──────────────────────────────────────────────────────────────
# 15. RSI 다이버전스
# indicators.py의 rsi_div_signal 컬럼을 사용한다.
# +1 = 강세 다이버전스 → LONG
# -1 = 약세 다이버전스 → SHORT
# ──────────────────────────────────────────────────────────────

def _rsi_divergence(curr, prev, cfg) -> dict:
    curr_p     = _g(curr, 'close')
    div_signal = _g(curr, 'rsi_div_signal')   # +1 / -1 / 0
    rsi        = _g(curr, 'rsi')
    tp_r       = float(cfg.get('trend_tp', 0.015))
    sl_r       = float(cfg.get('trend_sl', 0.006))

    if div_signal == 1:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'LONG')
        return _result('LONG', tp, sl,
                       f'[RSI다이버전스] 강세 다이버전스 | RSI={rsi:.1f}', curr_p)

    if div_signal == -1:
        tp, sl = _fixed_tp_sl(curr_p, tp_r, sl_r, 'SHORT')
        return _result('SHORT', tp, sl,
                       f'[RSI다이버전스] 약세 다이버전스 | RSI={rsi:.1f}', curr_p)

    return _no_signal()
