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
MODEL='survival-v1'
START=100.0; FEE=.0005; SLIP=.0008; FUNDING_FLOOR_PER_HOUR=.00005
STOP=.012; TARGET=.022; TRAIL=.009; ARM_TRAIL=.014
HORIZON=1800; MAX_HOLD=2700; GAP_LIMIT=40; QUOTE_MAX_AGE=20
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
        db.execute('CREATE TABLE IF NOT EXISTS equity (ts INTEGER PRIMARY KEY, value REAL NOT NULL, cash REAL NOT NULL, complete INTEGER NOT NULL)')
        db.commit();yield db;db.commit()
    except BaseException:db.rollback();raise
    finally:db.close()

def initial():
    return {'initial':START,'cash':START,'positions':{},'equity':START,'equity_complete':True,'peak':START,'day':None,'day_peak':None,'daily_lock':False,'halt':False,'halt_reason':None,'last_step':0,'last_equity':0,'fees':0.,'funding':0.,'realized':0.,'last_reason':'Chờ worker và dữ liệu','heartbeat':0,'feed':{},'closed':0,'wins':0}

def load_account(db):
    rec=db.execute('SELECT payload FROM account WHERE id=1').fetchone();return json.loads(rec[0]) if rec else initial()

def save_account(db,a):db.execute('INSERT OR REPLACE INTO account VALUES (1,?)',(dumps(a),))
def save_forecast(db,f):db.execute('INSERT OR REPLACE INTO forecasts VALUES (?,?,?,?,?)',(f['id'],f['coin'],f['signal_ts'],f['status'],dumps(f)))

def score_candidate(x):
    """Features must be observed and timestamped. No label uses future data.
    Returns None if gates are incomplete. Rules are research hypotheses only.
    """
    required=('r3','r5','r15','rvol','volume5','base_width','distance','wick','buy_share','cvd_ratio','flow_usdt','flow_seconds','flow_trades','oi5','funding','btc5','change24','turnover','spread')
    v={k:n(x.get(k)) for k in required}
    if any(v[k] is None for k in required):return None,'Thiếu dữ liệu trọng yếu'
    if not x.get('candle_fresh') or not x.get('flow_fresh') or not x.get('quote_fresh'):return None,'Dữ liệu xác nhận cũ/gián đoạn'
    if not (v['turnover']>=500000 and 0<=v['spread']<=.20 and v['flow_seconds']>=180 and v['flow_trades']>=20 and v['flow_usdt']>=1500):return None,'Thanh khoản/spread/độ phủ giao dịch chưa đạt'
    if not (-8<=v['change24']<=15 and -.15<=v['r3']<=1.8 and .15<=v['r5']<=2.5 and 0<=v['r15']<=4 and v['distance']<=1.8 and v['wick']<.55 and v['btc5']>=-.65 and abs(v['funding'])<=.15): return None,'Giá tăng xa, bối cảnh giảm hoặc rủi ro funding'
    if v['buy_share']<.54 or v['cvd_ratio']<.08 or v['oi5']<-.5 or v['rvol']<1.3:return None,'Lực mua/OI/RVOL chưa đồng thuận'
    points=0;why=[]
    for hit,w,name in [(v['rvol']>=1.6 and v['volume5']>=2000,20,'RVOL và GTGD 5M'),(v['buy_share']>=.58 and v['cvd_ratio']>=.16,20,'Mua chủ động/CVD'),(v['base_width']<=4 and -.8<=v['distance']<=1.5,15,'Nền giá/cản'),(v['r3']>=.25 and v['r5']>=.5 and v['r15']>=.5,15,'Động lượng 3/5/15M'),(v['oi5']>=.2,10,'OI tăng'),(v['btc5']>=0,10,'BTC không suy yếu'),(v['spread']<=.10 and v['turnover']>=1000000,10,'Thanh khoản')]:
        if hit:points+=w;why.append(name)
    return points,'; '.join(why) or 'Không đủ bằng chứng'

def band(score):return '90+' if score>=90 else '80-89' if score>=80 else '70-79' if score>=70 else '<70'

