"""Survival-100: paper-only two-sided simulator, forward calibration, durable ledger.
No credentials, exchange orders, leverage, transfers, or implied guaranteed return.
All fills use a subsequent observed bid/ask with modeled extra slippage and fees.
"""
from __future__ import annotations
import contextlib, json, math, os, sqlite3, time, uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import paper_adaptive as adaptive_model
import paper_flow_study as flow_study
from paper_capacity import MAX_RESEARCH_PENDING

ROOT=Path(__file__).resolve().parent
DB=Path(os.environ.get('PAPER_DB',str(ROOT/'data'/'paper_survival'/'account.sqlite3')))
SNAPSHOT=Path(os.environ.get('PAPER_SNAPSHOT',str(DB.parent/'latest.json')))
MODEL='survival-v1'  # persistence/export schema; do not reset existing accounts
STRATEGY_VERSION=10  # V10: forward-validated adaptive entry gate
MIN_TURNOVER_USDT=100_000
STRATEGY_LABELS={'prepump':'Pre-pump','pump':'Tăng tốc','continuation':'Tiếp diễn','recovery':'Hồi phục','postpump':'SHORT sau pump','predump':'Pre-dump','breakdown':'Breakdown','downtrend':'Tiếp diễn giảm'}
START=100.0; FEE=.0005; SLIP=.0008; FUNDING_FLOOR_PER_HOUR=.00005
STOP=.012; TARGET=.022; TRAIL=.009; ARM_TRAIL=.014
HORIZON=1800; MAX_HOLD=2700; GAP_LIMIT=40; QUOTE_MAX_AGE=20
# Base/hard maximum holding seconds. Extension requires current trend and flow.
HOLD_POLICY={'prepump':(3600,7200),'pump':(1500,2700),'continuation':(2700,5400),'recovery':(1800,3600),'postpump':(1500,2700),'predump':(1800,3600),'breakdown':(1500,2700),'downtrend':(1800,3600)}
STOP_CAP=.020;
# Research thresholds: allow a minor retracement with confirmed demand; no automatic
# fixed take-profit or 0.9pp trail on V9.4. Preserve independent capital safeguards.
FLOW_CONFIRM=15; FLOW_WINDOW_MAX_AGE=15; FLOW_MISSING_LIMIT=30
BUY_MIN=200.; BUY_DROP=.60; PROFIT_GIVEBACK=.030; PROFIT_FLOOR=.001
SPREAD_BASE_PCT=.20; SPREAD_MAX_PCT=.50; COST_STOP_FRACTION=.45
LOSS_STREAK=3; LOSS_PAUSE=1800
PROFIT_ARM_V96=.015; PROFIT_GIVEBACK_V96=.015; PROFIT_FLOOR_V96=.0015
V15_PROTECT_CONFIRM=15; V15_MAX_GIVEBACK=.025; V15_REENTRY_WAIT=60
REENTRY_WAIT=300; POST_MINUTES=(15,30,60,120); POST_TOLERANCE=60
MAX_POS=2; MAX_EXPOSURE=.40; MAX_TRADE=.25; RISK=.005; EXPLORE_RISK=.0025
DAILY_DD=.025; MAX_DD=.10; MIN_NOTIONAL=5.; MIN_CAL=25; MAX_PENDING=8


def n(v):
    try:
        x=float(v); return x if math.isfinite(x) else None
    except (ValueError,TypeError,OverflowError): return None

def pos(v):
    v=n(v); return v if v is not None and v>0 else None

def ret(p,b):
    p,b=pos(p),pos(b); return (p/b-1)*100 if p and b else None

def dumps(d): return json.dumps(d,allow_nan=False,ensure_ascii=False,separators=(',',':'))
def utcday(t): return datetime.fromtimestamp(t,timezone.utc).strftime('%Y-%m-%d')

def quote(q,now):
    """Use actual observed best bid/ask, no synthetic spread or candle-close fill."""
    if not isinstance(q,dict):return None
    a,b,t=pos(q.get('ask')),pos(q.get('bid')),n(q.get('ts'))
    if not a or not b or a<b or t is None or not 0<=now-t<=QUOTE_MAX_AGE:return None
    return {'ask':a,'bid':b,'ts':int(t),'spread':(a-b)/((a+b)/2)*100,
            'funding':n(q.get('funding')),'size':pos(q.get('size')),'step':pos(q.get('step')),'minimum':pos(q.get('minimum'))}


SHORT_STRATEGIES={'postpump','predump','breakdown','downtrend'}

def direction(record):
    return 'SHORT' if record.get('side')=='SHORT' or record.get('strategy') in SHORT_STRATEGIES else 'LONG'

def strategy_side(strategy):
    return 'SHORT' if strategy in SHORT_STRATEGIES else 'LONG'

def price_in(q,side='LONG'): return q['bid']*(1-SLIP) if side=='SHORT' else q['ask']*(1+SLIP)
def price_out(q,side='LONG'): return q['ask']*(1+SLIP) if side=='SHORT' else q['bid']*(1-SLIP)
def debit_rate(q,side='LONG'):
    # Explicit conservative *modeled reserve*, not exact exchange settlement.
    # Use adverse observed funding for each direction as if every hour; never book unverified credits.
    return max(FUNDING_FLOOR_PER_HOUR,max(0.,(-1 if side=='SHORT' else 1)*(q.get('funding') or 0.)))

def charge_funding(record,q):
    elapsed=max(0,q['ts']-record['last_ts']);rate=debit_rate(q,direction(record))
    record['funding_usdt']+=record['notional']*max(record.get('fund_rate',0),rate)*elapsed/3600
    record['fund_rate']=max(record.get('fund_rate',0),rate)

def position_value(record,exit_price):
    gross=record['qty']*exit_price
    # Isolated, 1x paper collateral: never credit short sale proceeds to cash.
    # Extreme adverse gaps can consume the entire reserved collateral.
    collateral=gross if direction(record)=='LONG' else 2*record['notional']-gross
    return max(0.,collateral-gross*FEE-record['funding_usdt'])

def position_pnl(record,exit_price):
    return position_value(record,exit_price)-record['notional']-record['fee_in']

def net_return(record,q):
    return position_pnl(record,price_out(q,direction(record)))/(record['notional']+record['fee_in'])

@contextlib.contextmanager
def connect(path=None):
    path=Path(path or DB); path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path,timeout=10)
    try:
        db.execute('PRAGMA busy_timeout=10000'); db.execute('PRAGMA journal_mode=WAL')
        db.execute('CREATE TABLE IF NOT EXISTS account (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS forecasts (id TEXT PRIMARY KEY, coin TEXT NOT NULL, ts INTEGER NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL)')
        db.execute('CREATE INDEX IF NOT EXISTS forecasts_status ON forecasts(status,ts)')
        db.execute('CREATE INDEX IF NOT EXISTS forecasts_coin ON forecasts(coin,ts)')
        db.execute('CREATE TABLE IF NOT EXISTS trades (id TEXT PRIMARY KEY, ts INTEGER NOT NULL, payload TEXT NOT NULL)')
        db.execute('CREATE INDEX IF NOT EXISTS trades_ts ON trades(ts)')
        db.execute('CREATE TABLE IF NOT EXISTS equity (ts INTEGER PRIMARY KEY, value REAL NOT NULL, cash REAL NOT NULL, complete INTEGER NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS decision_log (ts INTEGER NOT NULL, coin TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(ts,coin))')
        flow_study.schema(db)
        db.commit();yield db;db.commit()
    except BaseException:db.rollback();raise
    finally:db.close()

def initial():
    return {'initial':START,'cash':START,'positions':{},'equity':START,'equity_complete':True,'peak':START,'day':None,'day_peak':None,'daily_lock':False,'halt':False,'halt_reason':None,'last_step':0,'last_equity':0,'fees':0.,'funding':0.,'realized':0.,'last_reason':'Chờ worker và dữ liệu','heartbeat':0,'feed':{},'closed':0,'wins':0}

def load_account(db):
    rec=db.execute('SELECT payload FROM account WHERE id=1').fetchone();return json.loads(rec[0]) if rec else initial()

def save_account(db,a):db.execute('INSERT OR REPLACE INTO account VALUES (1,?)',(dumps(a),))
def save_forecast(db,f):db.execute('INSERT OR REPLACE INTO forecasts VALUES (?,?,?,?,?)',(f['id'],f['coin'],f['signal_ts'],f['status'],dumps(f)))

REQUIRED_FEATURES=('r1','r3','r5','r15','r60','atr_pct','support_distance','rvol','volume5','base_width','distance','wick','buy_share','cvd_ratio','flow_usdt','flow_seconds','flow_trades','oi5','funding','btc5','change24','turnover','spread')
def complete_numeric(x):
    return all(n(x.get(k)) is not None for k in REQUIRED_FEATURES)

def risk_stop(x,side):
    atr=max(0.,n(x.get('atr_pct')) or 0.)/100
    support=max(0.,n(x.get('resistance_distance' if side=='SHORT' else 'support_distance')) or 0.)/100
    return min(STOP_CAP,max(STOP,2.5*atr,support+2*FEE+2*SLIP+.001))

def spread_limit(x,side='LONG',stop=None):
    """Percentage points; spread + modeled roundtrip friction limited by stop budget.
    This is a conservative paper-research hypothesis, not a liquidity guarantee."""
    atr=n(x.get('atr_pct'))
    if atr is None or atr<0:return None
    risk=risk_stop(x,side) if stop is None else stop
    vol_cap=max(SPREAD_BASE_PCT,.75*atr)
    cost_cap=(COST_STOP_FRACTION*risk-2*FEE-2*SLIP)*100
    return max(0.,min(SPREAD_MAX_PCT,vol_cap,cost_cap))

def spread_reason(x,side='LONG',stop=None):
    spread=n(x.get('spread'));limit=spread_limit(x,side,stop)
    if spread is None or limit is None or not 0<=spread<=limit:
        return 'Spread vượt giới hạn động' if spread is None or limit is None else f'Spread {spread:.3f}% > giới hạn động {limit:.3f}%'
    return None

