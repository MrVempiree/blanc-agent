"""Blanc — Aureluis Trade paper-trading module.

PAPER TRADING ONLY. Is module me real paisa, broker login, exchange API key
ya asli order ka koi code hai hi nahi — hai bhi nahi hona chahiye. Sirf:
  1. Kraken public price (keyless, sirf padhna)
  2. Nakli Rs 1,00,000 se paper portfolio (SQLite)
  3. Signal analysis (EMA/RSI/VWAP) — analysis only, auto-trade kabhi nahi

Currency decision (imaandari se):
  Kraken price USD me deta hai, paper account INR (Rs) me hai. Dono ko jodne
  ke liye ek FIXED, configurable USDINR rate use hota hai:
  env BLANC_USDINR (ya USDINR), default 83.0. Ye rate APPROXIMATE hai —
  asli market rate nahi, live FX feed nahi. Har trade par usi rate se
  price_inr = price_usd * rate ban kar DB me save hota hai, isliye P&L math
  andar se poora consistent hai. Rate badlo to purane trades nahi badalte,
  sirf naye trades aur report ki current value naye rate se banti hai.
  User ko har jagah "approx rate" likh kar dikhaya jata hai.

Fees: har side 0.1% (buy par bhi, sell par bhi) — scalping me fees profit
kha jati hain, isliye paper result me fees hamesha gini jati hain.

Buy ka matlab: amount_inr = cash se kul kitna katega (fee samet).
  fee = amount * 0.1%, qty = (amount - fee) / price_inr.
  Cost basis = amount (fee samet), isliye avg price break-even price hai.
Sell ka matlab: qty coin becho, gross = qty * price_inr,
  fee = gross * 0.1%, cash me gross - fee aata hai.
  Realized P&L = (gross - fee) - qty * avg_price.
Is hisaab se hamesha: cash + holdings value = start cash + realized +
unrealized P&L. Koi number sajaya nahi gaya.

DB tables (apni alag, MemoryStore ki tables ko haath nahi lagta):
  paper_portfolio(coin, qty, avg_price_inr)  — holdings; 'INR' row = cash
  paper_trades(...)                          — har paper trade ka record
"""
import json
import os
import sqlite3
import urllib.request
from datetime import datetime

PAPER_ONLY = True

START_CASH_INR = 100000.0          # nakli Rs 1,00,000
FEE_RATE = 0.001                   # 0.1% har side
DEFAULT_USDINR = 83.0              # approximate fixed rate, env se badal sakte ho

# Coin -> Kraken pair mapping.
# Kraken apne purane naam use karta hai: BTC ko XBT, DOGE ko XDG kehta hai.
# Baaki coins seedhe <COIN>USD hain. Response me result ki key canonical
# naam hoti hai (jaise XXBTZUSD, XDGUSD), isliye parsing me key ka naam
# assume nahi karte — result ki pehli value lete hain.
COIN_PAIRS = {
    "BTC": "XBTUSD",
    "ETH": "ETHUSD",
    "SOL": "SOLUSD",
    "XRP": "XRPUSD",
    "ADA": "ADAUSD",
    "DOGE": "XDGUSD",
}
SUPPORTED_COINS = tuple(COIN_PAIRS)
_COIN_ALIASES = {"XBT": "BTC", "XDG": "DOGE"}

KRAKEN_TICKER_URL = "https://api.kraken.com/0/public/Ticker"
KRAKEN_OHLC_URL = "https://api.kraken.com/0/public/OHLC"
_OHLC_INTERVALS = (1, 5, 15, 30, 60, 240, 1440, 10080, 21600)

# Env me ye naam dikhe to matlab koi real broker/exchange key ghusane ki
# koshish kar raha hai — paper module wahi ruk jayega. LLM wali API keys
# (OPENAI_API_KEY wagera) is list me nahi hain, unse koi dikkat nahi.
_BROKER_KEY_WORDS = ("BROKER", "KRAKEN", "BINANCE", "COINDCX", "COINBASE",
                     "BYBIT", "WAZIRX", "ZERODHA", "UPSTOX", "GROWW", "ANGELONE")


class TradeError(Exception):
    """Paper trade ki har galti — message hamesha simple Hinglish me."""


