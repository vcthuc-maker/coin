"""Survival-100: paper-only long simulator, forward calibration, durable ledger.
No credentials, exchange orders, leverage, transfers, or implied guaranteed return.
All fills use a subsequent observed bid/ask with modeled extra slippage and fees.
"""
from __future__ import annotations
import contextlib, json, math, os, sqlite3, time, uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parent
DB=Path(os.environ.get('PAPER_DB',str(ROOT/'data'/'paper_survival'/'account.sqlite3')))
SNAPSHOT=Path(os.environ.get('PAPER_SNAPSHOT',str(DB.parent/'latest.json')))
MODEL='survival-v1'  # persistence/export schema; do not reset existing accounts
STRATEGY_VERSION=6  # flow-confirmed trend following; no automatic +2.2% take-profit
MIN_TURNOVER_USDT=100_000
STRATEGY_LABELS={'prepump':'Pre-pump','pump':'Tăng tốc','continuation':'Tiếp diễn','recovery':'Hồi phục'}
START=100.0; FEE=.0005; SLIP=.0008; FUNDING_FLOOR_PER_HOUR=.00005
STOP=.012; TARGET=.022; TRAIL=.009; ARM_TRAIL=.014
HORIZON=1800; MAX_HOLD=2700; GAP_LIMIT=40; QUOTE_MAX_AGE=20
# Base/hard maximum holding seconds. Extension requires current trend and flow.
HOLD_POLICY={'prepump':(3600,7200),'pump':(1500,2700),'continuation':(2700,5400),'recovery':(1800,3600)}
STOP_CAP=.020;
# Research thresholds: allow a minor retracement with confirmed demand; no automatic
# fixed take-profit or 0.9pp trail on V9.4. Preserve independent capital safeguards.
FLOW_CONFIRM=15; FLOW_WINDOW_MAX_AGE=15; FLOW_MISSING_LIMIT=30
BUY_MIN=200.; BUY_DROP=.60; PROFIT_GIVEBACK=.030; PROFIT_FLOOR=.001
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


def price_in(q): return q['ask']*(1+SLIP)
def price_out(q): return q['bid']*(1-SLIP)
def debit_rate(q):
    # Explicit conservative *modeled reserve*, not exact exchange settlement.
    # Use positive observed funding as if every hour; never book unverified credits.
    return max(FUNDING_FLOOR_PER_HOUR,max(0.,q.get('funding') or 0.))

def charge_funding(record,q):
    elapsed=max(0,q['ts']-record['last_ts'])
    record['funding_usdt']+=record['notional']*max(record.get('fund_rate',0),debit_rate(q))*elapsed/3600
    record['fund_rate']=max(record.get('fund_rate',0),debit_rate(q))

def net_return(record,q):
    cash=record['qty']*price_out(q)*(1-FEE)-record['funding_usdt']
    return cash/(record['notional']+record['fee_in'])-1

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

def evaluate_candidate(x):
    """Four independently evaluated setups, one best setup per coin. Rules are
    hypotheses for paper research, not calibrated probabilities."""
    v={k:n(x.get(k)) for k in REQUIRED_FEATURES}
    missing=[k for k in REQUIRED_FEATURES if v[k] is None]
    if missing:return None,None,'Thiếu: '+', '.join(missing)
    if not all(x.get(k) for k in ('candle_fresh','flow_fresh','quote_fresh')):return None,None,'Dữ liệu xác nhận cũ/gián đoạn'
    checks=[(v['turnover']>=MIN_TURNOVER_USDT,'GTGD 24h < 100.000 USDT'),(0<=v['spread']<=.20,'Spread > 0,20% hoặc không hợp lệ'),
            (v['flow_seconds']>=180,'Chưa đủ 180 giây dòng lệnh'),(v['flow_trades']>=20,'Ít hơn 20 giao dịch quan sát'),
            (v['flow_usdt']>=1500,'GTGD dòng lệnh < 1.500 USDT'),(v['btc5']>=-.65,'BTC 5M giảm quá 0,65%'),
            (abs(v['funding'])<=.15,'Funding vượt +/-0,15%'),(v['wick']<.55,'Râu nến trên quá dài'),
            (v['buy_share']>=.54,'Mua chủ động < 54%'),(v['cvd_ratio']>=.08,'CVD ratio < 8%'),
            (v['r1']>=-.35,'1M đang giảm quá 0,35%'),(v['r60']>=-1.,'60M giảm quá 1%'),
            (v['atr_pct']>=0 and v['support_distance']>=-.25,'ATR/hỗ trợ không hợp lệ hoặc đã thủng hỗ trợ'),
            (v['oi5']>=-.5,'OI 5M giảm quá 0,5%'),(v['rvol']>=1.3,'RVOL 5M < 1,3')]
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