def evaluate_long(x, *, research=False):
    """Four independently evaluated setups, one best setup per coin. Rules are
    hypotheses for paper research, not calibrated probabilities."""
    v={k:n(x.get(k)) for k in REQUIRED_FEATURES}
    missing=[k for k in REQUIRED_FEATURES if v[k] is None]
    if missing:return None,None,'Thiếu: '+', '.join(missing)
    if not all(x.get(k) for k in ('candle_fresh','flow_fresh','quote_fresh')):return None,None,'Dữ liệu xác nhận cũ/gián đoạn'
    checks=[(v['turnover']>=MIN_TURNOVER_USDT,'GTGD 24h < 100.000 USDT'),(spread_reason(x) is None,spread_reason(x) or 'Spread hợp lệ'),
            (v['flow_seconds']>=180,'Chưa đủ 180 giây dòng lệnh'),(v['flow_trades']>=(10 if research else 20),'Ít hơn 20 giao dịch quan sát'),
            (v['flow_usdt']>=(750 if research else 1500),'GTGD dòng lệnh < 1.500 USDT'),(v['btc5']>=-.65,'BTC 5M giảm quá 0,65%'),
            (abs(v['funding'])<=.15,'Funding vượt +/-0,15%'),(v['wick']<.55,'Râu nến trên quá dài'),
            (v['buy_share']>=(.50 if research else .54),'Mua chủ động < 54%'),(v['cvd_ratio']>=(0 if research else .08),'CVD ratio < 8%'),
            (v['r1']>=-.35,'1M đang giảm quá 0,35%'),(v['r60']>=-1.,'60M giảm quá 1%'),
            (v['atr_pct']>=0 and v['support_distance']>=-.25,'ATR/hỗ trợ không hợp lệ hoặc đã thủng hỗ trợ'),
            (v['oi5']>=-.5,'OI 5M giảm quá 0,5%'),(v['rvol']>=(1.0 if research else 1.3),'RVOL 5M < 1,3')]
    failed=[why for ok,why in checks if not ok]
    if failed:return None,None,'; '.join(failed)
    dip,bounce=n(x.get('dip_pct')),n(x.get('bounce_pct'))
    setups={
        'prepump':(-8<=v['change24']<=15 and -.15<=v['r3']<=1.8 and .15<=v['r5']<=2.5 and 0<=v['r15']<=4 and -1.5<=v['distance']<=1.8,
                   v['base_width']<=4 and -.8<=v['distance']<=1.5, v['r3']>=.25 and v['r5']>=.5 and v['r15']>=.5),
        'pump':(-8<=v['change24'] and .35<=v['r3']<=3.2 and .65<=v['r5']<=5 and .5<=v['r15']<=10 and -.8<=v['distance']<=4 and v['rvol']>=1.8 and v['buy_share']>=.58,
                v['base_width']<=6 and 0<=v['distance']<=3, v['r3']>=.7 and v['r5']>=1 and v['r15']>=1.5),
        'continuation':(v['change24']>=10 and .05<=v['r3']<=2 and .15<=v['r5']<=3 and .5<=v['r15']<=6 and -1.2<=v['distance']<=2.8,
                        v['base_width']<=6 and -.8<=v['distance']<=2.2, v['r3']>=.2 and v['r5']>=.4 and v['r15']>=1),
        'recovery':(v['change24']>=5 and dip is not None and bounce is not None and -4<=dip<=-.5 and .3<=bounce<=2.5 and .1<=v['r3']<=1.8 and -.75<=v['r5']<=2.5 and 0<=v['r15']<=6 and -2<=v['distance']<=1.8,
                    dip is not None and bounce is not None and -3<=dip<=-.6 and .5<=bounce<=2, v['r3']>=.3 and v['r5']>=0 and v['r15']>=.5),
    }
    choices=[]
    for key,(eligible,structure,momentum) in setups.items():
        if not eligible:continue
        points=0;why=[]
        for hit,w,name in [(v['rvol']>=1.6 and v['volume5']>=2000,20,'RVOL/GTGD 5M'),(v['buy_share']>=.58 and v['cvd_ratio']>=.16,20,'Mua chủ động/CVD'),(structure,15,'Cấu trúc '+STRATEGY_LABELS[key]),(momentum,15,'Động lượng'),(v['oi5']>=.2,10,'OI tăng'),(v['btc5']>=0,10,'BTC ổn định'),(v['spread']<=.10 and v['turnover']>=1000000,10,'Thanh khoản')]:
            if hit:points+=w;why.append(name)
        choices.append((points,key,'; '.join(why) or 'Không đủ bằng chứng'))
    # Prefer the first setup on ties. Only this selected setup is forward-tested;
    # never count the same coin as four independent winning observations.
    if not choices:return None,None,'Không đạt cấu trúc 4 nhóm (3/5/15M, khoảng cách cản, hoặc nhịp hồi)'
    return max(choices,key=lambda r:r[0])

def panic_sell(x):
    vals={k:n(x.get(k)) for k in ('r1','r3','r5','r15','r60')}
    if any(v is None for v in vals.values()):return False
    return vals['r1']<=-2 or vals['r3']<=-3.2 or vals['r5']<=-5 or vals['r15']<=-10 or vals['r60']<=-15

def postpump_watch(x):
    rise,day=n(x.get('pump_rise_pct')),n(x.get('change24'))
    return (rise is not None and rise>=8) or (day is not None and day>=15)

def evaluate_postpump(x, *, research=False):
    # Hypothesis: an observed pump followed by support loss and sustained
    # aggressive selling, not a contrarian bet against a price that is rising.
    keys=('pump_rise_pct','pump_peak','pump_age_min','pump_break_level','close_price','ask',
          'r1','r3','r5','r15','r60','ema5','ema10','ema30','lower_wick','atr_pct',
          'resistance_distance','rvol','volume5','buy_share','cvd_ratio','oi5','funding',
          'flow_seconds','flow_trades','flow_usdt','turnover','btc5','spread')
    v={k:n(x.get(k)) for k in keys}
    if not postpump_watch(x):return None,None,'SHORT sau pump: chưa có nhịp tăng đủ mạnh'
    if panic_sell(x):return None,None,'PANIC SELL — cảnh báo bán tháo, không SHORT đuổi'
    if not all(x.get(k) for k in ('candle_fresh','flow_fresh','quote_fresh')):return None,None,'SHORT sau pump: dữ liệu cũ/gián đoạn'
    if any(v[k] is None for k in keys):return None,None,'SHORT sau pump: thiếu đỉnh hoặc chưa có hỗ trợ bị phá trên nến đóng'
    cost=spread_reason(x,'SHORT')
    if cost:return None,None,cost
    if not (v['turnover']>=MIN_TURNOVER_USDT and v['flow_seconds']>=180 and v['flow_trades']>=(10 if research else 20) and v['flow_usdt']>=(750 if research else 1500) and abs(v['funding'])<=.15 and v['btc5']<=.65 and v['atr_pct']>=0 and v['rvol']>=(1.0 if research else 1.5) and v['volume5']>=(1000 if research else 2000)):
        return None,None,'SHORT sau pump: chưa đủ thanh khoản, RVOL hoặc thị trường không thuận'
    if not (0<v['ask']<v['pump_peak'] and 0<v['pump_break_level'] and 0<v['close_price']<v['pump_break_level'] and v['ask']<v['pump_break_level'] and 2<=v['pump_age_min']<=24):
        return None,None,'SHORT sau pump: chưa xác nhận phá hỗ trợ hoặc đỉnh đã cũ'
    drawdown=(1-v['ask']/v['pump_peak'])*100
    if not (.8<=drawdown<=4 and 0<v['ema5']<v['ema10'] and v['ask']<v['ema10'] and 0<=v['lower_wick']<.55 and v['resistance_distance']>=-.25 and v['r1']<=.25 and -.25>=v['r3']>=-2.5 and -.5>=v['r5']>=-4):
        return None,None,'SHORT sau pump: chưa gãy xu hướng ngắn hạn, có dấu hiệu hồi hoặc đã giảm quá xa'
    if not (0<=v['buy_share']<=(.46 if research else .40) and -1<=v['cvd_ratio']<=(-.08 if research else -.12)):
        return None,None,'SHORT sau pump: lực bán/CVD chưa xác nhận'
    score=85  # structure 25, flow 25, volume 20, momentum 15
    if research:
        if v['rvol']<1.5 or v['volume5']<2000:score-=20
        if v['buy_share']>.40 or v['cvd_ratio']>-.12:score-=25
    if v['rvol']>=2:score+=5
    if v['btc5']<=0:score+=5
    if v['spread']<=.10 and v['turnover']>=1000000:score+=5
    return score,'postpump',f'Tăng trước đỉnh {v["pump_rise_pct"]:.2f}% / 24H {n(x.get("change24")) or 0:.2f}% · giảm từ đỉnh {drawdown:.2f}% · gãy hỗ trợ · bán/CVD/RVOL'

def evaluate_short(x, *, research=False):
    # Independent rules: distribution/weakness, fresh observed sell flow,
    # distance from support and room to avoid chasing a panic or rebound.
    reversal=evaluate_postpump(x,research=research)
    if reversal[0] is not None:return reversal
    keys=('r1','r3','r5','r15','r60','atr_pct','resistance_distance','base_low_distance','lower_wick','rvol','volume5','base_width','buy_share','cvd_ratio','flow_usdt','flow_seconds','flow_trades','oi5','funding','btc5','change24','turnover','spread','ema5','ema10','ema30','ask')
    v={k:n(x.get(k)) for k in keys}
    missing=[k for k in keys if v[k] is None]
    if missing:return None,None,'Thiếu dữ liệu SHORT: '+', '.join(missing)
    if not all(x.get(k) for k in ('candle_fresh','flow_fresh','quote_fresh')):return None,None,'Dữ liệu xác nhận cũ/gián đoạn'
    if panic_sell(x):return None,None,'PANIC SELL — cảnh báo bán tháo, không SHORT đuổi'
    if spread_reason(x,'SHORT'):return None,None,spread_reason(x,'SHORT')
    if not (v['turnover']>=MIN_TURNOVER_USDT and v['flow_seconds']>=180 and v['flow_trades']>=(10 if research else 20) and v['flow_usdt']>=(750 if research else 1500) and abs(v['funding'])<=.15 and v['oi5']>=-.5 and v['rvol']>=(1.0 if research else 1.3) and v['atr_pct']>=0 and v['resistance_distance']>=-.25):
        return None,None,'SHORT chưa đủ thanh khoản, dòng lệnh, OI hoặc dữ liệu hợp lệ'
    if not (0<=v['buy_share']<=(.50 if research else .46) and -1<=v['cvd_ratio']<=(0 if research else -.08) and v['btc5']<=.65 and v['r1']<=.25 and v['r60']<=.5 and 0<=v['lower_wick']<.55 and v['ask']>0 and 0<v['ema5']<=v['ema10']<=v['ema30'] and v['ask']<=v['ema30']):
        return None,None,'SHORT chưa xác nhận áp lực bán, xu hướng hoặc có dấu hiệu hồi'
    gap=v['base_low_distance']
    if -2.5<=gap<=-.2 and v['r3']<=-.35 and v['r5']<=-.65 and v['r15']<=-.5 and v['rvol']>=(1.0 if research else 1.8):
        key='breakdown'
    elif -.2<gap<=1.8 and v['base_width']<=4 and -.15>=v['r5']>=-2.5 and v['r3']<=0 and v['r15']<=0:
        key='predump'
    elif v['change24']<=-5 and -2.5<=gap<=2 and -.1>=v['r3']>=-2 and -.25>=v['r5']>=-3 and v['r15']<=-.5:
        key='downtrend'
    else:return None,None,'SHORT chưa đạt cấu trúc hoặc giá đã đi quá xa hỗ trợ'
    points=0;why=[]
    for hit,w,label in [(True,20,'Cấu trúc '+STRATEGY_LABELS[key]),(v['buy_share']<=.42 and v['cvd_ratio']<=-.16,25,'Bán chủ động/CVD'),(v['rvol']>=1.6 and v['volume5']>=2000,15,'RVOL/GTGD'),(v['r3']<=-.25 and v['r5']<=-.5 and v['r15']<=-.5,15,'Động lượng giảm'),(v['oi5']>=.2,10,'OI tăng'),(v['btc5']<=0,5,'BTC không tăng'),(v['spread']<=.10 and v['turnover']>=1000000,10,'Thanh khoản')]:
        if hit:points+=w;why.append(label)
    return points,key,'; '.join(why)