def real_trade_blocked(*args, **kwargs):
    """Real-money trade ki maang par parent ye tool wire kar sakta hai."""
    return ("Real paisa wala trade Blanc nahi karega, broh. Ye sirf paper "
            "trading hai — nakli paisa, practice ke liye. Broker/exchange "
            "login ya API key kabhi mat do. Asli trade karna hai to woh "
            "tum khud apne haath se karoge, pehle paper par prove karo.")


def assert_paper_only(env=None):
    """Env me broker/exchange key dikhe to ruk jao. Paper only, pakka."""
    if not PAPER_ONLY:  # kabhi True se hataya gaya to bhi rukna hai
        raise TradeError("PAPER_ONLY band hai — trade module nahi chalega. "
                         "Real paisa wala code yahan allowed nahi hai.")
    for key in (env or {}):
        upper = str(key).upper()
        if any(word in upper for word in _BROKER_KEY_WORDS) and (
                "KEY" in upper or "SECRET" in upper or "TOKEN" in upper
                or "PASSWORD" in upper or "BROKER" in upper):
            raise TradeError(
                f"Env me '{key}' dikha — ye real broker/exchange key lagti "
                "hai. Blanc sirf paper trading karta hai, real key yahan "
                "mat rakho. Woh key hatao, phir paper trade chalega.")
    return True


def normalize_coin(coin):
    """'btc', 'BTC/USD', 'XBT' sab -> 'BTC'. Galat coin par Hinglish error."""
    c = str(coin or "").strip().upper()
    for sep in ("/", "-", "_"):
        if sep in c:
            c = c.split(sep)[0]
    c = _COIN_ALIASES.get(c, c)
    if c not in COIN_PAIRS:
        raise TradeError(
            f"'{coin}' coin supported nahi hai. Sirf ye coins hain: "
            + ", ".join(SUPPORTED_COINS) + ".")
    return c


def _pair_for(pair_or_coin):
    """Coin naam ('BTC') ya seedha Kraken pair ('XBTUSD') dono chalenge."""
    raw = str(pair_or_coin or "").strip().upper()
    try:
        return COIN_PAIRS[normalize_coin(raw)]
    except TradeError:
        if raw.endswith("USD") and len(raw) > 3:
            return raw
        raise


def _default_transport(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Blanc"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8", "ignore"))


def _kraken_get(url, transport):
    """Transport = callable(url) -> parsed JSON dict. Tests fake dete hain."""
    fetch = transport or _default_transport
    try:
        data = fetch(url)
    except TradeError:
        raise
    except Exception as exc:
        raise TradeError(
            "Kraken se price nahi aaya — net check karo aur dobara try "
            f"karo. (Error: {exc})") from exc
    if not isinstance(data, dict):
        raise TradeError("Kraken ka jawab samajh nahi aaya, dobara try karo.")
    errors = data.get("error") or []
    if errors:
        raise TradeError("Kraken ne error diya: " + "; ".join(map(str, errors))
                         + ". Coin/pair check karke dobara try karo.")
    result = data.get("result")
    if not isinstance(result, dict) or not result:
        raise TradeError("Kraken ke jawab me price data nahi mila, "
                         "dobara try karo.")
    return result


def fetch_ticker(pair, transport=None):
    """Kraken public ticker. pair = coin ('BTC') ya Kraken pair ('XBTUSD').

    Return: dict(pair, last, bid, ask, high, low, volume, vwap, open)
    sab USD floats. Keyless hai, koi login nahi chahiye.
    """
    kraken_pair = _pair_for(pair)
    result = _kraken_get(f"{KRAKEN_TICKER_URL}?pair={kraken_pair}", transport)
    # Result ki key canonical naam hoti hai (XXBTZUSD wagera) — pehli value lo.
    raw = next(iter(result.values()))
    try:
        return {
            "pair": kraken_pair,
            "last": float(raw["c"][0]),
            "bid": float(raw["b"][0]),
            "ask": float(raw["a"][0]),
            "high": float(raw["h"][1]),
            "low": float(raw["l"][1]),
            "volume": float(raw["v"][1]),
            "vwap": float(raw["p"][1]),
            "open": float(raw["o"]),
        }
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise TradeError("Kraken ticker ka format samajh nahi aaya, "
                         "dobara try karo.") from exc


