"""
optimizer.py — 백그라운드 독립 최적화 스크립트
브라우저/디바이스와 완전히 분리되어 오라클 서버에서 독립 실행됩니다.

실행 방법:
  nohup python3 optimizer.py > optimizer.log 2>&1 &

또는 대시보드의 "🔍 백그라운드 최적화 시작" 버튼으로 자동 실행됩니다.
"""

import ccxt
import pandas as pd
import numpy as np
import json, os, sys, time, itertools
from datetime import datetime, timedelta
from dotenv import load_dotenv

try:
    from discord_webhook import DiscordWebhook, DiscordEmbed
except ModuleNotFoundError:
    class DiscordWebhook:
        def __init__(self, *args, **kwargs):
            pass

        def add_embed(self, *args, **kwargs):
            pass

        def execute(self, *args, **kwargs):
            return None

    class DiscordEmbed:
        def __init__(self, *args, **kwargs):
            pass

        def set_description(self, *args, **kwargs):
            pass

        def add_embed_field(self, *args, **kwargs):
            pass

from indicators import calc_indicators
from strategy_engine import get_signal, normalize_strategy_config

load_dotenv()

# ================================================================
# 설정
# ================================================================
DISCORD_WEBHOOK_URL = os.getenv('DISCORD_WEBHOOK_URL')
DASHBOARD_URL = os.getenv('DASHBOARD_URL', 'http://your-oracle-ip:8501')

PROGRESS_FILE = 'optimizer_progress.json' # 진행 상황 저장
RESULT_FILE = 'optimizer_result.json' # 최종 결과 저장
PARAMS_FILE = 'optimizer_params.json' # 실행 파라미터 입력

# ================================================================
# 유틸리티
# ================================================================
def save_json(path, data):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False, default=str)

def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except:
            return default
    return default

def log(msg):
    ts = datetime.now().strftime('%H:%M:%S')
    try:
        print(f"[{ts}] {msg}", flush=True)
    except UnicodeEncodeError:
        safe_msg = str(msg).encode('cp949', errors='replace').decode('cp949')
        print(f"[{ts}] {safe_msg}", flush=True)

def update_progress(done, total, best_roi, best_wr, status="running"):
    """진행 상황을 파일에 저장 → 대시보드가 읽어서 표시"""
    save_json(PROGRESS_FILE, {
        "status": status,
        "done": done,
        "total": total,
        "pct": round(done / max(total, 1) * 100, 1),
        "best_roi": round(best_roi, 2),
        "best_wr": round(best_wr, 2),
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_sec": int(time.time() - START_TIME),
    })

# ================================================================
# 지표 계산 — indicators.py 위임
# ================================================================
# calc_indicators(df, period) 는 indicators.py에서 import됨
# 내부 구현 제거 — 하위 호환 래퍼만 유지
def _calc_indicators_compat(df, period):
    """하위 호환 래퍼 — 직접 호출 금지"""
    return calc_indicators(df.copy(), {'indicator_period': period})

# ================================================================
# 데이터 수집
# ================================================================
def fetch_data(tf, days):
    log(f"데이터 수집 시작: {tf} {days}일")
    tf_min = {'1m':1,'3m':3,'5m':5,'15m':15,'30m':30,
               '1h':60,'2h':120,'4h':240,'6h':360,'1d':1440}.get(tf, 15)
    tf_ms = tf_min * 60 * 1000

    ex = ccxt.binance({'options': {'defaultType': 'future'}})
    end_ts = ex.milliseconds()
    start_ts = end_ts - (days * 24 * 60 * 60 * 1000)

    all_ohlcv = []
    since = start_ts
    iteration = 0

    while since < end_ts and iteration < 500:
        try:
            ohlcv = ex.fetch_ohlcv('BTC/USDT', timeframe=tf, since=since, limit=1000)
        except Exception as e:
            log(f" 데이터 수집 오류 (재시도): {e}")
            time.sleep(2)
            continue

        if not ohlcv:
            break

        all_ohlcv.extend(ohlcv)
        since = ohlcv[-1][0] + tf_ms
        iteration += 1
        time.sleep(0.1)

    df = pd.DataFrame(all_ohlcv, columns=['ts','open','high','low','close','vol'])
    df = df.drop_duplicates('ts').sort_values('ts').reset_index(drop=True)
    df['ts'] = pd.to_datetime(df['ts'], unit='ms') + timedelta(hours=9)

    log(f"데이터 수집 완료: {len(df):,}개 캔들 "
        f"({df['ts'].min().strftime('%Y-%m-%d')} ~ {df['ts'].max().strftime('%Y-%m-%d')})")
    return df

