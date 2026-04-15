import ccxt
import pandas as pd
import time, json, os
import atexit
from datetime import datetime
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
from strategy_engine import get_signal, classify_regime, normalize_strategy_config
try:
    from ops_paths import state_path
except ModuleNotFoundError:
    from .ops_paths import state_path

load_dotenv()

# ==========================================================
# 1. 환경 변수
# ==========================================================
BINANCE_API_KEY = os.getenv('BINANCE_API_KEY')
BINANCE_SECRET_KEY = os.getenv('BINANCE_SECRET_KEY')
DISCORD_WEBHOOK_URL = os.getenv('DISCORD_WEBHOOK_URL')
DASHBOARD_URL = os.getenv('DASHBOARD_URL', 'http://your-oracle-ip:8501')

# ==========================================================
# 2. 파일 경로 상수
# ==========================================================
CONFIG_FILE = state_path('bot_config.json')
STATUS_FILE = state_path('heartbeat.json')
ACTIVE_TRADES_FILE = state_path('active_trades.json')
STATS_FILE = state_path('bot_stats.json')
HISTORY_FILE = state_path('trade_history.json')
BALANCE_HISTORY_FILE = state_path('balance_history.json')
BOT_LOCK_FILE = state_path('trading_bot.lock')
BALANCE_HISTORY_MAX_ROWS = 50000

# TP/SL 재시도 — 운영 안전 관련, config에서 분리
MAX_EXIT_RETRIES = 5
EXIT_RETRY_INTERVAL = 3
FORCE_EXIT_TIMEOUT = 300
TPSL_RETRY_MAX = 5

# 청산 후 재진입 금지 시간 (초)
# 청산 직후 같은 루프에서 즉시 재진입하는 폭주 방지
REENTRY_COOLDOWN = 60

_BOT_LOCK_HANDLE = None

# ==========================================================
# 3. bot_config.json 기본값
# ==========================================================
DEFAULT_CONFIG = {
    "strategy_key": "추세 추종/ADX + EMA 추세 진입",
    "strategy_names": "ADX + EMA 추세 진입",
    "applied_at": "",
    "applied_by": "default",
    "symbol": "BTC/USDT",
    "timeframe": "15m",
    "indicator_period": 16,
    "regime_rule": "at_least_2",
    "adx_threshold": 45,
    "di_gap_threshold": 5,
    "dx_threshold": 65,
    "tr_multiplier": 2.0,
    "risk_percent": 0.30,
    "leverage": 12,
    "fee_rate": 0.0004,
    "slippage": 0.0005,
    "max_positions": 1,
    "trend_tp": 0.007,
    "trend_sl": 0.007,
    "box_min_tp_dist": 0.006,
    "box_sl_buffer": 0.05,
    "rsi_long_entry": 30,
    "rsi_short_entry": 65,
    "use_candle_filter": True,
    "kc_multiplier": 2.0,
    "st_multiplier": 3.0,
    "ema_short": 9,
    "ema_long": 21,
    "atr_sl_mult": 2.0,
    "macd_fast": 12,
    "macd_slow": 26,
    "macd_signal_period": 9,
    "stoch_k": 14,
    "stoch_d": 3,
    "stoch_ob": 80,
    "stoch_os": 20,
    "vb_k": 0.5,
    "atr_ch_mult": 1.5,
    "atr_low_pct": 0.3,
    "dc_period": 20,
    "vol_mult": 1.5,
}

def load_config() -> dict:
    """bot_config.json을 읽어 DEFAULT_CONFIG와 병합한다."""
    file_cfg = {}
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                file_cfg = json.load(f)
        except Exception as e:
            print(f"[CONFIG] bot_config.json 읽기 실패, 기본값 사용: {e}")
    merged = {**DEFAULT_CONFIG, **file_cfg}
    return normalize_strategy_config(merged, include_metadata=True)


def build_runtime_signature(cfg: dict) -> tuple:
    """실시간 운영에 영향을 주는 설정의 변경 여부를 비교하기 위한 서명."""
    keys = (
        'strategy_key', 'trend_strategy_key', 'box_strategy_key', 'strategy_names',
        'symbol', 'timeframe',
        'indicator_period', 'regime_rule', 'adx_threshold', 'di_gap_threshold', 'dx_threshold', 'tr_multiplier',
        'risk_percent', 'leverage', 'fee_rate', 'slippage',
        'trend_tp', 'trend_sl', 'box_min_tp_dist', 'box_sl_buffer',
        'rsi_long_entry', 'rsi_short_entry', 'use_candle_filter',
        'kc_multiplier', 'st_multiplier', 'bb_multiplier',
        'ema_short', 'ema_long', 'atr_sl_mult',
        'macd_fast', 'macd_slow', 'macd_signal_period',
        'stoch_k', 'stoch_d', 'stoch_ob', 'stoch_os',
        'vb_k', 'atr_ch_mult', 'atr_low_pct', 'dc_period', 'vol_mult',
        'div_swing_order', 'div_lookback', 'div_cooldown',
        'use_integrated_mode', 'same_bar_exit_policy', 'invert_trend_signal',
        'max_positions', 'applied_at',
    )
    return tuple((k, cfg.get(k)) for k in keys)


def diff_runtime_signature(prev_sig: tuple, cur_sig: tuple) -> list[str]:
    prev_map = dict(prev_sig)
    cur_map = dict(cur_sig)
    changed = []
    for key, cur_val in cur_map.items():
        if prev_map.get(key) != cur_val:
            changed.append(f"{key}: {prev_map.get(key)} -> {cur_val}")
    return changed

# ==========================================================
# 4. 거래소 초기화
# ==========================================================
exchange = ccxt.binance({
    'apiKey': BINANCE_API_KEY,
    'secret': BINANCE_SECRET_KEY,
    'enableRateLimit': True,
    'options': {'defaultType': 'future'}
})
exchange.enable_demo_trading(True)

def init_leverage(cfg: dict):
    try:
        exchange.set_leverage(int(cfg['leverage']), cfg['symbol'])
        print(f"[INIT] Leverage set to {cfg['leverage']}x for {cfg['symbol']}")
    except Exception as e:
        print(f"[INIT] Failed to set leverage: {e}")

# ==========================================================
# 5. 유틸리티
# ==========================================================
def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            print(f"[JSON] Failed to load {path}: {e}")
    return default

def save_json(path, data):
    try:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
    except Exception as e:
        print(f"[JSON] Failed to save {path}: {e}")


def record_balance_snapshot(margin_info):
    total = float(margin_info.get('total', 0) or 0)
    free = float(margin_info.get('free', 0) or 0)
    used = float(margin_info.get('used', total - free) or 0)

    # Skip zeroed snapshots caused by temporary API failures.
    if total <= 0 and free <= 0 and used <= 0:
        return

    history = load_json(BALANCE_HISTORY_FILE, [])
    history.append({
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total": round(total, 6),
        "free": round(free, 6),
        "used": round(used, 6),
    })
    save_json(BALANCE_HISTORY_FILE, history[-BALANCE_HISTORY_MAX_ROWS:])

