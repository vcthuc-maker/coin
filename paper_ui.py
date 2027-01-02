"""Read-only, compact V15 paper dashboard; never starts or resets a worker."""
import os,time
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st
import paper_survival as paper
from paper_adaptive import FORWARD_PROFILE_NAMES, COMPLETED
from paper_flow_study import REASONS as FLOW_REASONS, ALTERNATIVES, MINUTES
from paper_campaign import CAMPAIGN
from paper_sync import PublicReader
from paper_cloudfile import CloudReader, source_url

VN=ZoneInfo('Asia/Ho_Chi_Minh')
UPDATE='https://github.com/vcthuc-maker/coin/blob/main/SURVIVAL100_V152.md'
DOWNLOAD='https://github.com/vcthuc-maker/coin/archive/refs/heads/main.zip'

def stamp(t):
    return datetime.fromtimestamp(t,VN).strftime('%d/%m %H:%M:%S') if t else '—'

def strategy_name(key):
    return paper.STRATEGY_LABELS.get(key,key or '—')

def profile_name(key):
    return FORWARD_PROFILE_NAMES.get(key,'—')

def money(v):
    return f"${float(v):,.3f}" if v is not None else '—'

def pct(v):
    return f"{float(v)*100:.1f}%" if v is not None else '—'

def num_pct(v):
    return f'{float(v):+.4f}%' if v is not None else '—'

def local_active():
    try:
        if not paper.DB.exists():return False
        with paper.connect() as db:a=paper.load_account(db)
        return 0<=time.time()-a.get('heartbeat',0)<=120
    except Exception:return False

@st.cache_resource
def _github_reader():return PublicReader()

@st.cache_resource
def _cloud_reader(url):return CloudReader(url)

def _public_snapshot():
    shared=source_url()
    if shared:return _cloud_reader(shared).read()
    url=os.getenv('PAPER_SNAPSHOT_URL','')
    if not url.startswith('https://'):return _github_reader().read()
    try:
        import httpx
        headers={};token=os.getenv('PAPER_READ_TOKEN')
        if token:headers['Authorization']='Bearer '+token
        r=httpx.get(url,headers=headers,timeout=4,follow_redirects=False);r.raise_for_status();data=r.json()
        return (data,None) if data.get('model')==paper.MODEL and isinstance(data.get('account'),dict) else (None,'Endpoint không trả về dữ liệu hợp lệ.')
    except Exception:return (None,'Không kết nối được endpoint đã cấu hình.')

def _table(rows, empty):
    if rows:st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
    else:st.caption(empty)

FORECAST_STATUS={
    'queued':'Chờ giá xác nhận','open':'Đang đo','missed_entry':'Không khớp dự báo',
    'missing_gap':'Thiếu dữ liệu','target':'Đạt đích','stop':'Cắt lỗ',
    'timeout':'Hết thời gian','trail':'Trailing stop','flow_exit':'Thoát dòng tiền',
    'protect':'Bảo vệ lợi nhuận','data_exit':'Thoát do thiếu xác nhận',
}

def forecast_detail_rows(forecasts, *, wide_only=True, limit=100):
    """Read-only forecast rows from either local or published snapshot."""
    selected=[f for f in forecasts if isinstance(f,dict) and (not wide_only or f.get('wide_entry') is True)]
    selected.sort(key=lambda f:paper.n(f.get('signal_ts')) or 0,reverse=True)
    rows=[]
    for f in selected[:limit]:
        status=f.get('status')
        net=paper.n(f.get('return_pct')) if status in COMPLETED else None
        result=('Lãi' if net>0 else 'Lỗ' if net<0 else 'Hòa') if net is not None else '—'
        opened=f.get('paper_opened')
        rows.append({
            'Thời gian tín hiệu VN':stamp(paper.n(f.get('signal_ts'))),
            'Coin':f.get('coin') or '—','Hướng':f.get('side') or '—',
            'Điểm':f.get('score'),'Chiến lược':strategy_name(f.get('strategy')),
            'Loại mẫu':'Mở rộng' if f.get('wide_entry') is True else 'Chuẩn/cũ',
            'Trạng thái':FORECAST_STATUS.get(status,status or '—'),
            'Kết quả':result,'PnL dự báo %':round(net,4) if net is not None else None,
            'Mở lệnh giả lập':'Có' if opened is True else 'Không' if opened is False else '—',
        })
    return rows

def _metric_row(items):
    for col,(label,value,delta) in zip(st.columns(len(items)),items):
        col.metric(label,value,delta)

