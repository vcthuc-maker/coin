"""Synthetic tests for V15 exits, re-entry and forward-only migration."""
import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import paper_survival as p
import paper_adaptive as a
import paper_sync as sync
from test_paper_survival import q,features
from test_paper_v14 import examples,CH,START,KEY,H
T=START

class V15Tests(unittest.TestCase):
    def record(self,side='LONG',atr=.25,peak=.05,v15=True):
        return {'side':side,'strategy':'prepump' if side=='LONG' else 'predump',
                'exit_policy':p.exit_policy(features(atr_pct=atr),'prepump' if side=='LONG' else 'predump',v15=v15),
                'peak_net':peak,'last_ts':T}

    def observe(self,r,v,t,state='strong',locked=False):
        r['last_ts']=t
        r['peak_net']=max(r['peak_net'],v)
        with patch('paper_survival.flow_trend',return_value=(state,'synthetic',{'window_ts':t})):
            return p.exit_decision(r,v,t-T,{},locked,now=t)[0]

    def test_temporary_rung_lac_and_recovery(self):
        for side in ('LONG','SHORT'):
            with self.subTest(side=side):
                old=self.record(side,v15=False)
                self.assertEqual(self.observe(old,.0349,T),'protect')
                r=self.record(side)
                self.assertIsNone(self.observe(r,.0349,T))
                self.assertIsNone(self.observe(r,.033,T+5))
                self.assertIsNone(self.observe(r,.037,T+10))
                self.assertNotIn('protect_since',r)
                self.assertIsNone(self.observe(r,.08,T+15))
                self.assertAlmostEqual(r['hold_state']['profit_floor'],.065)

    def test_atr_band_and_floor_hard_limit(self):
        r=self.record(atr=.8)
        self.assertAlmostEqual(r['exit_policy']['profit_giveback'],.02)
        self.assertEqual(r['exit_policy']['stop'],.02)
        self.assertIsNone(self.observe(r,.034,T))
        self.assertAlmostEqual(r['hold_state']['profit_floor'],.03)
        self.assertEqual(self.observe(r,.0174,T+1),'protect')
        self.assertEqual(self.record(atr=3)['exit_policy']['profit_giveback'],.025)
        r=self.record(peak=.015)
        self.assertEqual(self.observe(r,.0014,T),'protect')

    def test_confirmation_and_fail_closed(self):
        r=self.record()
        self.assertIsNone(self.observe(r,.034,T,'neutral'))
        self.assertIsNone(self.observe(r,.034,T,'neutral')) # duplicate
        self.assertIsNone(self.observe(r,.034,T+10,'neutral'))
        self.assertEqual(self.observe(r,.034,T+15,'neutral'),'protect')
        for state in ('weak','missing'):
            self.assertEqual(self.observe(self.record(),.034,T,state),'protect')
        r=self.record()
        self.assertIsNone(self.observe(r,.034,T))
        self.assertEqual(self.observe(r,.034,T+21),'protect')
        self.assertEqual(self.observe(self.record(),-.021,T),'stop')
        self.assertEqual(self.observe(self.record(),.03,T,locked=True),'risk')

    def test_original_stop_and_holds_are_not_changed(self):
        for strategy in p.HOLD_POLICY:
            old=p.exit_policy(features(),strategy)
            new=p.exit_policy(features(),strategy,v15=True)
            for k in ('stop','base_hold','max_hold','trend_follow','profit_guard_v96'):
                self.assertEqual(old[k],new[k])

    def test_profit_reentry_is_once_and_same_side(self):
        with tempfile.TemporaryDirectory() as td, p.connect(Path(td)/'ledger.db') as db:
            trade={'id':'original','coin':'A','side':'LONG','closed_at':T,'exit':100.,'exit_code':'protect',
                   'exit_reason':'Bảo vệ lợi nhuận','net_usdt':.8,'exit_policy':p.exit_policy(features(),'prepump',v15=True)}
            def save(t):
                db.execute('INSERT OR REPLACE INTO trades VALUES (?,?,?)',(t['id'],T,p.dumps(t)))
            save(trade)
            p.save_forecast(db,{'id':'original','coin':'A','signal_ts':T-120,'status':'protect'})
            x=features()
            self.assertEqual(p.cooldown_check(db,'A',x,90,q(T+59,101),T+59,v15=True),(False,None))
            self.assertEqual(p.cooldown_check(db,'A',x,90,q(T+60,101),T+60,v15=True),(True,'original'))
            self.assertEqual(p.cooldown_check(db,'A',x,90,q(T+60,101),T+60),(False,None))
            self.assertFalse(p.profit_recovery_confirmed(x,84,q(T+60,101),trade,'LONG'))
            self.assertFalse(p.profit_recovery_confirmed(x,90,q(T+60,100),trade,'LONG'))
            self.assertFalse(p.profit_recovery_confirmed(x,90,q(T+60,101),trade,'SHORT'))
            short={**trade,'side':'SHORT'}
            bearish=features(r1=-.2,r3=-.6,r5=-1,r15=-1,r60=-1,buy_share=.3,cvd_ratio=-.3)
            self.assertTrue(p.profit_recovery_confirmed(bearish,90,q(T+60,99),short,'SHORT'))
            save({**trade,'reentry_of':'older'})
            self.assertEqual(p.cooldown_check(db,'A',x,90,q(T+60,101),T+60,v15=True),(False,None))
            save(trade)
            p.save_forecast(db,{'id':'retry','coin':'A','signal_ts':T+60,'status':'missed_entry'})
            self.assertEqual(p.cooldown_check(db,'A',x,90,q(T+61,101),T+61,v15=True),(False,None))

    def test_post_exit_report_direction_and_missing(self):
        long={'side':'LONG','net_usdt':1,'exit_reason':'Bảo vệ lợi nhuận','exit_policy':{'profit_guard_v15':True},
              'post_exit':{'points':{'15':{'exit_pct':.5}}}}
        short={**long,'side':'SHORT','post_exit':{'points':{'15':{'exit_pct':-.5}}}}
        missing={**long,'post_exit':{'points':{}}}
        rows=p.protection_recovery_report([long,short,missing])
        self.assertEqual(rows[0]['Đi tiếp ≥0,35%'],2)
        self.assertEqual(rows[0]['Có dữ liệu'],2)
        self.assertEqual(rows[0]['Tổng lệnh'],3)
        self.assertEqual(rows[1]['Có dữ liệu'],0)

    def test_engine17_forward_only_and_preserve_ledger(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'ledger.db'
            with p.connect(path) as db:
                account=p.initial()
                account.update(account_id='a'*32,cash=99.0,equity=99.0,realized=-1.,closed=1,
                    campaign='v13-independent-1',adaptive={**a.fresh_state(T-1000),'v14':True,'v13_only':True})
                p.save_account(db,account)
            new=p.step({}, {},T,path=path,feed={'engine_revision':17})
            self.assertEqual((new['account_id'],new['cash'],new['realized'],new['closed']),('a'*32,99.,-1.,1))
            self.assertTrue(new['adaptive']['v15'])
            self.assertEqual(new['adaptive']['groups'],{})
            self.assertTrue(new['adaptive']['v14_history']['v14'])
            old=list(examples(T,engine=16))
            fresh=list(examples(T,engine=17))
            self.assertEqual(a.v13_report(old,CH,T,T+6*H,v14=True,v15=True)['n'],0)
            self.assertEqual(a.v13_report(old+fresh,CH,T,T+6*H,v14=True,v15=True)['n'],60)
            state=new['adaptive'];g=a.init_group(T);state['groups'][KEY]=g
            g['v13_shadow']=a.shadow_reset(T,'test')
            a.shadow_review(state,KEY,g,old,T+6*H,False)
            self.assertEqual(g['v13_shadow']['stage'],'collect')
            a.shadow_review(state,KEY,g,fresh,T+6*H,False)
            self.assertEqual(g['v13_shadow']['stage'],'validate')
            a.shadow_review(state,KEY,g,fresh+list(examples(T+6*H,engine=17)),T+12*H,False)
            self.assertEqual(g['stage'],'active')
            snap=sync.public_snapshot(p.read_snapshot(path,now=T))
            self.assertTrue(snap['account']['adaptive_summary']['v15'])
            self.assertEqual(set(snap['account']['feed']['v15_windows']),{'1','4','24'})

    def test_worker_queues_new_frozen_policy(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'ledger.db'
            for t in (T,T+2):
                x=features(flow_window_ts=t//5*5-5,v13_asof=T-60,v13_observed_at=t,v13_trend=1)
                p.step({'A':q(t)},{'A':x},t,path=path,feed={'engine_revision':17,'market_regime':'BULL'})
            f=p.read_snapshot(path,now=T+2)['forecasts'][0]
            self.assertEqual(f['collector_engine'],17)
            self.assertTrue(f['exit_policy']['profit_guard_v15'])
            self.assertFalse(f['paper_opened'])

if __name__=='__main__':unittest.main()
