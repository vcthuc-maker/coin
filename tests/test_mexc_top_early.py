import unittest
from mexc_top_gainers import early_watch

class EarlyThresholdTests(unittest.TestCase):
    def sample(self, old_pct, new_pct, old_price=1, new_price=1.03, previous=()):
        history = [{"ts": 900, "markets": {"SPOT": {"TEST": {"price": old_price, "change24_pct": old_pct}}}}]
        markets = {"SPOT": {"TEST": {"price": new_price, "change24_pct": new_pct, "turnover24_usdt": 200000}}}
        return early_watch(markets, history, 1000, previous)

    def test_cross_multiple(self):
        rows, events = self.sample(4, 8)
        self.assertEqual({e["level"] for e in events}, {5, 7})
        self.assertEqual(rows[0]["status"], "ĐANG TĂNG")

    def test_decline(self):
        rows, events = self.sample(15, 7, 1.15, 1.07)
        self.assertEqual(events, [])
        self.assertEqual(rows[0]["status"], "ĐANG SUY YẾU")

    def test_jump_above_band(self):
        rows, events = self.sample(4, 12)
        self.assertEqual(rows, [])
        self.assertEqual({e["level"] for e in events}, {5, 7, 10})

    def test_no_duplicate(self):
        _, events = self.sample(4, 8)
        _, again = self.sample(4, 8, previous=events)
        self.assertEqual(len(again), 2)

if __name__ == "__main__":
    unittest.main()