def evaluate_candidate(x, *, research=False):
    if all(x.get(k) for k in ('candle_fresh','flow_fresh','quote_fresh')) and panic_sell(x):
        return None,None,'PANIC SELL — cảnh báo bán tháo, không SHORT đuổi'
    long=evaluate_long(x,research=research)
    short=evaluate_short(x,research=research)
    if long[0] is not None and short[0] is not None:return None,None,'Tín hiệu mâu thuẫn; không giao dịch'
    if short[0] is not None:return short
    if long[0] is not None:return long
    return (evaluate_postpump(x,research=research) if postpump_watch(x) else short) if (n(x.get('buy_share')) is not None and n(x.get('buy_share'))<.5) else long

def score_candidate(x):
    score,_,reason=evaluate_candidate(x)
    return score,reason

def band(score):return '90+' if score>=90 else '80-89' if score>=80 else '70-79' if score>=70 else '<70'

def calibration(db,score,now,strategy='prepump'):
    outcomes=[]
    for (raw,) in db.execute("SELECT payload FROM forecasts WHERE status IN ('target','stop','timeout','trail','flow_exit','protect','data_exit') AND ts>=? ORDER BY ts DESC LIMIT 1500",(now-30*86400,)):
        f=json.loads(raw)
        # Identical legacy setup rules preserve V9.6 calibration; the new
        # strategy has no inherited evidence. Reports remain version-separated.
        versions=(9,STRATEGY_VERSION) if strategy=='postpump' else (8,9,STRATEGY_VERSION)
        if not f.get('wide_entry') and not f.get('reentry_of') and f.get('model')==MODEL and f.get('strategy_version') in versions and f.get('strategy')==strategy and f.get('completed_at',now)<now and band(f['score'])==band(score) and n(f.get('return_pct')) is not None:outcomes.append(f)
    count=len(outcomes);wins=sum(f['return_pct']>=TARGET*100-1e-9 for f in outcomes);mean=sum(f['return_pct'] for f in outcomes)/count if count else None
    if count:
        p=wins/count;z=1.96;d=1+z*z/count;lower=(p+z*z/(2*count)-z*math.sqrt(p*(1-p)/count+z*z/(4*count*count)))/d
    else:lower=None
    return {'n':count,'hits':wins,'rate':round((wins+1)/(count+2)*100,2) if count>=MIN_CAL else None,'lower':lower,'mean':mean}

def permission(score,cal):
    if score<80:return None
    if cal['n']<MIN_CAL:return 'Tập thử rủi ro thấp' if score>=85 else None
    if cal['lower'] is not None and cal['lower']>.40 and cal['mean']>.15:return 'Đã qua ngưỡng kiểm chứng nội bộ'
    return None

def mark(account,quotes,now):
    total=account['cash'];complete=True
    for coin,p in account['positions'].items():
        q=quote(quotes.get(coin),now)
        if q:
            p['mark']=price_out(q,direction(p)); p['mark_ts']=q['ts']
        else:complete=False
        # Reserve expected exit fee and accrued model funding. Stale marks are flagged.
        total+=position_value(p,p['mark'])
    account['equity']=max(0.,total);account['equity_complete']=complete
    if not complete:return
    account['peak']=max(account['peak'],total)
    day=utcday(now)
    if day!=account['day']:
        account['day']=day;account['day_peak']=total;account['daily_lock']=False
    account['day_peak']=max(account['day_peak'] if account['day_peak'] is not None else total,total)
    if total<=account['peak']*(1-MAX_DD):account['halt']=True;account['halt_reason']='Dừng bảo toàn vốn: drawdown >=10% từ đỉnh tài khoản'
    if total<=account['day_peak']*(1-DAILY_DD):account['daily_lock']=True


def can_open(a,coin,now):
    if a['halt'] or a['daily_lock'] or not a['equity_complete'] or coin in a['positions'] or len(a['positions'])>=MAX_POS:return False
    return a['equity']>MIN_NOTIONAL and a['cash']>MIN_NOTIONAL


def size_position(a,q,mode,stop=STOP,side='LONG'):
    equity=a['equity'];risk=equity*(EXPLORE_RISK if mode=='Tập thử rủi ro thấp' else RISK)
    used=sum(p['notional'] for p in a['positions'].values())
    budget=min(equity*MAX_TRADE,max(0,equity*MAX_EXPOSURE-used),risk/(stop+2*FEE+2*SLIP+q['spread']/100),max(0.,a['cash']/(1+FEE)))
    unit,step,minimum=q['size'],q['step'],q['minimum']
    if not unit or not step or not minimum:return None
    # Round down to real contract unit, even if this means no $100-account entry.
    contracts=math.floor(budget/(price_in(q,side)*unit)/step+1e-10)*step
    if contracts+1e-10<minimum:return None
    qty=contracts*unit;notional=qty*price_in(q,side);fee=notional*FEE
    if notional<MIN_NOTIONAL or notional+fee>a['cash']+1e-9:return None
    return qty,notional,fee,contracts


def exit_policy(x,strategy,*,v15=False):
    # Freeze the initial risk at signal time; never widen a live stop.
    stop=risk_stop(x,strategy_side(strategy))
    base,limit=HOLD_POLICY[strategy]
    policy={'stop':stop,'base_hold':base,'max_hold':limit,'trend_follow':True,'profit_guard_v96':True}
    if v15:
        atr=max(0.,n(x.get('atr_pct')) or 0.)/100
        policy.update(profit_guard_v15=True,profit_giveback=min(V15_MAX_GIVEBACK,max(PROFIT_GIVEBACK_V96,2.5*atr)))
    return policy

def trend_intact(x,value):
    if not x or not all(x.get(k) for k in ('candle_fresh','flow_fresh','quote_fresh')):return False
    v={k:n(x.get(k)) for k in ('r1','r5','r15','r60','buy_share','cvd_ratio','spread','btc5')}
    if any(x is None for x in v.values()):return False
    return (value>=-.004 and v['r1']>=-.2 and v['r5']>=0 and v['r15']>=0 and v['r60']>=0
            and v['buy_share']>=.54 and v['cvd_ratio']>=.08 and 0<=v['spread']<=.20 and v['btc5']>=-.65)

def flow_trend(x,now,side='LONG',strategy=None):
    """Assess *observed* order flow; missing data never means zero demand."""
    if not x or not all(x.get(k) for k in ('candle_fresh','flow_fresh','quote_fresh')):
        return 'missing','Thiếu dữ liệu nến/dòng lệnh/bid-ask mới',{}
    if side=='SHORT':return short_flow_trend(x,now,strategy)
    keys=('flow_window_ts','buy_usdt60','sell_usdt60','prev_buy_usdt60','flow_trades60','prev_flow_trades60',
          'buy_share','cvd_ratio','r3','r5','r15','r60','ema5','ema10','ema30','bid')
    v={k:n(x.get(k)) for k in keys}
    if any(val is None for val in v.values()) or not 0<=now-v['flow_window_ts']<=FLOW_WINDOW_MAX_AGE:
        return 'missing','Thiếu cửa sổ dòng lệnh 60 giây mới',{}
    buy,sell,prior=v['buy_usdt60'],v['sell_usdt60'],v['prev_buy_usdt60']
    if min(buy,sell,prior,v['flow_trades60'],v['prev_flow_trades60'])<0 or min(v['ema5'],v['ema10'],v['ema30'],v['bid'])<=0:
        return 'missing','Giá/dòng lệnh không hợp lệ',{}
    share=buy/(buy+sell) if buy+sell>0 else None
    ratio=buy/prior if prior>0 else None
    details={'buy_usdt60':buy,'prev_buy_usdt60':prior,'sell_usdt60':sell,'buy_share60':share,'buy_ratio60':ratio,'window_ts':int(v['flow_window_ts'])}
    # Require observed activity; silence or lost subscription is not proof of selling.
    if v['flow_trades60']<3 or share is None:
        return 'missing','Quá ít giao dịch quan sát trong 60 giây',details
    trend=v['ema5']>=v['ema10']>=v['ema30'] and v['bid']>=v['ema30'] and v['r5']>=0 and v['r15']>=0 and v['r60']>=0
    distribution=share<=.45 and sell>=BUY_MIN and (v['cvd_ratio']<=0 or v['r3']<0 or (ratio is not None and ratio<.8))
    broken=v['bid']<v['ema30'] and v['ema5']<v['ema10'] and v['r3']<0 and v['r5']<0
    shrinking=prior>=BUY_MIN and v['prev_flow_trades60']>=3 and buy<=prior*BUY_DROP
    thin=buy<BUY_MIN/2 and v['prev_flow_trades60']>=3
    if distribution:return 'weak','Bán chủ động áp đảo',details
    if broken:return 'weak','Phá cấu trúc EMA và động lượng giảm',details
    if shrinking or thin:return 'weak','GTGD mua 60 giây suy giảm',details
    # Demand remains substantial and roughly stable/rising. A small intrabar
    # retreat is not a sell signal when the broader trend and flow agree.
    if trend and v['r3']>=-.35 and v['buy_share']>=.54 and v['cvd_ratio']>=.08 and share>=.55 and buy>=BUY_MIN and ((ratio is not None and ratio>=.80) or prior==0):
        return 'strong','Xu hướng tăng, lực mua duy trì/tăng',details
    return 'neutral','Chưa có xác nhận mạnh hoặc yếu',details

