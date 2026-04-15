"""
indicators.py — 통합 지표 계산 모듈
=====================================
이 파일 하나가 모든 지표를 담당합니다.
dashboard.py / trading_bot.py / optimizer.py / strategy_lab.py
모두 이 파일을 import 하여 사용합니다.

사용법:
    from indicators import calc_indicators

    df = calc_indicators(df, config)
    # df에 아래 컬럼들이 추가됩니다:
    #   기본: ema20, rsi, adx, atr, bb_mid/upper/lower
    #   추가: ema9, ema21, ema50
    #         macd, macd_signal, macd_hist
    #         kc_upper, kc_lower
    #         st_direction, st_line  (슈퍼트렌드)
    #         stoch_k, stoch_d
    #         dc_upper, dc_lower     (Donchian)
    #         vol_ema
    #         ema_cross_up, ema_cross_down  (크로스 시그널 Boolean)

config 키 (모두 선택적, 없으면 기본값 사용):
    indicator_period  : int   = 14   ADX/RSI 기간
    kc_multiplier     : float = 2.0  켈트너 채널 ATR 배수
    st_multiplier     : float = 3.0  슈퍼트렌드 ATR 배수
    ema_short         : int   = 9    EMA 크로스 단기
    ema_long          : int   = 21   EMA 크로스 장기
    macd_fast         : int   = 12   MACD 빠른 EMA
    macd_slow         : int   = 26   MACD 느린 EMA
    macd_signal_period: int   = 9    MACD 시그널 EMA
    stoch_k           : int   = 14   스토캐스틱 %K 기간
    stoch_d           : int   = 3    스토캐스틱 %D 평활
    dc_period         : int   = 20   Donchian Channel 기간
"""

import pandas as pd
import numpy as np


# ──────────────────────────────────────────────────────────────
# 메인 진입점
# ──────────────────────────────────────────────────────────────

