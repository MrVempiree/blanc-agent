"""Blanc Aureluis Trade paper module ke tests. Koi net nahi, koi real paisa nahi."""
import tempfile
import unittest
from pathlib import Path

from blanc_trade import (PAPER_ONLY, PaperTrader, TradeError,
                         assert_paper_only, ema, fetch_ohlc, fetch_ticker,
                         normalize_coin, real_trade_blocked, rsi,
                         scalping_signal, vwap)


def make_candles(closes, volume=10.0):
    return [{"ts": i, "open": c, "high": c + 0.1, "low": c - 0.1,
             "close": c, "vwap": c, "volume": volume}
            for i, c in enumerate(closes)]


def zigzag(start, up_step, down_step, steps=60):
    closes = [start]
    for i in range(steps):
        closes.append(closes[-1] + (up_step if i % 2 == 0 else down_step))
    return closes


FAKE_TICKER = {"error": [], "result": {"XXBTZUSD": {
    "a": ["100001.0", "1", "1.0"], "b": ["99999.0", "1", "1.0"],
    "c": ["100000.0", "0.5"], "v": ["10.0", "20.0"],
    "p": ["99000.0", "99500.0"], "t": [100, 200],
    "l": ["98000.0", "97000.0"], "h": ["101000.0", "102000.0"],
    "o": "98500.0"}}}

FAKE_OHLC = {"error": [], "result": {"XXBTZUSD": [
    [1700000000, "100.0", "110.0", "90.0", "105.0", "102.0", "12.5", 42],
    [1700000300, "105.0", "115.0", "100.0", "112.0", "108.0", "9.0", 30],
], "last": 1700000300}}


class TestIndicators(unittest.TestCase):
    def test_ema_known_values(self):
        # k = 2/3; e0=1, e1=1+2/3, e2=1.6667+2/3*1.3333=2.5556
        out = ema([1, 2, 3], 2)
        self.assertAlmostEqual(out[0], 1.0)
        self.assertAlmostEqual(out[1], 5 / 3)
        self.assertAlmostEqual(out[2], 23 / 9)

    def test_ema_flat_and_errors(self):
        self.assertEqual(ema([7, 7, 7], 9), [7.0, 7.0, 7.0])
        with self.assertRaises(ValueError):
            ema([], 9)
        with self.assertRaises(ValueError):
            ema([1, 2], 0)

    def test_rsi_known_value(self):
        # period=2, changes +1,-1,+1 -> avg gain .75, avg loss .25 -> RSI 75
        self.assertAlmostEqual(rsi([10, 11, 10, 11], period=2), 75.0)

    def test_rsi_extremes_and_flat(self):
        self.assertEqual(rsi(list(range(1, 20))), 100.0)
        self.assertEqual(rsi(list(range(20, 1, -1))), 0.0)
        self.assertEqual(rsi([5.0] * 20), 50.0)
        with self.assertRaises(ValueError):
            rsi([1, 2, 3])  # period 14 ke liye data kam

    def test_vwap_known_value(self):
        # typical prices 10 (vol 10) aur 20 (vol 30) -> (100+600)/40 = 17.5
        candles = [{"high": 12, "low": 9, "close": 9, "volume": 10},
                   {"high": 21, "low": 18, "close": 21, "volume": 30}]
        self.assertAlmostEqual(vwap(candles), 17.5)

    def test_vwap_zero_volume_fallback_and_kraken_rows(self):
        rows = [[0, "10", "12", "9", "9", "10", "0", 1],
                [1, "20", "21", "18", "21", "20", "0", 1]]
        self.assertAlmostEqual(vwap(rows), 15.0)  # (10+20)/2 simple average
        with self.assertRaises(ValueError):
            vwap([])


class TestSignal(unittest.TestCase):
    def test_long(self):
        result = scalping_signal(make_candles(zigzag(100.0, 1.0, -0.6)))
        self.assertEqual(result["signal"], "LONG")
        self.assertGreater(result["ema_fast"], result["ema_slow"])
        self.assertGreater(result["price"], result["vwap"])
        self.assertLess(result["rsi"], 70)
        self.assertTrue(all(isinstance(r, str) for r in result["reasons"]))

    def test_short(self):
        result = scalping_signal(make_candles(zigzag(200.0, -1.0, 0.6)))
        self.assertEqual(result["signal"], "SHORT")
        self.assertLess(result["ema_fast"], result["ema_slow"])
        self.assertLess(result["price"], result["vwap"])
        self.assertGreater(result["rsi"], 30)

    def test_hold_flat(self):
        result = scalping_signal(make_candles([100.0] * 40))
        self.assertEqual(result["signal"], "HOLD")
        self.assertEqual(result["rsi"], 50.0)

    def test_hold_overbought_despite_uptrend(self):
        result = scalping_signal(make_candles([100.0 + i for i in range(40)]))
        self.assertEqual(result["signal"], "HOLD")
        self.assertEqual(result["rsi"], 100.0)
        self.assertTrue(any("overbought" in r for r in result["reasons"]))

    def test_hold_not_enough_data(self):
        result = scalping_signal(make_candles([100.0] * 10))
        self.assertEqual(result["signal"], "HOLD")
        self.assertIsNone(result["ema_fast"])
        self.assertIn("Not enough data", result["reasons"][0])