def short_flow_trend(x,now,strategy=None):
    keys=('flow_window_ts','buy_usdt60','sell_usdt60','prev_sell_usdt60','flow_trades60','prev_flow_trades60','buy_share','cvd_ratio','r3','r5','r15','r60','ema5','ema10','ema30','ask')
    v={k:n(x.get(k)) for k in keys}
    if any(a is None for a in v.values()) or not 0<=now-v['flow_window_ts']<=FLOW_WINDOW_MAX_AGE:return 'missing','Thiếu cửa sổ bán 60 giây mới',{}
    buy,sell,prior=v['buy_usdt60'],v['sell_usdt60'],v['prev_sell_usdt60']
    if min(buy,sell,prior,v['flow_trades60'],v['prev_flow_trades60'])<0 or min(v['ema5'],v['ema10'],v['ema30'],v['ask'])<=0:return 'missing','Giá/dòng lệnh SHORT không hợp lệ',{}
    share=sell/(sell+buy) if sell+buy>0 else None;ratio=sell/prior if prior>0 else None
    detail={'buy_usdt60':buy,'sell_usdt60':sell,'prev_sell_usdt60':prior,'sell_share60':share,'sell_ratio60':ratio,'window_ts':int(v['flow_window_ts'])}
    if v['flow_trades60']<3 or share is None:return 'missing','Quá ít giao dịch quan sát trong 60 giây',detail
    if share<=.45 and buy>=BUY_MIN and (v['cvd_ratio']>=0 or v['r3']>0 or (ratio is not None and ratio<.8)):return 'weak','Mua chủ động áp đảo',detail
    if v['ask']>v['ema10' if strategy=='postpump' else 'ema30'] and v['ema5']>v['ema10'] and v['r3']>0 and v['r5']>0:return 'weak','Hồi phục phá cấu trúc giảm',detail
    if v['prev_flow_trades60']>=3 and ((prior>=BUY_MIN and sell<=prior*BUY_DROP) or sell<BUY_MIN/2):return 'weak','GTGD bán 60 giây suy giảm',detail
    if strategy=='postpump':
        # After a pump the hourly return can remain positive for a long time.
        # Monitor the short-term reversal rather than requiring a negative hour.
        trend=v['ema5']<v['ema10'] and v['ask']<v['ema10'] and v['r5']<=0
    else:trend=v['ema5']<=v['ema10']<=v['ema30'] and v['ask']<=v['ema30'] and v['r5']<=0 and v['r15']<=0 and v['r60']<=0
    if trend and v['r3']<=.25 and v['buy_share']<=.46 and v['cvd_ratio']<=-.08 and share>=.55 and sell>=BUY_MIN and ((ratio is not None and ratio>=.8) or prior==0):return 'strong','Xu hướng giảm, lực bán duy trì/tăng',detail
    return 'neutral','Chưa xác nhận mạnh hoặc yếu',detail

def entry_flow_trend(x,now,side='LONG',strategy=None):
    state,reason,details=flow_trend(x,now,side,strategy)
    if state!='strong':return state,reason,details
    buy,sell,count=(n(x.get(k)) for k in ('prev_buy_usdt60','prev_sell_usdt60','prev_flow_trades60'))
    if any(v is None for v in (buy,sell,count)) or min(buy,sell,count)<0 or count<3 or buy+sell<=0:
        return 'missing','Thiếu cửa sổ dòng lệnh 60 giây liền trước',details
    dominant=buy if side=='LONG' else sell
    if dominant<BUY_MIN or dominant/(buy+sell)<.55:
        return 'neutral','Dòng tiền mới mạnh nhưng cửa sổ trước chưa đồng thuận',details
    if strategy=='postpump' and (dominant/(buy+sell)<.60 or details['sell_share60']<.60 or details['sell_usdt60']<dominant):
        return 'neutral','SHORT sau pump: cần bán ≥60% cả hai cửa sổ và GTGD bán không giảm',details
    return state,reason+'; đồng thuận hai cửa sổ 60 giây',details

def v15_profit_exit(record,value,state,now):
    # Hard floor remains immediate. Only fresh market evidence can justify a
    # brief delay of the soft floor; no floor can loosen as the peak increases.
    peak=record.get('peak_net',-1)
    if peak<PROFIT_ARM_V96:return None
    width=n(record['exit_policy'].get('profit_giveback'))
    width=min(V15_MAX_GIVEBACK,max(PROFIT_GIVEBACK_V96,width if width is not None else PROFIT_GIVEBACK_V96))
    hard=max(PROFIT_FLOOR_V96,peak*.35 if peak>=TARGET else 0.)
    soft=max(hard,peak-width)
    record['hold_state'].update(profit_floor=soft,profit_hard_floor=hard,profit_giveback=width)
    def clear():
        for k in ('protect_since','protect_last','protect_count'):record.pop(k,None)
    if value<=hard:
        clear();return 'Bảo vệ lợi nhuận: chạm sàn cứng V15'
    if value>soft:
        clear();return None
    if state not in ('strong','neutral'):
        clear();return 'Bảo vệ lợi nhuận: suy yếu hoặc thiếu dữ liệu V15'
    ts=n(record.get('last_ts'))
    if ts is None or not 0<=now-ts<=QUOTE_MAX_AGE:
        clear();return 'Bảo vệ lợi nhuận: không có báo giá đủ mới V15'
    last=record.get('protect_last')
    if last is not None and (ts<last or ts-last>QUOTE_MAX_AGE):
        clear();return 'Bảo vệ lợi nhuận: gián đoạn báo giá V15'
    if last is None:
        record.update(protect_since=ts,protect_last=ts,protect_count=1)
    elif ts>last:
        record['protect_last']=ts;record['protect_count']+=1
    elapsed=ts-record['protect_since']
    record['hold_state']['protect_seconds']=elapsed
    if elapsed>=V15_PROTECT_CONFIRM and record['protect_count']>=2:
        clear();return 'Bảo vệ lợi nhuận: xác nhận rung lắc không hồi ≥15 giây V15'
    return None


def follow_exit(record,value,elapsed,x,now,*,flow_confirm=FLOW_CONFIRM):
    """V9.4: confirm weakening over distinct windows; hard guards remain separate."""
    policy=record['exit_policy'];peak=record.get('peak_net',-1)
    state,reason,detail=flow_trend(x,now,direction(record),record.get('strategy'))
    record['hold_state']={'state':state,'reason':reason,**detail}
    # Persist confirmation across restarts; never count the same window twice.
    if state=='weak':
        ts=detail['window_ts'];last=record.get('weak_last')
        if last is None or ts<last or ts-last>10:
            record['weak_since']=ts;record['weak_count']=1
        elif ts>last:record['weak_count']=record.get('weak_count',1)+1
        record['weak_last']=ts
        duration=ts-record.get('weak_since',ts)
        record['hold_state']['weak_seconds']=max(0,duration)
        if duration>=flow_confirm and record.get('weak_count',0)>=3:return 'flow_exit',reason+f' (xác nhận ≥{flow_confirm} giây)'
    else:
        record.pop('weak_since',None);record.pop('weak_last',None);record.pop('weak_count',None)
    # Each stored policy retains its own guard; V15 uses the two-floor confirmation.
    modern=policy.get('profit_guard_v96',False)
    if policy.get('profit_guard_v15'):
        protect=v15_profit_exit(record,value,state,now)
        if protect:return 'protect',protect
    elif peak>=(PROFIT_ARM_V96 if modern else TARGET):
        floor=max(PROFIT_FLOOR_V96,peak-PROFIT_GIVEBACK_V96,peak*.35 if peak>=TARGET else 0.) if modern else max(PROFIT_FLOOR,peak-PROFIT_GIVEBACK)
        record['hold_state']['profit_floor']=floor
        if value<=floor:return 'protect','Bảo vệ lợi nhuận: giảm mạnh từ đỉnh'
    if state=='strong':
        record.pop('missing_since',None)
        return None,None  # do not exit merely because target or time is reached
    if state=='missing':
        start=record.setdefault('missing_since',now)
        if now-start>=FLOW_MISSING_LIMIT and (peak>=ARM_TRAIL or elapsed>=policy['base_hold']):
            return 'data_exit','Dữ liệu xác nhận thiếu ≥30 giây; thoát bảo toàn'
    else:record.pop('missing_since',None)
    # Non-confirmed positions retain a finite fallback, never force a strong
    # trend to exit at the legacy fixed holding time.
    if elapsed>=policy['max_hold'] and state!='weak':
        return 'timeout','Hết thời gian giám sát; chưa xác nhận xu hướng tiếp diễn'
    return None,None

def exit_decision(record,value,elapsed,x,locked=False,*,forecast=False,now=None,flow_confirm=FLOW_CONFIRM):
    policy=record.get('exit_policy')
    # Existing positions/forecasts keep their original risk limits after upgrade.
    stop=policy['stop'] if policy else STOP
    base=policy['base_hold'] if policy else HORIZON if forecast else MAX_HOLD
    limit=policy['max_hold'] if policy else base
    if value<=-stop:return 'stop','Cắt lỗ theo giá quan sát' if not policy else 'Cắt lỗ theo ATR/hỗ trợ (giới hạn rủi ro)'
    if locked:return 'risk','Khóa rủi ro tài khoản'
    if policy and policy.get('trend_follow'):
        return follow_exit(record,value,elapsed,x,int(time.time() if now is None else now),flow_confirm=flow_confirm)
    if value>=TARGET:return 'target','Đạt mục tiêu sau chi phí'
    if (policy or not forecast) and record.get('peak_net',-1)>=ARM_TRAIL and value<=record['peak_net']-TRAIL:return 'trail','Trailing stop'
    if elapsed>=limit:return 'timeout','Hết thời gian giữ vị thế'
    if elapsed>=base and not trend_intact(x,value):return 'timeout','Hết thời gian cơ sở; xu hướng/dòng tiền chưa xác nhận tiếp diễn'
    return None,None

def wide_candidate(x,now):
    score,strategy,reason=evaluate_candidate(x,research=True)
    if score is None or score<adaptive_model.WIDE_MIN_SCORE:return None,None,reason,[]
    side=strategy_side(strategy)
    state,_,_=entry_flow_trend(x,now,side,strategy)
    if state not in ('strong','neutral'):return None,None,'Thiếu hoặc suy yếu dòng lệnh',[]
    labels=adaptive_model.wide_profiles(score,x,side)
    return (score,strategy,reason,labels) if labels else (None,None,'Thiếu đồng thuận hai cửa sổ quan sát',[])


