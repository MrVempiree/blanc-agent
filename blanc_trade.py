"""Blanc — Aureluis Trade paper-trading module.

PAPER TRADING ONLY. This module contains no code for real money, broker
logins, exchange API keys, or real orders — and it never should. Only:
  1. Kraken public prices (keyless, read-only)
  2. A paper portfolio with a fictional Rs 1,00,000 (SQLite)
  3. Signal analysis (EMA/RSI/VWAP) — analysis only, never auto-trading

Currency decision (stated honestly):
  Kraken prices are in USD; the paper account is in INR (Rs). They are
  linked by one FIXED, configurable USDINR rate: env BLANC_USDINR (or
  USDINR), default 83.0. This rate is APPROXIMATE — not the real market
  rate and not a live FX feed. Every trade saves
  price_inr = price_usd * rate in the DB, so the P&L math is fully
  internally consistent. Changing the rate does not alter old trades;
  only new trades and the report's current value use the new rate.
  The user always sees it labelled as an "approx rate".

Fees: 0.1% on each side (buy and sell) — in scalping, fees eat the
profit, so paper results always include fees.

Buy semantics: amount_inr = the total deducted from cash (including fee).
  fee = amount * 0.1%, qty = (amount - fee) / price_inr.
  Cost basis = amount (including fee), so the average price is the
  break-even price.
Sell semantics: sell qty coins, gross = qty * price_inr,
  fee = gross * 0.1%, and gross - fee is added to cash.
  Realized P&L = (gross - fee) - qty * avg_price.
With this accounting, always: cash + holdings value = start cash +
realized + unrealized P&L. No number is dressed up.

DB tables (its own; MemoryStore tables are untouched):
  paper_portfolio(coin, qty, avg_price_inr)  — holdings; 'INR' row = cash
  paper_trades(...)                          — record of every paper trade
"""
import json
import os
import sqlite3
import urllib.request
from datetime import datetime

PAPER_ONLY = True

START_CASH_INR = 100000.0          # fictional Rs 1,00,000
FEE_RATE = 0.001                   # 0.1% per side
DEFAULT_USDINR = 83.0              # approximate fixed rate; can be changed via env

# Coin -> Kraken pair mapping.
# Kraken uses its legacy names: BTC is XBT, DOGE is XDG.
# Other coins are plain <COIN>USD. In responses, the result key is the
# canonical name (e.g. XXBTZUSD, XDGUSD), so parsing does not assume the
# key name — it takes the first value in result.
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

# If one of these names appears in env, someone is trying to insert a
# real broker/exchange key — the paper module stops right there. LLM API
# keys (OPENAI_API_KEY etc.) are not in this list and are fine.
_BROKER_KEY_WORDS = ("BROKER", "KRAKEN", "BINANCE", "COINDCX", "COINBASE",
                     "BYBIT", "WAZIRX", "ZERODHA", "UPSTOX", "GROWW", "ANGELONE")


class TradeError(Exception):
    """Every paper-trade error — the message is always in plain English."""


def real_trade_blocked(*args, **kwargs):
    """The parent can wire this tool for real-money trade requests."""
    return ("Blanc will not trade with real money. This is paper "
            "trading only — fictional money, for practice. Never share a "
            "broker/exchange login or API key. If you want to trade for real, "
            "do it yourself manually, and prove it on paper first.")


def assert_paper_only(env=None):
    """Stop if a broker/exchange key appears in env. Paper only, guaranteed."""
    if not PAPER_ONLY:  # must stop even if this is ever changed from True
        raise TradeError("PAPER_ONLY is off — the trade module will not run. "
                         "Real-money code is not allowed here.")
    for key in (env or {}):
        upper = str(key).upper()
        if any(word in upper for word in _BROKER_KEY_WORDS) and (
                "KEY" in upper or "SECRET" in upper or "TOKEN" in upper
                or "PASSWORD" in upper or "BROKER" in upper):
            raise TradeError(
                f"'{key}' was found in env — this looks like a real broker/exchange key. "
                "Blanc only does paper trading; do not keep a real key here. "
                "Remove that key, then paper trading will work.")
    return True


def normalize_coin(coin):
    """'btc', 'BTC/USD', 'XBT' all -> 'BTC'. Error for an invalid coin."""
    c = str(coin or "").strip().upper()
    for sep in ("/", "-", "_"):
        if sep in c:
            c = c.split(sep)[0]
    c = _COIN_ALIASES.get(c, c)
    if c not in COIN_PAIRS:
        raise TradeError(
            f"Coin '{coin}' is not supported. Supported coins: "
            + ", ".join(SUPPORTED_COINS) + ".")
    return c