class TestKrakenParsing(unittest.TestCase):
    def test_ticker_parsing_and_pair_mapping(self):
        urls = []

        def transport(url):
            urls.append(url)
            return FAKE_TICKER

        tick = fetch_ticker("BTC", transport=transport)
        self.assertIn("pair=XBTUSD", urls[0])  # BTC -> XBT Kraken naam
        self.assertEqual(tick["last"], 100000.0)
        self.assertEqual(tick["bid"], 99999.0)
        self.assertEqual(tick["ask"], 100001.0)
        self.assertEqual(tick["high"], 102000.0)
        self.assertEqual(tick["low"], 97000.0)

    def test_doge_pair_mapping(self):
        urls = []
        fetch_ticker("doge", transport=lambda u: urls.append(u) or FAKE_TICKER)
        self.assertIn("pair=XDGUSD", urls[0])  # DOGE -> XDG Kraken naam

    def test_ohlc_parsing(self):
        urls = []

        def transport(url):
            urls.append(url)
            return FAKE_OHLC

        candles = fetch_ohlc("ETH", interval=5, transport=transport)
        self.assertIn("pair=ETHUSD", urls[0])
        self.assertIn("interval=5", urls[0])
        self.assertEqual(len(candles), 2)
        self.assertEqual(candles[0]["close"], 105.0)
        self.assertEqual(candles[1]["volume"], 9.0)
        self.assertEqual(candles[1]["ts"], 1700000300)

    def test_kraken_error_and_network_failure(self):
        with self.assertRaises(TradeError):
            fetch_ticker("BTC", transport=lambda u: {
                "error": ["EQuery:Unknown asset pair"], "result": {}})

        def boom(url):
            raise OSError("net band hai")

        with self.assertRaises(TradeError) as ctx:
            fetch_ticker("BTC", transport=boom)
        self.assertIn("check your connection", str(ctx.exception))

    def test_bad_coin_and_interval(self):
        with self.assertRaises(TradeError):
            fetch_ticker("SHIB", transport=lambda u: FAKE_TICKER)
        with self.assertRaises(TradeError):
            fetch_ohlc("BTC", interval=7, transport=lambda u: FAKE_OHLC)
        self.assertEqual(normalize_coin("xbt/usd"), "BTC")
        self.assertEqual(normalize_coin(" sol "), "SOL")


class TraderTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "blanc.db")
        # Rate 100 rakha hai taaki hisaab saaf dikhe: $100 coin = Rs 10,000.
        self.trader = PaperTrader(self.db, env={"BLANC_USDINR": "100"})

    def tearDown(self):
        self.trader.close()
        self.tmp.cleanup()