# ================================================================
# 백테스트 엔진
# ================================================================
def resolve_intrabar_exit(position, candle, policy="conservative"):
    side = position['side']
    tp_price = float(position['tp_price'])
    sl_price = float(position['sl_price'])
    bar_open = float(candle['open'])
    bar_high = float(candle['high'])
    bar_low = float(candle['low'])

    if side == 'LONG':
        tp_touched = bar_high >= tp_price
        sl_touched = bar_low <= sl_price
    else:
        tp_touched = bar_low <= tp_price
        sl_touched = bar_high >= sl_price

    if not tp_touched and not sl_touched:
        return None, None, None, False
    if tp_touched and not sl_touched:
        return 'WIN', tp_price, 'tp_intrabar', False
    if sl_touched and not tp_touched:
        return 'LOSS', sl_price, 'sl_intrabar', False
    if policy == "optimistic":
        return 'WIN', tp_price, 'both_optimistic_tp_first', True
    if policy == "nearest_open" and abs(bar_open - tp_price) < abs(bar_open - sl_price):
        return 'WIN', tp_price, 'both_nearest_open_tp_first', True
    return 'LOSS', sl_price, 'both_conservative_sl_first', True


def run_backtest(df, p):
    p = normalize_strategy_config(dict(p), include_metadata=False)
    # indicators.py로 전체 지표 계산 (strategy_engine이 필요한 컬럼 포함)
    df_ind = calc_indicators(df.copy(), p)
    df_ind = df_ind.dropna().reset_index(drop=True)

    trades = []
    position = None
    capital = p['initial_capital']
    equity = []
    same_bar_exit_policy = p.get('same_bar_exit_policy', 'conservative')

    for i in range(2, len(df_ind)):
        curr = df_ind.iloc[i]
        prev = df_ind.iloc[i - 1]
        curr_p = float(curr['close'])

        # 포지션 보유 중 → TP/SL 체크
        if position is not None:
            if position['side'] == 'LONG':
                close_roi = (curr_p / position['entry']) - 1
                adverse_roi = (float(curr['low']) / position['entry']) - 1
            else:
                close_roi = 1 - (curr_p / position['entry'])
                adverse_roi = 1 - (float(curr['high']) / position['entry'])
            equity.append(capital + position['notional'] * adverse_roi)

            hit, exit_p, exit_reason, same_bar_tp_sl = resolve_intrabar_exit(
                position, curr, same_bar_exit_policy
            )

            if hit:
                roi = ((exit_p / position['entry']) - 1
                             if position['side'] == 'LONG'
                             else (1 - exit_p / position['entry']))
                gross_pnl = position['notional'] * roi
                fee = position['notional'] * (p['fee_rate'] + p['slippage']) * 2
                net_pnl = gross_pnl - fee
                capital += net_pnl
                trades.append({
                    'result': hit,
                    'regime': position['regime'],
                    'net_pnl': net_pnl,
                    'tp_p': position['tp_p'],
                    'sl_p': position['sl_p'],
                    'exit_reason': exit_reason,
                    'same_bar_tp_sl': same_bar_tp_sl,
                })
                position = None
                equity.append(capital)
            else:
                equity.append(capital + position['notional'] * close_roi)
            continue

        equity.append(capital)

        # 신규 진입 판단 — strategy_engine 위임
        sig = get_signal(curr, prev, p)
        signal = sig['signal']
        tp_val = sig['tp_val']
        sl_val = sig['sl_val']
        tp_p = sig['tp_p']
        sl_p = sig['sl_p']
        regime = sig.get('regime', 'TREND') # ← 버그픽스: regime 정의

        if signal is None or tp_p <= 0 or sl_p <= 0:
            continue

        notional = capital * p['risk_percent'] * p['leverage']
        position = {
            'side': signal,
            'regime': regime,
            'entry': curr_p,
            'tp_price':tp_val,
            'sl_price':sl_val,
            'tp_p': tp_p,
            'sl_p': sl_p,
            'notional':notional,
        }

    return trades, equity, capital

