"""V11.1 synthetic regression. These fixtures do not establish market performance."""
import tempfile,time,unittest
from pathlib import Path
import paper_survival as p
import paper_market as market
from paper_capacity import Capacity,FocusQuality,QUALITY_DWELL,QUALITY_COOLDOWN
from paper_worker import select_focus
from paper_sync import public_snapshot,encode,validate
from test_paper_survival import features,q
from test_paper_v10 import insert,KEY


class FlowTests(unittest.TestCase):
    def test_reject_reasons_no_filter_relaxation(self):
        t=1800000000;b=market.FlowBuffer();b.reset(t)
        now=t+181;e={'p':100,'v':2,'T':1,'M':2,'t':now*1000,'i':'1'}
        for item,size in [
            (e,None),(None,.1),({**e,'p':0},.1),({**e,'M':1},.1),
            ({**e,'M':None},.1),({**e,'t':(now+3)*1000},.1),
            ({**e,'t':(t-1)*1000},.1),({**e,'t':(now-31)*1000},.1),
        ]:b.add(item,size,now)
        self.assertIsNone(b.metrics(now))
        d=b.status(now);self.assertEqual(d['received'],8);self.assertEqual(d['rejected'],8)
        self.assertEqual(d['rejects'],dict.fromkeys(('metadata','schema','fields','self_trade','flag','future','before_sub','stale'),1))
        b.add(e,.1,now);b.add(e,.1,now);d=b.status(now)
        self.assertEqual((d['accepted'],d['duplicates'],d['rejected']), (1,1,8))
        self.assertEqual(b.metrics(now)['flow_usdt'],20)
        self.assertIsNone(b.metrics(now+21))
        b.reset(now+22);self.assertFalse(b.status(now+22)['rejects'])

    def test_sand_like_self_matches_and_old_eligible_trade(self):
        t=1800000000;b=market.FlowBuffer();b.reset(t)
        for i in range(34):b.add({'p':1,'v':2,'T':1,'M':1,'t':(t+181)*1000,'i':str(i)},1,t+181)
        self.assertEqual(b.status(t+181)['rejects']['self_trade'],34)
        self.assertIsNone(b.metrics(t+181))
        b.add({'p':1,'v':2,'T':2,'M':2,'t':(t+182)*1000,'i':'valid'},1,t+182)
        self.assertEqual(b.status(t+252)['last_age'],70)
        self.assertIsNone(b.metrics(t+252))

    def test_removed_symbol_not_counted_in_current_flow(self):
        t=1800000000;ws=market.StreamFeed();ws.connected=True;ws.last=t+180
        for c in ('A','B'):
            b=market.FlowBuffer();b.reset(t)
            b.add({'p':100,'v':20,'T':1,'M':2,'t':(t+180)*1000,'i':c},1,t+180)
            ws.flows[c]=b
        ws.target=['B'];_,_,flows,health=ws.snapshot(t+180)
        self.assertEqual(set(flows),{'B'})
        self.assertEqual(set(health['flow_detail']),{'B'})