def recovery_confirmed(x,score,q,trade):
    # New confirmation, not an unconditional retry of the same forecast.
    return (score>=85 and x['r1']>=.15 and x['r3']>=.5 and x['r5']>=.6 and x['r15']>0
            and x['r60']>=0 and x['buy_share']>=.60 and x['cvd_ratio']>=.20
            and price_in(q)>=trade['exit']*1.0035)

def profit_recovery_confirmed(x,score,q,trade,side):
    if (not (trade.get('exit_policy') or {}).get('profit_guard_v15')
            or trade.get('exit_code') not in ('protect','flow_exit')
            or not (n(trade.get('net_usdt')) or 0)>0
            or trade.get('reentry_of') or direction(trade)!=side or score<85):return False
    previous=pos(trade.get('exit'))
    values=[n(x.get(k)) for k in ('r1','r3','r5','r15','r60','buy_share','cvd_ratio')]
    if previous is None or any(v is None for v in values):return False
    r1,r3,r5,r15,r60,share,cvd=values
    if side=='SHORT':
        return (r1<=-.15 and r3<=-.5 and r5<=-.6 and r15<0 and r60<=0
                and share<=.40 and cvd<=-.20 and price_in(q,side)<=previous*.9965)
    return (r1>=.15 and r3>=.5 and r5>=.6 and r15>0 and r60>=0
            and share>=.60 and cvd>=.20 and price_in(q,side)>=previous*1.0035)


def cooldown_check(db,coin,x,score,q,now,side='LONG',*,v15=False):
    recent=db.execute('SELECT payload FROM forecasts WHERE coin=? AND ts>=? ORDER BY ts DESC LIMIT 1',(coin,now-HORIZON)).fetchone()
    row=db.execute("SELECT payload FROM trades WHERE ts>=? AND json_extract(payload,'$.coin')=? ORDER BY ts DESC LIMIT 1",(now-HORIZON,coin)).fetchone()
    t=json.loads(row[0]) if row else None;last=json.loads(recent[0]) if recent else None
    if (v15 and t and (t.get('exit_policy') or {}).get('profit_guard_v15')
            and t.get('exit_code') in ('protect','flow_exit') and (n(t.get('net_usdt')) or 0)>0):
        # Even if the original forecast is older than HORIZON, use the recent
        # closing timestamp. Never reopen immediately or retry a retry.
        if now-t['closed_at']>=V15_REENTRY_WAIT and not (last and last['signal_ts']>t['closed_at']) and profit_recovery_confirmed(x,score,q,t,side):
            return True,t['id']
        return False,None
    if not t or not str(t.get('exit_reason','')).startswith('Cắt lỗ'):return not recent,None
    if side=='SHORT' or direction(t)!='LONG':return not recent,None
    if (t.get('reentry_of') or (last and last['signal_ts']>t['closed_at']) or now-t['closed_at']<REENTRY_WAIT):return False,None
    if recovery_confirmed(x,score,q,t):return True,t['id']
    return False,None

def update_post_exit(db,quotes,now):
    for (raw,) in db.execute('SELECT payload FROM trades WHERE ts>=? ORDER BY ts DESC',(now-POST_MINUTES[-1]*60-POST_TOLERANCE,)).fetchall():
        t=json.loads(raw);post=t.get('post_exit')
        if not post:continue  # legacy trades cannot be reconstructed from future quotes
        q=quote(quotes.get(t['coin']),now)
        if not q or q['ts']<=post['last_ts'] or q['ts']>t['closed_at']+POST_MINUTES[-1]*60+POST_TOLERANCE:continue
        elapsed=q['ts']-t['closed_at'];px=price_out(q,direction(t));value=ret(px,t['exit'])
        if elapsed<=0 or value is None:continue
        post['max_gap']=max(post['max_gap'],q['ts']-post['last_ts']);post['last_ts']=q['ts']
        post['samples']+=1;post['high_pct']=max(post['high_pct'],value);post['low_pct']=min(post['low_pct'],value)
        for mins in POST_MINUTES:
            key=str(mins)
            if key not in post['points'] and mins*60<=elapsed<=mins*60+POST_TOLERANCE:
                post['points'][key]={'ts':q['ts'],'exit_pct':value,'entry_pct':ret(px,t['entry'])}
        db.execute('UPDATE trades SET payload=? WHERE id=?',(dumps(t),t['id']))

def open_pos(a,f,q,now):
    if not f.get('mode') or not can_open(a,f['coin'],now):return False
    if f.get('strategy_version',1)>=8 and (q['spread']>f.get('spread_limit_pct',0) or q['spread']<0):return False
    side=direction(f);made=size_position(a,q,f['mode'],(f.get('exit_policy') or {}).get('stop',STOP),side)
    if not made:return False
    qty,value,fee,contracts=made;a['cash']-=value+fee;a['fees']+=fee
    a['positions'][f['coin']]={'id':f['id'],'coin':f['coin'],'opened':now,'entry':price_in(q,side),'side':side,'qty':qty,'notional':value,'fee_in':fee,'contracts':contracts,'funding_usdt':0.,'fund_rate':debit_rate(q,side),'last_ts':q['ts'],'mark':price_out(q,side),'mark_ts':q['ts'],'peak_net':-1.,'mode':f['mode'],'score':f['score'],'reason':f['reason'],'strategy':f.get('strategy','legacy'),'strategy_version':f.get('strategy_version',1),'gap':0,'exit_policy':f.get('exit_policy'),'reentry_of':f.get('reentry_of'),'entry_spread_pct':q['spread'],'spread_limit_pct':f.get('spread_limit_pct'),'worst_net':0.}
    p=a['positions'][f['coin']]
    if f.get('collector_engine') is not None:p['collector_engine']=f['collector_engine']
    if f.get('adaptive_profile'):
        p.update({k:f[k] for k in ('adaptive_revision','adaptive_group','adaptive_profile','adaptive_activated_at')})
    p['worst_net']=net_return(p,q);p['peak_net']=p['worst_net']
    a['last_reason']='Mở vị thế giả lập '+f['coin'];return True


def close_pos(db,a,coin,p,q,now,reason,exit_code=None):
    px=price_out(q,direction(p));gross=p['qty']*px;fee=gross*FEE
    returned=position_value(p,px)
    # Fully collateralized paper positions cannot create a negative cash balance.
    net=returned-p['notional']-p['fee_in'];a['cash']+=returned;a['fees']+=fee;a['funding']+=p['funding_usdt'];a['realized']+=net;a['closed']+=1;a['wins']+=int(net>0)
    record={**p,'closed_at':now,'exit':px,'exit_spread_pct':q['spread'],'fee_out':fee,'net_usdt':net,'net_pct':net/(p['notional']+p['fee_in'])*100,'exit_reason':reason,'exit_code':exit_code,'post_exit':{'last_ts':now,'samples':0,'max_gap':0,'high_pct':0.,'low_pct':0.,'points':{}}}
    db.execute('INSERT OR REPLACE INTO trades VALUES (?,?,?)',(record['id'],now,dumps(record)))
    del a['positions'][coin];a['last_reason']=f'Đóng giả lập {coin}: {reason}'


def loss_pause(db,now):
    rows=[(ts,json.loads(raw)) for ts,raw in db.execute('SELECT ts,payload FROM trades ORDER BY ts DESC,rowid DESC LIMIT ?', (LOSS_STREAK,))]
    if len(rows)==LOSS_STREAK and all(n(t.get('net_usdt')) is not None and t['net_usdt']<0 for _,t in rows):
        return max(0,rows[0][0]+LOSS_PAUSE-now)
    return 0