def _pair_for(pair_or_coin):
    """A coin name ('BTC') or a direct Kraken pair ('XBTUSD') both work."""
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
    """Transport = callable(url) -> parsed JSON dict. Tests pass a fake."""
    fetch = transport or _default_transport
    try:
        data = fetch(url)
    except TradeError:
        raise
    except Exception as exc:
        raise TradeError(
            "Could not get a price from Kraken — check your connection and try "
            f"again. (Error: {exc})") from exc
    if not isinstance(data, dict):
        raise TradeError("The Kraken response could not be understood; please try again.")
    errors = data.get("error") or []
    if errors:
        raise TradeError("Kraken returned an error: " + "; ".join(map(str, errors))
                         + ". Check the coin/pair and try again.")
    result = data.get("result")
    if not isinstance(result, dict) or not result:
        raise TradeError("No price data in the Kraken response; "
                         "please try again.")
    return result


def fetch_ticker(pair, transport=None):
    """Kraken public ticker. pair = a coin ('BTC') or Kraken pair ('XBTUSD').

    Return: dict(pair, last, bid, ask, high, low, volume, vwap, open)
    all USD floats. Keyless; no login required.
    """
    kraken_pair = _pair_for(pair)
    result = _kraken_get(f"{KRAKEN_TICKER_URL}?pair={kraken_pair}", transport)
    # The result key is the canonical name (XXBTZUSD etc.) — take the first value.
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
        raise TradeError("The Kraken ticker format could not be understood; "
                         "please try again.") from exc


def fetch_ohlc(pair, interval=5, transport=None):
    """Kraken public OHLC candles. interval is in minutes (5 = scalping default).

    Returns: list of dict(ts, open, high, low, close, vwap, volume), in USD.
    The last candle is still forming (Kraken behavior) — keep that in
    mind for signals, as that candle can still change.
    """
    kraken_pair = _pair_for(pair)
    if int(interval) not in _OHLC_INTERVALS:
        raise TradeError(
            f"Interval {interval} minutes is not supported. Choose one of: "
            + ", ".join(map(str, _OHLC_INTERVALS)) + ".")
    url = f"{KRAKEN_OHLC_URL}?pair={kraken_pair}&interval={int(interval)}"
    result = _kraken_get(url, transport)
    rows = None
    for key, value in result.items():
        if key != "last" and isinstance(value, list):
            rows = value
            break
    if rows is None:
        raise TradeError("No candle data in the Kraken response; "
                         "please try again.")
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
        raise TradeError("The Kraken candle format could not be understood; "
                         "please try again.") from exc
    return candles


# ---------------------------------------------------------------- indicators
# Pure functions — no DB, no trading, just calculations.

def ema(values, period):
    """Full Exponential Moving Average list (same length as values).

    Seeded with the first value, k = 2/(period+1). This is a simple,
    testable approach; early values are less reliable, so signals need
    enough candles.
    """
    vals = [float(v) for v in values]
    if not vals:
        raise ValueError("Values for EMA are empty.")
    if int(period) < 1:
        raise ValueError("EMA period must be at least 1.")
    k = 2.0 / (int(period) + 1)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(out[-1] + k * (v - out[-1]))
    return out


def rsi(values, period=14):
    """Relative Strength Index (Wilder smoothing), final value 0-100.

    Above 70 = overbought (risen too fast), below 30 = oversold
    (fallen too far). Only up moves give 100, only down moves give 0,
    and completely flat gives 50.
    """
    vals = [float(v) for v in values]
    period = int(period)
    if period < 1:
        raise ValueError("RSI period must be at least 1.")
    if len(vals) <= period:
        raise ValueError(
            f"RSI needs at least {period + 1} values; "
            f"got {len(vals)}.")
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
    """Candle dict or Kraken list row -> (high, low, close, volume)."""
    if isinstance(candle, dict):
        return (float(candle["high"]), float(candle["low"]),
                float(candle["close"]), float(candle.get("volume", 0.0)))
    # Kraken row: [time, open, high, low, close, vwap, volume, count]
    return float(candle[2]), float(candle[3]), float(candle[4]), float(candle[6])