def render():
    # Keep the desktop and mobile view readable; no fixed horizontal scroll.
    st.markdown("<style>.block-container{max-width:1180px;padding-top:2rem;padding-bottom:3rem;} .stMetric{border:1px solid rgba(128,128,128,.25);border-radius:12px;padding:12px;} </style>",unsafe_allow_html=True)
    st.subheader('Survival100 · V15.2 Adaptive · Kiểm chứng')
    st.caption('Tài khoản mô phỏng độc lập · vốn $100 · LONG/SHORT 1x · không giao dịch tiền thật')
    try:data=paper.read_snapshot()
    except Exception as e:
        st.warning('Không đọc được sổ cục bộ: '+str(e)[:120]);data=None
    remote=data is None;sync_message=None
    if remote:data,sync_message=_public_snapshot()
    if not data or data.get('account',{}).get('campaign')!=CAMPAIGN:
        st.info('Chờ worker Survival100 độc lập khởi động hoặc đồng bộ.')
        if sync_message:st.caption(sync_message)
        st.link_button('Hướng dẫn cập nhật và chạy V15.2',UPDATE)
        st.link_button('Tải phần mềm Windows',DOWNLOAD)
        return
    a=data['account'];feed=a.get('feed',{});age=int(time.time())-data['ts']
    fresh=0<=age<=(360 if remote else 45)
    origin='Đồng bộ web' if remote else 'Worker cục bộ'
    if fresh and feed.get('ws'):st.success(f'{origin} · đang theo dõi · {stamp(data["ts"])}')
    elif fresh:st.info(f'{origin} · chờ dữ liệu thị trường ổn định · {stamp(data["ts"])}')
    else:st.warning(f'Dữ liệu cũ / mất kết nối · {stamp(data["ts"])} · không xác nhận đang giao dịch')
    if not a.get('equity_complete'):st.warning('Vị thế thiếu giá mới; equity chỉ là ước tính từ giá đã quan sát.')
    if a.get('halt'):st.error(a.get('halt_reason') or 'Khóa bảo toàn vốn')
    elif a.get('daily_lock'):st.warning('Khóa mở lệnh mới trong ngày UTC')
    elif a.get('loss_pause_seconds'):st.warning(f"Tạm nghỉ mở lệnh mới: {a['loss_pause_seconds']//60} phút")
    st.caption('Bắt đầu sổ: '+stamp(a.get('campaign_started_at'))+' VN · '+str(a.get('last_reason','')))
    pnl=a['equity']-a['initial'];closed=a['closed'];wins=a['wins']
    _metric_row([('Tổng tài sản',money(a['equity']),f"{pnl:+.3f} USD"),('Tiền mặt',money(a['cash']),None),
                 ('PnL đã chốt',money(a['realized']),None),('Tỷ lệ thắng',pct(wins/closed) if closed else '—',None)])
    _metric_row([('Lệnh đã đóng',closed,None),('Vị thế mở',len(a['positions']),None),
                 ('Sụt vốn từ đỉnh',pct(max(0,1-a['equity']/max(.0001,a['peak']))),None),
                 ('Phí + funding',money(a['fees']+a['funding']),None)])
    st.subheader('Tăng trưởng vốn')
    curve=data.get('curve',[])
    if curve:
        df=pd.DataFrame(curve);df=df[df['complete']==True]
        if not df.empty:
            df['Thời gian']=pd.to_datetime(df['ts'],unit='s',utc=True).dt.tz_convert(VN)
            st.line_chart(df.set_index('Thời gian')['equity'].rename('Equity USD'),height=230)
        else:st.caption('Chưa có điểm equity đầy đủ.')
        st.caption('Các điểm equity đầy đủ trong tối đa 7 ngày gần nhất.')
    else:st.caption('Chưa có lịch sử equity.')
    st.subheader('Radar thị trường')
    guard=feed.get('v13_guard') or {};coverage=guard.get('coverage') or {}
    guard_ready=fresh and guard.get('state')=='ready'
    _metric_row([('Radar', 'Đủ mẫu 5M' if guard_ready else 'Chờ dữ liệu',None),
                 ('Cặp theo dõi',guard.get('universe',0),None),
                 ('Đủ mốc 5M / 60M',f"{coverage.get('5',0)} / {coverage.get('60',0)}",None),
                 ('Đủ Price Action',feed.get('v13_ready',0),None)])
    if guard_ready:
        left,right=st.columns(2)
        for col, key, title in [(left,'up','Tăng 5 phút'),(right,'down','Giảm 5 phút')]:
            with col:
                st.caption(title)
                _table([{'Coin':r.get('coin'),'Biến động %':r.get('change_pct')} for r in guard.get(key,[])], 'Chưa có biến động đủ mẫu.')
    else:st.caption('Radar chờ đủ mốc quan sát mới; không nội suy giá thiếu.')
    st.subheader('Vị thế đang mở')
    _table([{'Coin':coin,'Hướng':p.get('side'),'Mở lúc':stamp(p.get('opened')),'Giá vào':p.get('entry'),
             'Vốn dùng USD':p.get('notional'),'Hồ sơ':profile_name(p.get('adaptive_profile')),
             'Giá quan sát':p.get('mark'),'SL %':round(-100*p['exit_policy']['stop'],2) if p.get('exit_policy') else None,
             'Sàn mềm %':round(100*p['hold_state']['profit_floor'],2) if (p.get('hold_state') or {}).get('profit_floor') is not None else None,
             'Sàn cứng %':round(100*p['hold_state']['profit_hard_floor'],2) if (p.get('hold_state') or {}).get('profit_hard_floor') is not None else None,
             'Theo dõi rung lắc (s)':(p.get('hold_state') or {}).get('protect_seconds')} for coin,p in a['positions'].items()],
           'Không có vị thế.')
    st.subheader('Tín hiệu và kiểm chứng')
    summary=a.get('adaptive_summary') or {}
    is_v15=feed.get('engine_revision')==17 and summary.get('v15')
    new=is_v15 or (feed.get('engine_revision')==16 and summary.get('v14'))
    version='V15' if is_v15 else 'V14' if new else 'V13'
    if not is_v15:st.info('Worker đang chạy '+version+'; cập nhật Worker để bật V15.')
    elif feed.get('sampling_revision') is None:st.info('Worker chưa xác nhận V15.2; cập nhật để thu mẫu mở rộng.')
    if new:
        st.caption('Rà soát hồ sơ gần nhất: '+stamp(summary.get('profile_reviewed_at'))+' VN · chu kỳ '+('15 phút' if feed.get('sampling_revision')==1 else '1H'))
        _table([{'Cửa sổ':h+'H','Đã đo':m.get('measured',0),'Lãi':m.get('positive',0),'Lỗ':m.get('negative',0),'PnL TB %':m.get('mean_net_pct')} for h,m in (feed.get('v15_windows' if is_v15 else 'v14_windows') or {}).items()], 'Chờ kết quả đã hoàn tất.')
        st.caption('Cửa sổ đo kết quả đã hoàn tất, không phải thời hạn giữ lệnh.')
    groups=summary.get('groups',[])
    active=[g for g in groups if g.get('stage')=='active' and g.get('profile') in FORWARD_PROFILE_NAMES]
    own=feed.get('engine_24h') or {}
    _metric_row([('Nhóm '+version+' được phép thử',len(active),None),('Đang đo dự báo',feed.get('pending_active',0),None),
                 ('Đo được 24H',own.get('measured',0),None),('Lãi / lỗ dự báo 24H',f"{own.get('positive',0)} / {own.get('negative',0)}",None)])
    if feed.get('sampling_revision')==1 or 'wide_24h' in feed:
        wide=feed.get('wide_24h') or {}
        st.caption('V15.2 mở rộng mẫu · '+('đang bật' if feed.get('sampling_revision')==1 else 'đang tắt')+' · thống kê riêng, đã bao gồm trong tổng dự báo V15.')
        _metric_row([('Mẫu mở rộng 24H',wide.get('signals',0),None),('Đang đo',wide.get('pending',0),None),
                     ('Đã đo',wide.get('measured',0),None),('Lãi / lỗ',f"{wide.get('positive',0)} / {wide.get('negative',0)}",None)])
        st.caption('Điểm nghiên cứu từ 50; RVOL từ 1,0; hồ sơ mở rộng phải qua tập học và tập tương lai riêng. Chưa đạt thì không cấp quyền thử.')
    st.markdown('**Chi tiết từng coin đã thu mẫu**')
    forecasts=data.get('forecasts',[])
    if not isinstance(forecasts,list):forecasts=[]
    default_wide=feed.get('sampling_revision')==1 or any(isinstance(f,dict) and f.get('wide_entry') is True for f in forecasts)
    scope=st.radio('Phạm vi dự báo',('Mẫu mở rộng V15.2','Tất cả dự báo'),
                   index=0 if default_wide else 1,horizontal=True,key='paper_forecast_scope')
    _table(forecast_detail_rows(forecasts,wide_only=scope=='Mẫu mở rộng V15.2'),
           'Chưa có dự báo thuộc phạm vi này trong ảnh chụp dữ liệu gần nhất.')
    st.caption('Hiển thị tối đa 100 dự báo mới nhất có trong dữ liệu hiện tại. PnL chỉ hiện khi đã đo hoàn tất; dự báo không phải lệnh giao dịch, trừ khi cột Mở lệnh giả lập là Có.')
    if not active:st.caption('Chưa có hồ sơ '+version+' đạt cổng tương lai. Worker vẫn thu mẫu; chỉ mở lệnh giả lập khi đủ điều kiện.')
    _table([{'Coin':r.get('coin'),'Hướng':r.get('side'),'Điểm':r.get('score'),'Trạng thái':r.get('status'),
             'Lý do':r.get('reason')} for r in a.get('decisions',[]) if r.get('score') is not None and r['score']>=(70 if new else 85)],
           'Chưa có ứng viên đạt điểm '+('70+' if new else '85+')+'.')
    with st.expander('Tiến độ học và kiểm chứng '+version,expanded=not bool(active)):
        rows=[]
        for g in groups:
            sh=g.get('v13_shadow') or {}
            is_active=g in active
            measuring=sh.get('profile')
            report=sh.get('validation') if sh.get('stage')=='validate' else None
            if sh.get('stage')=='collect':
                reports=sh.get('reports') or {}
                measuring=max(reports,key=lambda k:reports[k].get('n',0),default=None)
                report=reports.get(measuring,{})
            report=report or {}
            rows.append({'Nhóm':g.get('group'),'Quyền thử':'Đã đạt' if is_active else 'Chưa đạt',
                         'Hồ sơ đang thử':profile_name(g.get('profile')) if is_active else '—',
                         'Nghiên cứu':'Kiểm chứng tương lai' if sh.get('stage')=='validate' else 'Thu mẫu',
                         'Hồ sơ đang đo':profile_name(measuring),
                         'Mẫu / 60':f"{report.get('n',0)} / 60",
                         ('Block giờ / 4' if new else 'Ngày / 10'):(f"{report.get('blocks',0)} / 4" if new else f"{report.get('days',0)} / 10"),
                         'Coin / 12':f"{report.get('coins',0)} / 12",
                         'Tỷ lệ lãi':pct(report.get('win_rate')),'Lý do':sh.get('reason') or g.get('reason')})
        _table(rows,'Đang thu quan sát mới.')
        st.caption('Mẫu hợp lệ V13 trước ngày mở sổ được giữ riêng cho nghiên cứu, không cộng vào số lệnh hay lãi/lỗ tài khoản. Ngưỡng kiểm chứng 70% là điều kiện nghiên cứu, không phải cam kết.')
    with st.expander('Chẩn đoán bộ lọc',expanded=True):
        filt=feed.get('filter_report') or {}
        st.caption(f"Lượt rà soát 1H: {filt.get('observations',0)} · một lượt có thể bị loại vì nhiều điều kiện, không phải số coin độc lập.")
        reasons=filt.get('reasons',{})
        _table([{'Điều kiện':FLOW_REASONS.get(k,k),'Số lượt':v} for k,v in sorted(reasons.items(),key=lambda item:-item[1])],
               'Chờ tổng hợp quyết định; cần worker V15.1.')
        st.caption(f"Coin trọng tâm: {len(feed.get('focus_coins',[]))} · đủ dữ liệu: {feed.get('complete_features',0)} · dòng lệnh chất lượng: {feed.get('quality_ready',0)} · bản tin tự khớp bị loại (tích lũy): {(feed.get('flow_rejects') or {}).get('self_trade',0)}.")
        _table([{'Coin':r.get('coin'),'Điểm':r.get('score'),'Điểm mở rộng':r.get('research_score'),'Trạng thái':r.get('status'),'Lý do':r.get('reason'),'Spread %':r.get('spread')} for r in a.get('decisions',[])],
               'Chờ quyết định của worker.')
        st.caption('SHORT có một số lý do gộp; không suy ra ngưỡng riêng khi chưa có đủ dữ liệu.')
    with st.expander('Nghiên cứu thoát dòng tiền (V15.1)',expanded=True):
        study=feed.get('flow_study')
        if not study:
            st.caption('Chờ worker V15.1; không hồi tố dữ liệu cũ.')
        else:
            base=study.get('baseline',{})
            st.caption(f"Cohort tín hiệu mới 24H: {study.get('total',0)} · giới hạn nghiên cứu bỏ qua: {study.get('skipped_capacity',0)} · không cộng vào sổ, không cấp quyền vào lệnh.")
            _metric_row([('Đã đo đối chứng',base.get('measured',0),None),('PnL trước phí/trượt/funding',num_pct(base.get('mean_quote_pct')),None),('PnL ròng',num_pct(base.get('mean_net_pct')),None),('Giữ TB (giây)',round(base['mean_hold_s'],1) if base.get('mean_hold_s') is not None else '—',None)])
            st.caption('PnL trước phí/trượt/funding vẫn tính bid/ask (spread). Chỉ tính dự báo mới có quan sát thực.')
            variants=study.get('variants',{})
            _table([{'Xác nhận (giây)':sec,'Cặp đã đo':m.get('paired',0),'Đang đo':m.get('pending',0),'Thiếu dữ liệu/hết hạn':m.get('censored',0),'15s TB %':m.get('baseline_mean_pct'),'Thử TB %':m.get('variant_mean_pct'),'Chênh lệch điểm %':m.get('delta_mean_pct'),'Lãi 15s':m.get('baseline_positive',0),'Lãi thử':m.get('variant_positive',0)} for sec in ALTERNATIVES for m in [variants.get(str(sec),{})]], 'Chưa có mẫu.')
            st.caption('Cùng điểm vào, phí và SL; chỉ đổi thời lượng xác nhận suy yếu. Mỗi dòng so với đúng cặp 15s có đủ dữ liệu; không suy ra phương án thắng. Giới hạn theo dõi 2H, không thêm coin trọng tâm.')
            post=study.get('post',{})
            _table([{'Sau flow_exit (phút)':m,'Tổng':r.get('total',0),'Có giá':r.get('measured',0),'Đang chờ':r.get('pending',0),'Thiếu':r.get('missing',0),'Đi thuận hướng':r.get('favorable',0),'Biến động TB %':r.get('mean_pct')} for m in MINUTES for r in [post.get(str(m),{})]],'Chưa có dữ liệu sau thoát.')
            st.caption('Giá bid/ask thực quan sát sau thoát trong +20s mỗi mốc; SHORT đảo dấu. Không nội suy, không phải lợi nhuận bỏ lỡ hay lệnh tái vào.')
    st.subheader('Lịch sử giao dịch')
    _table([{'Đóng lúc':stamp(t.get('closed_at')),'Coin':t.get('coin'),'Hướng':t.get('side'),
             'PnL USD':t.get('net_usdt'),'PnL %':t.get('net_pct'),'Lý do thoát':t.get('exit_reason')}
            for t in data.get('trades',[])], 'Chưa có giao dịch đóng của sổ mới.')
    with st.expander('Theo dõi giá sau chốt bảo vệ'):
        _table(paper.protection_recovery_report(data.get('trades',[])), 'Chưa có lệnh chốt bảo vệ lãi để theo dõi.')
        st.caption('Chỉ tính các lệnh hiển thị, mốc có giá quan sát thật; SHORT được đảo dấu. Giá đi tiếp ≥0,35% là dấu hiệu nghiên cứu, không phải PnL bị bỏ lỡ hay kết quả đã thực hiện.')
    with st.expander('Tình trạng dữ liệu và đồng bộ'):
        st.caption(f"WS: {'ổn định' if feed.get('ws') else 'chờ'} · Coin trọng tâm: {len(feed.get('focus_coins',[]))} · Nến mới: {feed.get('fresh_candles',0)} · Dòng lệnh đủ: {feed.get('quality_ready',0)}")
        if feed.get('web_sync_error'):st.warning('Đồng bộ: '+feed['web_sync_error'])
        if sync_message:st.warning(sync_message)
        daily=feed.get('daily_research') or {}
        if daily:st.caption(f"Nghiên cứu MEXC nền: {daily.get('done',0)}/{daily.get('total',0)} cặp · lỗi: {daily.get('failed',0)}")
        _table([{'Nguyên nhân':paper.MISS_LABELS.get(k,k),'Số mẫu':v} for k,v in (feed.get('engine_miss_24h') or {}).items()], 'Chưa có bỏ lỡ được ghi nhận.')
        st.link_button('Hướng dẫn V15.2',UPDATE)