def score_candidate(x):
    score,_,reason=evaluate_candidate(x)
    return score,reason

def band(score):return '90+' if score>=90 else '80-89' if score>=80 else '70-79' if score>=70 else '<70'

def calibration(db,score,now,strategy='prepump'):
    outcomes=[]
    for (raw,) in db.execute("SELECT payload FROM forecasts WHERE status IN ('target','stop','timeout','trail','flow_exit','protect','data_exit') AND ts>=? ORDER BY ts DESC LIMIT 1500",(now-30*86400,)):
        f=json.loads(raw)
        if not f.get('reentry_of') and f.get('model')==MODEL and f.get('strategy_version')==STRATEGY_VERSION and f.get('strategy')==strategy and f.get('completed_at',now)<now and band(f['score'])==band(score) and n(f.get('return_pct')) is not None:outcomes.append(f)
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
            p['mark']=price_out(q); p['mark_ts']=q['ts']
        else:complete=False
        # Reserve expected exit fee and accrued model funding. Stale marks are flagged.
        total+=max(0,p['qty']*p['mark']*(1-FEE)-p['funding_usdt'])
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


def size_position(a,q,mode,stop=STOP):
    equity=a['equity'];risk=equity*(EXPLORE_RISK if mode=='Tập thử rủi ro thấp' else RISK)
    used=sum(p['notional'] for p in a['positions'].values())
    budget=min(equity*MAX_TRADE,max(0,equity*MAX_EXPOSURE-used),risk/(stop+2*FEE+2*SLIP+q['spread']/100),max(0.,a['cash']/(1+FEE)))
    unit,step,minimum=q['size'],q['step'],q['minimum']
    if not unit or not step or not minimum:return None
    # Round down to real contract unit, even if this means no $100-account entry.
    contracts=math.floor(budget/(price_in(q)*unit)/step+1e-10)*step
    if contracts+1e-10<minimum:return None
    qty=contracts*unit;notional=qty*price_in(q);fee=notional*FEE
    if notional<MIN_NOTIONAL or notional+fee>a['cash']+1e-9:return None
    return qty,notional,fee,contracts


def exit_policy(x,strategy):
    # Freeze the initial risk at signal time; never widen a live stop.
    atr=max(0.,n(x.get('atr_pct')) or 0.)/100
    support=max(0.,n(x.get('support_distance')) or 0.)/100
    stop=min(STOP_CAP,max(STOP,2.5*atr,support+2*FEE+2*SLIP+.001))
    base,limit=HOLD_POLICY[strategy]
    return {'stop':stop,'base_hold':base,'max_hold':limit,'trend_follow':True}

def trend_intact(x,value):
    if not x or not all(x.get(k) for k in ('candle_fresh','flow_fresh','quote_fresh')):return False
    v={k:n(x.get(k)) for k in ('r1','r5','r15','r60','buy_share','cvd_ratio','spread','btc5')}
    if any(x is None for x in v.values()):return False
    return (value>=-.004 and v['r1']>=-.2 and v['r5']>=0 and v['r15']>=0 and v['r60']>=0
            and v['buy_share']>=.54 and v['cvd_ratio']>=.08 and 0<=v['spread']<=.20 and v['btc5']>=-.65)

def flow_trend(x,now):
    """Assess *observed* order flow; missing data never means zero demand."""
    if not x or not all(x.get(k) for k in ('candle_fresh','flow_fresh','quote_fresh')):
        return 'missing','Thiếu dữ liệu nến/dòng lệnh/bid-ask mới',{}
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