def _release_bot_lock():
    global _BOT_LOCK_HANDLE
    if _BOT_LOCK_HANDLE is None:
        return
    try:
        _BOT_LOCK_HANDLE.close()
    except Exception:
        pass
    try:
        if os.path.exists(BOT_LOCK_FILE):
            os.remove(BOT_LOCK_FILE)
    except Exception:
        pass
    _BOT_LOCK_HANDLE = None

def acquire_bot_lock() -> bool:
    global _BOT_LOCK_HANDLE
    try:
        _BOT_LOCK_HANDLE = open(BOT_LOCK_FILE, 'x', encoding='utf-8')
        _BOT_LOCK_HANDLE.write(str(os.getpid()))
        _BOT_LOCK_HANDLE.flush()
        atexit.register(_release_bot_lock)
        return True
    except FileExistsError:
        try:
            with open(BOT_LOCK_FILE, 'r', encoding='utf-8') as f:
                owner = f.read().strip() or 'unknown'
        except Exception:
            owner = 'unknown'
        try:
            owner_pid = int(owner)
        except (TypeError, ValueError):
            owner_pid = None

        # 컨테이너 재시작/비정상 종료 후 lock 파일만 남는 경우 자동 복구
        is_stale = owner_pid is None or owner_pid <= 1 or not os.path.exists(f"/proc/{owner_pid}")
        if is_stale:
            print(f"[LOCK] Stale lock detected (pid={owner}). Removing and retrying.")
            try:
                os.remove(BOT_LOCK_FILE)
            except Exception as e:
                print(f"[LOCK] Failed to remove stale lock: {e}")
                return False
            return acquire_bot_lock()

        print(f"[LOCK] Another trading_bot instance is already running (pid={owner}).")
        return False

def log_trade(action, price, pnl=0, details=None):
    history = load_json(HISTORY_FILE, [])
    record = {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "action": action, "price": price, "pnl": pnl
    }
    if details:
        record.update(details)
    history.append(record)
    save_json(HISTORY_FILE, history[-500:])

def format_duration(seconds):
    seconds = int(seconds)
    h = seconds // 3600; m = (seconds % 3600) // 60; s = seconds % 60
    parts = []
    if h > 0: parts.append(f"{h}시간")
    if m > 0: parts.append(f"{m}분")
    parts.append(f"{s}초")
    return " ".join(parts)

def get_win_rate():
    stats = load_json(STATS_FILE, {"win": 0, "loss": 0})
    win = stats.get('win', 0); loss = stats.get('loss', 0)
    total = win + loss
    wr = (win / total * 100) if total > 0 else 0.0
    return win, loss, total, f"{wr:.1f}%"

def calculate_target_win_rate(tp_p, sl_p, fee_rate, slippage):
    cost = (fee_rate * 2) + (slippage * 2)
    return ((sl_p + cost) / (tp_p + sl_p)) * 100 if (tp_p + sl_p) > 0 else 0.0

def get_margin_info():
    try:
        balance = exchange.fetch_balance()
        info = balance.get('info', {})
        if info:
            total = float(info.get('totalMarginBalance',
                          info.get('totalWalletBalance', 0)))
            free = float(info.get('availableBalance',
                          info.get('availableWalletBalance', 0)))
            if total > 0:
                return {'total': total, 'free': free, 'used': total - free}
        tu = balance.get('total', {}).get('USDT', 0)
        fu = balance.get('free', {}).get('USDT', 0)
        if tu > 0:
            return {'total': tu, 'free': fu, 'used': tu - fu}
        return {'total': 0, 'free': 0, 'used': 0}
    except Exception as e:
        print(f"[MARGIN] {e}")
        return {'total': 0, 'free': 0, 'used': 0}

def check_sufficient_margin(qty, price, tp_p, sl_p, leverage):
    try:
        notional = qty * price
        req_margin = notional / leverage
        total_needed = req_margin * (1 + tp_p + sl_p + 0.20)
        balance = exchange.fetch_balance()
        available = float(balance.get('free', {}).get('USDT', 0))
        print(f"[MARGIN] Available:{available:.2f} Required:{total_needed:.2f}")
        return available >= total_needed, available, total_needed
    except Exception as e:
        print(f"[MARGIN] check error: {e}")
        return False, 0, 0

def extract_order_average_price(order, fallback_price):
    """시장가 주문 응답에서 실제 평균 체결가를 최대한 추출한다."""
    if not isinstance(order, dict):
        return fallback_price, "signal_price_fallback"

    for key in ('average', 'price'):
        value = order.get(key)
        if value:
            try:
                price = float(value)
                if price > 0:
                    return price, f"order_{key}"
            except (TypeError, ValueError):
                pass

    info = order.get('info') or {}
    for key in ('avgPrice', 'price'):
        value = info.get(key)
        if value:
            try:
                price = float(value)
                if price > 0:
                    return price, f"order_info_{key}"
            except (TypeError, ValueError):
                pass

    return fallback_price, "signal_price_fallback"

def fetch_order_average_price(order, symbol, fallback_price):
    """필요하면 주문 상세를 다시 조회해 평균 체결가를 보강한다."""
    price, source = extract_order_average_price(order, fallback_price)
    if source != "signal_price_fallback":
        return price, source

    order_id = order.get('id') if isinstance(order, dict) else None
    if not order_id:
        return price, source

    try:
        refreshed = exchange.fetch_order(order_id, symbol)
        return extract_order_average_price(refreshed, fallback_price)
    except Exception as e:
        print(f"[STRATEGY] fetch_order average price failed: {e}")
        return price, source

# ==========================================================
# 6. 포지션 조회
# ==========================================================
def get_exchange_position(side, symbol):
    """None=API오류, 0.0=포지션없음, float=수량"""
    try:
        for p in exchange.fetch_positions():
            sym = p.get('symbol', '')
            if 'BTC' not in sym or 'USDT' not in sym:
                continue
            if float(p.get('contracts', 0)) <= 0:
                continue
            if (p.get('side') or p.get('positionSide') or '').upper() == side:
                return float(p.get('contracts', 0))
        return 0.0
    except Exception as e:
        print(f"[POS] {e}")
        return None

def is_position_open(side, symbol):
    qty = get_exchange_position(side, symbol)
    return True if qty is None else qty > 0