def vwap(candles):
    """Volume Weighted Average Price — a reference for the day's fair price.

    The typical price (high+low+close)/3, averaged with volume weights.
    If volume is entirely zero, a simple average is returned (better a
    plain average than a fabricated number, and the caller can tell).
    """
    rows = [_candle_parts(c) for c in candles]
    if not rows:
        raise ValueError("Candles for VWAP are empty.")
    total_vol = sum(r[3] for r in rows)
    if total_vol <= 0:
        return sum((r[0] + r[1] + r[2]) / 3.0 for r in rows) / len(rows)
    return sum(((r[0] + r[1] + r[2]) / 3.0) * r[3] for r in rows) / total_vol


def scalping_signal(candles, fast=9, slow=21, rsi_period=14):
    """LONG/SHORT/HOLD analysis from EMA trend + VWAP position + RSI filter.

    ANALYSIS ONLY — this function never trades; it only explains.
    A signal is not a guarantee; do not treat a strategy as proven from
    a small sample.

    Returns: dict(signal, reasons, ema_fast, ema_slow, rsi, vwap, price).
    With too little data, HOLD plus the reason.
    """
    closes = [_candle_parts(c)[2] for c in candles]
    need = max(slow, rsi_period) + 1
    if len(closes) < need:
        return {"signal": "HOLD",
                "reasons": [f"Not enough data — at least {need} candles "
                            f"are needed, got {len(closes)}. No signal is "
                            "reliable yet; stay on HOLD."],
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
        reasons.append(f"EMA{fast} has just crossed above EMA{slow} — "
                       "the short-term trend has turned upward.")
    elif prev_fast >= prev_slow and trend_down:
        reasons.append(f"EMA{fast} has just crossed below EMA{slow} — "
                       "the short-term trend has turned downward.")
    elif trend_up:
        reasons.append(f"EMA{fast} is above EMA{slow} — the trend is up.")
    elif trend_down:
        reasons.append(f"EMA{fast} is below EMA{slow} — the trend is down.")
    else:
        reasons.append("Fast and slow EMA are equal — the trend is unclear.")

    above_vwap = price > vwap_value
    below_vwap = price < vwap_value
    if above_vwap:
        reasons.append("Price is above VWAP — buyers are ahead.")
    elif below_vwap:
        reasons.append("Price is below VWAP — sellers are ahead.")
    else:
        reasons.append("Price is exactly at VWAP — neither side is clear.")

    reasons.append(f"RSI is {rsi_value:.1f}"
                   + (" — overbought; it has risen too fast."
                      if rsi_value >= 70 else
                      " — oversold; it has fallen too far."
                      if rsi_value <= 30 else " — in the middle range, which is fine."))

    if trend_up and above_vwap and rsi_value < 70:
        signal = "LONG"
        reasons.append("All three factors point up — a paper LONG could be considered, "
                       "with a stop-loss decided first. There is no "
                       "guarantee.")
    elif trend_down and below_vwap and rsi_value > 30:
        signal = "SHORT"
        reasons.append("All three factors point down — a paper SHORT could be considered, "
                       "with a stop-loss decided first. "
                       "There is no guarantee.")
    else:
        signal = "HOLD"
        if trend_up and above_vwap and rsi_value >= 70:
            reasons.append("The trend is up but RSI is overbought — entering "
                           "now is risky; stay on HOLD.")
        elif trend_down and below_vwap and rsi_value <= 30:
            reasons.append("The trend is down but RSI is oversold — a SHORT "
                           "now is risky; stay on HOLD.")
        else:
            reasons.append("Signals are mixed — there is no clear opportunity; "
                           "stay on HOLD. Trading every candle is not necessary.")
    return {"signal": signal, "reasons": reasons, "ema_fast": ema_fast,
            "ema_slow": ema_slow, "rsi": rsi_value, "vwap": vwap_value,
            "price": price}


# ------------------------------------------------------------------- helpers

def _fmt_inr(amount):
    """Rs with Indian digit grouping: 100000 -> 'Rs 1,00,000.00'."""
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
                f"USDINR rate '{raw}' could not be understood — set a valid "
                "number in env, e.g. BLANC_USDINR=83.") from exc
    if rate <= 0:
        raise TradeError("USDINR rate cannot be zero or negative.")
    return rate


# -------------------------------------------------------------- paper trader