def follow_exit(record,value,elapsed,x,now):
    """V9.4: confirm weakening over distinct windows; hard guards remain separate."""
    policy=record['exit_policy'];peak=record.get('peak_net',-1)
    state,reason,detail=flow_trend(x,now)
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
        if duration>=FLOW_CONFIRM and record.get('weak_count',0)>=3:return 'flow_exit',reason+' (xác nhận ≥15 giây)'
    else:
        record.pop('weak_since',None);record.pop('weak_last',None);record.pop('weak_count',None)
    # Independent profit giveback guard: only armed after previously observed
    # >=2.2% net; no automatic close at 2.2% or fixed 0.9pp trail.
    if peak>=TARGET:
        floor=max(PROFIT_FLOOR,peak-PROFIT_GIVEBACK)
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

def exit_decision(record,value,elapsed,x,locked=False,*,forecast=False,now=None):
    policy=record.get('exit_policy')
    # Existing positions/forecasts keep their original risk limits after upgrade.
    stop=policy['stop'] if policy else STOP
    base=policy['base_hold'] if policy else HORIZON if forecast else MAX_HOLD
    limit=policy['max_hold'] if policy else base
    if value<=-stop:return 'stop','Cắt lỗ theo giá quan sát' if not policy else 'Cắt lỗ theo ATR/hỗ trợ (giới hạn rủi ro)'
    if locked:return 'risk','Khóa rủi ro tài khoản'
    if policy and policy.get('trend_follow'):
        return follow_exit(record,value,elapsed,x,int(time.time() if now is None else now))
    if value>=TARGET:return 'target','Đạt mục tiêu sau chi phí'
    if (policy or not forecast) and record.get('peak_net',-1)>=ARM_TRAIL and value<=record['peak_net']-TRAIL:return 'trail','Trailing stop'
    if elapsed>=limit:return 'timeout','Hết thời gian giữ vị thế'
    if elapsed>=base and not trend_intact(x,value):return 'timeout','Hết thời gian cơ sở; xu hướng/dòng tiền chưa xác nhận tiếp diễn'
    return None,None

def recovery_confirmed(x,score,q,trade):
    # New confirmation, not an unconditional retry of the same forecast.
    return (score>=85 and x['r1']>=.15 and x['r3']>=.5 and x['r5']>=.6 and x['r15']>0
            and x['r60']>=0 and x['buy_share']>=.60 and x['cvd_ratio']>=.20
            and price_in(q)>=trade['exit']*1.0035)

def cooldown_check(db,coin,x,score,q,now):
    recent=db.execute('SELECT payload FROM forecasts WHERE coin=? AND ts>=? ORDER BY ts DESC LIMIT 1',(coin,now-HORIZON)).fetchone()
    row=db.execute("SELECT payload FROM trades WHERE ts>=? AND json_extract(payload,'$.coin')=? ORDER BY ts DESC LIMIT 1",(now-HORIZON,coin)).fetchone()
    t=json.loads(row[0]) if row else None;last=json.loads(recent[0]) if recent else None
    if not t or not str(t.get('exit_reason','')).startswith('Cắt lỗ'):return not recent,None
    if (t.get('reentry_of') or (last and last['signal_ts']>t['closed_at']) or now-t['closed_at']<REENTRY_WAIT):return False,None
    if recovery_confirmed(x,score,q,t):return True,t['id']
    return False,None

def update_post_exit(db,quotes,now):
    for (raw,) in db.execute('SELECT payload FROM trades WHERE ts>=? ORDER BY ts DESC',(now-POST_MINUTES[-1]*60-POST_TOLERANCE,)).fetchall():
        t=json.loads(raw);post=t.get('post_exit')
        if not post:continue  # legacy trades cannot be reconstructed from future quotes
        q=quote(quotes.get(t['coin']),now)
        if not q or q['ts']<=post['last_ts'] or q['ts']>t['closed_at']+POST_MINUTES[-1]*60+POST_TOLERANCE:continue
        elapsed=q['ts']-t['closed_at'];value=ret(price_out(q),t['exit'])
        if elapsed<=0 or value is None:continue
        post['max_gap']=max(post['max_gap'],q['ts']-post['last_ts']);post['last_ts']=q['ts']
        post['samples']+=1;post['high_pct']=max(post['high_pct'],value);post['low_pct']=min(post['low_pct'],value)
        for mins in POST_MINUTES:
            key=str(mins)
            if key not in post['points'] and mins*60<=elapsed<=mins*60+POST_TOLERANCE:
                post['points'][key]={'ts':q['ts'],'exit_pct':value,'entry_pct':ret(price_out(q),t['entry'])}
        db.execute('UPDATE trades SET payload=? WHERE id=?',(dumps(t),t['id']))