# ==========================================================
# 7. 종료 보장형 청산
# ==========================================================
def guaranteed_exit(t, cfg):
    ticket_id = t.get('ticket_id', 'N/A')
    side = t['side']
    symbol = cfg['symbol']
    order_side = 'SELL' if side == "LONG" else 'BUY'

    for attempt in range(1, MAX_EXIT_RETRIES + 1):
        qty = get_exchange_position(side, symbol)
        if qty is None:
            print(f"[EXIT] {ticket_id} API error attempt {attempt}")
            if attempt < MAX_EXIT_RETRIES: time.sleep(EXIT_RETRY_INTERVAL)
            continue
        if qty == 0:
            print(f"[EXIT] {ticket_id} confirmed closed (attempt {attempt})")
            return True
        try:
            exchange.create_order(symbol, 'MARKET', order_side, qty,
                                  params={'positionSide': side})
            time.sleep(1.0)
            q2 = get_exchange_position(side, symbol)
            if q2 is None or q2 == 0:
                print(f"[EXIT] {ticket_id} confirmed attempt={attempt}")
                return True
            print(f"[EXIT] {ticket_id} still open attempt={attempt}")
        except Exception as e:
            print(f"[EXIT] {ticket_id} attempt {attempt} FAILED: {e}")
        if attempt < MAX_EXIT_RETRIES: time.sleep(EXIT_RETRY_INTERVAL)

    print(f"[EXIT] CRITICAL: {ticket_id} failed after {MAX_EXIT_RETRIES} attempts!")
    send_emergency_alert(t, cfg)
    return False

# ==========================================================
# 8. TP/SL 주문
# ==========================================================
def place_tp_sl_orders(side, qty, tp_price, sl_price, ticket_id, symbol):
    order_side = 'SELL' if side == "LONG" else 'BUY'
    tp_ok = sl_ok = False
    try:
        exchange.create_order(symbol, 'TAKE_PROFIT_MARKET', order_side, qty,
            params={'positionSide': side, 'stopPrice': str(tp_price),
                    'closePosition': True, 'workingType': 'MARK_PRICE',
                    'timeInForce': 'GTE_GTC'})
        tp_ok = True
        print(f"[TP/SL] {ticket_id} TP @ ${tp_price:,.2f}")
    except Exception as e:
        print(f"[TP/SL] {ticket_id} TP FAILED: {e}")
    try:
        exchange.create_order(symbol, 'STOP_MARKET', order_side, qty,
            params={'positionSide': side, 'stopPrice': str(sl_price),
                    'closePosition': True, 'workingType': 'MARK_PRICE',
                    'timeInForce': 'GTE_GTC'})
        sl_ok = True
        print(f"[TP/SL] {ticket_id} SL @ ${sl_price:,.2f}")
    except Exception as e:
        print(f"[TP/SL] {ticket_id} SL FAILED: {e}")
    return tp_ok, sl_ok

def retry_tp_sl_orders(t, curr_p, symbol):
    side = t['side']
    order_side = 'SELL' if side == "LONG" else 'BUY'
    tp_failed = t.get('tp_order_id') == "FAILED"
    sl_failed = t.get('sl_order_id') == "FAILED"
    if not tp_failed and not sl_failed:
        return t

    tid = t.get('ticket_id', '')
    tp_p = t['tp_price']; sl_p = t['sl_price']; qty = t['qty']

    if tp_failed and t.get('tp_retry_count', 0) < TPSL_RETRY_MAX:
        if (side=="LONG" and curr_p>=tp_p) or (side=="SHORT" and curr_p<=tp_p):
            t['tp_order_id'] = "SKIPPED"
        else:
            try:
                exchange.create_order(symbol, 'TAKE_PROFIT_MARKET', order_side, qty,
                    params={'positionSide': side, 'stopPrice': str(tp_p),
                            'closePosition': True, 'workingType': 'MARK_PRICE',
                            'timeInForce': 'GTE_GTC'})
                t['tp_order_id'] = "SUCCESS"; t['tp_retry_count'] = 0
            except Exception as e:
                t['tp_retry_count'] = t.get('tp_retry_count', 0) + 1

    if sl_failed and t.get('sl_retry_count', 0) < TPSL_RETRY_MAX:
        if (side=="LONG" and curr_p<=sl_p) or (side=="SHORT" and curr_p>=sl_p):
            t['sl_order_id'] = "SKIPPED"
        else:
            try:
                exchange.create_order(symbol, 'STOP_MARKET', order_side, qty,
                    params={'positionSide': side, 'stopPrice': str(sl_p),
                            'closePosition': True, 'workingType': 'MARK_PRICE',
                            'timeInForce': 'GTE_GTC'})
                t['sl_order_id'] = "SUCCESS"; t['sl_retry_count'] = 0
            except Exception as e:
                t['sl_retry_count'] = t.get('sl_retry_count', 0) + 1
    return t

# ==========================================================
# 9. Discord 알림
# ==========================================================
def send_emergency_alert(t, cfg):
    try:
        held = format_duration(time.time() - t.get('entry_time', time.time()))
        wh = DiscordWebhook(url=DISCORD_WEBHOOK_URL)
        em = DiscordEmbed(title="🚨 긴급: 포지션 청산 실패!", color="ff0000")
        em.set_description(f"⚠️ 즉시 수동 청산하세요!\n🖥️ [대시보드]({DASHBOARD_URL})")
        em.add_embed_field(name="티켓", value=t.get('ticket_id','N/A'), inline=True)
        em.add_embed_field(name="방향", value=t.get('side','N/A'), inline=True)
        em.add_embed_field(name="보유", value=held, inline=True)
        wh.add_embed(em); wh.execute()
    except Exception as e:
        print(f"[ALERT] emergency error: {e}")

def send_entry_alert(signal, cfg, curr_p, reason,
                     tp_val, sl_val, qty, tp_p, sl_p,
                     ticket_id, adx, rsi):
    try:
        color = "00ff00" if signal == "LONG" else "ff0000"
        qty_usdt = qty * curr_p
        target_wr = calculate_target_win_rate(tp_p, sl_p,
                                               cfg['fee_rate'], cfg['slippage'])
        strategy_name = cfg.get('strategy_names', cfg.get('strategy_key','N/A'))
        regime, _ = classify_regime(
            {'adx': adx, 'di_gap': 0, 'dx': 0, 'tr': 0, 'atr': 1},
            cfg,
        )

        wh = DiscordWebhook(url=DISCORD_WEBHOOK_URL)
        em = DiscordEmbed(title=f"🚀 [{signal}] 포지션 진입", color=color)
        em.set_description(f"🖥️ [대시보드]({DASHBOARD_URL})")
        em.add_embed_field(name="🎯 전략", value=strategy_name, inline=False)
        em.add_embed_field(name="📍 레짐", value=regime, inline=True)
        em.add_embed_field(name="🧠 진입 사유", value=reason, inline=False)
        em.add_embed_field(name="🎟️ 티켓", value=ticket_id, inline=True)
        em.add_embed_field(name="📊 지표", value=f"ADX:{adx:.1f} RSI:{rsi:.1f}", inline=True)
        em.add_embed_field(name="⚡ 레버리지", value=f"{cfg['leverage']}x", inline=True)
        em.add_embed_field(name="💵 현재가", value=f"${curr_p:,.1f}", inline=True)
        em.add_embed_field(name="📦 수량", value=f"{qty:.4f} BTC", inline=True)
        em.add_embed_field(name="💰 USDT", value=f"{qty_usdt:,.2f}", inline=True)
        margin = get_margin_info()
        em.add_embed_field(name="📊 마진",
            value=f"총:{margin['total']:,.0f}|가용:{margin['free']:,.0f}", inline=False)
        em.add_embed_field(name="✅ TP", value=f"${tp_val:,.1f}(+{tp_p*100:.2f}%)", inline=True)
        em.add_embed_field(name="🛑 SL", value=f"${sl_val:,.1f}(-{sl_p*100:.2f}%)", inline=True)
        em.add_embed_field(name="📈 손익분기", value=f"{target_wr:.1f}%", inline=True)
        em.add_embed_field(name="⏰ 시각",
            value=datetime.now().strftime('%Y-%m-%d %H:%M:%S'), inline=True)
        wh.add_embed(em); wh.execute()
    except Exception as e:
        print(f"[ALERT] entry alert error: {e}")

