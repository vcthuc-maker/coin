import unittest
from mexc_market_guard import detect, candle_priority, remember, snapshot
from volume_radar import high_volume, classify

def market(price=0.041,change=-2,turnover=100000):
    return {"pair":"AT_USDT","price":price,"change24_pct":change,"turnover24_usdt":turnover}

class GuardTests(unittest.TestCase):
    def test_at_already_pumped_without_volume_gate(self):
        rows=detect({"AT":market(.12383,196.74,2324000)},[],1000)
        self.assertEqual(rows[0]["status"],"ĐÃ TĂNG MẠNH")
        self.assertIn("AT",candle_priority(rows))
        self.assertEqual(high_volume({"AT":market(.12383,196.74,2324000)})[0]["Coin"],"AT")
        self.assertIsNone(rows[0]["r1m"])

    def test_low_turnover_early(self):
        now=1000
        rows=detect({"AT":market(.0415,-1,10000)},[snapshot({"AT":market(.041,-2,9000)},940)],now)
        self.assertEqual(rows[0]["status"],"TĂNG TỐC MỚI (TICKER)")
        self.assertGreater(rows[0]["r1m"],.5)
        self.assertIn("AT",candle_priority(rows))

    def test_gap_no_short_return(self):
        rows=detect({"AT":market(.08392,101.05,571666)},[snapshot({"AT":market(.04097,-1.84,107635)},1000)],7074)
        self.assertIsNone(rows[0]["r5m"])
        self.assertEqual(rows[0]["status"],"ĐÃ TĂNG MẠNH")

    def test_proxy_and_retention(self):
        rows=detect({"AT":market(.041,-2,11000)},[snapshot({"AT":market(.041,-2,10000)},940)],1000)
        self.assertEqual(rows[0]["status"],"GTGD TĂNG — CHỜ NẾN")
        events=remember({},rows,1000)
        self.assertEqual(remember(events,[],1100)["AT"]["first_ts"],1000)
        self.assertEqual(remember(events,[],87401),{})

    def test_low_absolute_volume_spike(self):
        self.assertEqual(classify({"closed_ts":960,"rvol1m":3,"volume1m":600,
                                   "1m":.1,"5m":.2,"15m":.3},1000),"VOLUME EARLY")

    def test_bard_drawdown_without_history(self):
        bard={**market(.08846,24.66,7171000),"high24":.09769}
        row=detect({"BARD":bard},[],1000)[0]
        self.assertEqual(row["down_status"],"GIẢM MẠNH TỪ ĐỈNH")
        self.assertAlmostEqual(row["drawdown24_pct"],9.448,places=2)
        self.assertEqual(row["priority"],2)
        self.assertIsNone(row["r5m"])
        self.assertIn("BARD",candle_priority([row]))

    def test_mixed_horizons_do_not_mask_downside(self):
        bard={**market(.08846,24.66,7171000),"high24":.09769}
        samples=[snapshot({"BARD":market(.095,20)},940),
                 snapshot({"BARD":market(.073,6)},100)]
        row=detect({"BARD":bard},samples,1000)[0]
        self.assertLess(row["r1m"],0)
        self.assertGreater(row["r15m"],0)
        self.assertIsNotNone(row["up_status"])
        self.assertEqual(row["down_status"],"GIẢM MẠNH TỪ ĐỈNH")
        self.assertEqual(row["priority"],2)

    def test_rebound_still_below_peak(self):
        bard={**market(.09,20),"high24":.10}
        row=detect({"BARD":bard},[snapshot({"BARD":market(.088,18)},940)],1000)[0]
        self.assertEqual(row["up_status"],"NHỊP HỒI — VẪN DƯỚI ĐỈNH")
        self.assertEqual(row["down_severity"],3)

    def test_ordinary_coin_not_postpump(self):
        self.assertEqual(detect({"X":{**market(1,0),"high24":1.06}},[],1000),[])

    def test_missing_high_uses_observed_peak(self):
        row=detect({"BARD":market(.09,20)},[snapshot({"BARD":market(.10,25)},700)],1000)[0]
        self.assertIsNone(row["drawdown24_pct"])
        self.assertAlmostEqual(row["drawdown_recent_pct"],10)
        self.assertEqual(row["down_severity"],3)