def calibration(db,score,now):
    # Only completed independent forecasts and strictly prior outcomes, no current labels.
    outcomes=[]
    for (raw,) in db.execute("SELECT payload FROM forecasts WHERE status IN ('target','stop','timeout') AND ts>=? ORDER BY ts DESC LIMIT 1500",(now-30*86400,)):
        f=json.loads(raw)
        if f.get('model')==MODEL and f.get('completed_at',now)<now and band(f['score'])==band(score) and n(f.get('return_pct')) is not None:outcomes.append(f)
    count=len(outcomes);wins=sum(f['status']=='target' for f in outcomes);mean=sum(f['return_pct'] for f in outcomes)/count if count else None
    if count:
        p=wins/count;z=1.96;d=1+z*z/count;lower=(p+z*z/(2*count)-z*math.sqrt(p*(1-p)/count+z*z/(4*count*count)))/d
    else:lower=None
    return {'n':count,'hits':wins,'rate':round((wins+1)/(count+2)*100,2) if count>=MIN_CAL else None,'lower':lower,'mean':mean}

def permission(score,cal):
    if score<80:return None
    if cal['n']<MIN_CAL:return 'Tập thử rủi ro thấp' if score>=90 else None
    # Lower bound above conservative 40% and positive realized forward mean.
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


def size_position(a,q,mode):
    equity=a['equity'];risk=equity*(EXPLORE_RISK if mode=='Tập thử rủi ro thấp' else RISK)
    used=sum(p['notional'] for p in a['positions'].values())
    budget=min(equity*MAX_TRADE,max(0,equity*MAX_EXPOSURE-used),risk/(STOP+2*FEE+2*SLIP+q['spread']/100),max(0.,a['cash']/(1+FEE)))
    unit,step,minimum=q['size'],q['step'],q['minimum']
    if not unit or not step or not minimum:return None
    # Round down to real contract unit, even if this means no $100-account entry.
    contracts=math.floor(budget/(price_in(q)*unit)/step+1e-10)*step
    if contracts+1e-10<minimum:return None
    qty=contracts*unit;notional=qty*price_in(q);fee=notional*FEE
    if notional<MIN_NOTIONAL or notional+fee>a['cash']+1e-9:return None
    return qty,notional,fee,contracts


def open_pos(a,f,q,now):
    if not f.get('mode') or not can_open(a,f['coin'],now):return False
    made=size_position(a,q,f['mode'])
    if not made:return False
    qty,value,fee,contracts=made;a['cash']-=value+fee;a['fees']+=fee
    a['positions'][f['coin']]={'id':f['id'],'coin':f['coin'],'opened':now,'entry':price_in(q),'qty':qty,'notional':value,'fee_in':fee,'contracts':contracts,'funding_usdt':0.,'fund_rate':debit_rate(q),'last_ts':q['ts'],'mark':price_out(q),'mark_ts':q['ts'],'peak_net':-1.,'mode':f['mode'],'score':f['score'],'reason':f['reason'],'gap':0}
    a['last_reason']='Mở vị thế giả lập '+f['coin'];return True


def close_pos(db,a,coin,p,q,now,reason):
    px=price_out(q);gross=p['qty']*px;fee=gross*FEE
    net=gross-p['notional']-p['fee_in']-fee-p['funding_usdt'];returned=max(0.,gross-fee-p['funding_usdt'])
    # Fully collateralized paper positions cannot create a negative cash balance.
    net=returned-p['notional']-p['fee_in'];a['cash']+=returned;a['fees']+=fee;a['funding']+=p['funding_usdt'];a['realized']+=net;a['closed']+=1;a['wins']+=int(net>0)
    record={**p,'closed_at':now,'exit':px,'fee_out':fee,'net_usdt':net,'net_pct':net/(p['notional']+p['fee_in'])*100,'exit_reason':reason}
    db.execute('INSERT OR REPLACE INTO trades VALUES (?,?,?)',(record['id'],now,dumps(record)))
    del a['positions'][coin];a['last_reason']=f'Đóng giả lập {coin}: {reason}'