def send_exit_alert(hit, t, curr_p, roi, realized_pnl, fee, balance_info, cfg):
    try:
        entry_time = t.get('entry_time', time.time())
        held = format_duration(time.time() - entry_time)
        entry_dt = datetime.fromtimestamp(entry_time).strftime('%Y-%m-%d %H:%M:%S')
        exit_dt = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        total_bal = balance_info.get('total', 1)
        seed_pct = (realized_pnl / total_bal * 100) if total_bal > 0 else 0
        actual_fee = (t['qty'] * t['entry_price'] * cfg['fee_rate'] +
                      t['qty'] * curr_p * cfg['fee_rate'])
        win, loss, total_t, wr_str = get_win_rate()
        strategy_name = cfg.get('strategy_names', cfg.get('strategy_key','N/A'))

        color = "00ff00" if hit == "WIN" else "ff0000"
        result = "익절 🟢" if hit == "WIN" else "손절 🔴"

        wh = DiscordWebhook(url=DISCORD_WEBHOOK_URL)
        em = DiscordEmbed(title="🏁 포지션 종료", color=color)
        em.set_description(f"🖥️ [대시보드]({DASHBOARD_URL})")
        em.add_embed_field(name="🎯 전략", value=strategy_name, inline=False)
        em.add_embed_field(name="🏁 결과", value=result, inline=True)
        em.add_embed_field(name="📍 방향", value=t.get('side','N/A'), inline=True)
        em.add_embed_field(name="📉 레짐", value=t.get('regime','N/A'), inline=True)
        em.add_embed_field(name="💵 진입가", value=f"{t.get('entry_price',0):,.1f}", inline=True)
        em.add_embed_field(name="💵 청산가", value=f"{curr_p:,.1f}", inline=True)
        em.add_embed_field(name="📊 수익률", value=f"{roi*100:+.2f}%", inline=True)
        em.add_embed_field(name="💰 손익금", value=f"{realized_pnl:+.4f} USDT", inline=True)
        em.add_embed_field(name="📈 시드증감", value=f"{seed_pct:+.2f}%", inline=True)
        em.add_embed_field(name="🧾 수수료", value=f"{actual_fee:.4f} USDT", inline=True)
        em.add_embed_field(name="🏦 최종잔고", value=f"{total_bal:,.2f} USDT", inline=True)
        em.add_embed_field(name="🎟️ 티켓", value=t.get('ticket_id','N/A'), inline=True)
        em.add_embed_field(name="🕐 진입", value=entry_dt, inline=True)
        em.add_embed_field(name="🕑 청산", value=exit_dt, inline=True)
        em.add_embed_field(name="⏱️ 보유", value=held, inline=True)
        em.add_embed_field(name="🏆 누적 승률",
            value=f"{wr_str} ({win}승 {loss}패 / {total_t}회)", inline=False)
        wh.add_embed(em); wh.execute()
    except Exception as e:
        print(f"[ALERT] exit alert error: {e}")

# ==========================================================
# 10. 포지션 동기화
# ==========================================================
def _extract_stop_price(order):
    raw_candidates = [
        order.get('stopPrice'),
        order.get('triggerPrice'),
        (order.get('info') or {}).get('stopPrice'),
        (order.get('info') or {}).get('triggerPrice'),
    ]
    for candidate in raw_candidates:
        try:
            value = float(candidate)
            if value > 0:
                return value
        except (TypeError, ValueError):
            continue
    return None


def _find_exit_orders(open_orders, side):
    tp_order = None
    sl_order = None
    close_side = 'SELL' if side == 'LONG' else 'BUY'

    for order in open_orders:
        order_side = str(order.get('side') or '').upper()
        order_type = str(order.get('type') or '').upper()
        info = order.get('info') or {}
        position_side = str(
            info.get('positionSide')
            or order.get('positionSide')
            or ''
        ).upper()
        close_position = str(info.get('closePosition', '')).lower() == 'true'
        reduce_only = bool(info.get('reduceOnly')) or bool(order.get('reduceOnly'))

        if order_side != close_side:
            continue
        if position_side and position_side != side:
            continue
        if not (close_position or reduce_only or position_side == side):
            continue

        stop_price = _extract_stop_price(order)
        if stop_price is None:
            continue

        if order_type in ('TAKE_PROFIT_MARKET', 'TAKE_PROFIT') and tp_order is None:
            tp_order = {'id': order.get('id', 'UNKNOWN'), 'price': stop_price}
        elif order_type in ('STOP_MARKET', 'STOP') and sl_order is None:
            sl_order = {'id': order.get('id', 'UNKNOWN'), 'price': stop_price}

    return tp_order, sl_order


