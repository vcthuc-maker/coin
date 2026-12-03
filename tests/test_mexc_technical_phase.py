import unittest
from mexc_top_gainers import technical_phase, stable_phase

class TechnicalPhaseTests(unittest.TestCase):
    def setUp(self):
        self.row = {"status": "THEO DÕI"}
        self.m = {"1m": .3, "5m": .8, "15m": 1.2, "rvol": 1.8,
                  "base_width": 1.5, "distance": -.3, "held": 0,
                  "wick": .2, "buy_share": None, "closed_ts": 960}
    def test_preparation(self):
        self.assertEqual(technical_phase(self.row, self.m, 1000)[0], "CHUẨN BỊ PUMP")
    def test_strong(self):
        self.assertEqual(technical_phase(self.row, {**self.m, "5m": 1.8, "15m": 3, "rvol": 2.5, "distance": 1, "held": 2}, 1000)[0], "PUMP MẠNH")
    def test_weak(self):
        self.assertEqual(technical_phase(self.row, {**self.m, "5m": -1}, 1000)[0], "SUY YẾU")
    def test_stale(self):
        self.assertEqual(technical_phase(self.row, self.m, 1200)[0], "CHƯA XÁC NHẬN")
    def test_distinct_bars(self):
        phase = "CHUẨN BỊ PUMP"
        a = stable_phase({}, "A", phase, 960, 1000)
        b = stable_phase({"A": a}, "A", phase, 960, 1015)
        self.assertEqual(b["phase"], "CHỜ XÁC NHẬN")
        c = stable_phase({"A": b}, "A", phase, 1020, 1025)
        self.assertEqual(c["phase"], phase)
