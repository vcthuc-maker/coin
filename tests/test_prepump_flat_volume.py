import unittest
import pandas as pd
from mexc_top_gainers import technical_phase
from mexc_early import classify_early, PREP

class FlatVolumeTests(unittest.TestCase):
    def test_live_warning_and_guards(self):
        row = {"status": "THEO DÕI", "change24_pct": 2}
        m = {"1m": 0, "5m": 0, "15m": 0, "rvol": 3,
             "volume5m": 9000, "base_width": 1, "distance": -.2,
             "held": 0, "wick": .1, "buy_share": .65, "closed_ts": 960}
        self.assertEqual(technical_phase(row, m, 1000)[0], PREP)
        for patch in ({"buy_share": .4}, {"rvol": 1}, {"wick": .7},
                      {"5m": -1}, {"closed_ts": 700}, {"volume5m": 100}):
            self.assertNotEqual(technical_phase(row, {**m, **patch}, 1000)[0], PREP)
        self.assertEqual(technical_phase(row, {**m, "buy_share": None}, 1000)[0], PREP)

    def test_scheduled_warning_and_future_rejection(self):
        t = 1700000000
        rows = [{"t": t+i*60, "open": 1, "close": 1,
                 "high": 1.0001, "low": .999, "amount": 1000 if i < 63 else 3000}
                for i in range(65)]
        df = pd.DataFrame(rows)
        market = {"coin": "TEST/USDT", "change24": 2}
        now = t+65*60
        self.assertEqual(classify_early(market, df, now=now)["trạng thái"], PREP)
        self.assertIsNone(classify_early(market, df, now=now-1))
        df["amount"] = 1000
        self.assertIsNone(classify_early(market, df, now=now))