def sync_positions(cfg):
    active_trades = load_json(ACTIVE_TRADES_FILE, [])
    symbol = cfg['symbol']
    try:
        positions = exchange.fetch_positions()
        btc_pos = [p for p in positions
                     if 'BTC' in p.get('symbol','') and 'USDT' in p.get('symbol','')
                     and float(p.get('contracts',0)) > 0]
        print(f"[SYNC] Open BTC/USDT positions: {len(btc_pos)}")
    except Exception as e:
        print(f"[SYNC] fetch_positions error: {e}")
        return active_trades

    if not btc_pos and active_trades:
        # Do not erase tracked trades here. A TP/SL filled on Binance makes the
        # exchange position disappear; manage_exits() must log and alert it first.
        print(f"[SYNC] No exchange position, preserving {len(active_trades)} tracked trade(s) for exit handling")
        return active_trades

    try:
        open_orders = exchange.fetch_open_orders(symbol)
    except Exception as e:
        print(f"[SYNC] fetch_open_orders error: {e}")
        open_orders = []

    synced = []
    for bp in btc_pos:
        try:
            side_raw = (bp.get('side') or bp.get('positionSide') or '').upper()
            side = 'LONG' if side_raw in ('LONG','BUY') else 'SHORT'
            entry_price = float(bp.get('entryPrice', 0))
            qty = float(bp.get('contracts', 0))
            if entry_price == 0 or qty == 0:
                continue

            matched = next(
                (t for t in active_trades
                 if t.get('side') == side and t.get('entry_price',0) > 0
                and abs(entry_price - t['entry_price']) / t['entry_price'] <= 0.005),
                None)

            tp_order, sl_order = _find_exit_orders(open_orders, side)
            if matched:
                matched['qty'] = qty
                matched['entry_price'] = entry_price
                if tp_order:
                    matched['tp_price'] = tp_order['price']
                    matched['tp_order_id'] = tp_order['id']
                if sl_order:
                    matched['sl_price'] = sl_order['price']
                    matched['sl_order_id'] = sl_order['id']
                synced.append(matched)
            else:
                ticket_id = datetime.now().strftime("%y%m%d_%H%M")
                tp_price = tp_order['price'] if tp_order else (
                    entry_price * (1 + cfg['trend_tp']) if side == "LONG"
                    else entry_price * (1 - cfg['trend_tp'])
                )
                sl_price = sl_order['price'] if sl_order else (
                    entry_price * (1 - cfg['trend_sl']) if side == "LONG"
                    else entry_price * (1 + cfg['trend_sl'])
                )
                new_pos = {
                    "ticket_id": ticket_id, "side": side, "qty": qty,
                    "entry_price": entry_price, "tp_price": tp_price,
                    "sl_price": sl_price, "regime": "SYNCED",
                    "timeframe": cfg.get('timeframe', ''),
                    "tp_order_id": tp_order['id'] if tp_order else "PENDING",
                    "sl_order_id": sl_order['id'] if sl_order else "PENDING",
                    "tp_retry_count": 0, "sl_retry_count": 0,
                    "entry_time": time.time(),
                    "strategy_key": cfg.get('strategy_key',''),
                    "strategy_names": cfg.get('strategy_names',''),
                    "sync_note": "restored_from_open_orders" if tp_order or sl_order else "fallback_from_config",
                }
                if not (tp_order and sl_order):
                    for _ in range(3):
                        tp_ok, sl_ok = place_tp_sl_orders(
                            side, qty, tp_price, sl_price, ticket_id, symbol)
                        if not tp_order:
                            new_pos['tp_order_id'] = "SUCCESS" if tp_ok else "FAILED"
                        if not sl_order:
                            new_pos['sl_order_id'] = "SUCCESS" if sl_ok else "FAILED"
                        if (tp_order or tp_ok) and (sl_order or sl_ok):
                            break
                        time.sleep(1)
                synced.append(new_pos)
        except Exception as e:
            print(f"[SYNC] Error: {e}")

    save_json(ACTIVE_TRADES_FILE, synced)
    return synced

