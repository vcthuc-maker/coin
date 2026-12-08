import unittest
from pump_display import crypto_symbol, probability_rows

class DisplayTests(unittest.TestCase):
    def test_exclusions(self):
        for s in ("RBRKSTOCK_USDT","QBTSSTOCK_USDT","NVDA_USDT","ABCETF_USDT"):
            self.assertFalse(crypto_symbol(s))
        self.assertTrue(crypto_symbol("RAVE_USDT"))
    def test_fresh_and_exact_market(self):
        rows=[{"coin":"RAVE_USDT","price":1,"candle_closed_utc":1000,"15m_3pct":2,"rvol5":3},
              {"coin":"RBRKSTOCK_USDT","candle_closed_utc":1000,"15m_3pct":99},
              {"coin":"OLD_USDT","candle_closed_utc":700,"15m_3pct":99}]
        targets={"15m_3pct":{"status":"validated","test_rate":.01}}
        radar=[{"Coin":"RAVE","Sàn":"SPOT","Trạng thái":"PUMP MẠNH","RVOL":9},
               {"Coin":"RAVE","Sàn":"FUTURES","Trạng thái":"CHUẨN BỊ PUMP","RVOL":4}]
        result=probability_rows(rows,targets,radar,1001)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]["So với nền +3% / 15p"],2)
        self.assertEqual(result[0]["Radar kỹ thuật"],"CHUẨN BỊ PUMP")
        self.assertEqual(result[0]["RVOL 5M (AI)"],3)
        self.assertEqual(probability_rows(rows,targets,radar[:1],1001)[0]["Radar kỹ thuật"],"Chưa quét chi tiết")