def calc_stats(trades, equity, initial_capital, final_capital):
    if not trades:
        return None

    t_df = pd.DataFrame(trades)
    total = len(t_df)

    wins = t_df[t_df['result'] == 'WIN']
    losses = t_df[t_df['result'] == 'LOSS']
    win_cnt = len(wins)
    loss_cnt = len(losses)
    win_rate = win_cnt / total * 100
    total_pnl = t_df['net_pnl'].sum()
    avg_win = wins['net_pnl'].mean() if win_cnt > 0 else 0
    avg_loss = losses['net_pnl'].mean() if loss_cnt > 0 else 0
    gross_profit = wins['net_pnl'].sum() if win_cnt > 0 else 0
    gross_loss = abs(losses['net_pnl'].sum()) if loss_cnt > 0 else 0
    pf = gross_profit / gross_loss if gross_loss > 0 else 0
    avg_profit_factor = abs(avg_win / avg_loss) if avg_loss != 0 else 0
    roi = (final_capital - initial_capital) / initial_capital * 100

    # 최대 드로우다운 (MDD) — equity 곡선 기반
    if equity:
        eq_arr = np.array(equity)
        peak = np.maximum.accumulate(eq_arr)
        dd = (eq_arr - peak) / np.where(peak > 0, peak, 1) * 100
        max_dd = float(dd.min())
    else:
        max_dd = 0.0

    # 최대 연속 승 / 최대 연속 패
    max_consec_win = max_consec_loss = 0
    cur_win = cur_loss = 0
    for r in t_df['result']:
        if r == 'WIN':
            cur_win += 1; cur_loss = 0
            max_consec_win = max(max_consec_win, cur_win)
        else:
            cur_loss += 1; cur_win = 0
            max_consec_loss = max(max_consec_loss, cur_loss)

    # TREND/BOX 분리
    def regime_stat(reg):
        r = t_df[t_df['regime'] == reg]
        if r.empty: return {'total':0,'win_rate':0,'net_pnl':0}
        rw = r[r['result']=='WIN']
        return {
            'total': len(r),
            'wins': len(rw),
            'losses': len(r) - len(rw),
            'win_rate': round(len(rw)/len(r)*100, 2),
            'net_pnl': round(r['net_pnl'].sum(), 2),
        }

    cost = (0.0004 + 0.0005) * 2
    avg_tp = t_df['tp_p'].mean()
    avg_sl = t_df['sl_p'].mean()
    be_wr = ((avg_sl + cost) / (avg_tp + avg_sl)) * 100 if (avg_tp + avg_sl) > 0 else 0
    same_bar_conflicts = int(t_df.get('same_bar_tp_sl', pd.Series(dtype=bool)).fillna(False).sum())

    return {
        'total': total,
        'win_cnt': win_cnt,
        'loss_cnt': loss_cnt,
        'win_rate': round(win_rate, 2),
        'total_pnl': round(total_pnl, 2),
        'avg_win': round(avg_win, 2),
        'avg_loss': round(avg_loss, 2),
        'gross_profit': round(gross_profit, 2),
        'gross_loss': round(gross_loss, 2),
        'profit_factor': round(pf, 3),
        'avg_profit_factor': round(avg_profit_factor, 3),
        'roi': round(roi, 2),
        'final_capital': round(final_capital, 2),
        'max_drawdown': round(max_dd, 2),
        'max_consec_win': max_consec_win,
        'max_consec_loss': max_consec_loss,
        'breakeven_wr': round(be_wr, 2),
        'same_bar_conflicts': same_bar_conflicts,
        'same_bar_conflict_pct': round((same_bar_conflicts / total * 100) if total else 0, 2),
        'trend': regime_stat('TREND'),
        'box': regime_stat('BOX'),
    }