class TestPaperPortfolio(TraderTestCase):
    def test_starts_with_nakli_one_lakh(self):
        report = self.trader.portfolio_report(prices_usd={})
        self.assertEqual(report["cash_inr"], 100000.0)
        self.assertEqual(report["total_value_inr"], 100000.0)
        self.assertEqual(report["total_pnl_inr"], 0.0)
        self.assertEqual(report["holdings"], [])

    def test_buy_fee_math_exact(self):
        # Rs 10,000 ka buy $100 par (Rs 10,000/coin): fee Rs 10,
        # qty = 9990/10000 = 0.999, cash 90,000 bacha.
        r = self.trader.paper_buy("BTC", 10000, price_usd=100)
        self.assertAlmostEqual(r["fee_inr"], 10.0)
        self.assertAlmostEqual(r["qty"], 0.999)
        self.assertAlmostEqual(r["cash_left_inr"], 90000.0)

    def test_sell_fee_and_realized_pnl_exact(self):
        self.trader.paper_buy("BTC", 10000, price_usd=100)
        # Poora 0.999 BTC $110 (Rs 11,000) par: gross 10,989,
        # fee 10.989, proceeds 10,978.011, realized = 978.011.
        r = self.trader.paper_sell("BTC", "all", price_usd=110)
        self.assertAlmostEqual(r["qty"], 0.999)
        self.assertAlmostEqual(r["fee_inr"], 10.989)
        self.assertAlmostEqual(r["proceeds_inr"], 10978.011)
        self.assertAlmostEqual(r["realized_pnl_inr"], 978.011)
        self.assertAlmostEqual(r["cash_left_inr"], 100978.011)

    def test_round_trip_same_price_loses_only_fees(self):
        self.trader.paper_buy("ETH", 10000, price_usd=100)
        r = self.trader.paper_sell("ETH", "all", price_usd=100)
        # Buy fee 10 + sell fee 9.99 = 19.99 loss, aur kuch nahi.
        self.assertAlmostEqual(r["realized_pnl_inr"], -19.99)
        self.assertAlmostEqual(r["cash_left_inr"], 99980.01)

    def test_insufficient_cash_blocked(self):
        with self.assertRaises(TradeError) as ctx:
            self.trader.paper_buy("BTC", 100001, price_usd=100)
        self.assertIn("Not enough paper cash", str(ctx.exception))
        # Balance negative nahi gaya, trade record bhi nahi bana.
        self.assertEqual(self.trader.portfolio_report({})["cash_inr"], 100000.0)
        self.assertEqual(self.trader.trade_history(), [])

    def test_sell_more_than_holding_blocked(self):
        self.trader.paper_buy("BTC", 10000, price_usd=100)
        with self.assertRaises(TradeError) as ctx:
            self.trader.paper_sell("BTC", 1.0, price_usd=100)  # paas 0.999 hai
        self.assertIn("do not hold that much", str(ctx.exception))
        with self.assertRaises(TradeError):
            self.trader.paper_sell("SOL", "all", price_usd=100)  # hai hi nahi

    def test_avg_price_and_partial_sell(self):
        self.trader.paper_buy("BTC", 10000, price_usd=100)   # 0.999 @ cost 10000
        self.trader.paper_buy("BTC", 10000, price_usd=200)   # 0.4995 @ cost 10000
        report = self.trader.portfolio_report({"BTC": 200})
        holding = report["holdings"][0]
        self.assertAlmostEqual(holding["qty"], 1.4985)
        self.assertAlmostEqual(holding["avg_price_inr"], 20000 / 1.4985)
        self.trader.paper_sell("BTC", 0.4985, price_usd=200)
        report = self.trader.portfolio_report({"BTC": 200})
        self.assertAlmostEqual(report["holdings"][0]["qty"], 1.0)
        # Avg price partial sell ke baad bhi wahi rehta hai.
        self.assertAlmostEqual(report["holdings"][0]["avg_price_inr"],
                               20000 / 1.4985)

    def test_portfolio_report_pnl_math(self):
        self.trader.paper_buy("BTC", 10000, price_usd=100)
        report = self.trader.portfolio_report({"BTC": 110})
        # Value 0.999*11000 = 10,989; unrealized 989; kul 1,00,989.
        self.assertAlmostEqual(report["cash_inr"], 90000.0)
        self.assertAlmostEqual(report["holdings_value_inr"], 10890 + 99)
        self.assertAlmostEqual(report["unrealized_pnl_inr"], 989.0)
        self.assertAlmostEqual(report["realized_pnl_inr"], 0.0)
        self.assertAlmostEqual(report["total_value_inr"], 100989.0)
        self.assertAlmostEqual(report["total_pnl_inr"], 989.0)
        # Hisaab band hona chahiye: total = start + realized + unrealized.
        self.assertAlmostEqual(
            report["total_value_inr"],
            report["start_cash_inr"] + report["realized_pnl_inr"]
            + report["unrealized_pnl_inr"])

    def test_report_missing_price_errors(self):
        self.trader.paper_buy("BTC", 10000, price_usd=100)
        with self.assertRaises(TradeError):
            self.trader.portfolio_report({"ETH": 100})

    def test_persistence_across_reopen(self):
        self.trader.paper_buy("BTC", 10000, price_usd=100)
        self.trader.close()
        reopened = PaperTrader(self.db, env={"BLANC_USDINR": "100"})
        try:
            report = reopened.portfolio_report({"BTC": 100})
            self.assertAlmostEqual(report["cash_inr"], 90000.0)  # reset nahi
            self.assertAlmostEqual(report["holdings"][0]["qty"], 0.999)
            self.assertEqual(len(reopened.trade_history()), 1)
        finally:
            reopened.close()
            self.trader = PaperTrader(self.db, env={"BLANC_USDINR": "100"})

    def test_history_records_everything(self):
        self.trader.paper_buy("BTC", 10000, price_usd=100)
        self.trader.paper_sell("BTC", "all", price_usd=110)
        history = self.trader.trade_history()
        self.assertEqual([t["side"] for t in history], ["SELL", "BUY"])
        sell = history[0]
        self.assertEqual(sell["coin"], "BTC")
        self.assertAlmostEqual(sell["price_usd"], 110.0)
        self.assertAlmostEqual(sell["price_inr"], 11000.0)
        self.assertAlmostEqual(sell["fee_inr"], 10.989)
        self.assertAlmostEqual(sell["realized_pnl_inr"], 978.011)
        self.assertTrue(sell["ts"])

    def test_bad_amounts_blocked(self):
        for bad in (0, -500, "das hazaar", None):
            with self.assertRaises(TradeError):
                self.trader.paper_buy("BTC", bad, price_usd=100)
        self.trader.paper_buy("BTC", 10000, price_usd=100)
        for bad in (0, -1, "aadha"):
            with self.assertRaises(TradeError):
                self.trader.paper_sell("BTC", bad, price_usd=100)