# ==========================================================
# 11. 청산 관리
# ==========================================================
def manage_exits(cfg) -> bool:
    """청산이 발생했으면 True 반환 — 같은 루프에서 재진입 방지용"""
    active_trades = load_json(ACTIVE_TRADES_FILE, [])
    stats = load_json(STATS_FILE, {"win": 0, "loss": 0})
    symbol = cfg['symbol']

    if not active_trades:
        return

    try:
        curr_p = exchange.fetch_ticker(symbol)['last']
    except Exception as e:
        print(f"[EXIT] fetch_ticker error: {e}")
        return

    remaining = []
    exited_now = False # 이 루프에서 청산이 발생했는지
    for t in active_trades:
        ticket_id = t.get('ticket_id','N/A')
        side = t['side']
        entry_price = t['entry_price']
        tp_price = t['tp_price']
        sl_price = t['sl_price']
        entry_time = t.get('entry_time', time.time())

        pos_qty = get_exchange_position(side, symbol)

        if pos_qty is None:
            print(f"[EXIT] {ticket_id} API error, skipping")
            remaining.append(t); continue

        if pos_qty == 0:
            # 이미 알림 처리 완료된 거래는 건너뜀
            if t.get('exit_alerted') and t.get('exit_logged'):
                continue

            # ── 실제 청산가 조회 (바이낸스 체결 내역) ──────
            actual_exit_p = None
            try:
                orders = exchange.fetch_closed_orders(symbol, limit=10)
                # 가장 최근 청산 주문 찾기 (TAKE_PROFIT_MARKET 또는 STOP_MARKET)
                for o in reversed(orders):
                    o_type = (o.get('type') or '').upper()
                    o_status = (o.get('status') or '').upper()
                    o_side = (o.get('side') or '').upper()
                    o_qty = float(o.get('filled', 0) or 0)
                    o_price = float(o.get('average') or o.get('price') or 0)
                    # 반대 방향 주문이 체결된 것 = 청산 주문
                    close_side = 'SELL' if side == 'LONG' else 'BUY'
                    if (o_side == close_side
                            and o_status in ('CLOSED', 'FILLED')
                            and o_qty > 0
                            and o_price > 0
                            and o_type in ('TAKE_PROFIT_MARKET','STOP_MARKET',
                                           'MARKET','TAKE_PROFIT','STOP')):
                        actual_exit_p = o_price
                        break
            except Exception as e:
                print(f"[EXIT] fetch_closed_orders error: {e}")

            # 실제 청산가 없으면 현재가로 대체
            exit_p = actual_exit_p if actual_exit_p else curr_p

            # ── WIN/LOSS 판단 ─────────────────────────────
            # 실제 청산가 기준으로 정확히 판단
            if side == "LONG":
                hit = "WIN" if exit_p >= entry_price else "LOSS"
                # TP/SL 어느쪽에 더 가까운지로 보완
                if abs(exit_p - tp_price) < abs(exit_p - sl_price):
                    hit = "WIN"
                else:
                    hit = "LOSS"
            else:
                if abs(exit_p - tp_price) < abs(exit_p - sl_price):
                    hit = "WIN"
                else:
                    hit = "LOSS"

            roi = ((exit_p/entry_price)-1 if side=="LONG"
                            else (1-exit_p/entry_price))
            realized_pnl = t['qty'] * entry_price * roi
            fee = t['qty'] * exit_p * cfg['fee_rate'] * 2
            actual_fee = (t['qty'] * entry_price * cfg['fee_rate'] +
                          t['qty'] * exit_p * cfg['fee_rate'])
            balance_info = get_margin_info()

            stats['win' if hit=="WIN" else 'loss'] += 1
            stats['last_exit_time'] = time.time()
            save_json(STATS_FILE, stats)
            send_exit_alert(hit, t, exit_p, roi, realized_pnl, fee, balance_info, cfg)

            held = time.time() - entry_time
            src_info = f"실제가=${exit_p:,.2f}" if actual_exit_p else f"현재가=${exit_p:,.2f}(추정)"
            log_trade(f"EXIT_{hit}", exit_p, roi, {
                "ticket_id": ticket_id,
                "result": hit,
                "side": side,
                "symbol": symbol,
                "timeframe": t.get('timeframe', cfg.get('timeframe', '')),
                "strategy_key": t.get('strategy_key', cfg.get('strategy_key', '')),
                "strategy_names": t.get('strategy_names', cfg.get('strategy_names', 'N/A')),
                "regime": t.get('regime', 'N/A'),
                "entry_price": entry_price,
                "exit_price": exit_p,
                "tp_price": tp_price,
                "sl_price": sl_price,
                "qty": t.get('qty', 0),
                "realized_pnl": realized_pnl,
                "roi_pct": roi * 100,
                "fee": actual_fee,
                "balance_total": balance_info.get('total'),
                "balance_free": balance_info.get('free'),
                "seed_change_pct": (realized_pnl / balance_info.get('total', 1) * 100) if balance_info.get('total', 0) else 0,
                "entry_time": datetime.fromtimestamp(entry_time).strftime('%Y-%m-%d %H:%M:%S'),
                "exit_time": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                "hold_seconds": held,
                "hold_duration": format_duration(held),
                "exit_price_source": "closed_order" if actual_exit_p else "ticker_estimate",
                "entry_reason": t.get('entry_reason', ''),
                "adx": t.get('adx'),
                "rsi": t.get('rsi'),
                "leverage": t.get('leverage', cfg.get('leverage')),
                "target_win_rate": t.get('target_win_rate'),
                "tp_pct": t.get('tp_pct'),
                "sl_pct": t.get('sl_pct'),
            })
            print(f"[EXIT] Auto-closed: {ticket_id} → {hit} | {src_info} "
                  f"PnL=${realized_pnl:.2f} held={format_duration(held)}")

            t['exit_alerted'] = True
            t['exit_logged'] = True
            exited_now = True # ← 이 루프 청산 발생
            continue

        hit = ""
        if side == "LONG":
            if curr_p >= tp_price: hit = "WIN"
            elif curr_p <= sl_price: hit = "LOSS"
        else:
            if curr_p <= tp_price: hit = "WIN"
            elif curr_p >= sl_price: hit = "LOSS"

        if hit:
            try:
                for o in exchange.fetch_open_orders(symbol):
                    exchange.cancel_order(o['id'], symbol)
            except: pass

            if guaranteed_exit(t, cfg):
                roi = ((curr_p/entry_price)-1 if side=="LONG"
                                else (1-curr_p/entry_price))
                realized_pnl = t['qty'] * entry_price * roi
                fee = t['qty'] * curr_p * cfg['fee_rate']
                balance_info = get_margin_info()

                stats['win' if hit=="WIN" else 'loss'] += 1
                stats['last_exit_time'] = time.time()
                save_json(STATS_FILE, stats)
                send_exit_alert(hit, t, curr_p, roi, realized_pnl, fee, balance_info, cfg)

                held = time.time() - entry_time
                actual_fee = (t['qty'] * entry_price * cfg['fee_rate'] +
                              t['qty'] * curr_p * cfg['fee_rate'])
                log_trade(f"EXIT_{hit}", curr_p, roi, {
                    "ticket_id": ticket_id,
                    "result": hit,
                    "side": side,
                    "symbol": symbol,
                    "timeframe": t.get('timeframe', cfg.get('timeframe', '')),
                    "strategy_key": t.get('strategy_key', cfg.get('strategy_key', '')),
                    "strategy_names": t.get('strategy_names', cfg.get('strategy_names', 'N/A')),
                    "regime": t.get('regime', 'N/A'),
                    "entry_price": entry_price,
                    "exit_price": curr_p,
                    "tp_price": tp_price,
                    "sl_price": sl_price,
                    "qty": t.get('qty', 0),
                    "realized_pnl": realized_pnl,
                    "roi_pct": roi * 100,
                    "fee": actual_fee,
                    "balance_total": balance_info.get('total'),
                    "balance_free": balance_info.get('free'),
                    "seed_change_pct": (realized_pnl / balance_info.get('total', 1) * 100) if balance_info.get('total', 0) else 0,
                    "entry_time": datetime.fromtimestamp(entry_time).strftime('%Y-%m-%d %H:%M:%S'),
                    "exit_time": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    "hold_seconds": held,
                    "hold_duration": format_duration(held),
                    "exit_price_source": "live_trigger",
                    "entry_reason": t.get('entry_reason', ''),
                    "adx": t.get('adx'),
                    "rsi": t.get('rsi'),
                    "leverage": t.get('leverage', cfg.get('leverage')),
                    "target_win_rate": t.get('target_win_rate'),
                    "tp_pct": t.get('tp_pct'),
                    "sl_pct": t.get('sl_pct'),
                })
                print(f"[EXIT] {hit}: {ticket_id} ${entry_price:.2f}→${curr_p:.2f} "
                      f"PnL=${realized_pnl:.2f} held={format_duration(held)}")
                exited_now = True # ← 이 루프 청산 발생
            else:
                # guaranteed_exit 실패 — 긴급 알림은 guaranteed_exit 내부에서 발송됨
                # exit_alerted=True, exit_logged=False: 포지션이 사라지면 Case A에서 처리
                t['exit_alerted'] = True
                if time.time()-entry_time > FORCE_EXIT_TIMEOUT:
                    print(f"[EXIT] CRITICAL: {ticket_id} "
                          f"held {format_duration(time.time()-entry_time)} — 수동 청산 필요")
                remaining.append(t)
        else:
            t = retry_tp_sl_orders(t, curr_p, symbol)
            remaining.append(t)

    save_json(ACTIVE_TRADES_FILE, remaining)
    return exited_now # 청산 발생 여부 반환