# ================================================================
# Discord 알림
# ================================================================
def send_discord_complete(best, criteria, total_tested, elapsed):
    if not DISCORD_WEBHOOK_URL:
        return
    try:
        webhook = DiscordWebhook(url=DISCORD_WEBHOOK_URL)
        embed = DiscordEmbed(
            title="🤖 파라미터 최적화 완료!",
            color="00ff00"
        )
        embed.set_description(
            f"🖥️ **[대시보드에서 전체 결과 확인]({DASHBOARD_URL})**"
        )
        s = best['stats']
        p = best['params']
        roi_color = "✅" if s['roi'] >= 0 else "❌"

        embed.add_embed_field(
            name="🎯 최적화 기준", value=criteria, inline=True)
        embed.add_embed_field(
            name="📊 탐색 조합 수", value=f"{total_tested:,}개", inline=True)
        embed.add_embed_field(
            name="⏱️ 소요 시간",
            value=f"{elapsed//60:.0f}분 {elapsed%60:.0f}초", inline=True)

        embed.add_embed_field(name="─────", value="**최적 파라미터 성과**", inline=False)
        embed.add_embed_field(
            name=f"{roi_color} 수익률",
            value=f"**{s['roi']:+.2f}%**", inline=True)
        embed.add_embed_field(
            name="🏆 승률",
            value=f"**{s['win_rate']:.1f}%** ({s['win_cnt']}승/{s['loss_cnt']}패)",
            inline=True)
        embed.add_embed_field(
            name="⚖️ 손익비",
            value=f"**{s['profit_factor']:.2f}:1**", inline=True)
        embed.add_embed_field(
            name="💰 최종 자본",
            value=f"${s['final_capital']:,.2f}", inline=True)
        embed.add_embed_field(
            name="📉 최대 DD",
            value=f"{s.get('max_drawdown', 0):.2f}%", inline=True)
        embed.add_embed_field(
            name="🔄 총 거래",
            value=f"{s['total']}회", inline=True)

        embed.add_embed_field(name="─────", value="**최적 파라미터 설정값**", inline=False)
        embed.add_embed_field(
            name="⚙️ 파라미터",
            value=(
                f"전략: {p.get('strategy_key','N/A').split('/')[-1]}\n"
                f"ADX기간: {p.get('indicator_period', p.get('period','?'))} | ADX임계: {p['adx_threshold']}\n"
                f"RSI롱: {p.get('rsi_long_entry', p.get('rsi_long','?'))} | RSI숏: {p.get('rsi_short_entry', p.get('rsi_short','?'))}\n"
                f"TP: {p['trend_tp']*100:.1f}% | SL: {p['trend_sl']*100:.1f}%\n"
                f"레버리지: {p['leverage']}x | 리스크: {p['risk_percent']*100:.0f}%"
            ),
            inline=False
        )
        embed.add_embed_field(
            name="⏰ 완료 시각",
            value=datetime.now().strftime('%Y-%m-%d %H:%M:%S'), inline=True)

        webhook.add_embed(embed)
        webhook.execute()
        log("Discord 알림 발송 완료")
    except Exception as e:
        log(f"Discord 알림 실패: {e}")

def send_discord_error(msg):
    if not DISCORD_WEBHOOK_URL:
        return
    try:
        webhook = DiscordWebhook(url=DISCORD_WEBHOOK_URL)
        embed = DiscordEmbed(title="❌ 최적화 오류 발생", color="ff0000")
        embed.add_embed_field(name="오류 내용", value=msg)
        webhook.add_embed(embed)
        webhook.execute()
    except:
        pass