class QualityTests(unittest.TestCase):
    def setUp(self):
        self.t=1800000000
        self.markets={f'C{i}':{'price':100.,'turnover24_usdt':2e6+i*10000,'change24_pct':i-30} for i in range(60)}
        self.old=list(self.markets)[:18];self.pinned=['C0']
        self.since=dict.fromkeys(self.old,self.t)
        self.good={'C1','C2','C3','C4'}
        self.flows={c:{'flow_trades':30,'flow_usdt':2000} for c in self.good}
        self.quotes={c:{'spread':.05} for c in self.markets}
        self.detail={c:{'age':420} for c in self.old}

    def observe(self,quality,dt,healthy=True,detail=None):
        quality.observe(self.t+dt,focus=self.old,since=self.since,flows=self.flows,
            detail=self.detail if detail is None else detail,quotes=self.quotes,pinned=self.pinned,healthy=healthy)

    def test_rotation_only_after_dwell_and_streak(self):
        ql=FocusQuality()
        self.observe(ql,QUALITY_DWELL-60);self.assertFalse(ql.cooldown)
        self.observe(ql,QUALITY_DWELL);self.assertFalse(ql.cooldown)
        self.observe(ql,QUALITY_DWELL+1);self.assertFalse(ql.cooldown)
        self.observe(ql,QUALITY_DWELL+60)
        self.assertEqual(set(ql.cooldown),set(self.old)-set(self.pinned)-self.good)
        rotated=select_focus(self.markets,[],self.t+QUALITY_DWELL+60,self.pinned,self.old,since=self.since,capacity=18,quality=ql)
        self.assertEqual(len(rotated),18)
        self.assertTrue(self.good.union(self.pinned)<=set(rotated))
        self.assertEqual(len(set(rotated)-set(self.old)),3)
        ql.record_rotation(self.old,rotated,self.pinned)
        self.assertEqual(ql.rotations,3)
        # No permanent blacklist; cooling symbols can be sampled again.
        ql.observe(self.t+QUALITY_DWELL+60+QUALITY_COOLDOWN,focus=[],since={},flows={},detail={},quotes=self.quotes,pinned=[],healthy=True)
        self.assertFalse(ql.cooldown)

    def test_disconnection_not_a_coin_failure_and_pinned_kept(self):
        ql=FocusQuality();self.observe(ql,420)
        self.observe(ql,480,False);self.observe(ql,540)
        self.assertFalse(ql.cooldown)
        self.observe(ql,600,detail={c:{'age':5} for c in self.old})
        self.assertFalse(ql.cooldown)
        self.assertIn('C0',select_focus(self.markets,[],self.t+600,self.pinned,self.old,since=self.since,capacity=18,quality=ql))

    def test_pinned_symbol_with_missing_ticker_remains_subscribed(self):
        ql=FocusQuality()
        ql.cooldown['MISSING']=self.t+600
        chosen=select_focus(self.markets,[],self.t,['MISSING']+self.pinned,self.old,since=self.since,capacity=18,quality=ql)
        self.assertIn('MISSING',chosen);self.assertIn('C0',chosen)
        self.assertEqual(len(chosen),18)
    def test_cold_start_avoid_wide_spread_and_seed_liquid(self):
        ql=FocusQuality();q={c:{'spread':.05} for c in self.markets};q['C59']={'spread':2.1}
        ql.observe(self.t,focus=[],since={},flows={},detail={},quotes=q,pinned=[],healthy=True)
        chosen=select_focus(self.markets,[],self.t,[],[],capacity=24,quality=ql)
        self.assertEqual(len(chosen),24)
        self.assertNotIn('C59',chosen)
        self.assertTrue({'C58','C57','C56','C55','C54','C53'}<=set(chosen))

    def test_sparse_deals_rotate_without_unbounded_growth(self):
        cap=Capacity()
        def tick(t,ws=True,flow=4):
            return cap.update(t,focus=cap.limit,flow=flow,candles=cap.limit,full=flow,
                              ws=ws,rest_error=None,subscription_error=None,reconnects=0,pinned=0,liquidity_rotation=True)
        self.assertEqual(tick(0),24)
        self.assertEqual(tick(420),24)
        self.assertIn('luân chuyển',cap.reason)
        self.assertEqual(tick(840,flow=24),32)
        self.assertEqual(tick(1260,False),24)
        self.assertEqual(tick(1680,False),18)


class EntryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'paper.db'
        self.t=int(time.time())-120
        self.feed={'engine_revision':12,'market_regime':'BULL','host':'LOCAL-PRIVATE',
                   'quality_ready':4,'quality_cooling':2,'flow_rejects':{'self_trade':34,'LOCAL-PRIVATE':7},
                   'flow_detail':{'A':{'reason':'LOCAL-PRIVATE'}}}
    def tearDown(self):self.tmp.cleanup()
    def step(self,dt,price=100,spread=.0005,feat=True,quotes=True):
        t=self.t+dt
        return p.step({'A':q(t,price,spread)} if quotes else {},
                      {'A':features(flow_window_ts=t//5*5-5)} if feat else {},
                      t,path=self.path,feed=self.feed,research_limit=16)

    def test_price_and_spread_codes_and_public_privacy(self):
        self.step(0);self.step(2,price=103,spread=.01)
        snap=p.read_snapshot(self.path,self.t+2)
        miss=snap['forecasts'][0]
        self.assertEqual(miss['entry_miss_code'],'spread_and_price')
        self.assertEqual(miss['collector_engine'],12)
        self.assertGreater(miss['miss_price_move_pct'],.45)
        self.assertEqual(snap['account']['feed']['engine_miss_24h'],{'spread_and_price':1})
        self.assertFalse(snap['account']['positions'])
        public=public_snapshot(snap,now=self.t+2)
        self.assertNotIn('LOCAL-PRIVATE',encode(public))
        self.assertNotIn('flow_detail',public['account']['feed'])
        self.assertEqual(public['account']['feed']['flow_rejects'],{'self_trade':34})
        self.assertEqual(public['account']['feed']['engine_24h']['missed'],1)
        validate(public)

    def test_quote_timeout_no_synthetic_fill(self):
        self.step(0);self.step(21,feat=False,quotes=False)
        snap=p.read_snapshot(self.path,self.t+21)
        self.assertEqual(snap['forecasts'][0]['entry_miss_code'],'quote_timeout')
        self.assertEqual(snap['account']['cash'],100)
        self.assertEqual(snap['account']['feed']['engine_24h']['measured'],0)

    def test_missing_features_not_mislabeled_as_wide_spread(self):
        self.step(0);self.step(2,feat=False)
        miss=p.read_snapshot(self.path,self.t+2)['forecasts'][0]
        self.assertEqual(miss['entry_miss_code'],'missing_features')

    def test_old_samples_not_retagged_and_balance_unchanged(self):
        start=self.t-10*86400
        with p.connect(self.path) as db:
            a=p.initial();a.update(cash=99.083,equity=99.083,closed=21,realized=-.917);p.save_account(db,a)
            a['adaptive']=p.adaptive_model.fresh_state(start-1);p.save_account(db,a)
            insert(db,start,[1.5]*10+[-.8]*12+[0])
            p.save_forecast(db,dict(id='old',coin='B',signal_ts=self.t-60,completed_at=self.t-20,
                status='missed_entry',strategy_version=10,strategy='prepump',entry_decision='Spread/giá lệch vượt giới hạn vào lệnh'))
        a=self.step(0);self.assertEqual(a['cash'],99.083)
        self.assertEqual(a['adaptive']['groups'][KEY]['training_profiles']['standard']['n'],23)
        snap=p.read_snapshot(self.path,self.t)
        self.assertEqual(snap['account']['feed']['entry_miss_24h'],{'legacy_combined':1})
        self.assertEqual(snap['account']['feed']['engine_24h']['signals'],1)
        self.assertEqual(snap['account']['feed']['research_24h']['signals'],2)
        self.assertFalse(snap['account']['feed']['engine_miss_24h'])
        self.assertEqual(snap['forecast_counts']['flow_exit'],23)
        self.assertFalse(snap['account']['positions'])

    def test_prospective_eligible_completed_separate_from_missed(self):
        self.step(0);self.step(2);self.step(10,price=95)
        snap=p.read_snapshot(self.path,self.t+10)
        own=snap['account']['feed']['engine_24h']
        self.assertEqual((own['measured'],own['negative'],own['paired']), (1,1,1))
        self.assertEqual(own['positive'],0);self.assertLess(own['mean_net_pct'],0)
        self.assertEqual(snap['account']['cash'],100)


if __name__=='__main__':unittest.main()