# ==========================================================
# 12. 전략 실행
# ==========================================================
def execute_strategy(cfg):
    symbol = cfg['symbol']
    timeframe = cfg['timeframe']

    stats = load_json(STATS_FILE, {})
    last_exit = stats.get('last_exit_time', 0)
    since_exit = time.time() - last_exit if last_exit else None
    if last_exit and since_exit is not None and since_exit < REENTRY_COOLDOWN:
        print(f"[STRATEGY] Re-entry cooldown active ({since_exit:.0f}s / {REENTRY_COOLDOWN}s)")
        return

    try:
        ohlcv = exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=120)
    except Exception as e:
        print(f"[STRATEGY] fetch_ohlcv error: {e}"); return

    df = pd.DataFrame(ohlcv, columns=['ts','open','high','low','close','vol'])
    df = calc_indicators(df, cfg).dropna().reset_index(drop=True)
    if len(df) < 3:
        print("[STRATEGY] Not enough candles"); return

    # 마지막 OHLCV row는 진행 중인 미완성 캔들일 수 있다.
    # 백테스트와 신호 기준을 맞추기 위해 직전 확정 캔들만 사용한다.
    curr = df.iloc[-2]
    prev = df.iloc[-3]
    live = df.iloc[-1]
    curr_p = float(curr['close'])
    adx_v = float(curr['adx'])
    rsi_v = float(curr['rsi'])
    regime, regime_detail = classify_regime(curr, cfg)

    # heartbeat 저장 — 현재 전략 정보와 유효 파라미터만 기록
    effective_params = {
        key: cfg.get(key)
        for key in cfg.get('effective_param_keys', [])
        if key in cfg
    }
    heartbeat_payload = {
        "last_heartbeat": time.time(),
        "regime": regime,
        "regime_detail": regime_detail,
        "regime_score": regime_detail.get("score"),
        "regime_confidence": regime_detail.get("confidence"),
        "regime_confidence_label": regime_detail.get("confidence_label"),
        "regime_state": regime_detail.get("state"),
        "regime_summary": regime_detail.get("summary"),
        "regime_active_conditions": regime_detail.get("active_conditions", []),
        "regime_inactive_conditions": regime_detail.get("inactive_conditions", []),
        "regime_matched_patterns": regime_detail.get("matched_patterns", []),
        "regime_trigger_count": regime_detail.get("count"),
        "adx": adx_v,
        "rsi": rsi_v,
        "price": curr_p,
        "bb_upper": float(curr['bb_upper']),
        "bb_mid": float(curr['bb_mid']),
        "bb_lower": float(curr['bb_lower']),
        "kc_upper": float(curr['kc_upper']),
        "kc_lower": float(curr['kc_lower']),
        "st_direction": int(curr['st_direction']),
        "macd": float(curr['macd']),
        "macd_signal": float(curr['macd_signal']),
        "stoch_k": float(curr['stoch_k']),
        "stoch_d": float(curr['stoch_d']),
        "signal_candle_ts": str(curr.get('ts', '')),
        "live_candle_ts": str(live.get('ts', '')),
        "live_price": float(live['close']),
        "effective_param_keys": cfg.get('effective_param_keys', []),
        "ignored_param_keys": cfg.get('ignored_param_keys', []),
        "effective_params": effective_params,
    }
    heartbeat_payload.update(effective_params)
    save_json(STATUS_FILE, heartbeat_payload)

    active_trades = load_json(ACTIVE_TRADES_FILE, [])
    if len(active_trades) >= cfg['max_positions']:
        print(f"[STRATEGY] Max positions reached ({len(active_trades)}/{cfg['max_positions']})"); return

    # ── 이중 가드: 바이낸스 실제 포지션도 직접 조회 ──────────
    # active_trades 파일이 비어 있어도 실제 포지션이 있으면 진입 금지
    try:
        real_positions = [
            p for p in exchange.fetch_positions()
            if cfg['symbol'].replace('/', '') in p.get('symbol', '').replace('/', '')
            and float(p.get('contracts', 0)) > 0
        ]
        if len(real_positions) >= cfg['max_positions']:
            print(f"[STRATEGY] 🚨 실제 포지션 감지 ({len(real_positions)}개) — 진입 차단")
            # active_trades 파일이 비어있으면 sync로 복구
            if not active_trades:
                print("[STRATEGY] active_trades 불일치 — sync_positions 재실행")
                sync_positions(cfg)
            return
    except Exception as e:
        print(f"[STRATEGY] 포지션 조회 오류 (진입 차단): {e}")
        return  # 조회 실패 시 안전하게 진입 막음

    # strategy_engine에 위임
    sig = get_signal(curr, prev, cfg)
    signal = sig['signal']

    if not signal:
        if sig['skip_reason']:
            print(f"[STRATEGY] Skip: {sig['skip_reason']}")
        return

    tp_val = sig['tp_val']; sl_val = sig['sl_val']
    tp_p = sig['tp_p']; sl_p = sig['sl_p']
    reason = sig['reason']
    target_wr = calculate_target_win_rate(tp_p, sl_p, cfg['fee_rate'], cfg['slippage'])

    margin = get_margin_info()
    qty = (margin['free'] * cfg['risk_percent'] * cfg['leverage']) / curr_p

    print(f"[STRATEGY] {signal} | {cfg['strategy_names']} | "
          f"qty:{qty:.4f} | TP:${tp_val:,.1f} | SL:${sl_val:,.1f}")
    print(f"[STRATEGY] TP:{tp_p*100:.2f}% SL:{sl_p*100:.2f}% "
          f"손익비:{tp_p/sl_p:.2f}:1 "
          f"손익분기:{target_wr:.1f}%")

    ok, available, required = check_sufficient_margin(
        qty, curr_p, tp_p, sl_p, cfg['leverage'])
    if not ok:
        print(f"[STRATEGY] Insufficient margin: ${available:.2f} < ${required:.2f}"); return

    refreshed_active = load_json(ACTIVE_TRADES_FILE, [])
    if len(refreshed_active) >= cfg['max_positions']:
        print(f"[STRATEGY] Entry aborted: active_trades changed ({len(refreshed_active)}/{cfg['max_positions']})")
        return

    try:
        refreshed_positions = [
            p for p in exchange.fetch_positions()
            if cfg['symbol'].replace('/', '') in p.get('symbol', '').replace('/', '')
            and float(p.get('contracts', 0)) > 0
        ]
        if len(refreshed_positions) >= cfg['max_positions']:
            print(f"[STRATEGY] Entry aborted: real position already exists ({len(refreshed_positions)})")
            sync_positions(cfg)
            return
    except Exception as e:
        print(f"[STRATEGY] Final position check failed: {e}")
        return

    entry_time = time.time()
    try:
        print(f"[STRATEGY] Entering {signal} {qty:.4f} BTC @ ~${curr_p:,.2f} ({cfg['leverage']}x)")
        entry_order = exchange.create_order(symbol, 'market',
            'buy' if signal=="LONG" else 'sell', qty,
            params={'positionSide': signal})
        time.sleep(0.5)
    except Exception as e:
        print(f"[STRATEGY] Entry FAILED: {e}"); return

    entry_price, entry_price_source = fetch_order_average_price(entry_order, symbol, curr_p)
    if entry_price != curr_p:
        tp_val, sl_val = (
            entry_price * (1 + tp_p), entry_price * (1 - sl_p)
        ) if signal == "LONG" else (
            entry_price * (1 - tp_p), entry_price * (1 + sl_p)
        )
        print(f"[STRATEGY] Fill price adjusted: ${curr_p:,.2f} → ${entry_price:,.2f} ({entry_price_source})")

    ticket_id = datetime.now().strftime("%y%m%d_%H%M")
    tp_ok, sl_ok = place_tp_sl_orders(signal, qty, tp_val, sl_val, ticket_id, symbol)

    active = load_json(ACTIVE_TRADES_FILE, [])
    entry_record = {
        "ticket_id": ticket_id,
        "side": signal,
        "qty": qty,
        "entry_price": entry_price,
        "signal_price": curr_p,
        "entry_price_source": entry_price_source,
        "tp_price": tp_val,
        "sl_price": sl_val,
        "regime": regime,
        "timeframe": cfg.get('timeframe', ''),
        "strategy_key": cfg.get('strategy_key',''),
        "strategy_names": cfg.get('strategy_names',''),
        "tp_order_id": "SUCCESS" if tp_ok else "FAILED",
        "sl_order_id": "SUCCESS" if sl_ok else "FAILED",
        "tp_retry_count": 0,
        "sl_retry_count": 0,
        "entry_time": entry_time,
        "entry_reason": reason,
        "adx": adx_v,
        "rsi": rsi_v,
        "leverage": cfg.get('leverage'),
        "risk_percent": cfg.get('risk_percent'),
        "target_win_rate": target_wr,
        "tp_pct": tp_p * 100,
        "sl_pct": sl_p * 100,
        "margin_total": margin.get('total'),
        "margin_free": margin.get('free'),
        "entry_notional": qty * entry_price,
    }
    active.append(entry_record)
    save_json(ACTIVE_TRADES_FILE, active)
    log_trade(f"ENTRY_{signal}", entry_price, 0, {
        "ticket_id": ticket_id,
        "side": signal,
        "symbol": symbol,
        "timeframe": cfg.get('timeframe', ''),
        "strategy_key": cfg.get('strategy_key',''),
        "strategy_names": cfg.get('strategy_names',''),
        "regime": regime,
        "regime_score": regime_detail.get("score"),
        "regime_confidence": regime_detail.get("confidence"),
        "entry_price": entry_price,
        "signal_price": curr_p,
        "entry_price_source": entry_price_source,
        "tp_price": tp_val,
        "sl_price": sl_val,
        "qty": qty,
        "entry_notional": qty * entry_price,
        "leverage": cfg.get('leverage'),
        "risk_percent": cfg.get('risk_percent'),
        "tp_pct": tp_p * 100,
        "sl_pct": sl_p * 100,
        "target_win_rate": target_wr,
        "entry_reason": reason,
        "adx": adx_v,
        "rsi": rsi_v,
        "margin_total": margin.get('total'),
        "margin_free": margin.get('free'),
        "tp_order_id": entry_record["tp_order_id"],
        "sl_order_id": entry_record["sl_order_id"],
    })

    send_entry_alert(signal, cfg, entry_price, reason,
                     tp_val, sl_val, qty, tp_p, sl_p,
                     ticket_id, adx_v, rsi_v)
    print(f"[STRATEGY] Done: {ticket_id} {signal} "
          f"TP={'OK' if tp_ok else 'FAIL'} SL={'OK' if sl_ok else 'FAIL'}")