def fetch_ohlc(pair, interval=5, transport=None):
    """Kraken public OHLC candles. interval minutes me (5 = scalping default).

    Return: list of dict(ts, open, high, low, close, vwap, volume), USD me.
    Aakhri candle abhi ban rahi hoti hai (Kraken ki aadat) — signal me ye
    baat yaad rakho, woh candle badal sakti hai.
    """
    kraken_pair = _pair_for(pair)
    if int(interval) not in _OHLC_INTERVALS:
        raise TradeError(
            f"Interval {interval} minute supported nahi hai. Inme se chuno: "
            + ", ".join(map(str, _OHLC_INTERVALS)) + ".")
    url = f"{KRAKEN_OHLC_URL}?pair={kraken_pair}&interval={int(interval)}"
    result = _kraken_get(url, transport)
    rows = None
    for key, value in result.items():
        if key != "last" and isinstance(value, list):
            rows = value
            break
    if rows is None:
        raise TradeError("Kraken ke jawab me candle data nahi mila, "
                         "dobara try karo.")
    candles = []
    try:
        for r in rows:
            # Kraken row: [time, open, high, low, close, vwap, volume, count]
            candles.append({
                "ts": int(r[0]), "open": float(r[1]), "high": float(r[2]),
                "low": float(r[3]), "close": float(r[4]),
                "vwap": float(r[5]), "volume": float(r[6]),
            })
    except (IndexError, TypeError, ValueError) as exc:
        raise TradeError("Kraken candle ka format samajh nahi aaya, "
                         "dobara try karo.") from exc
    return candles


# ---------------------------------------------------------------- indicators
# Pure functions — koi DB nahi, koi trade nahi, sirf hisaab.

def ema(values, period):
    """Exponential Moving Average ki poori list (values jitni lambi).

    Seed pehli value se hota hai, k = 2/(period+1). Ye simple aur test
    karne layak tareeka hai; shuru ki values thodi kam bharosemand hoti
    hain, isliye signal ke liye kaafi candles chahiye.
    """
    vals = [float(v) for v in values]
    if not vals:
        raise ValueError("EMA ke liye values khaali hain.")
    if int(period) < 1:
        raise ValueError("EMA period kam se kam 1 hona chahiye.")
    k = 2.0 / (int(period) + 1)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(out[-1] + k * (v - out[-1]))
    return out


def rsi(values, period=14):
    """Relative Strength Index (Wilder smoothing), aakhri value 0-100.

    70 ke upar = overbought (bahut tez chadh chuka), 30 ke neeche =
    oversold (bahut gir chuka). Sirf upar gaya to 100, sirf neeche to 0,
    bilkul flat to 50.
    """
    vals = [float(v) for v in values]
    period = int(period)
    if period < 1:
        raise ValueError("RSI period kam se kam 1 hona chahiye.")
    if len(vals) <= period:
        raise ValueError(
            f"RSI ke liye kam se kam {period + 1} values chahiye, "
            f"mili {len(vals)}.")
    gains, losses = [], []
    for prev, cur in zip(vals, vals[1:]):
        diff = cur - prev
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    if avg_gain == 0:
        return 0.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


def _candle_parts(candle):
    """Candle dict ya Kraken list row -> (high, low, close, volume)."""
    if isinstance(candle, dict):
        return (float(candle["high"]), float(candle["low"]),
                float(candle["close"]), float(candle.get("volume", 0.0)))
    # Kraken row: [time, open, high, low, close, vwap, volume, count]
    return float(candle[2]), float(candle[3]), float(candle[4]), float(candle[6])


def vwap(candles):
    """Volume Weighted Average Price — din ka 'sahi daam' jaisa reference.

    Typical price (high+low+close)/3 ko volume se weight karke average.
    Volume bilkul zero ho to simple average de dete hain (jhootha number
    banane se achha hai seedha average, aur caller ko pata rahe).
    """
    rows = [_candle_parts(c) for c in candles]
    if not rows:
        raise ValueError("VWAP ke liye candles khaali hain.")
    total_vol = sum(r[3] for r in rows)
    if total_vol <= 0:
        return sum((r[0] + r[1] + r[2]) / 3.0 for r in rows) / len(rows)
    return sum(((r[0] + r[1] + r[2]) / 3.0) * r[3] for r in rows) / total_vol


