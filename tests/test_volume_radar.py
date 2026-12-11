import unittest
from volume_radar import ratios, high_volume, priority, classify, update_history, rank_alerts

class VolumeRadarTests(unittest.TestCase):
    def setUp(self):
        self.power = {"pair": "POWER_USDT", "price": .13541,
                      "change24_pct": 90.34, "turnover24_usdt": 12_623_000}
        self.m = {"closed_ts": 960, "1m": .1, "5m": .2, "15m": .3,
                  "rvol1m": 4, "rvol5m": 1, "rvol15m": 1,
                  "volume1m": 4000, "volume5m": 5000, "volume15m": 15000}
    def test_high_turnover_independent_of_prepump(self):
        rows = high_volume({"POWER": self.power})
        self.assertEqual(rows[0]["Coin"], "POWER")
        self.assertIn("TĂNG NÓNG", rows[0]["Trạng thái"])
    def test_priority(self):
        markets = {f"C{i}": {**self.power, "change24_pct": i/10,
                             "turnover24_usdt": 20_000_000} for i in range(100)}
        markets["POWER"] = self.power
        chosen = priority(markets, [], 1000)
        self.assertIn("POWER", chosen)
        self.assertEqual(len(set(chosen)), 8)
    def test_ratio_excludes_recent_window(self):
        r = ratios([100]*60+[400]*5)
        self.assertEqual(r["rvol5m"], 4)
        self.assertEqual(r["volume5m"], 2000)
    def test_directions_and_stale(self):
        self.assertEqual(classify(self.m, 1000), "VOLUME EARLY")
        self.assertEqual(classify({**self.m, "5m": 4}, 1000), "PUMP STRONG")
        self.assertEqual(classify({**self.m, "5m": -2}, 1000), "DUMP VOLUME")
        self.assertIsNone(classify(self.m, 1200))
        self.assertIsNone(classify({**self.m, "volume1m": 1}, 1000))
    def test_history_no_duplicate_and_expiry(self):
        markets = {"POWER": self.power}
        details = {("FUTURES", "POWER_USDT"): self.m}
        first = update_history({}, markets, details, 1000)
        self.assertEqual(first["POWER"]["ts"], 960)
        self.assertEqual(update_history(first, markets, details, 1050), first)
        self.assertEqual(update_history(first, markets, {}, 4561), {})

    def test_rank_alerts_rvol_then_turnover(self):
        base = {"RVOL 1M": 4, "RVOL 5M": 3, "RVOL 15M": 2,
                "GTGD 5M USDT": 3000, "GTGD 24H USDT": 5000000, "ts": 960}
        rows = [
            {**base, "Coin": "BASE"},
            {**base, "Coin": "POWER", "RVOL 1M": 18.5, "ts": 900},
            {**base, "Coin": "SECOND", "RVOL 5M": 8},
            {**base, "Coin": "THIRD", "RVOL 15M": 5},
            {**base, "Coin": "FOURTH", "GTGD 5M USDT": 6000},
            {**base, "Coin": "FIFTH", "GTGD 24H USDT": 6000000},
            {**base, "Coin": "MISSING", "RVOL 1M": None, "RVOL 5M": 100},
            {**base, "Coin": "NAN", "RVOL 1M": float("nan"), "RVOL 5M": 1},
        ]
        self.assertEqual([r["Coin"] for r in rank_alerts(rows)],
                         ["POWER", "SECOND", "THIRD", "FOURTH", "FIFTH", "BASE", "MISSING", "NAN"])

    def test_relative_activity_beats_normal_large_turnover(self):
        now = 1000
        markets = {
            "BTC": {"pair": "BTC_USDT", "price": 1, "change24_pct": 0,
                    "turnover24_usdt": 1000000000},
            "AT": {"pair": "AT_USDT", "price": 1.02, "change24_pct": 2,
                   "turnover24_usdt": 20000},
        }
        old = {"BTC": dict(markets["BTC"]), "AT": {**markets["AT"], "price": 1, "turnover24_usdt": 10000}}
        self.assertEqual(priority(markets, [{"ts": 700, "markets": {"FUTURES": old}}], now, limit=1), ["AT"])
        self.assertIsNone(classify({**self.m, "rvol1m": 1, "rvol5m": 1, "rvol15m": 1,
                                     "volume1m": 1000000}, now))
        self.assertEqual(classify({**self.m, "volume1m": 1000000}, now), "VOLUME EARLY")