# ==========================================================
# 13. 메인 루프
# ==========================================================
if __name__ == "__main__":
    print("=" * 60)
    print("[BOT] Starting — bot_config.json 기반 동적 파라미터 모드")
    print(f"[BOT] CONFIG_FILE = {CONFIG_FILE}")
    print("=" * 60)

    if not acquire_bot_lock():
        raise SystemExit(1)

    cfg = load_config()
    print(f"[BOT] Strategy : {cfg['strategy_names']}")
    print(f"[BOT] Symbol={cfg['symbol']} TF={cfg['timeframe']} "
          f"Leverage={cfg['leverage']}x ADX≥{cfg['adx_threshold']}")

    # Discord 웹훅 URL 확인
    if DISCORD_WEBHOOK_URL:
        print(f"[BOT] Discord Webhook: 설정됨 ✅")
    else:
        print(f"[BOT] Discord Webhook: ❌ 미설정 — .env DISCORD_WEBHOOK_URL 확인 필요")

    init_leverage(cfg)

    prev_runtime_sig = build_runtime_signature(cfg)
    prev_leverage_sig = (cfg.get('symbol'), cfg.get('leverage'))

    while True:
        try:
            cfg = load_config()

            cur_runtime_sig = build_runtime_signature(cfg)
            cur_leverage_sig = (cfg.get('symbol'), cfg.get('leverage'))
            if cur_runtime_sig != prev_runtime_sig:
                changed_items = diff_runtime_signature(prev_runtime_sig, cur_runtime_sig)
                print(f"[CONFIG] 설정 변경 감지: {cfg.get('strategy_names','N/A')} "
                      f"(적용: {cfg.get('applied_at','?')})")
                if changed_items:
                    print(f"[CONFIG] 변경 항목: {', '.join(changed_items[:8])}")
                if cur_leverage_sig != prev_leverage_sig:
                    init_leverage(cfg)
                prev_runtime_sig = cur_runtime_sig
                prev_leverage_sig = cur_leverage_sig

            status = load_json(STATUS_FILE, {})
            active = load_json(ACTIVE_TRADES_FILE, [])

            try:
                margin = get_margin_info()
            except Exception as e:
                margin = {'free': 0, 'total': 0}

            record_balance_snapshot(margin)

            win, loss, _, wr_str = get_win_rate()
            print(
                f"[{datetime.now().strftime('%H:%M:%S')}] "
                f"{cfg['strategy_names'][:18]:18s} | "
                f"Regime:{status.get('regime','N/A'):5} | "
                f"Price:${status.get('price',0):,.1f} | "
                f"ADX:{status.get('adx',0):.1f} | "
                f"RSI:{status.get('rsi',0):.1f} | "
                f"Active:{len(active)} | "
                f"Free:{margin.get('free',0):,.0f} USDT | "
                f"WR:{wr_str}({win}W/{loss}L)"
            )

            exited_this_loop = False
            try:
                exited_this_loop = manage_exits(cfg)
            except Exception as e:
                print(f"[MAIN] manage_exits error: {e}")

            if not exited_this_loop:
                try:
                    sync_positions(cfg)
                except Exception as e:
                    print(f"[MAIN] sync error: {e}")

            # ── 청산된 루프에서는 재진입 금지 ────────────────
            # 이유: manage_exits()가 active_trades를 비운 직후
            # execute_strategy()가 포지션 없음으로 판단해 즉시 재진입
            if exited_this_loop:
                print(f"[MAIN] 청산 발생 — 이번 루프 재진입 스킵 (다음 루프부터 가능)")
            else:
                # ── 쿨다운 추가 방어선 ───────────────────────
                _stats = load_json(STATS_FILE, {})
                _last_exit = _stats.get('last_exit_time', 0)
                _since_exit = time.time() - _last_exit
                if _last_exit > 0 and _since_exit < REENTRY_COOLDOWN:
                    print(f"[MAIN] 재진입 쿨다운 중 ({_since_exit:.0f}s / {REENTRY_COOLDOWN}s)")
                else:
                    try:
                        execute_strategy(cfg)
                    except Exception as e:
                        print(f"[MAIN] execute_strategy error: {e}")

        except Exception as e:
            print(f"[MAIN] Unexpected error: {e}")

        time.sleep(10)