def scalping_signal(candles, fast=9, slow=21, rsi_period=14):
    """EMA trend + VWAP position + RSI filter se LONG/SHORT/HOLD analysis.

    ANALYSIS ONLY — ye function kabhi trade nahi karta, sirf samjhata hai.
    Signal ka matlab guarantee bilkul nahi; chhota sample dekh kar strategy
    ko proven mat samjho.

    Return: dict(signal, reasons[Hinglish], ema_fast, ema_slow, rsi, vwap,
    price). Data kam ho to HOLD + wajah.
    """
    closes = [_candle_parts(c)[2] for c in candles]
    need = max(slow, rsi_period) + 1
    if len(closes) < need:
        return {"signal": "HOLD",
                "reasons": [f"Data kam hai — kam se kam {need} candles "
                            f"chahiye, mili {len(closes)}. Abhi koi signal "
                            "bharosemand nahi, HOLD rakho."],
                "ema_fast": None, "ema_slow": None, "rsi": None,
                "vwap": None, "price": closes[-1] if closes else None}
    ema_fast_list = ema(closes, fast)
    ema_slow_list = ema(closes, slow)
    ema_fast, ema_slow = ema_fast_list[-1], ema_slow_list[-1]
    prev_fast, prev_slow = ema_fast_list[-2], ema_slow_list[-2]
    rsi_value = rsi(closes, rsi_period)
    vwap_value = vwap(candles)
    price = closes[-1]
    reasons = []

    trend_up = ema_fast > ema_slow
    trend_down = ema_fast < ema_slow
    if prev_fast <= prev_slow and trend_up:
        reasons.append(f"EMA{fast} ne EMA{slow} ko abhi upar cross kiya — "
                       "chhota trend upar ki taraf muda hai.")
    elif prev_fast >= prev_slow and trend_down:
        reasons.append(f"EMA{fast} ne EMA{slow} ko abhi neeche cross kiya — "
                       "chhota trend neeche ki taraf muda hai.")
    elif trend_up:
        reasons.append(f"EMA{fast} EMA{slow} ke upar hai — trend upar hai.")
    elif trend_down:
        reasons.append(f"EMA{fast} EMA{slow} ke neeche hai — trend neeche hai.")
    else:
        reasons.append("EMA fast aur slow barabar hain — trend saaf nahi hai.")

    above_vwap = price > vwap_value
    below_vwap = price < vwap_value
    if above_vwap:
        reasons.append("Price VWAP ke upar hai — kharidne wale aage hain.")
    elif below_vwap:
        reasons.append("Price VWAP ke neeche hai — bechne wale aage hain.")
    else:
        reasons.append("Price VWAP par hi hai — koi side saaf nahi hai.")

    reasons.append(f"RSI {rsi_value:.1f} hai"
                   + (" — overbought, bahut tez chadh chuka hai."
                      if rsi_value >= 70 else
                      " — oversold, bahut gir chuka hai."
                      if rsi_value <= 30 else " — beech me hai, theek hai."))

    if trend_up and above_vwap and rsi_value < 70:
        signal = "LONG"
        reasons.append("Teeno baatein upar ki taraf hain — paper LONG soch "
                       "sakte ho, stop-loss pehle tay karke. Guarantee "
                       "koi nahi hai.")
    elif trend_down and below_vwap and rsi_value > 30:
        signal = "SHORT"
        reasons.append("Teeno baatein neeche ki taraf hain — paper SHORT "
                       "soch sakte ho, stop-loss pehle tay karke. "
                       "Guarantee koi nahi hai.")
    else:
        signal = "HOLD"
        if trend_up and above_vwap and rsi_value >= 70:
            reasons.append("Trend upar hai par RSI overbought hai — abhi "
                           "ghusna risky hai, HOLD rakho.")
        elif trend_down and below_vwap and rsi_value <= 30:
            reasons.append("Trend neeche hai par RSI oversold hai — abhi "
                           "SHORT risky hai, HOLD rakho.")
        else:
            reasons.append("Signals mile-jule hain — saaf mauka nahi hai, "
                           "HOLD rakho. Har candle par trade zaroori nahi.")
    return {"signal": signal, "reasons": reasons, "ema_fast": ema_fast,
            "ema_slow": ema_slow, "rsi": rsi_value, "vwap": vwap_value,
            "price": price}


# ------------------------------------------------------------------- helpers