def calc_indicators(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    """
    OHLCV DataFrame에 전략에 필요한 모든 지표를 추가한다.

    Parameters
    ----------
    df     : 컬럼 [ts, open, high, low, close, vol] 을 가진 DataFrame
    config : bot_config.json 또는 params dict.
             indicator_period 등 관련 키만 읽고 나머지는 무시한다.

    Returns
    -------
    지표 컬럼이 추가된 DataFrame (copy)
    """
    df = df.copy()
    p = int(config.get('indicator_period', 14))

    df = _base(df, p, config)
    df = _ema_family(df, config)
    df = _macd(df, config)
    df = _keltner(df, config)
    df = _supertrend(df, config)
    df = _stochastic(df, config)
    df = _donchian(df, config)
    df = _volume_ema(df)
    df = _atr_context(df)
    df = _rsi_divergence(df, config)

    return df


# ──────────────────────────────────────────────────────────────
# 기본 지표 (EMA20 / RSI / ADX / ATR / BB)
# 기존 4개 파일이 공통으로 사용하던 로직을 그대로 유지
# ──────────────────────────────────────────────────────────────

def _base(df: pd.DataFrame, period: int, config: dict) -> pd.DataFrame:

    # ── EMA20 ────────────────────────────────────────────────
    df['ema20'] = df['close'].ewm(span=20, adjust=False).mean()

    # ── RSI ──────────────────────────────────────────────────
    diff        = df['close'].diff()
    gain        = diff.where(diff > 0, 0).rolling(window=period).mean()
    loss        = abs(diff.where(diff < 0, 0)).rolling(window=period).mean()
    df['rsi']   = 100 - (100 / (1 + (gain / (loss + 1e-9))))

    # ── ATR / ADX ────────────────────────────────────────────
    # True Range
    tr = pd.concat([
        df['high'] - df['low'],
        abs(df['high'] - df['close'].shift(1)),
        abs(df['low']  - df['close'].shift(1)),
    ], axis=1).max(axis=1)

    atr = tr.rolling(window=period).mean()
    df['tr'] = tr
    df['atr'] = atr          # ATR 컬럼으로 저장 (기존 코드에서 누락됐던 부분)

    # Directional Movement
    p_di      = 100 * (df['high'].diff().clip(lower=0).rolling(period).mean()
                       / (atr + 1e-9))
    m_di      = 100 * (df['low'].diff().clip(upper=0).abs().rolling(period).mean()
                       / (atr + 1e-9))
    dx        = 100 * abs(p_di - m_di) / (p_di + m_di + 1e-9)
    df['di_plus'] = p_di
    df['di_minus'] = m_di
    df['di_gap'] = (p_di - m_di).abs()
    df['dx'] = dx
    df['adx'] = dx.rolling(period).mean()

    # ── 볼린저 밴드 (20, 2σ) ─────────────────────────────────
    bb_mult = float(config.get('bb_multiplier', 2.0))
    df['bb_mid']   = df['close'].rolling(20).mean()
    bb_std         = df['close'].rolling(20).std()
    df['bb_upper'] = df['bb_mid'] + bb_std * bb_mult
    df['bb_lower'] = df['bb_mid'] - bb_std * bb_mult

    return df


# ──────────────────────────────────────────────────────────────
# EMA 계열 (EMA9 / EMA21 / EMA50 + 크로스 시그널)
# ──────────────────────────────────────────────────────────────

def _ema_family(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    short = int(config.get('ema_short', 9))
    long_ = int(config.get('ema_long',  21))

    df['ema9']  = df['close'].ewm(span=9,  adjust=False).mean()
    df['ema21'] = df['close'].ewm(span=21, adjust=False).mean()
    df['ema50'] = df['close'].ewm(span=50, adjust=False).mean()

    # config에서 단기/장기 EMA 기간을 커스텀한 경우
    if short != 9 or long_ != 21:
        df[f'ema{short}'] = df['close'].ewm(span=short, adjust=False).mean()
        df[f'ema{long_}'] = df['close'].ewm(span=long_, adjust=False).mean()

    # 크로스 시그널 — EMA 크로스오버 전략에서 사용
    fast = df[f'ema{short}']
    slow = df[f'ema{long_}']
    df['ema_cross_up']   = (fast > slow) & (fast.shift(1) <= slow.shift(1))
    df['ema_cross_down'] = (fast < slow) & (fast.shift(1) >= slow.shift(1))

    return df


# ──────────────────────────────────────────────────────────────
# MACD (12, 26, 9)
# ──────────────────────────────────────────────────────────────

def _macd(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    fast   = int(config.get('macd_fast',          12))
    slow   = int(config.get('macd_slow',          26))
    signal = int(config.get('macd_signal_period',  9))

    ema_fast          = df['close'].ewm(span=fast,   adjust=False).mean()
    ema_slow          = df['close'].ewm(span=slow,   adjust=False).mean()
    df['macd']        = ema_fast - ema_slow
    df['macd_signal'] = df['macd'].ewm(span=signal, adjust=False).mean()
    df['macd_hist']   = df['macd'] - df['macd_signal']

    # 크로스 시그널
    df['macd_cross_up']   = (df['macd'] > df['macd_signal']) & \
                            (df['macd'].shift(1) <= df['macd_signal'].shift(1))
    df['macd_cross_down'] = (df['macd'] < df['macd_signal']) & \
                            (df['macd'].shift(1) >= df['macd_signal'].shift(1))

    return df


# ──────────────────────────────────────────────────────────────
# 켈트너 채널 (EMA20 ± ATR × multiplier)
# ──────────────────────────────────────────────────────────────

def _keltner(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    mult           = float(config.get('kc_multiplier', 2.0))
    df['kc_upper'] = df['ema20'] + df['atr'] * mult
    df['kc_lower'] = df['ema20'] - df['atr'] * mult
    df['kc_mid']   = df['ema20']   # 중심선 = EMA20
    return df


# ──────────────────────────────────────────────────────────────
# 슈퍼트렌드
# ATR 기반 상단/하단 밴드를 그리고 가격이 밴드를 돌파하면 방향 전환
# st_direction: +1 = 상승 추세, -1 = 하락 추세
# st_line     : 현재 추세 기준선 (지지 or 저항)
# ──────────────────────────────────────────────────────────────

def _supertrend(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    mult = float(config.get('st_multiplier', 3.0))
    hl2  = (df['high'] + df['low']) / 2

    # numpy array로 작업 — pandas iloc 쓰기의 chained assignment 문제 회피
    basic_upper = (hl2 + mult * df['atr']).values
    basic_lower = (hl2 - mult * df['atr']).values
    close_arr   = df['close'].values
    n           = len(df)

    final_upper = basic_upper.copy()
    final_lower = basic_lower.copy()
    direction   = np.ones(n, dtype=np.int8)   # 1=상승, -1=하락
    st_line     = np.full(n, np.nan)

    for i in range(1, n):
        # ATR 워밍업(기간 초반) NaN 구간은 이전 값 그대로 유지
        if np.isnan(basic_upper[i]) or np.isnan(final_upper[i - 1]):
            final_upper[i] = basic_upper[i]
        else:
            # 상단 밴드: 이전 상단보다 낮거나 직전 종가가 이전 상단 위면 갱신
            final_upper[i] = basic_upper[i] \
                if (basic_upper[i] < final_upper[i - 1]
                    or close_arr[i - 1] > final_upper[i - 1]) \
                else final_upper[i - 1]

        if np.isnan(basic_lower[i]) or np.isnan(final_lower[i - 1]):
            final_lower[i] = basic_lower[i]
        else:
            # 하단 밴드: 이전 하단보다 높거나 직전 종가가 이전 하단 아래면 갱신
            final_lower[i] = basic_lower[i] \
                if (basic_lower[i] > final_lower[i - 1]
                    or close_arr[i - 1] < final_lower[i - 1]) \
                else final_lower[i - 1]

        # 아직 NaN 구간이면 방향 유지, st_line은 NaN
        if np.isnan(final_upper[i]) or np.isnan(final_lower[i]):
            direction[i] = direction[i - 1]
            continue

        # 방향 결정
        if direction[i - 1] == -1 and close_arr[i] > final_upper[i]:
            direction[i] = 1    # 하락 → 상승 전환
        elif direction[i - 1] == 1 and close_arr[i] < final_lower[i]:
            direction[i] = -1   # 상승 → 하락 전환
        else:
            direction[i] = direction[i - 1]

        # 추세선: 상승이면 하단 밴드가 지지선, 하락이면 상단 밴드가 저항선
        st_line[i] = final_lower[i] if direction[i] == 1 else final_upper[i]

    df['st_direction'] = direction
    df['st_line']      = st_line

    # 방향 전환 시그널
    dir_s = pd.Series(direction, index=df.index)
    df['st_cross_up']   = (dir_s == 1)  & (dir_s.shift(1) == -1)
    df['st_cross_down'] = (dir_s == -1) & (dir_s.shift(1) == 1)

    return df


# ──────────────────────────────────────────────────────────────
# 스토캐스틱 (%K, %D)
# ──────────────────────────────────────────────────────────────

def _stochastic(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    k_period = int(config.get('stoch_k', 14))
    d_period = int(config.get('stoch_d',  3))

    low_min       = df['low'].rolling(k_period).min()
    high_max      = df['high'].rolling(k_period).max()
    df['stoch_k'] = (df['close'] - low_min) / (high_max - low_min + 1e-9) * 100
    df['stoch_d'] = df['stoch_k'].rolling(d_period).mean()

    # 크로스 시그널
    df['stoch_cross_up']   = (df['stoch_k'] > df['stoch_d']) & \
                             (df['stoch_k'].shift(1) <= df['stoch_d'].shift(1))
    df['stoch_cross_down'] = (df['stoch_k'] < df['stoch_d']) & \
                             (df['stoch_k'].shift(1) >= df['stoch_d'].shift(1))

    return df


# ──────────────────────────────────────────────────────────────
# Donchian Channel (N봉 고점 / 저점)
# shift(1): 현재 봉 포함하지 않음 — 돌파 판정을 위해
# ──────────────────────────────────────────────────────────────

def _donchian(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    period         = int(config.get('dc_period', 20))
    df['dc_upper'] = df['high'].rolling(period).max().shift(1)
    df['dc_lower'] = df['low'].rolling(period).min().shift(1)
    df['dc_mid']   = (df['dc_upper'] + df['dc_lower']) / 2
    return df


# ──────────────────────────────────────────────────────────────
# 거래량 EMA (거래량 확인 진입 전략용)
# ──────────────────────────────────────────────────────────────

def _volume_ema(df: pd.DataFrame) -> pd.DataFrame:
    df['vol_ema'] = df['vol'].ewm(span=20, adjust=False).mean()
    return df


def _atr_context(df: pd.DataFrame) -> pd.DataFrame:
    """ATR 상대 수축/확장 판정에 사용하는 기준선."""
    df['atr_sma20'] = df['atr'].rolling(20).mean()
    return df


# ──────────────────────────────────────────────────────────────
# RSI 다이버전스 (스윙 포인트 기반)
# rsi_div_signal:
#   +1 = 강세 다이버전스 (가격 신저점 & RSI 저점 상승 → LONG)
#   -1 = 약세 다이버전스 (가격 신고점 & RSI 고점 하락 → SHORT)
#    0 = 없음
#
# config 키:
#   div_swing_order : int   = 3   스윙 감지 좌우 봉 수 (클수록 드물고 정확)
#   div_lookback    : int   = 30  비교할 과거 구간 봉 수
#   div_cooldown    : int   = 10  연속 신호 방지 최소 간격
# ──────────────────────────────────────────────────────────────

def _rsi_divergence(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    order    = int(config.get('div_swing_order', 3))
    lookback = int(config.get('div_lookback',    30))
    cooldown = int(config.get('div_cooldown',    10))

    price  = df['close'].values
    rsi_v  = df['rsi'].values
    n      = len(df)
    signal = np.zeros(n, dtype=np.int8)

    min_bars    = lookback + order * 2
    last_signal = -cooldown  # cooldown 초기값

    for i in range(min_bars, n):
        if i - last_signal < cooldown:
            continue

        # 비교 구간: [i - lookback - order, i - order)
        win_start = i - lookback - order
        win_end   = i - order    # 현재 봉 제외

        p_win = price[win_start:win_end]
        r_win = rsi_v[win_start:win_end]
        curr_p = price[i]
        curr_r = rsi_v[i]

        # NaN 방어
        if np.isnan(curr_r) or np.any(np.isnan(r_win)):
            continue

        # 스윙 로우/하이 인덱스 (윈도우 내 상대 인덱스)
        wn = len(p_win)

        def swing_low_idx():
            for j in range(order, wn - order):
                if p_win[j] == min(p_win[j-order:j+order+1]):
                    return j
            return None

        def swing_high_idx():
            for j in range(order, wn - order):
                if p_win[j] == max(p_win[j-order:j+order+1]):
                    return j
            return None

        # ── 강세 다이버전스: RSI < 40 구간에서만 유효 ───────
        if curr_r < 40:
            sl = swing_low_idx()
            if sl is not None:
                prev_p = p_win[sl]
                prev_r = r_win[sl]
                if not np.isnan(prev_r):
                    if curr_p < prev_p and curr_r > prev_r + 1.0:
                        signal[i]   = 1
                        last_signal = i
                        continue

        # ── 약세 다이버전스: RSI > 60 구간에서만 유효 ───────
        if curr_r > 60:
            sh = swing_high_idx()
            if sh is not None:
                prev_p = p_win[sh]
                prev_r = r_win[sh]
                if not np.isnan(prev_r):
                    if curr_p > prev_p and curr_r < prev_r - 1.0:
                        signal[i]   = -1
                        last_signal = i

    df['rsi_div_signal'] = signal
    return df
