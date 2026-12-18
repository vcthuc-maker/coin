import unittest
import pandas as pd
from dump_scanner import assess_dump,select_universe,aggregate_dump

def candles():
    p=[100-i*.05 for i in range(75)];p[-1]=p[-2]*.98
    d=pd.DataFrame({'t':[i*3600000 for i in range(75)],'open':[v+.12 for v in p],'high':[v+.2 for v in p],'low':[v-.1 for v in p],'close':p,'turnover':[1000]*74+[3000]})
    return d

class TestDump(unittest.TestCase):
    def test_breakdown(self):
        d=candles();r=assess_dump(d,75*3600000)
        self.assertEqual(r['Dump trạng thái'],'BREAKDOWN');self.assertGreaterEqual(r['Dump Score /100'],50)
    def test_panic(self):
        d=candles();d.loc[74,['open','high','low','close']]=[96,97,80,81]
        self.assertEqual(assess_dump(d)['Dump trạng thái'],'PANIC SELL')
    def test_missing_and_current_bar(self):
        d=candles();self.assertIsNone(assess_dump(d.iloc[:-1]));self.assertIsNone(assess_dump(d,74*3600000))
        d.loc[50,'t']+=1000;self.assertIsNone(assess_dump(d))
    def test_universe_preserves_liquid_and_adds_loser(self):
        rows=[('A','A',1,100,10),('B','B',1,90,5),('C','C',1,70,-40)]
        self.assertEqual([r[0] for r in select_universe(rows,2)],['A','B','C'])
    def test_aggregation_does_not_hide_risk(self):
        base=assess_dump(candles());frame=pd.DataFrame([{'coin':'A','sàn':'one',**base},{'coin':'A','sàn':'two',**base,'Dump trạng thái':'PANIC SELL'}])
        r=aggregate_dump(frame).iloc[0];self.assertEqual(r['Trạng thái'],'PANIC SELL');self.assertEqual(r['Sàn cảnh báo'],2)
