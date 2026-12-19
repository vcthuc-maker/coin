"""Synthetic forward/ledger regressions; no claim of trading performance."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import paper_survival as p
from paper_market import candle_features, MAX_FOCUS
from paper_worker import select_focus, watch_decisions, build_candidates
from paper_sync import public_snapshot
from test_paper_short import bearish
from test_paper_survival import features, q, T

def reversal(**kw):
    return bearish(**dict(dict(r60=12.,r15=3.,change24=28.,pump_rise_pct=12.,pump_peak=102.8,pump_age_min=7.,pump_break_level=100.8,close_price=100.2,pump_drawdown_pct=2.7,ema5=100.3,ema10=100.6,ema30=97.,oi5=-2.5),**kw))

class PostPump(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.path=Path(self.tmp.name)/'test.db'
    def tearDown(self):self.tmp.cleanup()
    def step(self,t,x=None,price=100,spread=.0005):
        x=dict(reversal() if x is None else x,flow_window_ts=t//5*5-5)
        return p.step({'A':q(t,price,spread)},{'A':x},t,path=self.path,adaptive=False)
    def test_positive_hour_independent_short(self):
        score,strategy,_=p.evaluate_candidate(reversal())
        self.assertEqual(strategy,'postpump');self.assertGreaterEqual(score,85)
        self.assertEqual(p.strategy_side(strategy),'SHORT')
        self.assertEqual(p.entry_flow_trend(reversal(),T,'SHORT',strategy)[0],'strong')
        self.assertNotEqual(p.entry_flow_trend(reversal(),T,'SHORT')[0],'strong')
        self.assertEqual(p.evaluate_candidate(features())[:2],(100,'prepump'))
        self.assertEqual(p.evaluate_candidate(bearish())[:2],(100,'breakdown'))
    def test_pump_via_day_or_recent_rise(self):
        self.assertEqual(p.evaluate_candidate(reversal(change24=0))[1],'postpump')
        self.assertEqual(p.evaluate_candidate(reversal(pump_rise_pct=2))[1],'postpump')
        self.assertIsNone(p.evaluate_candidate(reversal(change24=0,pump_rise_pct=2))[0])
    def test_reject_still_pumping_stale_broken_or_panic(self):
        for x in [reversal(r3=.1),reversal(r5=.4),reversal(buy_share=.51),
                  reversal(pump_break_level=None),reversal(close_price=101),
                  reversal(ask=101),reversal(pump_age_min=26),reversal(pump_peak=110),
                  reversal(r5=-6),reversal(spread=3.5),reversal(flow_fresh=False),
                  reversal(lower_wick=.9),reversal(btc5=.9),reversal(rvol=1.2)]:
            self.assertIsNone(p.evaluate_candidate(x)[0],x)
    def test_two_windows_60pct_and_nondecreasing_sell(self):
        for x in [reversal(prev_buy_usdt60=500),reversal(prev_sell_usdt60=1000),
                  reversal(buy_usdt60=600),reversal(prev_buy_usdt60=None)]:
            self.assertNotEqual(p.entry_flow_trend(x,T,'SHORT','postpump')[0],'strong')
    def test_next_quote_confirms_and_short_profit_protection(self):
        self.assertFalse(self.step(T)['positions'])
        a=self.step(T+2);self.assertEqual(a['positions']['A']['strategy'],'postpump')
        self.assertLess(a['positions']['A']['entry'],100)
        a=self.step(T+10,price=97);self.assertIn('A',a['positions'])
        self.step(T+15,price=99)
        snap=p.read_snapshot(self.path,T+15)
        self.assertEqual(snap['trades'][0]['strategy'],'postpump')
        self.assertEqual(snap['trades'][0]['strategy_version'],p.STRATEGY_VERSION)
        self.assertGreater(snap['trades'][0]['net_usdt'],0)
        self.assertEqual(public_snapshot(snap,now=T+15)['trade_report'][0]['strategy'],'postpump')
    def test_rebound_before_fill_and_spread(self):
        self.step(T);a=self.step(T+2,x=reversal(prev_sell_usdt60=1200))
        self.assertFalse(a['positions'])
        self.assertEqual(p.read_snapshot(self.path,T+2)['forecasts'][0]['status'],'missed_entry')
    def test_quote_recross_of_broken_support(self):
        x=reversal(pump_break_level=100.25)
        self.step(T,x=x)
        a=self.step(T+2,x=x,price=100.3)
        self.assertFalse(a['positions'])
        self.assertEqual(p.read_snapshot(self.path,T+2)['forecasts'][0]['status'],'missed_entry')
    def test_calibration_preserves_unchanged_long_but_not_postpump(self):
        with p.connect(self.path) as db:
            for key in ('prepump','postpump'):
                p.save_forecast(db,dict(id=key,coin='B',signal_ts=T-500,status='target',model=p.MODEL,strategy_version=8,strategy=key,score=100,completed_at=T-20,return_pct=2.3))
            self.assertEqual(p.calibration(db,100,T,'prepump')['n'],1)
            self.assertEqual(p.calibration(db,100,T,'postpump')['n'],0)
    def test_focus_priority_with_pinned_and_radar(self):
        old=[f'C{i}' for i in range(MAX_FOCUS)]
        markets={c:dict(price=100,change24_pct=0,turnover24_usdt=2e6) for c in old}
        markets['REV']=dict(price=99,change24_pct=40,turnover24_usdt=1e6)
        markets['UP']=dict(price=101,change24_pct=40,turnover24_usdt=1e6)
        hist=[(T-180,{c:dict(m,price=100) for c,m in markets.items()}),(T-300,{c:dict(m,price=100.2) for c,m in markets.items()})]
        focus=select_focus(markets,hist,T,[old[0]],old,since=dict.fromkeys(old,T-240))
        self.assertEqual(len(focus),MAX_FOCUS);self.assertIn(old[0],focus);self.assertIn('REV',focus)
        row=next(r for r in watch_decisions(focus,markets,{}, {}, {}, hist,T) if r['coin']=='REV')
        self.assertIn('SAU PUMP',row['alert'])
    def test_closed_candles_no_lookahead_and_feature_wiring(self):
        closes=[100.]*45+[100.+i*.75 for i in range(17)]+[111.,110.5,108.5]
        raw={'time':[T-(65-i)*60 for i in range(65)],'open':closes,'high':[c+.1 for c in closes],'low':[c-.1 for c in closes],'close':closes,'amount':[1000.]*65}
        bar=candle_features(raw,T)
        self.assertAlmostEqual(bar['pump_rise_pct'],12)
        self.assertAlmostEqual(bar['pump_peak'],112)
        self.assertGreater(bar['pump_break_level'],bar['close_price'])
        for k in raw:raw[k].append(T if k=='time' else 100000)
        self.assertEqual(bar,candle_features(raw,T))
        markets={'BTC':{'price':100.},'A':{'price':108.5,'oi_contracts':100,'change24_pct':12,'turnover24_usdt':2e6}}
        hist=[(T-180,markets),(T-300,markets)]
        result=build_candidates(['A'],markets,{'A':q(T,108.5)}, {'A':reversal()}, {'A':bar},hist,T)['A']
        self.assertEqual(result['pump_peak'],112)
        self.assertGreater(result['pump_drawdown_pct'],0)

if __name__=='__main__':unittest.main()