# ================================================================
# 메인 최적화 실행
# ================================================================
def main():
    global START_TIME
    START_TIME = time.time()

    log("=" * 55)
    log("백그라운드 파라미터 최적화 시작")
    log("=" * 55)

    # 파라미터 파일 로드
    cfg = load_json(PARAMS_FILE, {})
    if not cfg:
        msg = f"파라미터 파일({PARAMS_FILE})이 없습니다."
        log(msg)
        send_discord_error(msg)
        update_progress(0, 1, 0, 0, status="error")
        sys.exit(1)

    log(f"최적화 기준: {cfg.get('criteria', 'composite')}")
    log(f"데이터: {cfg['tf']} {cfg['days']}일")

    # 데이터 수집
    try:
        raw_df = fetch_data(cfg['tf'], cfg['days'])
    except Exception as e:
        msg = f"데이터 수집 실패: {e}"
        log(msg)
        send_discord_error(msg)
        update_progress(0, 1, 0, 0, status="error")
        sys.exit(1)

    # 파라미터 범위 생성
    def parse(key):
        return cfg.get(key, [])

    # ── 고유 파라미터 범위 추출 (r_unique_* 키) ──────────────
    unique_param_keys = [] # 고유 파라미터 이름 목록 (예: ['macd_fast', 'macd_slow'])
    unique_param_ranges = [] # 각 파라미터의 후보 값 리스트
    for k, v in cfg.items():
        if k.startswith('r_unique_') and isinstance(v, list) and v:
            param_name = k[len('r_unique_'):] # 'r_unique_macd_fast' → 'macd_fast'
            unique_param_keys.append(param_name)
            unique_param_ranges.append(v)

    log(f"고유 파라미터: {unique_param_keys if unique_param_keys else '없음'}")

    # 공통 9개 + 고유 파라미터를 포함한 전체 조합 생성
    # 순서: period, lev, risk, tp, sl, adx, di, dx, tr_mult
    base_ranges = [
        parse('r_indicator_period'),
        parse('r_leverage'),
        parse('r_risk_percent'),
        parse('r_trend_tp'),
        parse('r_trend_sl'),
        parse('r_adx_threshold'),
        parse('r_di_gap_threshold'),
        parse('r_dx_threshold'),
        parse('r_tr_multiplier'),
    ] + unique_param_ranges

    all_combos = list(itertools.product(*base_ranges))

    total = len(all_combos)
    log(f"총 조합 수: {total:,}개")
    update_progress(0, total, 0, 0, status="running")

    criteria = cfg.get('criteria', 'composite')
    results = []
    best_score = -float('inf')
    best_result = None
    done = 0
    skipped_tp_sl = 0
    skipped_stats = 0
    error_count = 0
    first_error = None

    for combo in all_combos:
        # 공통 9개 언패킹 + 나머지는 고유 파라미터
        period, lev, risk, tp, sl, adx, di, dx, tr_m = combo[:9]
        unique_vals = combo[9:] # 고유 파라미터 값들

        # 비논리적 조합 스킵 (TP <= SL 등 최소 검증)
        if tp <= sl:
            skipped_tp_sl += 1
            done += 1
            continue

        # 고유 파라미터 dict 구성
        unique_p = {}
        for i, param_name in enumerate(unique_param_keys):
            unique_p[param_name] = unique_vals[i]

        p = {
            'strategy_key': cfg.get('strategy_key', '추세 추종/ADX + EMA 추세 진입'),
            'use_integrated_mode': cfg.get('use_integrated_mode', True),
            'trend_strategy_key': cfg.get('trend_strategy_key', cfg.get('strategy_key', '추세 추종/ADX + EMA 추세 진입')),
            'box_strategy_key': cfg.get('box_strategy_key', '평균 회귀/볼린저 밴드 반등'),
            'timeframe': cfg.get('tf', '15m'),
            'regime_rule': cfg.get('regime_rule', 'at_least_2'),
            'indicator_period': int(period),
            'leverage': int(lev),
            'risk_percent': risk / 100,
            'trend_tp': tp / 100,
            'trend_sl': sl / 100,
            # 국면 설정 (Regime)
            'adx_threshold': adx,
            'di_gap_threshold': di,
            'dx_threshold': dx,
            'tr_multiplier': tr_m,
            # 고정 기본값
            'box_sl_buffer': cfg.get('box_sl_buffer', 0.20),
            'box_min_tp_dist': cfg.get('box_min_tp_dist', 0.006),
            'invert_trend_signal': cfg.get('invert_trend_signal', False),
            'use_candle_filter': cfg.get('use_candle_filter', cfg.get('candle_filter', True)),
            'fee_rate': cfg.get('fee_rate', 0.0004),
            'slippage': cfg.get('slippage', 0.0005),
            'initial_capital': cfg.get('initial_capital', 5000),
            'risk_percent': risk / 100,
            'leverage': int(lev),
            **unique_p, # ← 고유 파라미터 병합 (get_signal()에 전달됨)
        }

        try:
            trades, equity, final_cap = run_backtest(raw_df, p)
            stats = calc_stats(trades, equity, p['initial_capital'], final_cap)
        except Exception as e:
            error_count += 1
            if first_error is None:
                first_error = str(e)
            done += 1
            continue

        if stats is None:
            skipped_stats += 1
            done += 1
            continue

        # 기준별 점수 계산
        roi_n = min(max(stats['roi'], -100), 200) / 200
        wr_n = stats['win_rate'] / 100
        pf_n = min(stats['profit_factor'], 3) / 3

        dd_n = max(0, 1 - abs(stats.get('max_drawdown', 0)) / 100) # 드로우다운 정규화
        if criteria == 'roi': score = roi_n
        elif criteria == 'wr': score = wr_n
        elif criteria == 'pf': score = pf_n
        elif criteria == 'dd': score = dd_n # ← 버그픽스: dd 기준 추가
        elif criteria == 'composite': score = roi_n*0.50 + wr_n*0.30 + pf_n*0.20
        elif criteria == 'safe': score = roi_n*0.40 + wr_n*0.30 + pf_n*0.20 - (1-dd_n)*0.10 # ← 버그픽스: DD 페널티 적용
        else: score = roi_n*0.50 + wr_n*0.30 + pf_n*0.20

        # 결과 labels에 고유 파라미터도 포함
        _unique_labels = {k: round(v, 4) if isinstance(v, float) else v
                          for k, v in unique_p.items()}
        results.append({
            'score': score,
            'params': p,
            'stats': stats,
            'labels': {
                '전략': cfg.get('strategy_key', 'ADX+EMA').split('/')[-1],
                '분석기간': int(period),
                'ADX임계값': adx,
                'DX임계값': dx,
                '레버리지': int(lev),
                '리스크(%)': risk,
                'TREND_TP(%)': tp,
                'TREND_SL(%)': sl,
                '레버리지': int(lev),
                '리스크(%)': risk,
                **_unique_labels, # ← 고유 파라미터 레이블 추가
            }
        })

        if score > best_score:
            best_score = score
            best_result = results[-1]

        done += 1

        # 진행 상황 업데이트 (완료 시점에는 아래에서 status='done'으로 별도 처리)
        if done % 10 == 0:
            best_roi = best_result['stats']['roi'] if best_result else 0
            best_wr = best_result['stats']['win_rate'] if best_result else 0
            if done < total:
                update_progress(done, total, best_roi, best_wr, status="running")

            elapsed = int(time.time() - START_TIME)
            remain = int((total - done) * (elapsed / max(done, 1)))
            log(f"진행: {done:,}/{total:,} ({done/total*100:.1f}%) "
                f"현재 최고: ROI {best_roi:+.1f}% WR {best_wr:.1f}% "
                f"남은 시간: 약 {remain}초")

    # 완료 처리
    elapsed = int(time.time() - START_TIME)
    log(f"\n최적화 완료 - {len(results):,}개 유효 조합 / 소요 {elapsed}초")

    log(f"스킵 요약: TP<=SL {skipped_tp_sl:,} / 통계탈락 {skipped_stats:,} / 예외 {error_count:,}")
    if first_error:
        log(f"첫 예외: {first_error}")

    if not results:
        msg = "유효한 결과가 없습니다."
        log(msg)
        send_discord_error(msg)
        update_progress(done, total, 0, 0, status="error")
        sys.exit(1)

    # 결과 정렬 및 저장
    results.sort(key=lambda x: x['score'], reverse=True)
    top10 = results[:10]

    final_result = {
        "completed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "criteria": criteria,
        "total_tested": len(results),
        "elapsed_sec": elapsed,
        "data_tf": cfg['tf'],
        "data_days": cfg['days'],
        "best": top10[0],
        "top10": top10,
    }

    save_json(RESULT_FILE, final_result)
    update_progress(done, total,
                    top10[0]['stats']['roi'],
                    top10[0]['stats']['win_rate'],
                    status="done")

    log(f"결과 저장 완료: {RESULT_FILE}")
    log(f"1위 ROI: {top10[0]['stats']['roi']:+.2f}% "
        f"WR: {top10[0]['stats']['win_rate']:.1f}% "
        f"PF: {top10[0]['stats']['profit_factor']:.2f}")

    # Discord 알림
    send_discord_complete(top10[0], criteria, len(results), elapsed)
    log("완료!")

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"치명적 오류: {e}")
        try:
            prog = load_json(PROGRESS_FILE, {})
            update_progress(
                prog.get("done", 0),
                prog.get("total", 1),
                prog.get("best_roi", 0),
                prog.get("best_wr", 0),
                status="error",
            )
        except Exception:
            pass
        raise