def step(quotes,candidates,now=None,*,path=None,feed=None,allow_new=True,watch=None,adaptive=True,research_limit=MAX_PENDING):
    now=int(time.time() if now is None else now)
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE');a=load_account(db)
        if now<=a['last_step']:return a
        if not a.get('account_id'):a['account_id']=uuid.uuid4().hex
        a['last_step']=now;a['heartbeat']=now;a['feed']=dict(feed or {});mark(a,quotes,now)
        engine=a['feed'].get('engine_revision')
        v15=engine==17
        wide=bool(adaptive and v15 and a['feed'].get('sampling_revision')==adaptive_model.WIDE_REVISION)
        v14=engine in (16,17)
        version='V15' if v15 else 'V14' if v14 else 'V13'
        v13_only=a.get('campaign')=='v13-independent-1'
        if v13_only:
            adaptive=True
            allow_new=allow_new and engine in (15,16,17) and (v14 or not (a.get('adaptive') or {}).get('v14')) and (v15 or not (a.get('adaptive') or {}).get('v15'))
        closed_before=a['closed']
        # Manage existing positions first. Stops fill at the actual next observed quote, not stop price.
        for coin,p in list(a['positions'].items()):
            q=quote(quotes.get(coin),now)
            if not q:
                if (p.get('exit_policy') or {}).get('trend_follow'):
                    p['hold_state']={'state':'missing','reason':'Thiếu bid/ask mới; chờ giá để quản lý vị thế'}
                    p.pop('weak_since',None);p.pop('weak_last',None);p.pop('weak_count',None)
                    p.setdefault('missing_since',now)
                continue
            if q['ts']<=p['last_ts']:continue
            p['gap']=max(p['gap'],q['ts']-p['last_ts']);charge_funding(p,q);p['last_ts']=q['ts'];value=net_return(p,q);p['peak_net']=max(value,p['peak_net']);reason=None
            if p.get('worst_net') is not None:p['worst_net']=min(value,p['worst_net'])
            code,reason=exit_decision(p,value,now-p['opened'],candidates.get(coin),a['halt'] or a['daily_lock'],now=now)
            if reason:close_pos(db,a,coin,p,q,now,reason,code)
        update_post_exit(db,quotes,now)
        mark(a,quotes,now)
        a['loss_pause_seconds']=loss_pause(db,now)
        if adaptive:
            frozen=(Path(path or DB).parent/'adaptive-freeze.flag').exists()
            a['adaptive']=adaptive_model.review(db,a.get('adaptive'),now,frozen,force=a['closed']!=closed_before,auto=a['feed'].get('engine_revision') in (13,14,15,16,17),v13=a['feed'].get('engine_revision') in (15,16,17),v13_only=v13_only,v14=v14,v15=v15,wide=wide)
        pending=[json.loads(x[0]) for x in db.execute("SELECT payload FROM forecasts WHERE status IN ('queued','open') ORDER BY ts")]
        for f in pending:
            q=quote(quotes.get(f['coin']),now)
            if f['status']=='queued':
                if (f.get('wide_entry') and not wide) or f.get('strategy_version')!=STRATEGY_VERSION or (v13_only and f.get('collector_engine')!=(17 if v15 else 16 if v14 else 15)):
                    f['status']='missed_entry';f['completed_at']=now;f['entry_decision']='Phiên bản tín hiệu cũ; không mở lệnh mới';f['entry_miss_code']='old_version'
                elif now-f['signal_ts']>QUOTE_MAX_AGE:
                    f['status']='missed_entry';f['completed_at']=now;f['entry_decision']='Không có báo giá tiếp theo trong 20 giây';f['entry_miss_code']='quote_timeout'
                elif q and q['ts']>f['signal_quote_ts']:
                    fresh_x=dict(candidates.get(f['coin'],{}),spread=q['spread'])
                    if f['strategy']=='postpump' or f.get('wide_entry'):fresh_x.update(ask=q['ask'],bid=q['bid'])
                    fresh_limit=spread_limit(fresh_x,direction(f),(f.get('exit_policy') or {}).get('stop'))
                    entry_limit=min(f.get('spread_limit_pct',SPREAD_BASE_PCT),fresh_limit if fresh_limit is not None else 0.)
                    price_move=abs(ret(price_in(q,direction(f)),f['signal_price']) or 0)
                    if q['spread']>entry_limit or price_move>.45:
                        # Preserve the exact original decision; only classify.
                        code='missing_features' if fresh_limit is None else 'spread_and_price' if q['spread']>entry_limit and price_move>.45 else 'spread' if q['spread']>entry_limit else 'price_move'
                        f.update(status='missed_entry',completed_at=now,entry_miss_code=code,
                                 entry_decision={'missing_features':'Thiếu dữ liệu ATR/candidate ở báo giá mới','spread_and_price':'Spread và giá lệch vượt giới hạn','spread':'Spread vượt giới hạn ở báo giá mới','price_move':'Giá lệch vượt giới hạn ở báo giá mới'}[code],
                                 miss_spread_pct=q['spread'],miss_price_move_pct=price_move)
                    else:
                        fresh_state,_,_=entry_flow_trend(fresh_x,now,direction(f),f['strategy'])
                        fresh_score,fresh_strategy,_=evaluate_candidate(fresh_x)
                        ws,wstrategy,_,wlabels=wide_candidate(fresh_x,now) if wide and f.get('wide_entry') and f.get('sampling_revision')==adaptive_model.WIDE_REVISION else (None,None,None,[])
                        is_wide=bool(f.get('wide_entry'))
                        if is_wide:
                            fresh_score,fresh_strategy=ws,wstrategy
                        if ((not wlabels if is_wide else fresh_state!='strong' or fresh_score is None or fresh_score<70)
                                or fresh_strategy!=f['strategy']):
                            missing=not complete_numeric(fresh_x) or not all(fresh_x.get(k) for k in ('candle_fresh','flow_fresh','quote_fresh'))
                            f.update(status='missed_entry',completed_at=now,
                                     entry_decision='Thiếu dữ liệu xác nhận ở báo giá mới' if missing else 'Tín hiệu không còn xác nhận ở báo giá mới',
                                     entry_miss_code='missing_features' if missing else 'confirmation')
                            save_forecast(db,f);continue
                        if f.get('reentry_of'):
                            prior=db.execute('SELECT payload FROM trades WHERE id=?',(f['reentry_of'],)).fetchone()
                            trade=json.loads(prior[0]) if prior else None
                            valid_retry=bool(trade and (profit_recovery_confirmed(fresh_x,fresh_score,q,trade,direction(f))
                                if v15 and trade.get('exit_code') in ('protect','flow_exit') else recovery_confirmed(fresh_x,fresh_score,q,trade)))
                            if not valid_retry:
                                f.update(status='missed_entry',completed_at=now,entry_decision='Xác nhận hồi phục không còn đạt ở báo giá mới',entry_miss_code='recovery')
                                save_forecast(db,f);continue
                        px=price_in(q,direction(f));f.update(status='open',entry=px,entry_ts=q['ts'],last_ts=q['ts'],qty=1.,notional=px,fee_in=px*FEE,funding_usdt=0.,fund_rate=debit_rate(q,direction(f)),max_gap=0)
                        if adaptive:
                            key=adaptive_model.group(fresh_strategy,a['feed'].get('market_regime'))
                            eligible=[] if is_wide else (adaptive_model.v14_profiles if v14 and f.get('collector_engine')==engine else adaptive_model.v13_profiles if f.get('collector_engine')==15 and a['feed'].get('engine_revision')==15 else adaptive_model.research_profiles if f.get('collector_engine') in (13,14,15) and a['feed'].get('engine_revision') in (13,14,15) else adaptive_model.profiles)(fresh_score,fresh_x,direction(f))
                            if wstrategy==fresh_strategy:eligible+=wlabels
                            paired=[p for p in eligible if p in f.get('adaptive_signal_profiles',[])] if key==f.get('adaptive_group') else []
                            f['adaptive_profiles']=paired
                            granted=adaptive_model.permit(a['adaptive'],key,paired,now) if paired else None
                            confirmed=bool(granted and f.get('adaptive_signal_profile')==granted['adaptive_profile'] and f.get('adaptive_signal_activated_at')==granted['adaptive_activated_at'] and f.get('adaptive_revision')==adaptive_model.REVISION)
                            f['mode']=adaptive_model.LOW_RISK if confirmed else None
                            if confirmed:f.update(granted)
                        else:
                            fresh_mode=permission(fresh_score,calibration(db,fresh_score,now,fresh_strategy)) if fresh_score is not None else None
                            confirmed=bool(fresh_mode and fresh_strategy==f['strategy'])
                            if fresh_mode=='Tập thử rủi ro thấp':f['mode']=fresh_mode if f.get('mode') else None
                        f['spread_limit_pct']=entry_limit;f['entry_spread_pct']=q['spread']
                        f['paper_opened']=bool(allow_new and not a['loss_pause_seconds'] and confirmed and open_pos(a,f,q,now))
                        f['entry_decision']=('Đã mở giả lập' if f['paper_opened'] else 'Dữ liệu thị trường không ổn định' if not allow_new else 'Tạm nghỉ sau 3 lệnh lỗ liên tiếp' if a['loss_pause_seconds'] else (version+': chỉ kiểm chứng, chưa đạt cổng thích nghi' if v13_only else 'V10: chỉ kiểm chứng, chưa đạt cổng thích nghi') if adaptive and not confirmed else 'Tín hiệu không còn xác nhận ở báo giá mới' if not confirmed else 'Điểm/kiểm chứng chưa cho phép' if not f.get('mode') else 'Giới hạn vị thế/vốn/khối lượng tối thiểu')
                        if v15 and f.get('collector_engine')==17 and not is_wide and not flow_study.start(db,f,q):f['flow_study_skipped']='capacity'
                        mark(a,quotes,now)
                save_forecast(db,f);continue
            if not q or q['ts']<=f['last_ts']:
                if now-f['last_ts']>GAP_LIMIT:
                    f.update(status='missing_gap',completed_at=now);save_forecast(db,f)
                    if v15:flow_study.finish(db,f)
                continue
            gap=q['ts']-f['last_ts'];f['max_gap']=max(f['max_gap'],gap)
            if gap>GAP_LIMIT:
                f.update(status='missing_gap',completed_at=now);save_forecast(db,f)
                if v15:flow_study.finish(db,f)
                continue
            charge_funding(f,q);f['last_ts']=q['ts'];v=net_return(f,q);f['peak_net']=max(f.get('peak_net',-1),v)
            status,_=exit_decision(f,v,q['ts']-f['entry_ts'],candidates.get(f['coin']),forecast=True,now=now)
            if status:
                f.update(status=status,completed_at=now,return_pct=v*100)
                if v15:flow_study.finish(db,f,q)
            save_forecast(db,f)
        if v15:flow_study.advance(db,quotes,candidates,now)
        mark(a,quotes,now)
        # Record auditable decisions for monitored coins, with bounded history.
        pending_count=db.execute("SELECT COUNT(*) FROM forecasts WHERE status IN ('queued','open')").fetchone()[0]
        limit=max(MAX_PENDING,min(MAX_RESEARCH_PENDING,int(research_limit))) if adaptive else MAX_PENDING
        available=max(0,limit-pending_count);ranked=[]
        wide_pending=sum(bool(f.get('wide_entry')) for f in pending if f['status'] in ('queued','open'))
        wide_available=max(0,min(8,limit//2)-wide_pending)
        decisions={x['coin']:dict(x) for x in (watch or []) if isinstance(x.get('coin'),str)}
        for coin,x in candidates.items():
            q=quote(quotes.get(coin),now)
            x=dict(x,spread=q['spread']) if q else x
            if q and postpump_watch(x):x=dict(x,ask=q['ask'])
            score,strategy,why=evaluate_candidate(x) if q else (None,None,'Thiếu báo giá bid/ask mới')
            d=decisions.setdefault(coin,{'coin':coin});d.update(pump_rise_pct=x.get('pump_rise_pct'),pump_drawdown_pct=x.get('pump_drawdown_pct'),spread=x.get('spread'),spread_limit_pct=spread_limit(x,strategy_side(strategy) if strategy else ('SHORT' if (n(x.get('buy_share')) or 0)<.5 else 'LONG')),score=score,strategy=strategy,side=strategy_side(strategy) if strategy else None,reason=why,status='PANIC SELL — KHÔNG VÀO' if why.startswith('PANIC SELL') else 'Không đạt' if score is None or score<70 else 'Có tín hiệu')
            if postpump_watch(x) and (n(x.get('r3')) or 0)<0 and (n(x.get('r5')) or 0)<0:d['alert']='SAU PUMP — CHỜ SHORT'
            if score is not None and score>=70 and q and q['spread']<=spread_limit(x,strategy_side(strategy)):
                strict_ok=not wide or (entry_flow_trend(x,now,strategy_side(strategy),strategy)[0]=='strong'
                    and adaptive_model.v14_profiles(score,x,strategy_side(strategy)))
                if strict_ok:ranked.append((score,coin,why,q,x,strategy,False));continue
            if wide and q:
                ws,wstrategy,wreason,wlabels=wide_candidate(x,now)
                if wlabels:
                    ranked.append((ws,coin,wreason,q,x,wstrategy,True))
                    d.update(wide_entry=True,research_score=ws,research_strategy=wstrategy)
        ranked.sort(key=lambda r:(r[6],-r[0],r[1]))
        # Prioritize post-pump among SHORT slots, while keeping the positions
        # of LONG candidates in the original score-ordered queue.
        shorts=iter(sorted((r for r in ranked if strategy_side(r[5])=='SHORT'),key=lambda r:(r[6],r[5]!='postpump',-r[0],r[1])))
        ranked=[next(shorts) if strategy_side(r[5])=='SHORT' else r for r in ranked]
        a['candidates']=[]
        for score,coin,why,q,x,strategy,is_wide in ranked:
            cal=calibration(db,score,now,strategy);mode=permission(score,cal)
            if adaptive:
                key=adaptive_model.group(strategy,a['feed'].get('market_regime'))
                eligible=[] if is_wide else (adaptive_model.v14_profiles if v14 else adaptive_model.v13_profiles if a['feed'].get('engine_revision')==15 else adaptive_model.research_profiles if a['feed'].get('engine_revision') in (13,14) else adaptive_model.profiles)(score,x,strategy_side(strategy))
                if is_wide:
                    _,wstrategy,_,wlabels=wide_candidate(x,now)
                    if wstrategy==strategy:eligible+=wlabels
                # Baseline is evidence only, never an executable profile.
                granted=adaptive_model.permit(a['adaptive'],key,eligible,now)
                mode=adaptive_model.LOW_RISK if granted else None
            if not is_wide and len(a['candidates'])<12:a['candidates'].append({'coin':coin,'score':score,'strategy':strategy,'side':strategy_side(strategy),'reason':why,'features':{k:n(v) for k,v in x.items() if isinstance(v,(float,int)) and not isinstance(v,bool)},'calibration':cal})
            d=decisions[coin];side=strategy_side(strategy);ready,reentry_of=cooldown_check(db,coin,x,score,q,now,side,v15=v15);state,state_reason,_=entry_flow_trend(x,now,side,strategy)
            if coin in a['positions']:d.update(status='Đang giữ vị thế')
            elif not allow_new:d.update(status='Khóa dữ liệu')
            elif not is_wide and state!='strong':d.update(status='Chờ dòng bán xác nhận' if side=='SHORT' else 'Chờ dòng mua xác nhận',reason=state_reason)
            elif adaptive and (not key or not eligible):d.update(status=('Chưa đạt hồ sơ '+version) if v13_only else 'Chưa đạt hồ sơ V10',reason='Thiếu phân loại thị trường hoặc chưa đạt bộ lọc '+('70+' if v14 else '85+'))
            elif is_wide and db.execute("SELECT 1 FROM forecasts WHERE coin=? AND ts>=? AND status!='missed_entry' AND json_extract(payload,'$.sampling_revision')=? LIMIT 1",(coin,now//3600*3600,adaptive_model.WIDE_REVISION)).fetchone():d.update(status='Mở rộng: coin đã có mẫu trong giờ')
            elif is_wide and (reentry_of or wide_available<=0):d.update(status='Mở rộng: chờ suất kiểm chứng hoặc hồi phục')
            elif not ready:d.update(status='Đang kiểm chứng / chờ xác nhận hồi phục')
            elif db.execute("SELECT 1 FROM forecasts WHERE coin=? AND status IN ('open','queued') LIMIT 1",(coin,)).fetchone():d.update(status='Đang kiểm chứng')
            elif available<=0:d.update(status='Đủ số tín hiệu đang kiểm chứng')
            else:
                f={'id':f'{coin}:{now}','model':MODEL,'strategy':strategy,'side':side,'strategy_version':STRATEGY_VERSION,'signal_ts':now,'coin':coin,'signal_quote_ts':q['ts'],'signal_price':price_in(q,side),'score':score,'reason':why,'calibration':cal,'mode':mode,'status':'queued','paper_opened':False,'entry_decision':'Chờ báo giá mới','exit_policy':exit_policy(x,strategy,v15=v15),'spread_limit_pct':spread_limit(x,side),'reentry_of':reentry_of}
                if wide:
                    f.update(sampling_revision=adaptive_model.WIDE_REVISION,wide_entry=is_wide)
                if a['feed'].get('engine_revision') in (11,12,13,14,15,16,17):
                    f['collector_engine']=a['feed']['engine_revision']
                if adaptive:
                    group_state=a['adaptive']['groups'].setdefault(key,adaptive_model.init_group(a['adaptive']['started_at']))
                    if a['feed'].get('engine_revision') in (15,16,17):group_state.setdefault('v13_shadow',adaptive_model.shadow_reset(now,'Thu mẫu mới '+version))
                    f.update(adaptive_revision=adaptive_model.REVISION,adaptive_group=key,adaptive_signal_profiles=eligible,
                             adaptive_signal_profile=granted['adaptive_profile'] if granted else None,
                             adaptive_signal_activated_at=granted['adaptive_activated_at'] if granted else None)
                save_forecast(db,f);available-=1
                if is_wide:wide_available-=1
                d.update(status=('Chờ giá để thử lại sau hồi phục' if reentry_of else 'Chờ giá để thử lệnh') if mode and not a['loss_pause_seconds'] and can_open(a,coin,now) else 'Chỉ kiểm chứng',reason=why+(((' | '+version)+': chưa đạt kiểm chứng tương lai' if v13_only else ' | V10: chưa đạt kiểm chứng tương lai') if adaptive and not mode else ' | Chưa đủ điểm/kiểm chứng' if not mode else ' | Tạm nghỉ sau 3 lệnh lỗ liên tiếp' if a['loss_pause_seconds'] else ' | Tài khoản đang giới hạn mở lệnh' if not can_open(a,coin,now) else ''))
        if wide:
            for d in decisions.values():
                if d.get('wide_entry') and d.get('status')=='Chỉ kiểm chứng':
                    d.update(status='Kiểm chứng mở rộng',reason='Mẫu V15.2 riêng · '+d.get('reason',''))
        for coin,p in a['positions'].items():
            if p.get('hold_state'):
                d=decisions.setdefault(coin,{'coin':coin})
                d.update(status='Đang giữ vị thế',reason=p['hold_state']['reason'])
        a['strategy_version']=STRATEGY_VERSION
        a['decisions']=list(decisions.values())[:48]
        if a['feed'].get('engine_revision') in (11,12,13,14,15,16,17):
            a['feed'].update(pending_limit=limit,pending_active=pending_count+max(0,limit-pending_count)-available,
                             decision_counts=dict(Counter(d.get('status','Chờ') for d in decisions.values())))
        # Save one bounded decision snapshot each five minutes, local only.
        if now-a.get('last_decision_log',0)>=300:
            db.executemany('INSERT OR REPLACE INTO decision_log VALUES (?,?,?)',[(now,d['coin'],dumps(d)) for d in a['decisions']])
            db.execute('DELETE FROM decision_log WHERE ts<?',(now-7*86400,))
            db.execute('DELETE FROM decision_log WHERE rowid NOT IN (SELECT rowid FROM decision_log ORDER BY ts DESC,rowid DESC LIMIT 10000)')
            a['last_decision_log']=now
        if now-a['last_equity']>=60:
            db.execute('INSERT OR REPLACE INTO equity VALUES (?,?,?,?)',(now,a['equity'],a['cash'],int(a['equity_complete'])));a['last_equity']=now
        if a['halt']:a['last_reason']=a['halt_reason']
        elif a['daily_lock']:a['last_reason']='Tạm ngừng vào lệnh cho đến ngày UTC tiếp theo'
        elif a['loss_pause_seconds']:a['last_reason']='Tạm nghỉ mở lệnh sau 3 lệnh lỗ liên tiếp; vẫn kiểm chứng và quản lý vị thế'
        elif not allow_new:a['last_reason']='Thiếu dữ liệu mới: khóa mở lệnh, chỉ quản lý vị thế có giá quan sát'
        elif adaptive and not a['positions'] and not any(g['stage']=='active' for g in a['adaptive']['groups'].values()):a['last_reason']=(version if v13_only else 'V10')+': giữ tiền mặt, chạy dự báo kiểm chứng độc lập; chưa có nhóm đạt chuẩn'
        elif not ranked and not a['positions']:a['last_reason']='Giữ tiền mặt: chưa có tín hiệu đồng thuận đủ điều kiện'
        save_account(db,a);return a


def closed_trade_report(trades):
    """Summary of closed paper trades; old entries have unknown spread/MAE."""
    by={}
    for t in trades:
        version=t.get('strategy_version',1);side=direction(t);strategy=t.get('strategy') or 'legacy'
        reason=t.get('exit_reason') or 'Không rõ'
        # Collapse dynamic decorated exit reasons rather than creating endless categories.
        key=(version,side,strategy,reason.split(' (')[0])
        row=by.setdefault(key,{'strategy_version':version,'side':side,'strategy':strategy,'reason':key[3],'closed':0,'wins':0,'net_usdt':0.,'gross_wins':0.,'gross_losses':0.,'fees':0.,'funding':0.,'peak_sum_pct':0.,'peak_samples':0,'giveback_sum_pct':0.})
        pnl=n(t.get('net_usdt'))
        if pnl is None:continue
        row['closed']+=1;row['wins']+=int(pnl>0);row['net_usdt']+=pnl
        row['gross_wins']+=max(0.,pnl);row['gross_losses']+=max(0.,-pnl)
        row['fees']+=(n(t.get('fee_in')) or 0)+(n(t.get('fee_out')) or 0);row['funding']+=n(t.get('funding_usdt')) or 0
        peak=n(t.get('peak_net'));net=n(t.get('net_pct'))
        if peak is not None and peak>-1 and net is not None:
            row['peak_sum_pct']+=peak*100;row['giveback_sum_pct']+=max(0.,peak*100-net);row['peak_samples']+=1
    return sorted(by.values(),key=lambda row:(row['strategy_version'],row['side'],row['strategy'],row['reason']),reverse=True)

# Stable categories; previously stored combined causes are never guessed.
MISS_LABELS={'old_version':'Phiên bản cũ','quote_timeout':'Hết 20s chờ giá',
             'missing_features':'Thiếu đặc trưng khi khớp','spread_and_price':'Spread và trượt giá',
             'spread':'Spread','price_move':'Giá lệch','confirmation':'Mất xác nhận',
             'recovery':'Mất xác nhận hồi phục','legacy_combined':'Spread/giá (bản cũ)',
             'unknown':'Không phân loại (bản cũ)'}

def miss_counts(rows):
    counts=Counter()
    old={'Phiên bản tín hiệu cũ; không mở lệnh mới':'old_version',
         'Không có báo giá tiếp theo trong 20 giây':'quote_timeout',
         'Spread/giá lệch vượt giới hạn vào lệnh':'legacy_combined',
         'Tín hiệu không còn xác nhận ở báo giá mới':'confirmation',
         'Xác nhận hồi phục không còn đạt ở báo giá mới':'recovery'}
    for f in rows:
        if f.get('status')!='missed_entry':continue
        code=f.get('entry_miss_code') or old.get(f.get('entry_decision'),'unknown')
        counts[code if code in MISS_LABELS else 'unknown']+=1
    return dict(counts)

def research_counts(rows):
    status=Counter(f.get('status') for f in rows)
    measured=[f for f in rows if f.get('status') in adaptive_model.COMPLETED and n(f.get('return_pct')) is not None]
    values=[n(f['return_pct']) for f in measured]
    positive=sum(v>0 for v in values)
    negative=sum(v<0 for v in values)
    gross_positive=sum(max(0.,v) for v in values);gross_negative=sum(max(0.,-v) for v in values)
    return {'signals':len(rows),'completed':sum(status[st] for st in adaptive_model.COMPLETED),
            'missed':status['missed_entry'],'missing':status['missing_gap'],
            'pending':status['queued']+status['open'],'measured':len(measured),
            'positive':positive,'negative':negative,'flat':len(measured)-positive-negative,
            'paired':sum(bool(f.get('adaptive_profiles')) for f in measured),
            'mean_net_pct':sum(values)/len(values) if values else None,
            'pf':gross_positive/gross_negative if gross_negative else None}

def protection_recovery_report(trades):
    """Descriptive checkpoints after profitable protective exits; no hypothetical PnL."""
    rows=[]
    selected=[t for t in trades if str(t.get('exit_reason','')).startswith('Bảo vệ lợi nhuận') and (n(t.get('net_usdt')) or 0)>0]
    for version in ('V14/cũ','V15'):
        group=[t for t in selected if bool((t.get('exit_policy') or {}).get('profit_guard_v15'))==(version=='V15')]
        if not group:continue
        for m in POST_MINUTES:
            values=[]
            for t in group:
                v=n(((t.get('post_exit') or {}).get('points') or {}).get(str(m),{}).get('exit_pct'))
                if v is not None:values.append(v if direction(t)=='LONG' else -v)
            rows.append({'Phiên bản':version,'Mốc':str(m)+' phút','Có dữ liệu':len(values),
                         'Tổng lệnh':len(group),'Đi tiếp ≥0,35%':sum(v>=.35 for v in values)})
    return rows


def read_snapshot(path=None,now=None):
    """A missing DB is not an active $100 account. Dashboard never initializes one."""
    path=Path(path or DB)
    if not path.exists():return None
    now=int(time.time() if now is None else now)
    with connect(path) as db:
        a=load_account(db)
        if not a.get('heartbeat'):return None
        if a.get('adaptive'):a['adaptive_summary']=adaptive_model.public_view(a.pop('adaptive'))
        trades=[json.loads(x[0]) for x in db.execute('SELECT payload FROM trades ORDER BY ts DESC LIMIT 150')]
        forecasts=[json.loads(x[0]) for x in db.execute('SELECT payload FROM forecasts ORDER BY ts DESC LIMIT 150')]
        metrics=dict(db.execute('SELECT status,COUNT(*) FROM forecasts GROUP BY status').fetchall())
        curve=[{'ts':t,'equity':v,'cash':c,'complete':bool(ok)} for t,v,c,ok in db.execute('SELECT ts,value,cash,complete FROM equity WHERE ts>=? ORDER BY ts',(now-7*86400,))]
        # Versioned strategy counts keep old experiments separate from new ones.
        strategy_stats={}
        for key,version,status,count in db.execute("SELECT COALESCE(json_extract(payload,'$.strategy'),'legacy'),COALESCE(json_extract(payload,'$.strategy_version'),1),status,COUNT(*) FROM forecasts GROUP BY 1,2,3"):
            row=strategy_stats.setdefault((key,version),{'strategy':key,'strategy_version':version});row[status]=count
        for key,version,count in db.execute("SELECT COALESCE(json_extract(payload,'$.strategy'),'legacy'),COALESCE(json_extract(payload,'$.strategy_version'),1),COUNT(*) FROM forecasts WHERE status IN ('target','stop','timeout','trail','flow_exit','protect','data_exit') AND json_extract(payload,'$.return_pct')>=? GROUP BY 1,2",(TARGET*100-1e-9,)):
            if (key,version) in strategy_stats:strategy_stats[(key,version)]['target_net']=count
        # Actual realized forecast outcomes, not target hit rates; missing is separate.
        for strategy,version,count,wins,losses,mean,positive,negative in db.execute("""
            SELECT COALESCE(json_extract(payload,'$.strategy'),'legacy'),
                   COALESCE(json_extract(payload,'$.strategy_version'),1), COUNT(*),
                   SUM(CASE WHEN json_extract(payload,'$.return_pct')>0 THEN 1 ELSE 0 END),
                   SUM(CASE WHEN json_extract(payload,'$.return_pct')<0 THEN 1 ELSE 0 END),
                   AVG(json_extract(payload,'$.return_pct')),
                   SUM(MAX(0,json_extract(payload,'$.return_pct'))),
                   SUM(MAX(0,-json_extract(payload,'$.return_pct')))
            FROM forecasts WHERE status IN ('target','stop','timeout','trail','flow_exit','protect','data_exit')
                AND json_type(payload,'$.return_pct') IN ('integer','real') GROUP BY 1,2
        """):
            row=strategy_stats[(strategy,version)]
            row.update(measured=count,positive=wins,negative=losses,flat=count-wins-losses,
                       mean_net_pct=mean,pf=positive/negative if negative else None)
        for strategy,version,status,count in db.execute("""
            SELECT COALESCE(json_extract(payload,'$.strategy'),'legacy'),
                   COALESCE(json_extract(payload,'$.strategy_version'),1),status,COUNT(*)
            FROM forecasts WHERE status IN ('target','stop','timeout','trail','flow_exit','protect','data_exit')
              AND json_type(payload,'$.return_pct') IN ('integer','real')
              AND json_extract(payload,'$.return_pct')<0 GROUP BY 1,2,3
        """):
            strategy_stats[(strategy,version)].setdefault('loss_by_exit',{})[status]=count
        if a.get('feed',{}).get('engine_revision') in (11,12,13,14,15,16,17):
            recent=[json.loads(raw) for raw, in db.execute("""SELECT payload FROM forecasts
                WHERE ts>=? AND ts<=? AND json_extract(payload,'$.strategy_version')=?""",
                (now-86400,now,STRATEGY_VERSION))]
            a['feed']['research_24h']=research_counts(recent)
            if a['feed']['engine_revision'] in (12,13,14,15,16,17):
                own=[f for f in recent if f.get('collector_engine')==a['feed']['engine_revision']]
                a['feed']['engine_24h']=research_counts(own)
                if a['feed']['engine_revision'] in (16,17):
                    # Rolling result windows, not holding periods.
                    final=[json.loads(raw) for raw, in db.execute("SELECT payload FROM forecasts WHERE ts>=? AND json_extract(payload,'$.collector_engine')=? AND json_extract(payload,'$.completed_at')>=?",(now-26*3600,a['feed']['engine_revision'],now-86400))]
                    a['feed']['v15_windows' if a['feed']['engine_revision']==17 else 'v14_windows']={str(h):research_counts([f for f in final if now-h*3600<=f['completed_at']<=now]) for h in (1,4,24)}
                a['feed']['entry_miss_24h']=miss_counts(recent)
                a['feed']['engine_miss_24h']=miss_counts(own)
                a['feed']['engine_strategy_24h']={k:research_counts([f for f in own if f.get('strategy')==k])
                    for k in sorted({f['strategy'] for f in own if f.get('strategy') in adaptive_model.STRATEGIES})}
        if a.get('feed',{}).get('engine_revision')==17:
            a['feed']['flow_study']=flow_study.report(db,now)
            a['feed']['flow_study']['skipped_capacity']=sum(f.get('flow_study_skipped')=='capacity' for f in own)
            a['feed']['filter_report']=flow_study.filter_report(db,now)
            expanded=[f for f in own if f.get('wide_entry')]
            if expanded or a['feed'].get('sampling_revision')==adaptive_model.WIDE_REVISION:
                a['feed']['wide_24h']=research_counts(expanded)
        side_stats={}
        for side,count,wins,pnl in db.execute("SELECT COALESCE(json_extract(payload,'$.side'),'LONG'),COUNT(*),SUM(CASE WHEN json_extract(payload,'$.net_usdt')>0 THEN 1 ELSE 0 END),SUM(json_extract(payload,'$.net_usdt')) FROM trades GROUP BY 1"):
            side_stats[side]={'closed':count,'wins':wins,'net_usdt':pnl}
        trade_report=closed_trade_report(json.loads(raw) for (raw,) in db.execute('SELECT payload FROM trades'))
        audit=[{'ts':t,**json.loads(raw)} for t,raw in db.execute('SELECT ts,payload FROM decision_log ORDER BY ts DESC,rowid DESC LIMIT 150')]
        return {'model':MODEL,'ts':a['heartbeat'],'account':a,'trades':trades,'forecasts':forecasts,'forecast_counts':metrics,'curve':curve,'decision_log':audit,'strategy_stats':list(strategy_stats.values()),'side_stats':side_stats,'trade_report':trade_report}


def pending_coins(path=None):
    path=Path(path or DB)
    if not path.exists():return []
    with connect(path) as db:
        a=load_account(db);active=list(a['positions'])+[x[0] for x in db.execute("SELECT coin FROM forecasts WHERE status IN ('open','queued') ORDER BY ts")]
        # Preserve the same two-slot cap. V15 profitable protective exits also
        # need fresh quotes/flow for a possible one-time recovery.
        stopped=[json.loads(raw)['coin'] for (raw,) in db.execute("""SELECT payload FROM trades WHERE ts>=?
            AND (json_extract(payload,'$.exit_reason') LIKE 'Cắt lỗ%' OR
                 (json_extract(payload,'$.collector_engine')=17 AND json_extract(payload,'$.net_usdt')>0
                  AND json_extract(payload,'$.exit_code') IN ('protect','flow_exit')
                  AND json_extract(payload,'$.reentry_of') IS NULL))
            ORDER BY ts DESC LIMIT 8""",(int(time.time())-HORIZON,))]
        return list(dict.fromkeys(active+list(dict.fromkeys(stopped))[:2]))


def write_snapshot(path=None,target=None,now=None):
    snap=read_snapshot(path,now)
    if snap is None:return None
    target=Path(target or SNAPSHOT)
    target.parent.mkdir(parents=True,exist_ok=True)
    # A Windows reader, indexer or sync client may temporarily deny replacement.
    # Keep the previous complete JSON until an atomic replacement succeeds.
    temp=target.with_name(f'.{target.name}.{uuid.uuid4().hex}.tmp')
    try:
        temp.write_text(dumps(snap),encoding='utf-8')
        for attempt in range(6):
            try:
                temp.replace(target)
                return snap
            except PermissionError:
                if attempt==5:raise
                time.sleep(.1*(attempt+1))
    finally:
        with contextlib.suppress(OSError):
            temp.unlink(missing_ok=True)