class PaperTrader:
    """Aureluis Trade paper portfolio. Fictional money, real accounting.

    db_path: SQLite file (the MemoryStore file works too — the tables
             are separate, so there is no clash).
    env:     dict as returned by blanc.load_env(); BLANC_USDINR comes
             from here. If a broker key is present, the constructor stops.
    transport: callable(url) -> parsed JSON; a fake for tests.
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
        # Cash = the 'INR' row. The fictional Rs 1,00,000 is added only
        # the first time; reopening keeps the old balance, never resets.
        self.conn.execute(
            "INSERT OR IGNORE INTO paper_portfolio(coin, qty, avg_price_inr)"
            " VALUES('INR', ?, 1)", (self.start_cash_inr,))
        self.conn.commit()

    def close(self):
        self.conn.close()

    def _now(self):
        return datetime.now().isoformat(timespec="seconds")

    # -- internal calculations (numeric; TradeError on failure) ----------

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
                raise TradeError("Price cannot be zero or negative.")
            return price
        return fetch_ticker(coin, transport=self.transport)["last"]

    def paper_buy(self, coin, amount_inr, price_usd=None):
        """amount_inr is deducted from cash (including the 0.1% fee) for coins.

        If price_usd is None, the live Kraken price is used.
        Returns a dict: coin, qty, price_usd, price_inr, fee_inr, amount_inr,
        cash_left_inr.
        """
        coin = normalize_coin(coin)
        try:
            amount = float(amount_inr)
        except (TypeError, ValueError) as exc:
            raise TradeError(f"Amount '{amount_inr}' is not a number — "
                             "enter the amount in Rs, e.g. 10000.") from exc
        if amount <= 0:
            raise TradeError("Buy amount must be greater than zero.")
        cash = self._cash()
        if amount > cash:
            raise TradeError(
                f"Not enough paper cash — you have {_fmt_inr(cash)}, "
                f"so a {_fmt_inr(amount)} buy is not possible. Reduce the amount.")
        price_usd = self._live_price_usd(coin, price_usd)
        price_inr = price_usd * self.usd_inr
        fee = amount * FEE_RATE
        qty = (amount - fee) / price_inr
        old_qty, old_avg = self._holding(coin)
        new_qty = old_qty + qty
        # Cost basis includes the fee, so avg = break-even price.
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
        """Sell qty coins ('all', plus Hindi aliases, = the full holding); 0.1% fee applies.

        Returns a dict: coin, qty, price_usd, price_inr, fee_inr,
        proceeds_inr, realized_pnl_inr, cash_left_inr.
        """
        coin = normalize_coin(coin)
        held_qty, avg_price = self._holding(coin)
        if held_qty <= 0:
            raise TradeError(f"You do not hold any {coin} — there is nothing "
                             "to sell. Do a paper buy first.")
        if isinstance(qty_or_all, str) and qty_or_all.strip().lower() in (
                "all", "sab", "poora", "pura", "full"):
            qty = held_qty
        else:
            try:
                qty = float(qty_or_all)
            except (TypeError, ValueError) as exc:
                raise TradeError(
                    f"Qty '{qty_or_all}' could not be understood — enter a number "
                    "or 'all' to sell the full holding.") from exc
        if qty <= 0:
            raise TradeError("Sell qty must be greater than zero.")
        if qty > held_qty:
            raise TradeError(
                f"You do not hold that much {coin} — holding is {_fmt_qty(held_qty)} "
                f"{coin}; you cannot sell {_fmt_qty(qty)}.")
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
        """Full accounting as a dict. prices_usd = {coin: USD price} or None
        (if None, each holding uses the live Kraken price).

        Returns: cash_inr, holdings[{coin, qty, avg_price_inr,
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
                        f"No price for {coin} — the report needs a price "
                        "for every holding.")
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
        """Numeric history list, newest trades first."""
        rows = self.conn.execute(
            "SELECT id, ts, side, coin, qty, price_usd, price_inr, fee_inr,"
            " amount_inr, realized_pnl_inr FROM paper_trades"
            " ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
        keys = ("id", "ts", "side", "coin", "qty", "price_usd", "price_inr",
                "fee_inr", "amount_inr", "realized_pnl_inr")
        return [dict(zip(keys, row)) for row in rows]

    # -- tool-friendly English strings (the parent turns these into tools) -
    # Errors also return a string, not an exception — the tool does not
    # crash, and the user gets the reason in English.

    def price(self, coin):
        """trade_price tool: live price in USD plus approx Rs."""
        try:
            coin = normalize_coin(coin)
            tick = fetch_ticker(coin, transport=self.transport)
        except TradeError as exc:
            return str(exc)
        return (f"{coin} live price is ${tick['last']:,.2f} "
                f"(approx {_fmt_inr(tick['last'] * self.usd_inr)}, "
                f"rate 1 USD = Rs {self.usd_inr:g} approx). "
                f"24-hour high ${tick['high']:,.2f}, "
                f"low ${tick['low']:,.2f}.")

    def signal(self, coin, interval=5):
        """trade_signal tool: scalping analysis on 5-minute candles."""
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
        lines.append("This is analysis only — no auto-trading, and "
                     "the signal comes with no guarantee.")
        return "\n".join(lines)

    def buy(self, coin, amount):
        """paper_buy tool: amount = how much to buy in Rs (including fee)."""
        try:
            r = self.paper_buy(coin, amount)
        except TradeError as exc:
            return str(exc)
        return (f"Paper BUY complete: {_fmt_qty(r['qty'])} {r['coin']} "
                f"at ${r['price_usd']:,.2f} (approx "
                f"{_fmt_inr(r['price_inr'])} per coin, rate 1 USD = "
                f"Rs {self.usd_inr:g} approx). Total {_fmt_inr(r['amount_inr'])}"
                f" deducted, including a fee of {_fmt_inr(r['fee_inr'])}. "
                f"Paper cash remaining: {_fmt_inr(r['cash_left_inr'])}. "
                "This is fictional money; no real trade happened.")

    def sell(self, coin, qty_or_all):
        """paper_sell tool: qty as a number, or 'all' to sell the full holding."""
        try:
            r = self.paper_sell(coin, qty_or_all)
        except TradeError as exc:
            return str(exc)
        pnl = r["realized_pnl_inr"]
        return (f"Paper SELL complete: {_fmt_qty(r['qty'])} {r['coin']} "
                f"at ${r['price_usd']:,.2f}. After a fee of {_fmt_inr(r['fee_inr'])}, "
                f"{_fmt_inr(r['proceeds_inr'])} was added to cash. "
                f"This trade's {'profit' if pnl >= 0 else 'loss'}: "
                f"{_fmt_inr(abs(pnl))}. Paper cash now: "
                f"{_fmt_inr(r['cash_left_inr'])}. "
                "This is fictional money; no real trade happened.")

    def report(self):
        """paper_report tool: the full portfolio in English."""
        try:
            r = self.portfolio_report()
        except TradeError as exc:
            return str(exc)
        lines = ["Paper portfolio (fictional money, for practice):",
                 f"Cash: {_fmt_inr(r['cash_inr'])}"]
        if r["holdings"]:
            for h in r["holdings"]:
                lines.append(
                    f"{h['coin']}: {_fmt_qty(h['qty'])} coin, avg buy "
                    f"{_fmt_inr(h['avg_price_inr'])} (including fee), now "
                    f"{_fmt_inr(h['price_inr'])}, value "
                    f"{_fmt_inr(h['value_inr'])}, unrealized P&L "
                    f"{_fmt_inr(h['unrealized_pnl_inr'])}")
        else:
            lines.append("Holdings: no coins at the moment.")
        lines.append(f"Total value: {_fmt_inr(r['total_value_inr'])} "
                     f"(started with {_fmt_inr(r['start_cash_inr'])})")
        lines.append(f"Realized P&L (locked in by selling): "
                     f"{_fmt_inr(r['realized_pnl_inr'])}")
        lines.append(f"Unrealized P&L (on paper for now): "
                     f"{_fmt_inr(r['unrealized_pnl_inr'])}")
        lines.append(f"Total P&L after fees: {_fmt_inr(r['total_pnl_inr'])}")
        lines.append(f"Note: USD->Rs rate 1 USD = Rs {self.usd_inr:g} "
                     "is a fixed approximation, not the real market rate.")
        return "\n".join(lines)

    def history(self, limit=10):
        """List of paper trades in English, newest first."""
        trades = self.trade_history(limit)
        if not trades:
            return "No paper trades yet."
        lines = [f"Last {len(trades)} paper trade(s):"]
        for t in trades:
            line = (f"{t['ts']} {t['side']} {_fmt_qty(t['qty'])} {t['coin']}"
                    f" @ ${t['price_usd']:,.2f}, fee "
                    f"{_fmt_inr(t['fee_inr'])}, amount "
                    f"{_fmt_inr(t['amount_inr'])}")
            if t["side"] == "SELL":
                line += f", P&L {_fmt_inr(t['realized_pnl_inr'])}"
            lines.append(line)
        return "\n".join(lines)