def open_pos(a,f,q,now):
    if not f.get('mode') or not can_open(a,f['coin'],now):return False
    made=size_position(a,q,f['mode'],(f.get('exit_policy') or {}).get('stop',STOP))
    if not made:return False
    qty,value,fee,contracts=made;a['cash']-=value+fee;a['fees']+=fee
    a['positions'][f['coin']]={'id':f['id'],'coin':f['coin'],'opened':now,'entry':price_in(q),'qty':qty,'notional':value,'fee_in':fee,'contracts':contracts,'funding_usdt':0.,'fund_rate':debit_rate(q),'last_ts':q['ts'],'mark':price_out(q),'mark_ts':q['ts'],'peak_net':-1.,'mode':f['mode'],'score':f['score'],'reason':f['reason'],'strategy':f.get('strategy','legacy'),'strategy_version':f.get('strategy_version',1),'gap':0,'exit_policy':f.get('exit_policy'),'reentry_of':f.get('reentry_of')}
    a['last_reason']='Mở vị thế giả lập '+f['coin'];return True


def close_pos(db,a,coin,p,q,now,reason):
    px=price_out(q);gross=p['qty']*px;fee=gross*FEE
    net=gross-p['notional']-p['fee_in']-fee-p['funding_usdt'];returned=max(0.,gross-fee-p['funding_usdt'])
    # Fully collateralized paper positions cannot create a negative cash balance.
    net=returned-p['notional']-p['fee_in'];a['cash']+=returned;a['fees']+=fee;a['funding']+=p['funding_usdt'];a['realized']+=net;a['closed']+=1;a['wins']+=int(net>0)
    record={**p,'closed_at':now,'exit':px,'fee_out':fee,'net_usdt':net,'net_pct':net/(p['notional']+p['fee_in'])*100,'exit_reason':reason,'post_exit':{'last_ts':now,'samples':0,'max_gap':0,'high_pct':0.,'low_pct':0.,'points':{}}}
    db.execute('INSERT OR REPLACE INTO trades VALUES (?,?,?)',(record['id'],now,dumps(record)))
    del a['positions'][coin];a['last_reason']=f'Đóng giả lập {coin}: {reason}'


