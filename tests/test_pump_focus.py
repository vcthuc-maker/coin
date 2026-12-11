import unittest
from pump_focus import choose, pattern

class FocusTests(unittest.TestCase):
    def test_volume_priority_and_bound(self):
        now=1000
        markets={f"C{i}":{"pair":f"C{i}_USDT","price":1,"turnover24_usdt":100000} for i in range(120)}
        old={c:dict(r) for c,r in markets.items()}
        markets["C119"]["turnover24_usdt"]=120000
        chosen,evidence=choose(markets,[{"ts":700,"markets":{"FUTURES":old}}],now,{"C118":900})
        self.assertEqual(len(set(chosen)),80)
        self.assertIn("C119",chosen)
        self.assertIn("C118",chosen)
        self.assertGreater(evidence["C119"]["activity_proxy"],1.5)
    def test_flat_volume_and_ema(self):
        c=[1.0]*60+[1.001]*5
        p=pattern(c,c,c,[100]*60+[400]*5)
        self.assertTrue(p["volume_early"])
        self.assertTrue(p["ema_expanding"])

    def test_focus_uses_relative_activity_not_size(self):
        markets = {"BTC": {"pair":"BTC_USDT", "price":1, "turnover24_usdt":1000000000},
                   "AT": {"pair":"AT_USDT", "price":1.02, "turnover24_usdt":20000}}
        old = {"BTC": dict(markets["BTC"]), "AT": {**markets["AT"], "price":1, "turnover24_usdt":10000}}
        selected, _ = choose(markets,[{"ts":700,"markets":{"FUTURES":old}}],1000,limit=1)
        self.assertEqual(selected, ["AT"])
