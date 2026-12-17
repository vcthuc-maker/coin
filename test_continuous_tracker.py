import tempfile
import unittest
from pathlib import Path
from continuous_tracker import (tick,read_state,ingest_candles,priority_coins,restore_checkpoint,export_checkpoint,
    _background_history, BASE, EARLY, WAIT, BREAK, TREND, INVALID, PAUSE, HOT)
T=1_800_000_000

def market(price=100, ch=0, oi=1000, coin='TEST'):
    return {coin:{'pair':coin+'_USDT','price':price,'turnover24_usdt':1000000,'change24_pct':ch,'oi_contracts':oi,'funding_pct':.01,'high24':max(price,105)}}

def candle(ts, **kwargs):
    return {'closed_ts':ts,'base_width':2,'distance':-.3,'5m':.1,'15m':.3,'1m':.1,'rvol':2.1,'rvol1m':2,'rvol15m':1.8,'volume5m':10000,'held':0,'wick':.15,'close_price':100,'base_high':100.3,'base_low':98.4,**kwargs}

class TrackerTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.path=Path(self.temp.name)/'tracker.sqlite3'
    def tearDown(self): self.temp.cleanup()
    def tick(self,price,ts,**kw): return tick(market(price,**kw),ts,path=self.path)
    def episodes(self,ts): return read_state(ts,path=self.path)['episodes']
    def ingest(self,price,ts,m): return ingest_candles(market(price),{('FUTURES','TEST_USDT'):m},ts,path=self.path)
    def test_first_signal_requires_real_window_not_24h(self):
        self.tick(100,T,ch=70); self.assertEqual(self.episodes(T),[])
        self.tick(150,T+22*60,ch=90); self.assertEqual(self.episodes(T+22*60),[])
    def test_journal_keeps_first_price_peak_and_invalidation(self):
        self.tick(100,T); self.tick(100.7,T+60); e=self.episodes(T+60)[0]
        self.assertEqual(e['phase'],WAIT); self.assertEqual(e['entry'],100.7)
        self.tick(102,T+75); self.tick(101.95,T+90); self.tick(99,T+105)
        e=self.episodes(T+105)[0]; self.assertEqual(e['start'],T+60); self.assertEqual(e['peak'],102)
        self.assertEqual(e['phase'],INVALID); self.assertTrue(e['invalidated_at'])
        self.tick(103,T+120); e=self.episodes(T+120)[0]; self.assertEqual(e['phase'],INVALID)
        self.assertEqual(e['entry'],100.7); self.assertEqual(len(self.episodes(T+120)),1)
    def test_candle_candidate_and_single_bar_not_replayed(self):
        self.tick(100,T); self.assertEqual(self.ingest(100,T+2,candle(T)),1)
        e=self.episodes(T+2)[0]; self.assertEqual(e['phase'],EARLY); self.assertEqual(e['start'],T+2); self.assertEqual(e['entry_quote_ts'],T)
        self.assertEqual(self.ingest(100,T+3,candle(T)),0)
        self.tick(100.5,T+60); self.ingest(100.5,T+61,candle(T+60,distance=.2,held=1,**{'5m':.5,'15m':.8,'close_price':100.5}))
        e=self.episodes(T+61)[0]; self.assertEqual(e['phase'],BREAK); self.assertEqual(e['breakout_level'],100.3)
        self.tick(101,T+120); self.ingest(101,T+121,candle(T+120,distance=.8,held=2,**{'5m':.8,'15m':1.5,'close_price':101}))
        self.assertEqual(self.episodes(T+121)[0]['phase'],TREND)
        self.tick(99.5,T+135); self.assertEqual(self.episodes(T+135)[0]['phase'],INVALID)
    def test_stale_data_and_duplicate_ticker(self):
        self.tick(100,T); self.assertFalse(self.tick(200,T)); self.assertEqual(self.ingest(100,T+250,candle(T+240)),0)
        self.assertFalse(self.tick(100,T-10)); self.assertEqual(self.episodes(T+250),[])
        self.tick(100,T+300); self.assertEqual(self.ingest(100,T+301,candle(T+120)),0) # 181 sec old
    def test_outcome_is_actual_snapshot_not_synthetic(self):
        self.tick(100,T); self.tick(101,T+60)
        self.tick(102,T+360); e=self.episodes(T+360)[0]
        self.assertAlmostEqual(e['outcomes']['5']['return'],.9901,places=4)
        self.tick(102,T+60+15*60+181); e=self.episodes(T+60+15*60+181)[0]
        self.assertEqual(e['outcomes']['15'],{'missing':True}); self.assertIsNone(e['metrics']['returns']['1'])
    def test_active_priority_and_persistent_db(self):
        self.tick(100,T); self.tick(101,T+60)
        self.assertEqual(priority_coins(T+60,path=self.path),['TEST'])
        self.assertEqual(read_state(T+60,path=self.path)['episodes'][0]['entry'],101)
    def test_new_cycle_only_after_two_hours(self):
        self.tick(100,T); self.tick(101,T+60); self.tick(99,T+120)
        self.tick(99,T+7200+60); self.tick(100,T+7200+120)
        self.assertEqual(len(self.episodes(T+7200+120)),2)
    def test_checkpoint_preserves_original_entry_and_background_refs(self):
        self.tick(100,T); self.tick(101,T+60)
        target=Path(self.temp.name)/'tracker.json'; data=export_checkpoint(self.path,target=target,now=T+60)
        other=Path(self.temp.name)/'other.sqlite3'; self.assertEqual(restore_checkpoint(data,T+61,path=other),1)
        tick(market(102),T+120,path=other); e=read_state(T+120,path=other)['episodes'][0]
        self.assertEqual(e['entry'],101); self.assertEqual(e['peak'],102)
        hist=Path(self.temp.name)/'history.json'; _background_history(self.path,hist,T+60)
        third=Path(self.temp.name)/'third.sqlite3'; _background_history(third,hist,T+120,restore=True)
        tick(market(102),T+120,path=third); self.assertEqual(read_state(T+120,path=third)['episodes'][0]['metrics']['returns']['1'],.9901)
    def test_price_missing_does_not_invent_dump(self):
        self.tick(100,T); self.tick(101,T+60)
        tick(market(1,coin='OTHER'),T+120,path=self.path)
        e=self.episodes(T+120)[0]; self.assertEqual(e['price'],101); self.assertEqual(e['last'],T+60)
    def test_hot_not_early(self):
        self.tick(100,T,ch=30); self.tick(101,T+60,ch=31)
        self.assertEqual(self.episodes(T+60)[0]['phase'],HOT)
    def test_obvious_stock_and_etf_excluded(self):
        before={**market(100,coin='KDPSTOCK'),**market(100,coin='BITO'),**market(100,coin='COINX')}
        after={**market(101,coin='KDPSTOCK'),**market(101,coin='BITO'),**market(101,coin='COINX')}
        tick(before,T,path=self.path); tick(after,T+60,path=self.path)
        self.assertEqual([e['coin'] for e in self.episodes(T+60)],['COINX'])
    def test_real_low_volume_included(self):
        a=market(100);a['TEST']['turnover24_usdt']=0
        b=market(101);b['TEST']['turnover24_usdt']=0
        tick(a,T,path=self.path);tick(b,T+60,path=self.path)
        self.assertEqual(len(self.episodes(T+60)),1)

if __name__=='__main__': unittest.main()