def step(quotes,candidates,now=None,*,path=None,feed=None,allow_new=True,watch=None):
    now=int(time.time() if now is None else now)
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE');a=load_account(db)
        if now<=a['last_step']:return a
        if not a.get('account_id'):a['account_id']=uuid.uuid4().hex
        a['last_step']=now;a['heartbeat']=now;a['feed']=feed or {};mark(a,quotes,now)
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
            _,reason=exit_decision(p,value,now-p['opened'],candidates.get(coin),a['halt'] or a['daily_lock'],now=now)
            if reason:close_pos(db,a,coin,p,q,now,reason)
        update_post_exit(db,quotes,now)
        mark(a,quotes,now)
        pending=[json.loads(x[0]) for x in db.execute("SELECT payload FROM forecasts WHERE status IN ('queued','open') ORDER BY ts")]
        for f in pending:
            q=quote(quotes.get(f['coin']),now)
            if f['status']=='queued':
                if f.get('strategy_version')!=STRATEGY_VERSION:
                    f['status']='missed_entry';f['completed_at']=now;f['entry_decision']='Phiên bản tín hiệu cũ; không mở lệnh mới'
                elif now-f['signal_ts']>QUOTE_MAX_AGE:
                    f['status']='missed_entry';f['completed_at']=now;f['entry_decision']='Không có báo giá tiếp theo trong 20 giây'
                elif q and q['ts']>f['signal_quote_ts']:
                    if q['spread']>.20 or abs(ret(price_in(q),f['signal_price']) or 0)>.45:
                        f['status']='missed_entry';f['completed_at']=now;f['entry_decision']='Spread/giá lệch vượt giới hạn vào lệnh'
                    else:
                        fresh_x=candidates.get(f['coin'],{})
                        fresh_state,_,_=flow_trend(fresh_x,now)
                        fresh_score,fresh_strategy,_=evaluate_candidate(fresh_x)
                        if fresh_state in ('weak','missing') or fresh_score is None or fresh_score<70 or fresh_strategy!=f['strategy']:
                            f.update(status='missed_entry',completed_at=now,entry_decision='Tín hiệu không còn xác nhận ở báo giá mới')
                            save_forecast(db,f);continue
                        if f.get('reentry_of'):
                            prior=db.execute('SELECT payload FROM trades WHERE id=?',(f['reentry_of'],)).fetchone()
                            if not prior or not recovery_confirmed(candidates[f['coin']],fresh_score,q,json.loads(prior[0])):
                                f.update(status='missed_entry',completed_at=now,entry_decision='Xác nhận hồi phục không còn đạt ở báo giá mới')
                                save_forecast(db,f);continue
                        f.update(status='open',entry=price_in(q),entry_ts=q['ts'],last_ts=q['ts'],qty=1.,notional=price_in(q),fee_in=price_in(q)*FEE,funding_usdt=0.,fund_rate=debit_rate(q),max_gap=0)
                        fresh_mode=permission(fresh_score,calibration(db,fresh_score,now,fresh_strategy)) if fresh_score is not None else None
                        confirmed=bool(fresh_mode and fresh_strategy==f['strategy'])
                        if fresh_mode=='Tập thử rủi ro thấp':f['mode']=fresh_mode if f.get('mode') else None
                        f['paper_opened']=bool(allow_new and confirmed and open_pos(a,f,q,now))
                        f['entry_decision']=('Đã mở giả lập' if f['paper_opened'] else 'Dữ liệu thị trường không ổn định' if not allow_new else 'Tín hiệu không còn xác nhận ở báo giá mới' if not confirmed else 'Điểm/kiểm chứng chưa cho phép' if not f.get('mode') else 'Giới hạn vị thế/vốn/khối lượng tối thiểu')
                        mark(a,quotes,now)
                save_forecast(db,f);continue
            if not q or q['ts']<=f['last_ts']:
                if now-f['last_ts']>GAP_LIMIT:f.update(status='missing_gap',completed_at=now);save_forecast(db,f)
                continue
            gap=q['ts']-f['last_ts'];f['max_gap']=max(f['max_gap'],gap)
            if gap>GAP_LIMIT:f.update(status='missing_gap',completed_at=now);save_forecast(db,f);continue
            charge_funding(f,q);f['last_ts']=q['ts'];v=net_return(f,q);f['peak_net']=max(f.get('peak_net',-1),v)
            status,_=exit_decision(f,v,q['ts']-f['entry_ts'],candidates.get(f['coin']),forecast=True,now=now)
            if status:f.update(status=status,completed_at=now,return_pct=v*100)
            save_forecast(db,f)
        mark(a,quotes,now)
        # Record auditable decisions for monitored coins, with bounded history.
        pending_count=db.execute("SELECT COUNT(*) FROM forecasts WHERE status IN ('queued','open')").fetchone()[0]
        available=max(0,MAX_PENDING-pending_count);ranked=[]
        decisions={x['coin']:dict(x) for x in (watch or []) if isinstance(x.get('coin'),str)}
        for coin,x in candidates.items():
            q=quote(quotes.get(coin),now)
            score,strategy,why=evaluate_candidate(x) if q else (None,None,'Thiếu báo giá bid/ask mới')
            d=decisions.setdefault(coin,{'coin':coin});d.update(score=score,strategy=strategy,reason=why,status='Không đạt' if score is None or score<70 else 'Có tín hiệu')
            if score is not None and score>=70 and q:ranked.append((score,coin,why,q,x,strategy))
        ranked.sort(key=lambda r:(-r[0],r[1]))
        a['candidates']=[]
        for score,coin,why,q,x,strategy in ranked:
            cal=calibration(db,score,now,strategy);mode=permission(score,cal)
            if len(a['candidates'])<12:a['candidates'].append({'coin':coin,'score':score,'strategy':strategy,'reason':why,'features':{k:n(v) for k,v in x.items() if isinstance(v,(float,int)) and not isinstance(v,bool)},'calibration':cal})
            d=decisions[coin];ready,reentry_of=cooldown_check(db,coin,x,score,q,now);state,state_reason,_=flow_trend(x,now)
            if coin in a['positions']:d.update(status='Đang giữ vị thế')
            elif not allow_new:d.update(status='Khóa dữ liệu')
            elif state in ('weak','missing'):d.update(status='Chờ dòng mua xác nhận',reason=state_reason)
            elif not ready:d.update(status='Đang kiểm chứng / chờ xác nhận hồi phục')
            elif db.execute("SELECT 1 FROM forecasts WHERE coin=? AND status IN ('open','queued') LIMIT 1",(coin,)).fetchone():d.update(status='Đang kiểm chứng')
            elif available<=0:d.update(status='Đủ số tín hiệu đang kiểm chứng')
            else:
                f={'id':f'{coin}:{now}','model':MODEL,'strategy':strategy,'strategy_version':STRATEGY_VERSION,'signal_ts':now,'coin':coin,'signal_quote_ts':q['ts'],'signal_price':price_in(q),'score':score,'reason':why,'calibration':cal,'mode':mode,'status':'queued','paper_opened':False,'entry_decision':'Chờ báo giá mới','exit_policy':exit_policy(x,strategy),'reentry_of':reentry_of}
                save_forecast(db,f);available-=1
                d.update(status=('Chờ giá để thử lại sau hồi phục' if reentry_of else 'Chờ giá để thử lệnh') if mode and can_open(a,coin,now) else 'Chỉ kiểm chứng',reason=why+(' | Chưa đủ điểm/kiểm chứng' if not mode else ' | Tài khoản đang giới hạn mở lệnh' if not can_open(a,coin,now) else ''))
        for coin,p in a['positions'].items():
            if p.get('hold_state'):
                d=decisions.setdefault(coin,{'coin':coin})
                d.update(status='Đang giữ vị thế',reason=p['hold_state']['reason'])
        a['strategy_version']=STRATEGY_VERSION
        a['decisions']=list(decisions.values())[:48]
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
        elif not allow_new:a['last_reason']='Thiếu dữ liệu mới: khóa mở lệnh, chỉ quản lý vị thế có giá quan sát'
        elif not ranked and not a['positions']:a['last_reason']='Giữ tiền mặt: chưa có tín hiệu đồng thuận đủ điều kiện'
        save_account(db,a);return a