def step(quotes,candidates,now=None,*,path=None,feed=None,allow_new=True):
    now=int(time.time() if now is None else now)
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE');a=load_account(db)
        if now<=a['last_step']:return a
        if not a.get('account_id'):a['account_id']=uuid.uuid4().hex
        a['last_step']=now;a['heartbeat']=now;a['feed']=feed or {};mark(a,quotes,now)
        # Manage existing positions first. Stops fill at the actual next observed quote, not stop price.
        for coin,p in list(a['positions'].items()):
            q=quote(quotes.get(coin),now)
            if not q or q['ts']<=p['last_ts']:continue
            p['gap']=max(p['gap'],q['ts']-p['last_ts']);charge_funding(p,q);p['last_ts']=q['ts'];value=net_return(p,q);p['peak_net']=max(value,p['peak_net']);reason=None
            if value<=-STOP:reason='Cắt lỗ theo giá quan sát'
            elif a['halt'] or a['daily_lock']:reason='Khóa rủi ro tài khoản'
            elif value>=TARGET:reason='Đạt mục tiêu sau chi phí'
            elif p['peak_net']>=ARM_TRAIL and value<=p['peak_net']-TRAIL:reason='Trailing stop'
            elif now-p['opened']>=MAX_HOLD:reason='Hết thời gian giữ vị thế'
            if reason:close_pos(db,a,coin,p,q,now,reason)
        mark(a,quotes,now)
        pending=[json.loads(x[0]) for x in db.execute("SELECT payload FROM forecasts WHERE status IN ('queued','open') ORDER BY ts")]
        for f in pending:
            q=quote(quotes.get(f['coin']),now)
            if f['status']=='queued':
                if now-f['signal_ts']>QUOTE_MAX_AGE:
                    f['status']='missed_entry';f['completed_at']=now
                elif q and q['ts']>f['signal_quote_ts']:
                    if q['spread']>.20 or abs(ret(price_in(q),f['signal_price']) or 0)>.45:
                        f['status']='missed_entry';f['completed_at']=now
                    else:
                        f.update(status='open',entry=price_in(q),entry_ts=q['ts'],last_ts=q['ts'],qty=1.,notional=price_in(q),fee_in=price_in(q)*FEE,funding_usdt=0.,fund_rate=debit_rate(q),max_gap=0)
                        f['paper_opened']=bool(allow_new and open_pos(a,f,q,now))
                        mark(a,quotes,now)
                save_forecast(db,f);continue
            if not q or q['ts']<=f['last_ts']:
                if now-f['last_ts']>GAP_LIMIT:f.update(status='missing_gap',completed_at=now);save_forecast(db,f)
                continue
            gap=q['ts']-f['last_ts'];f['max_gap']=max(f['max_gap'],gap)
            if gap>GAP_LIMIT:f.update(status='missing_gap',completed_at=now);save_forecast(db,f);continue
            charge_funding(f,q);f['last_ts']=q['ts'];v=net_return(f,q);status='target' if v>=TARGET else 'stop' if v<=-STOP else 'timeout' if q['ts']-f['entry_ts']>=HORIZON else None
            if status:f.update(status=status,completed_at=now,return_pct=v*100)
            save_forecast(db,f)
        mark(a,quotes,now)
        # Record shadow forecasts for both entered and rejected candidates; calibrated only on prior completed observations.
        available=MAX_PENDING-db.execute("SELECT COUNT(*) FROM forecasts WHERE status IN ('queued','open')").fetchone()[0]
        ranked=[]
        for coin,x in candidates.items():
            q=quote(quotes.get(coin),now)
            if not q:continue
            score,why=score_candidate(x)
            if score is not None and score>=70:ranked.append((score,coin,why,q,x))
        ranked.sort(key=lambda r:(-r[0],r[1]))
        a['candidates']=[{'coin':coin,'score':score,'reason':why,'features':{k:n(v) for k,v in x.items() if isinstance(v,(float,int)) and not isinstance(v,bool)},'calibration':calibration(db,score,now)} for score,coin,why,q,x in ranked[:12]]
        if allow_new:
            for score,coin,why,q,x in ranked:
                if available<=0:break
                if db.execute('SELECT 1 FROM forecasts WHERE coin=? AND ts>=? LIMIT 1',(coin,now-HORIZON)).fetchone():continue
                cal=calibration(db,score,now);mode=permission(score,cal)
                f={'id':f'{coin}:{now}','model':MODEL,'coin':coin,'signal_ts':now,'signal_quote_ts':q['ts'],'signal_price':price_in(q),'score':score,'reason':why,'calibration':cal,'mode':mode,'status':'queued','paper_opened':False}
                save_forecast(db,f);available-=1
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
        return {'model':MODEL,'ts':a['heartbeat'],'account':a,'trades':trades,'forecasts':forecasts,'forecast_counts':metrics,'curve':curve}


def pending_coins(path=None):
    path=Path(path or DB)
    if not path.exists():return []
    with connect(path) as db:
        a=load_account(db);return list(dict.fromkeys(list(a['positions'])+[x[0] for x in db.execute("SELECT coin FROM forecasts WHERE status IN ('open','queued') ORDER BY ts")]))


def write_snapshot(path=None,target=None,now=None):
    snap=read_snapshot(path,now)
    if snap is None:return None
    target=Path(target or SNAPSHOT);target.parent.mkdir(parents=True,exist_ok=True);temp=target.with_suffix('.tmp');temp.write_text(dumps(snap),encoding='utf-8');temp.replace(target);return snap
