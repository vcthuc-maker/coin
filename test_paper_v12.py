import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch,Mock
import paper_gainers as g
import paper_adaptive as a
import paper_market as market
from mexc_top_gainers import _spot_markets

class V12Tests(unittest.TestCase):
    def test_archived_sources_and_counts(self):
        seed=g.read(g.SEED)
        self.assertEqual(len(seed['snapshots']),15)
        self.assertTrue(all(len(x['commit'])==40 for x in seed['snapshots']))
        self.assertEqual(seed['snapshots'][0]['spot'][0]['change24_pct'],237.43)
        self.assertEqual(seed['comparison']['summary']['FUTURES']['preHits'],42)
    def test_spot_pct_conversion(self):
        client=Mock()
        client.get.side_effect=[Mock(json=lambda:{'symbols':[{'symbol':'ABCUSDT','status':'1','quoteAsset':'USDT'}]}),
                                Mock(json=lambda:[{'symbol':'ABCUSDT','lastPrice':'1','priceChangePercent':'.25','quoteVolume':'200000'}])]
        with patch('mexc_top_gainers.httpx.Client') as factory:
            factory.return_value.__enter__.return_value=client
            self.assertEqual(_spot_markets()['ABC']['change24_pct'],25)
    def test_closed_bars_and_units(self):
        t=100*g.DAY
        raw=[[t*1000,1,2,1,1.5,200,(t+g.DAY)*1000-1,200],[(t+g.DAY)*1000,1,2,1,2,200,0,0],[t*1000+5000,1,1,1,1,1,0,0]]
        self.assertEqual(list(g.bars(raw,'SPOT',t+g.DAY)),[t])
        raw={'time':[t,t+g.DAY],'open':[1,1],'high':[2,2],'low':[1,1],'close':[1.5,2],'vol':[200,200]}
        self.assertEqual(list(g.bars(raw,'FUTURES',t+g.DAY)),[t])
    def test_no_lookahead(self):
        t=100*g.DAY
        h={t-i*g.DAY:(1,1.1,.9,1,100) for i in range(1,8)}
        f=g.features(h,t)
        h[t]=(1,99,1,99,100000)
        self.assertEqual(g.features(h,t),f)
        del h[t-2*g.DAY]
        self.assertIsNone(g.features(h,t))
    def test_panel_not_case_and_missing_days(self):
        end=100*g.DAY
        symbols=['S'+str(i) for i in range(10)]
        h={s:{t:(1,2,.5,1,100) for t in range(end-38*g.DAY,end,g.DAY)} for s in symbols}
        h['WIN']={t:(1,2,.5,1.5,100) for t in range(end-38*g.DAY,end,g.DAY)}
        h['S0'][end-g.DAY]=(1,2,.5,1.3,100)
        r=g.evaluate({'SPOT':h},{'SPOT':symbols},end)['SPOT']
        self.assertEqual(r['test_baseline']['hits'],1)
        self.assertEqual(r['winners'][0]['coin'],'S0')
        self.assertEqual(r['valid_days'],30)
        self.assertFalse(r['research_pass'])
        r=g.evaluate({'SPOT':{'S0':h['S0']}},{'SPOT':symbols},end)['SPOT']
        self.assertEqual(r['valid_days'],0)
    def test_profiles_are_prospective_and_keep_baseline(self):
        x={'spread':.08,'rvol':2.1,'buy_usdt60':70,'sell_usdt60':30,'prev_buy_usdt60':70,'prev_sell_usdt60':30,'change24':4,'gainer_context':True}
        self.assertEqual(a.profiles(95,x,'LONG'),list(a.PROFILE_NAMES))
        self.assertIn('v12_context',a.research_profiles(95,x,'LONG'))
        self.assertIn('v12_early',a.research_profiles(95,x,'LONG'))
        self.assertEqual(a.research_profiles(84,x,'LONG'),[])
        self.assertNotIn('v12_context',a.research_profiles(95,{**x,'gainer_context':False},'LONG'))
    def test_disk_guard_no_request(self):
        with tempfile.TemporaryDirectory() as td:
            r=g.Research(Path(td)/'report.json')
            c=Mock()
            with patch('paper_gainers.shutil.disk_usage',return_value=Mock(free=100)):
                self.assertEqual(r.tick(c,{},100*g.DAY)['state'],'disk_low')
            c.get.assert_not_called();c.get_spot.assert_not_called()
    def test_spot_public_allowlist(self):
        c=object.__new__(market.PublicMarket)
        with self.assertRaises(ValueError):c.get_spot('/api/v3/order')
        with self.assertRaises(ValueError):c.get('/api/v3/klines')
    def test_panel_separate_archive_cases(self):
        u={'SPOT':{'ABCUSDT':(100,4),'XYZUSDT':(5,30)},'FUTURES':{'ABC_USDT':(100,4),'XYZ_USDT':(5,30)}}
        with patch('paper_gainers.PANEL',1):
            panel,case=g.select(u,{'snapshots':[]})
        self.assertEqual(panel['SPOT'],['ABCUSDT'])
        self.assertEqual(case['SPOT'],['XYZUSDT'])
    def test_daily_background_completion_and_restart(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'report.json';r=g.Research(path);end=100*g.DAY
            u={m:{str(i)+('USDT' if m=='SPOT' else '_USDT'):(100000+i,0) for i in range(10)} for m in g.MARKETS}
            with patch('paper_gainers.shutil.disk_usage',return_value=Mock(free=g.MIN_FREE+100)),patch('paper_gainers.universe',return_value=u),patch('paper_gainers.fetch',return_value={end-g.DAY:(1,1,1,1,10)}) as fetch:
                for i in range(20):result=r.tick(Mock(),{},end+1)
                self.assertEqual(result['state'],'complete')
                self.assertEqual(result['done'],20)
                self.assertTrue(path.exists())
                restarted=g.Research(path)
                self.assertEqual(restarted.tick(Mock(),{},end+2)['done'],20)
                self.assertEqual(fetch.call_count,20)
                self.assertEqual(restarted.priorities(end+g.DAY),[])
    def test_new_profile_needs_new_future_cohort(self):
        import paper_survival as p
        from test_paper_v10 import insert,GOOD,KEY,T
        with tempfile.TemporaryDirectory() as td:
            with p.connect(Path(td)/'ledger.db') as db:
                start=T-6*g.DAY
                insert(db,start,GOOD,profiles=['v12_context'])
                state=a.review(db,a.fresh_state(start-1),T,auto=True)
                self.assertEqual(state['groups'][KEY]['stage'],'validate')
                self.assertIsNone(a.permit(state,KEY,['v12_context'],T))
                insert(db,T,GOOD,profiles=['v12_context'])
                state=a.review(db,state,T+6*g.DAY,auto=True)
                self.assertEqual(state['groups'][KEY]['stage'],'active')
                self.assertIsNotNone(a.permit(state,KEY,['v12_context'],T+6*g.DAY))
    def test_proxy_not_ledger(self):
        self.assertEqual(g.next_day_proxy((1,2,.5,1.1,10)),{'long_net_pct':9.5,'short_net_pct':-10.5})

if __name__=='__main__':unittest.main()
