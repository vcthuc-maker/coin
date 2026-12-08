import unittest
from pump_candle_model import parse_bars, vector, outcome, select, build_report, STEP

class CandleModelTests(unittest.TestCase):
    def test_closed_only_and_invalid(self):
        raw={"time":[0,300,600],"open":[1,1,1],"high":[1.1,.9,1.1],
             "low":[.9,.8,.9],"close":[1,1,1],"amount":[100,100,100]}
        self.assertEqual(list(parse_bars(raw,600)),[0])
    def test_future_high_and_missing(self):
        bars={i*STEP:(1,1.01,.99,1,100) for i in range(310)}
        t=300*STEP
        before=vector(bars,t)
        self.assertEqual(len(before),18)
        bars[t+STEP]=(1,1.04,.99,1,100)
        self.assertEqual(vector(bars,t),before)
        self.assertEqual(outcome(bars,t,15,3),1)
        del bars[t+2*STEP]
        self.assertIsNone(outcome(bars,t,15,3))
        del bars[t-STEP]
        self.assertIsNone(vector(bars,t))
    def test_selection_and_no_fake_probability(self):
        markets={str(i):None for i in range(100)}
        self.assertEqual(len(set(select(markets,3600))),64)
        r=build_report({},3600,100,64,[])
        self.assertEqual(r["rows"],[])
        self.assertEqual(r["coverage"],0)
        self.assertTrue(all(v["status"]=="insufficient_data" for v in r["targets"].values()))
