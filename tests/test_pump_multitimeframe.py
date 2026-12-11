import unittest
from pump_multitimeframe import (features, technical, split_for, build_report,
                                  live_scan, candidates, TARGETS, STEP, N_FEATURES)

class V4Tests(unittest.TestCase):
    def test_targets_and_split(self):
        self.assertEqual(TARGETS, ((60,3),(240,5),(720,10),(1440,20)))
        self.assertEqual(split_for(90,10,100,200,300),0)
        self.assertEqual(split_for(95,10,100,200,300),-1)
        self.assertEqual(split_for(195,10,100,200,300),-1)
        self.assertEqual(split_for(295,10,100,200,300),-1)
        self.assertEqual(split_for(200,10,100,200,300),2)

    def test_features_no_future(self):
        end=STEP*500
        bars={end-i*STEP:(1,1.01,.99,1,100) for i in range(1,290)}
        x=features(bars,end-STEP)
        self.assertEqual(len(x),N_FEATURES)
        bars[end]=(1,2,.99,2,100000)
        self.assertEqual(features(bars,end-STEP),x)
        self.assertTrue(0<=technical(x)[0]<=100)

    def test_no_fake_probability_and_stale(self):
        end=STEP*500
        def fetch(s,e,d):
            return {e-i*STEP:(1,1.01,.99,1,100) for i in range(1,290)}
        live=live_scan({},end,["POWER_USDT"],fetch,lambda:end+10)
        self.assertEqual(live["status"],"ready")
        self.assertNotIn("+3% / 1H",live["rows"][0])
        self.assertIn("Điểm kỹ thuật",live["rows"][0])
        self.assertEqual(live_scan({},end,["POWER_USDT"],fetch,lambda:end+300)["rows"],[])
        report=build_report({},end,0,[])
        self.assertEqual(len(report["targets"]),4)
        self.assertEqual(report["models"],{})
        self.assertTrue(all(x["status"]=="insufficient_data" for x in report["targets"].values()))

    def test_candidate_limit(self):
        p=[f"C{i}_USDT" for i in range(80)]
        self.assertEqual(len(set(candidates(p,STEP*500))),24)
        self.assertEqual(candidates(p,STEP*500)[:8],p[:8])
