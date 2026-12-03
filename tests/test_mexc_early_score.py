import unittest
from mexc_top_gainers import score_early

class EarlyScoreTests(unittest.TestCase):
    def setUp(self):
        self.row = {"market": "SPOT", "coin": "TEST", "price": 1.01, "status": "ĐANG TĂNG"}
        self.events = [{"market": "SPOT", "coin": "TEST", "level": 5, "ts": 900, "detected_price": 1.0}]
        self.m = {"1m": .4, "5m": 1.2, "15m": 2.8, "rvol": 2.5, "volume5m": 10000}
    def test_priority(self):
        result = score_early(self.row, self.events, 1000, self.m)
        self.assertEqual(result["score"], 100)
        self.assertEqual(result["priority"], "ƯU TIÊN THEO DÕI")
    def test_missing(self):
        self.assertIsNone(score_early(self.row, self.events, 1000)["score"])
    def test_decline(self):
        result = score_early(self.row, self.events, 1000, {**self.m, "5m": -1})
        self.assertEqual(result["priority"], "SUY YẾU")
    def test_extended(self):
        result = score_early({**self.row, "price": 1.04}, self.events, 1000, self.m)
        self.assertEqual(result["priority"], "ĐÃ TĂNG XA")
    def test_no_crossing(self):
        self.assertNotEqual(score_early(self.row, [], 1000, self.m)["priority"], "ƯU TIÊN THEO DÕI")