def _fmt_inr(amount):
    """Rs Indian grouping me: 100000 -> 'Rs 1,00,000.00'."""
    sign = "-" if amount < 0 else ""
    whole, _, frac = f"{abs(amount):.2f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    return f"{sign}Rs {whole}.{frac}"


def _fmt_qty(qty):
    return f"{qty:.8f}".rstrip("0").rstrip(".") or "0"


def _resolve_rate(env, usd_inr):
    if usd_inr is not None:
        rate = float(usd_inr)
    else:
        raw = None
        for source in (env or {}, os.environ):
            for key in ("BLANC_USDINR", "USDINR"):
                if source.get(key):
                    raw = source[key]
                    break
            if raw is not None:
                break
        try:
            rate = float(raw) if raw is not None else DEFAULT_USDINR
        except (TypeError, ValueError) as exc:
            raise TradeError(
                f"USDINR rate '{raw}' samajh nahi aaya — env me sahi "
                "number rakho, jaise BLANC_USDINR=83.") from exc
    if rate <= 0:
        raise TradeError("USDINR rate zero ya negative nahi ho sakta.")
    return rate


# -------------------------------------------------------------- paper trader

class PaperTrader:
    """Aureluis Trade paper portfolio. Nakli paisa, asli hisaab.

    db_path: SQLite file (MemoryStore wali hi file chalegi — tables alag
             hain, takraav nahi hoga).
    env:     dict jaise blanc.load_env() deta hai; BLANC_USDINR yahi se
             aata hai. Broker key dikhi to constructor hi ruk jayega.
    transport: callable(url) -> parsed JSON, tests ke liye fake.
    """

    def __init__(self, db_path, env=None, transport=None, usd_inr=None,
                 start_cash_inr=START_CASH_INR):
        assert_paper_only(env)
        self.db_path = str(db_path)
        self.transport = transport
        self.usd_inr = _resolve_rate(env, usd_inr)
        self.start_cash_inr = float(start_cash_inr)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS paper_portfolio(
                coin TEXT PRIMARY KEY, qty REAL NOT NULL,
                avg_price_inr REAL NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS paper_trades(
                id INTEGER PRIMARY KEY, ts TEXT, side TEXT, coin TEXT,
                qty REAL, price_usd REAL, price_inr REAL, fee_inr REAL,
                amount_inr REAL, realized_pnl_inr REAL DEFAULT 0);
            """
        )
        # Cash = 'INR' row. Pehli baar hi nakli Rs 1,00,000 padta hai;
        # dobara khulne par purana balance hi rehta hai, reset nahi hota.
        self.conn.execute(
            "INSERT OR IGNORE INTO paper_portfolio(coin, qty, avg_price_inr)"
            " VALUES('INR', ?, 1)", (self.start_cash_inr,))
        self.conn.commit()

    def close(self):
        self.conn.close()

    def _now(self):
        return datetime.now().isoformat(timespec="seconds")

    # -- andar ke hisaab (numeric, galti par TradeError) -------------------

    def _cash(self):
        row = self.conn.execute(
            "SELECT qty FROM paper_portfolio WHERE coin='INR'").fetchone()
        return float(row[0]) if row else 0.0

    def _holding(self, coin):
        row = self.conn.execute(
            "SELECT qty, avg_price_inr FROM paper_portfolio WHERE coin=?",
            (coin,)).fetchone()
        return (float(row[0]), float(row[1])) if row else (0.0, 0.0)

    def _live_price_usd(self, coin, price_usd):
        if price_usd is not None:
            price = float(price_usd)
            if price <= 0:
                raise TradeError("Price zero ya negative nahi ho sakta.")
            return price
        return fetch_ticker(coin, transport=self.transport)["last"]

    def paper_buy(self, coin, amount_inr, price_usd=None):
        """amount_inr cash se katega (0.1% fee samet), coin milega.

        price_usd None ho to Kraken se live price aata hai.
        Return dict: coin, qty, price_usd, price_inr, fee_inr, amount_inr,
        cash_left_inr.
        """
        coin = normalize_coin(coin)
        try:
            amount = float(amount_inr)
        except (TypeError, ValueError) as exc:
            raise TradeError(f"Amount '{amount_inr}' number nahi hai — "
                             "Rs me amount likho, jaise 10000.") from exc
        if amount <= 0:
            raise TradeError("Buy amount zero se zyada hona chahiye.")
        cash = self._cash()
        if amount > cash:
            raise TradeError(
                f"Paper cash kam hai — paas {_fmt_inr(cash)} hai, "
                f"{_fmt_inr(amount)} ka buy nahi ho sakta. Amount kam karo.")
        price_usd = self._live_price_usd(coin, price_usd)
        price_inr = price_usd * self.usd_inr
        fee = amount * FEE_RATE
        qty = (amount - fee) / price_inr
        old_qty, old_avg = self._holding(coin)
        new_qty = old_qty + qty
        # Cost basis fee samet hai, isliye avg = break-even price.
        new_avg = (old_qty * old_avg + amount) / new_qty
        self.conn.execute(
            "UPDATE paper_portfolio SET qty=? WHERE coin='INR'",
            (cash - amount,))
        self.conn.execute(
            "INSERT INTO paper_portfolio(coin, qty, avg_price_inr)"
            " VALUES(?,?,?) ON CONFLICT(coin) DO UPDATE SET"
            " qty=excluded.qty, avg_price_inr=excluded.avg_price_inr",
            (coin, new_qty, new_avg))
        self.conn.execute(
            "INSERT INTO paper_trades(ts, side, coin, qty, price_usd,"
            " price_inr, fee_inr, amount_inr, realized_pnl_inr)"
            " VALUES(?,?,?,?,?,?,?,?,0)",
            (self._now(), "BUY", coin, qty, price_usd, price_inr, fee, amount))
        self.conn.commit()
        return {"coin": coin, "qty": qty, "price_usd": price_usd,
                "price_inr": price_inr, "fee_inr": fee, "amount_inr": amount,
                "cash_left_inr": cash - amount}

    def paper_sell(self, coin, qty_or_all, price_usd=None):
        """qty coin becho ('all'/'sab' = poora holding), 0.1% fee katega.

        Return dict: coin, qty, price_usd, price_inr, fee_inr,
        proceeds_inr, realized_pnl_inr, cash_left_inr.
        """
        coin = normalize_coin(coin)
        held_qty, avg_price = self._holding(coin)
        if held_qty <= 0:
            raise TradeError(f"Paas {coin} hai hi nahi — bechne ko kuch "
                             "nahi hai. Pehle paper buy karo.")
        if isinstance(qty_or_all, str) and qty_or_all.strip().lower() in (
                "all", "sab", "poora", "pura", "full"):
            qty = held_qty
        else:
            try:
                qty = float(qty_or_all)
            except (TypeError, ValueError) as exc:
                raise TradeError(
                    f"Qty '{qty_or_all}' samajh nahi aayi — number likho "
                    "ya 'all' likho poora bechne ke liye.") from exc
        if qty <= 0:
            raise TradeError("Sell qty zero se zyada honi chahiye.")
        if qty > held_qty:
            raise TradeError(
                f"Itna {coin} paas nahi hai — holding {_fmt_qty(held_qty)} "
                f"{coin} hai, {_fmt_qty(qty)} bech nahi sakte.")
        price_usd = self._live_price_usd(coin, price_usd)
        price_inr = price_usd * self.usd_inr
        gross = qty * price_inr
        fee = gross * FEE_RATE
        proceeds = gross - fee
        realized = proceeds - qty * avg_price
        cash = self._cash()
        left_qty = held_qty - qty
        if left_qty <= 1e-12:
            self.conn.execute("DELETE FROM paper_portfolio WHERE coin=?",
                              (coin,))
            left_qty = 0.0
        else:
            self.conn.execute(
                "UPDATE paper_portfolio SET qty=? WHERE coin=?",
                (left_qty, coin))
        self.conn.execute(
            "UPDATE paper_portfolio SET qty=? WHERE coin='INR'",
            (cash + proceeds,))
        self.conn.execute(
            "INSERT INTO paper_trades(ts, side, coin, qty, price_usd,"
            " price_inr, fee_inr, amount_inr, realized_pnl_inr)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (self._now(), "SELL", coin, qty, price_usd, price_inr, fee,
             proceeds, realized))
        self.conn.commit()
        return {"coin": coin, "qty": qty, "price_usd": price_usd,
                "price_inr": price_inr, "fee_inr": fee,
                "proceeds_inr": proceeds, "realized_pnl_inr": realized,
                "cash_left_inr": cash + proceeds, "qty_left": left_qty}

    def portfolio_report(self, prices_usd=None):
        """Poora hisaab dict me. prices_usd = {coin: USD price} ya None
        (None ho to har holding ka live Kraken price aata hai).

        Return: cash_inr, holdings[{coin, qty, avg_price_inr,
        price_inr, value_inr, unrealized_pnl_inr}], holdings_value_inr,
        unrealized_pnl_inr, realized_pnl_inr, total_value_inr,
        total_pnl_inr, start_cash_inr, usd_inr.
        """
        rows = self.conn.execute(
            "SELECT coin, qty, avg_price_inr FROM paper_portfolio"
            " WHERE coin != 'INR' AND qty > 0 ORDER BY coin").fetchall()
        holdings = []
        for coin, qty, avg_price in rows:
            if prices_usd is not None:
                if coin not in prices_usd:
                    raise TradeError(
                        f"{coin} ka price nahi mila — report ke liye har "
                        "holding ka price chahiye.")
                price_usd = float(prices_usd[coin])
            else:
                price_usd = fetch_ticker(
                    coin, transport=self.transport)["last"]
            price_inr = price_usd * self.usd_inr
            value = qty * price_inr
            holdings.append({
                "coin": coin, "qty": float(qty),
                "avg_price_inr": float(avg_price), "price_usd": price_usd,
                "price_inr": price_inr, "value_inr": value,
                "unrealized_pnl_inr": value - qty * float(avg_price),
            })
        cash = self._cash()
        realized = self.conn.execute(
            "SELECT COALESCE(SUM(realized_pnl_inr), 0) FROM paper_trades"
        ).fetchone()[0]
        holdings_value = sum(h["value_inr"] for h in holdings)
        unrealized = sum(h["unrealized_pnl_inr"] for h in holdings)
        total = cash + holdings_value
        return {
            "cash_inr": cash, "holdings": holdings,
            "holdings_value_inr": holdings_value,
            "unrealized_pnl_inr": unrealized,
            "realized_pnl_inr": float(realized),
            "total_value_inr": total,
            "total_pnl_inr": float(realized) + unrealized,
            "start_cash_inr": self.start_cash_inr,
            "usd_inr": self.usd_inr,
        }

    def trade_history(self, limit=20):
        """Numeric history list, naye trade pehle."""
        rows = self.conn.execute(
            "SELECT id, ts, side, coin, qty, price_usd, price_inr, fee_inr,"
            " amount_inr, realized_pnl_inr FROM paper_trades"
            " ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
        keys = ("id", "ts", "side", "coin", "qty", "price_usd", "price_inr",
                "fee_inr", "amount_inr", "realized_pnl_inr")
        return [dict(zip(keys, row)) for row in rows]

    # -- tool-friendly Hinglish strings (parent inhe tool banayega) --------
    # Galti par bhi string hi lautti hai, exception nahi — tool crash nahi
    # hoga, user ko wajah Hinglish me mil jayegi.

    def price(self, coin):
        """trade_price tool: live price USD + approx Rs me."""
        try:
            coin = normalize_coin(coin)
            tick = fetch_ticker(coin, transport=self.transport)
        except TradeError as exc:
            return str(exc)
        return (f"{coin} ka live price ${tick['last']:,.2f} hai "
                f"(approx {_fmt_inr(tick['last'] * self.usd_inr)}, "
                f"rate 1 USD = Rs {self.usd_inr:g} approx). "
                f"24 ghante high ${tick['high']:,.2f}, "
                f"low ${tick['low']:,.2f}.")

    def signal(self, coin, interval=5):
        """trade_signal tool: 5-minute candles par scalping analysis."""
        try:
            coin = normalize_coin(coin)
            candles = fetch_ohlc(coin, interval=interval,
                                 transport=self.transport)
        except TradeError as exc:
            return str(exc)
        result = scalping_signal(candles)
        lines = [f"{coin} {interval}-minute scalping analysis: "
                 f"{result['signal']}"]
        if result["price"] is not None:
            lines.append(f"Price ${result['price']:,.2f}"
                         + (f", EMA9 {result['ema_fast']:,.2f}, "
                            f"EMA21 {result['ema_slow']:,.2f}, "
                            f"RSI {result['rsi']:.1f}, "
                            f"VWAP ${result['vwap']:,.2f}"
                            if result["ema_fast"] is not None else ""))
        lines += ["- " + reason for reason in result["reasons"]]
        lines.append("Ye sirf analysis hai — auto trade nahi hoga, aur "
                     "signal ki koi guarantee nahi hoti.")
        return "\n".join(lines)

    def buy(self, coin, amount):
        """paper_buy tool: amount = Rs me kitne ka kharidna hai (fee samet)."""
        try:
            r = self.paper_buy(coin, amount)
        except TradeError as exc:
            return str(exc)
        return (f"Paper BUY ho gaya: {_fmt_qty(r['qty'])} {r['coin']} "
                f"${r['price_usd']:,.2f} par (approx "
                f"{_fmt_inr(r['price_inr'])} per coin, rate 1 USD = "
                f"Rs {self.usd_inr:g} approx). Kul {_fmt_inr(r['amount_inr'])}"
                f" kata, usme fee {_fmt_inr(r['fee_inr'])}. "
                f"Paper cash bacha {_fmt_inr(r['cash_left_inr'])}. "
                "Ye nakli paisa hai, asli trade nahi hua.")

    def sell(self, coin, qty_or_all):
        """paper_sell tool: qty number ya 'all' poora bechne ke liye."""
        try:
            r = self.paper_sell(coin, qty_or_all)
        except TradeError as exc:
            return str(exc)
        pnl = r["realized_pnl_inr"]
        return (f"Paper SELL ho gaya: {_fmt_qty(r['qty'])} {r['coin']} "
                f"${r['price_usd']:,.2f} par. Fee {_fmt_inr(r['fee_inr'])} "
                f"kat kar {_fmt_inr(r['proceeds_inr'])} cash me aaya. "
                f"Is trade ka {'profit' if pnl >= 0 else 'loss'} "
                f"{_fmt_inr(abs(pnl))}. Paper cash ab "
                f"{_fmt_inr(r['cash_left_inr'])}. "
                "Ye nakli paisa hai, asli trade nahi hua.")

    def report(self):
        """paper_report tool: poora portfolio Hinglish me."""
        try:
            r = self.portfolio_report()
        except TradeError as exc:
            return str(exc)
        lines = ["Paper portfolio (nakli paisa, practice ke liye):",
                 f"Cash: {_fmt_inr(r['cash_inr'])}"]
        if r["holdings"]:
            for h in r["holdings"]:
                lines.append(
                    f"{h['coin']}: {_fmt_qty(h['qty'])} coin, avg kharid "
                    f"{_fmt_inr(h['avg_price_inr'])} (fee samet), abhi "
                    f"{_fmt_inr(h['price_inr'])}, value "
                    f"{_fmt_inr(h['value_inr'])}, unrealized P&L "
                    f"{_fmt_inr(h['unrealized_pnl_inr'])}")
        else:
            lines.append("Holding: koi coin nahi hai abhi.")
        lines.append(f"Kul value: {_fmt_inr(r['total_value_inr'])} "
                     f"(shuru {_fmt_inr(r['start_cash_inr'])} tha)")
        lines.append(f"Realized P&L (bech kar pakka): "
                     f"{_fmt_inr(r['realized_pnl_inr'])}")
        lines.append(f"Unrealized P&L (abhi kagaz par): "
                     f"{_fmt_inr(r['unrealized_pnl_inr'])}")
        lines.append(f"Kul P&L fees kat kar: {_fmt_inr(r['total_pnl_inr'])}")
        lines.append(f"Note: USD->Rs rate 1 USD = Rs {self.usd_inr:g} "
                     "approx fixed hai, asli market rate nahi.")
        return "\n".join(lines)

    def history(self, limit=10):
        """Paper trades ki list Hinglish me, naye pehle."""
        trades = self.trade_history(limit)
        if not trades:
            return "Abhi koi paper trade nahi hua hai."
        lines = [f"Aakhri {len(trades)} paper trade:"]
        for t in trades:
            line = (f"{t['ts']} {t['side']} {_fmt_qty(t['qty'])} {t['coin']}"
                    f" @ ${t['price_usd']:,.2f}, fee "
                    f"{_fmt_inr(t['fee_inr'])}, amount "
                    f"{_fmt_inr(t['amount_inr'])}")
            if t["side"] == "SELL":
                line += f", P&L {_fmt_inr(t['realized_pnl_inr'])}"
            lines.append(line)
        return "\n".join(lines)