def read_snapshot(path=None,now=None):
    """A missing DB is not an active $100 account. Dashboard never initializes one."""
    path=Path(path or DB)
    if not path.exists():return None
    now=int(time.time() if now is None else now)
    with connect(path) as db:
        a=load_account(db)
        if not a.get('heartbeat'):return None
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
        audit=[{'ts':t,**json.loads(raw)} for t,raw in db.execute('SELECT ts,payload FROM decision_log ORDER BY ts DESC,rowid DESC LIMIT 150')]
        return {'model':MODEL,'ts':a['heartbeat'],'account':a,'trades':trades,'forecasts':forecasts,'forecast_counts':metrics,'curve':curve,'decision_log':audit,'strategy_stats':list(strategy_stats.values())}


def pending_coins(path=None):
    path=Path(path or DB)
    if not path.exists():return []
    with connect(path) as db:
        a=load_account(db);active=list(a['positions'])+[x[0] for x in db.execute("SELECT coin FROM forecasts WHERE status IN ('open','queued') ORDER BY ts")]
        # At most two extra focus coins, only recent stops, after all active obligations.
        stopped=[json.loads(raw)['coin'] for (raw,) in db.execute("SELECT payload FROM trades WHERE ts>=? AND json_extract(payload,'$.exit_reason') LIKE 'Cắt lỗ%' ORDER BY ts DESC LIMIT 8",(int(time.time())-HORIZON,))]
        return list(dict.fromkeys(active+list(dict.fromkeys(stopped))[:2]))


def write_snapshot(path=None,target=None,now=None):
    snap=read_snapshot(path,now)
    if snap is None:return None
    target=Path(target or SNAPSHOT);target.parent.mkdir(parents=True,exist_ok=True);temp=target.with_suffix('.tmp');temp.write_text(dumps(snap),encoding='utf-8');temp.replace(target);return snap