class TestToolStrings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "blanc.db")
        self.trader = PaperTrader(
            self.db, env={"BLANC_USDINR": "100"},
            transport=lambda url: FAKE_OHLC if "OHLC" in url else FAKE_TICKER)

    def tearDown(self):
        self.trader.close()
        self.tmp.cleanup()

    def test_price_string(self):
        text = self.trader.price("BTC")
        self.assertIn("$100,000.00", text)
        self.assertIn("approx", text)  # rate approximate saaf likha hai

    def test_buy_sell_report_history_strings(self):
        buy_text = self.trader.buy("BTC", 10000)  # live fake price $100,000
        self.assertIn("Paper BUY complete", buy_text)
        self.assertIn("fictional money", buy_text)
        report_text = self.trader.report()
        self.assertIn("Paper portfolio", report_text)
        self.assertIn("BTC:", report_text)
        sell_text = self.trader.sell("BTC", "all")
        self.assertIn("Paper SELL complete", sell_text)
        history_text = self.trader.history()
        self.assertIn("SELL", history_text)
        self.assertIn("BUY", history_text)

    def test_tool_errors_are_strings_not_crashes(self):
        self.assertIn("is not supported", self.trader.price("SHIB"))
        self.assertIn("Not enough paper cash", self.trader.buy("BTC", 999999999))
        self.assertIn("do not hold any", self.trader.sell("BTC", "all"))
        self.assertIn("No paper trades yet", self.trader.history())

    def test_signal_string(self):
        text = self.trader.signal("BTC")  # fake OHLC me sirf 2 candles
        self.assertIn("HOLD", text)
        self.assertIn("Not enough data", text)
        self.assertIn("no auto-trading", text)


class TestPaperOnlyGuard(unittest.TestCase):
    def test_paper_only_flag_and_refusal(self):
        self.assertTrue(PAPER_ONLY)
        text = real_trade_blocked("BTC", 10000)
        self.assertIn("paper", text.lower())
        self.assertIn("will not trade with real money", text)

    def test_broker_key_in_env_blocked(self):
        with self.assertRaises(TradeError):
            assert_paper_only({"KRAKEN_API_KEY": "xyz"})
        with self.assertRaises(TradeError):
            assert_paper_only({"BROKER_PASSWORD": "xyz"})
        tmp = tempfile.TemporaryDirectory()
        try:
            with self.assertRaises(TradeError):
                PaperTrader(str(Path(tmp.name) / "b.db"),
                            env={"BINANCE_API_SECRET": "xyz"})
        finally:
            tmp.cleanup()

    def test_llm_keys_and_rate_env_allowed(self):
        # Blanc ki LLM keys se paper module ko koi dikkat nahi honi chahiye.
        self.assertTrue(assert_paper_only(
            {"OPENAI_API_KEY": "x", "BLANC_USDINR": "83"}))
        self.assertTrue(assert_paper_only(None))

    def test_default_rate_is_labelled_approximate(self):
        tmp = tempfile.TemporaryDirectory()
        trader = PaperTrader(str(Path(tmp.name) / "b.db"), env={},
                             transport=lambda url: FAKE_TICKER)
        try:
            self.assertEqual(trader.usd_inr, 83.0)
            self.assertIn("approx", trader.price("BTC"))
            self.assertIn("approx", trader.report())
        finally:
            trader.close()
            tmp.cleanup()

    def test_bad_rate_blocked(self):
        tmp = tempfile.TemporaryDirectory()
        try:
            with self.assertRaises(TradeError):
                PaperTrader(str(Path(tmp.name) / "b.db"),
                            env={"BLANC_USDINR": "abc"})
            with self.assertRaises(TradeError):
                PaperTrader(str(Path(tmp.name) / "b.db"), usd_inr=0)
        finally:
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
