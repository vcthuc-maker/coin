"""Read-only Streamlit view. A web session NEVER starts a paper worker or creates an account."""
import os,time,json
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st
import paper_survival as paper
from paper_research import REPORT as RESEARCH_REPORT
from paper_sync import PublicReader, TOKEN_URL
from paper_cloudfile import CloudReader, source_url
VN=ZoneInfo('Asia/Ho_Chi_Minh')
DOWNLOAD='https://github.com/vcthuc-maker/coin/archive/refs/heads/main.zip'
README='https://github.com/vcthuc-maker/coin/blob/main/SURVIVAL100_ONEDRIVE.md'
UPDATE='https://github.com/vcthuc-maker/coin/blob/main/SURVIVAL100_V13.md'

def strategy_name(key):return paper.STRATEGY_LABELS.get(key,'V1 / chưa phân nhóm')

def stamp(t):return datetime.fromtimestamp(t,VN).strftime('%d/%m %H:%M:%S') if t else '—'

def local_active():
    try:
        if not paper.DB.exists():return False
        with paper.connect() as db:a=paper.load_account(db)
        return 0<=time.time()-a.get('heartbeat',0)<=120
    except Exception:return False

@st.cache_resource
def _github_reader():
    return PublicReader()

@st.cache_resource
def _cloud_reader(url):
    return CloudReader(url)

def _public_snapshot():
    shared=source_url()
    if shared:return _cloud_reader(shared).read()
    # Optional future always-on server; only user-configured HTTPS read endpoint.
    url=os.getenv('PAPER_SNAPSHOT_URL','')
    if not url.startswith('https://'):return _github_reader().read()
    try:
        import httpx
        headers={};token=os.getenv('PAPER_READ_TOKEN')
        if token:headers['Authorization']='Bearer '+token
        r=httpx.get(url,headers=headers,timeout=4,follow_redirects=False);r.raise_for_status();data=r.json()
        return (data,None) if data.get('model')==paper.MODEL and isinstance(data.get('account'),dict) else (None,'Endpoint không trả về dữ liệu hợp lệ.')
    except Exception:return (None,'Không kết nối được endpoint đã cấu hình.')


def render():
    st.subheader('🛡️ SURVIVAL 100 — TÀI KHOẢN MÔ PHỎNG ĐỘC LẬP')
    st.caption('Vốn giả định $100 · LONG / SHORT mô phỏng 1x, không vay · Không API key giao dịch · Không đặt lệnh thực · Không đòn bẩy. Worker chạy riêng khỏi trình duyệt.')
    col1,col2=st.columns(2)
    col1.link_button('Tải bộ phần mềm Windows',DOWNLOAD,use_container_width=True)
    col2.link_button('Hướng dẫn cài / đồng bộ web / chuyển máy',README,use_container_width=True)
    st.link_button('Cập nhật Windows V13 — Adaptive Research (giữ nguyên sổ và mẫu)',UPDATE)
    try:data=paper.read_snapshot()
    except Exception as e:st.warning('Không đọc được nhật ký cục bộ: '+str(e)[:120]);data=None
    origin='Worker cục bộ';remote=False;sync_message=None
    if data is None:
        data,sync_message=_public_snapshot();origin='Worker Windows · đồng bộ web';remote=True
    if not data:
        st.warning('CHƯA NHẬN DỮ LIỆU GIAO DỊCH — chưa xác nhận worker đang chạy. Bảng quét coin bên dưới vẫn hoạt động.')
        if sync_message:st.caption(sync_message)
        st.markdown('**Không cần token GitHub:** tải ZIP mới → SETUP_PAPER_WINDOWS.bat → ENABLE_PAPER_ONEDRIVE_SYNC.bat → RUN_PAPER_WORKER.bat. Chia sẻ duy nhất tệp Survival100-public.json (ai có link, chỉ xem) và gửi link để kết nối website một lần.')
        if not source_url():st.info('Chưa cấu hình link tệp cloud trên website. Khi đã có link chỉ xem, gửi link để kết nối.')
        else:st.caption('Đã cấu hình nguồn cloud; chờ tải tệp hợp lệ.')
        with st.expander('Đồng bộ qua GitHub (tùy chọn khi đã có token)'):
            st.caption('Chạy ENABLE_PAPER_WEB_SYNC.bat; không nhập token trên website.')
            st.link_button('Tạo token đồng bộ GitHub',TOKEN_URL)
        st.caption('Dữ liệu mô phỏng tóm tắt công khai; backup đầy đủ vẫn nằm trong tài khoản cloud riêng. Không có số dư/giao dịch giả được tạo ở website.')
        return
    a=data['account'];
    st.caption('Chiến lược '+('V10 Adaptive · tự chọn và kiểm chứng trước khi vào lệnh' if a.get('strategy_version')==10 else 'V9.7 · LONG giữ nguyên · ưu tiên SHORT sau pump' if a.get('strategy_version')==9 else 'V9.6 · spread động · xác nhận 2 cửa sổ dòng tiền' if a.get('strategy_version')==8 else 'V9.5 · Long/Short · lực mua/bán 60 giây · GTGD từ 100.000 USDT' if a.get('strategy_version')==7 else 'V9.4 · Bám xu hướng + lực mua 60 giây · GTGD từ 100.000 USDT' if a.get('strategy_version')==6 else 'V9.3 · ATR / xác nhận hồi phục / theo dõi sau đóng · GTGD từ 100.000 USDT' if a.get('strategy_version')==5 else 'V9.2 · GTGD 24h từ 100.000 USDT · Pre-pump / tăng tốc / tiếp diễn / hồi phục' if a.get('strategy_version')==4 else 'V2.1 (V9.1) · Pre-pump / tăng tốc / tiếp diễn / hồi phục · Thu thập cải tiến' if a.get('strategy_version')==3 else 'V2 · Pre-pump / tăng tốc / tiếp diễn / hồi phục' if a.get('strategy_version')==2 else 'V1 · worker chưa gửi dữ liệu bản mới'))
    if a.get('strategy_version')!=paper.STRATEGY_VERSION:st.warning('Worker chưa gửi bản ghi mô hình V10. Hãy cập nhật và khởi động lại worker; số dư và lịch sử được giữ nguyên.')
    now=int(time.time());heartbeat=data.get('ts',0);age=now-heartbeat;fresh=0<=age<=(360 if remote else 45);feed=a.get('feed',{})
    if remote:
        st.caption('Dữ liệu mô phỏng công khai từ máy chạy · tự làm mới khoảng 1–2 phút, có thể trễ do đồng bộ cloud · bản online chỉ là tóm tắt, không phải sổ gốc.')
        if data.get('synced_at'):st.caption('Đồng bộ lần cuối: '+stamp(data['synced_at'])+' VN')
        if sync_message:st.warning(sync_message)
    if fresh:
        st.success(f'{origin} · đã nhận dữ liệu {stamp(heartbeat)} VN ({age}s trước)')
    else:st.warning(f'DỮ LIỆU CŨ / MẤT KẾT NỐI ({stamp(heartbeat)} VN). Đây là bản ghi cuối, không xác nhận worker đang giao dịch.')
    if fresh and feed.get('ws'):
        st.info('ĐANG THEO DÕI / QUẢN LÝ VỊ THẾ' if a['positions'] else 'ĐANG THEO DÕI — chưa có vị thế đạt điều kiện mở lệnh / đang chờ dữ liệu')
    elif fresh:st.warning('Worker có heartbeat nhưng dữ liệu WebSocket chưa ổn định. Chưa mở lệnh mới nếu dữ liệu không đạt.')
    if not remote:
        if feed.get('web_sync_enabled'):
            if feed.get('web_sync_last'):st.caption(('Đã ghi file cloud (chưa xác nhận đã tải lên): ' if feed.get('web_sync_method')=='cloudfile' else 'Đồng bộ lên web: ')+stamp(feed['web_sync_last'])+' VN')
            elif not feed.get('web_sync_error'):st.caption('Đang chờ lần gửi đầu tiên lên web.')
            if feed.get('web_sync_error'):st.warning('Đồng bộ web: '+feed['web_sync_error'])
        else:st.info('Chưa bật đồng bộ website. Chạy ENABLE_PAPER_ONEDRIVE_SYNC.bat (không token) hoặc ENABLE_PAPER_WEB_SYNC.bat (GitHub token), rồi khởi động lại worker.')
    if not a.get('equity_complete'):st.warning('Có vị thế thiếu bid/ask mới. Equity là ước tính từ giá đã quan sát, không phải giá trị hiện hành.')
    if a.get('halt'):st.error(a.get('halt_reason') or 'Khóa bảo toàn vốn')
    elif a.get('daily_lock'):st.warning('Khóa mở vị thế trong ngày UTC; tiếp tục quản lý vị thế có giá mới.')
    if a.get('loss_pause_seconds'):st.warning(f"Tạm nghỉ mở lệnh mới sau 3 lệnh lỗ liên tiếp: còn {a['loss_pause_seconds']//60} phút. Vẫn kiểm chứng và quản lý vị thế.")
    cols=st.columns(4)
    cols[0].metric('Equity giả lập',f"${a['equity']:.3f}",f"{a['equity']-100:+.3f} USD")
    cols[1].metric('Tiền mặt',f"${a['cash']:.3f}")
    cols[2].metric('PnL đã chốt',f"${a['realized']:+.3f}")
    cols[3].metric('Sụt vốn từ đỉnh',f"{max(0,1-a['equity']/max(a['peak'],.0001))*100:.2f}%")
    cols=st.columns(4);cols[0].metric('Vị thế đang mở',len(a['positions']));cols[1].metric('Lệnh đã đóng',a['closed']);cols[2].metric('Phí giả lập',f"${a['fees']:.3f}");cols[3].metric('Funding đã ghi',f"${a['funding']:.3f}")
    st.caption(f"WS: {'đang nhận' if feed.get('ws') else 'chưa ổn định'} · Hợp đồng: {feed.get('universe',0)} · Coin trọng tâm: {len(feed.get('focus_coins',[]))} · Có đặc trưng: {feed.get('complete_features',0)} · {a.get('last_reason','')}")
    if feed.get('market_regime'):
        st.caption('Thị trường MEXC theo tỷ lệ coin giảm 24H: '+feed['market_regime']+' · Chỉ là trạng thái mô tả, không phải lệnh.')
    if feed.get('engine_revision') in (11,12,13,14,15):
        v111=feed.get('engine_revision') in (12,13,14,15)
        label={11:'V11',12:'V11.1',13:'V12',14:'V12.1',15:'V13'}[feed['engine_revision']]
        st.markdown(f'**{label} Research — tiến độ thu mẫu**')
        if feed['engine_revision']!=15:st.info('Worker chưa chạy V13; bản web không tự thay đổi worker Windows.')
        cols=st.columns(4)
        cols[0].metric('Coin trọng tâm / giới hạn',f"{len(feed.get('focus_coins',[]))}/{feed.get('focus_limit',0)}")
        cols[1].metric('Kiểm chứng đang chạy',f"{feed.get('pending_active',0)}/{feed.get('pending_limit',0)}")
        cols[2].metric('Đủ toàn bộ trường',feed.get('full_features',0))
        cols[3].metric('WS kết nối lại',feed.get('ws_reconnects',0))
        st.caption(str(feed.get('capacity_reason',''))+' · 18–40 coin tùy độ ổn định; không đổi chuẩn dự báo, vốn hoặc giới hạn vị thế.')
        recent=feed.get('research_24h',{})
        if recent:
            cols=st.columns(4)
            cols[0].metric('Tín hiệu phát 24H',recent.get('signals',0))
            cols[1].metric('Đã có kết quả',recent.get('completed',0))
            cols[2].metric('Bỏ lỡ vào',recent.get('missed',0))
            cols[3].metric('Thiếu chuỗi',recent.get('missing',0))
            st.caption('Tín hiệu V10 phát trong 24 giờ gần nhất, gồm các bản thu thập cũ và mới; tính một lần mỗi hồ sơ.')
        if v111:
            qcols=st.columns(4)
            qcols[0].metric('Dòng lệnh đủ thanh khoản',feed.get('quality_ready',0))
            qcols[1].metric('Coin tạm nhường suất',feed.get('quality_cooling',0))
            qcols[2].metric('Đã xoay coin yếu (phiên chạy)',feed.get('quality_rotations',0))
            own=feed.get('engine_24h',{})
            qcols[3].metric(f'Mẫu {label} đủ hồ sơ khi khớp',own.get('paired',0))
            st.caption('Coin đủ thanh khoản có giá mới, spread ≤0,5%, ≥20 deal và ≥1.500 USDT trong 3 phút. Chưa đồng nghĩa đạt tín hiệu.')
            if own:
                st.write(f'**Chỉ tín hiệu phát bằng bộ thu {label} trong 24H**')
                cols=st.columns(4)
                for col,metric_label,key in zip(cols,('Phát','Hoàn tất','Bỏ lỡ','Lãi ròng / lỗ ròng'),('signals','completed','missed','positive')):
                    col.metric(metric_label,f"{own.get('positive',0)} / {own.get('negative',0)}" if key=='positive' else own.get(key,0))
                st.caption('Không hồi tố phiên bản của dữ liệu cũ; mẫu đủ hồ sơ khi khớp không đồng nghĩa được chọn vào mọi cohort V10.')
                strategy=feed.get('engine_strategy_24h',{})
                if strategy:
                    st.dataframe(pd.DataFrame([{'Chiến lược':strategy_name(k),'Phát':v.get('signals',0),'Đo được':v.get('measured',0),'Đủ hồ sơ':v.get('paired',0),'Lãi':v.get('positive',0),'Lỗ':v.get('negative',0),'PnL TB %':v.get('mean_net_pct'),'PF':v.get('pf'),'Bỏ lỡ':v.get('missed',0)} for k,v in strategy.items()]),hide_index=True,use_container_width=True)
            with st.expander(f'{label} — Nguyên nhân bỏ lỡ điểm vào 24H'):
                all_miss=feed.get('entry_miss_24h',{});new_miss=feed.get('engine_miss_24h',{})
                if all_miss:
                    st.dataframe(pd.DataFrame([{'Nguyên nhân':paper.MISS_LABELS.get(k,k),'Tất cả V10':v,f'Riêng {label}':new_miss.get(k,0)} for k,v in all_miss.items()]),hide_index=True,use_container_width=True)
                else:st.caption('Chưa có tín hiệu bỏ lỡ trong cửa sổ này.')
                st.caption('Bỏ lỡ không phải lệnh thua; không gán lại nguyên nhân của bản ghi cũ.')
            with st.expander(f'{label} — Chẩn đoán dòng lệnh MEXC'):
                labels={'metadata':'Thiếu quy mô hợp đồng','schema':'Sai cấu trúc','fields':'Thiếu giá/khối lượng/hướng/thời gian','self_trade':'Tự khớp','flag':'Cờ M thiếu/sai','future':'Thời gian tương lai','before_sub':'Trước đăng ký','stale':'Quá trễ'}
                rejects=feed.get('flow_rejects',{})
                if rejects:st.dataframe(pd.DataFrame([{'Nguyên nhân':labels.get(k,k),'Bản tin bị loại':v} for k,v in rejects.items()]),hide_index=True,use_container_width=True)
                else:st.caption('Chưa ghi nhận loại bản tin trên các buffer đang theo dõi.')
                if not remote and feed.get('flow_detail'):
                    rows=[]
                    for c,d in feed['flow_detail'].items():
                        rows.append({'Coin':c,'Tuổi đăng ký (s)':d.get('age'),'Deal cuối cách (s)':d.get('last_age'),'Nhận':d.get('received',0),'Hợp lệ':d.get('accepted',0),'Loại':d.get('rejected',0),'Trùng':d.get('duplicates',0),'Lý do':d.get('reason')})
                    st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
                st.caption('Bộ đếm của các buffer hiện tại, reset khi đăng ký mới/kết nối lại; không phải tổng 24H.')
        with st.expander('Tại sao chưa tạo thêm mẫu?'):
            st.dataframe(pd.DataFrame([{'Trạng thái hiện tại':k,'Số coin':v} for k,v in feed.get('decision_counts',{}).items()]),hide_index=True,use_container_width=True)
            st.caption('Ảnh chụp trạng thái, không phải số mẫu độc lập; không cộng các lần làm mới.')
    else:st.info('Chưa nhận heartbeat V11/V11.1/V12/V12.1. Cài bản cập nhật Windows để tăng tốc thu mẫu.')
    if feed.get('engine_revision')==15:
        st.markdown('**V13 — Radar cục bộ từ ticker REST sẵn có**')
        guard=feed.get('v13_guard') or {}; coverage=guard.get('coverage') or {}
        gc=st.columns(4)
        gc[0].metric('Trạng thái',{'ready':'Đủ mẫu 5M','warming':'Đang làm nóng','stale':'Dữ liệu cũ'}.get(guard.get('state'),'Chờ'))
        gc[1].metric('Cặp / đủ 5M',f"{guard.get('universe',0)} / {coverage.get('5',0)}")
        gc[2].metric('Đủ 60M',coverage.get('60',0))
        gc[3].metric('Đủ Price Action',feed.get('v13_ready',0))
        # A previously synced snapshot must not look live after the worker disconnects.
        fresh=guard.get('ts') and 0<=time.time()-guard['ts']<=180
        if not fresh or guard.get('state')!='ready':st.warning('Chưa đủ snapshot mới; không suy diễn biến động từ dữ liệu thiếu.')
        elif guard.get('up') or guard.get('down'):
            st.dataframe(pd.DataFrame([{'Coin':r['coin'],'5M %':r['change_pct']} for r in guard.get('up',[])+guard.get('down',[])]),hide_index=True,use_container_width=True)
        st.caption('Mẫu quan sát từ worker; 5M dùng mốc gần 300 giây (±75 giây), không phải nến hay lệnh. Không gọi thêm API riêng, khoảng trống thời gian không được nội suy; lịch sử RAM làm nóng lại khi khởi động.')
    if feed.get('engine_revision') in (13,14,15):
        st.markdown(f'**{label} — MEXC Spot + Futures: nghiên cứu top gainer tự động**')
        d=feed.get('daily_research',{})
        states={'waiting':'Chờ dữ liệu MEXC ổn định','collecting':'Đang tải nến lịch sử','complete':'Đã hoàn thành lượt nghiên cứu','disk_low':'Tạm dừng nghiên cứu: còn dưới 2 GB trống','retry':'Đang chờ thử lại API'}
        cols=st.columns(3)
        cols[0].metric('Trạng thái',states.get(d.get('state'),'Chờ báo cáo'))
        cols[1].metric('Cặp đã xử lý',f"{d.get('done',0)}/{d.get('total',0)}")
        cols[2].metric('Cặp thiếu / lỗi',d.get('failed',0))
        st.caption('Nghiên cứu tự động 30 ngày nến UTC đã đóng; tối đa 60 cặp thanh khoản + 40 cặp nghiên cứu ca trên mỗi thị trường. Mẫu hiện niêm yết có thiên lệch sống sót. Không cộng vào mẫu giao dịch hay tự mở vị thế.')
        if not remote:
            from paper_gainers import read, SEED
            report=read(paper.DB.parent/'gainers_v12.json')
            with st.expander('Kết quả lịch sử — Top gainer, đối chứng và kiểm định ngoài mẫu',expanded=True):
                if report.get('panel'):
                    st.caption('Lần hoàn thành: '+stamp(report.get('generated_at'))+' VN. Top 5 trong panel và tăng ≥10% ngày; không phải top toàn sàn. Kiểm tra 70% ngày đầu / 30% cuối.')
                    summary=[]
                    for market,p in report['panel'].items():
                        b=p['test_baseline']; h=p.get('holdout') or {}
                        summary.append({'Thị trường':market,'Cặp panel':p['panel'],'Ngày đủ dữ liệu':p['valid_days'],'Tỷ lệ nền kiểm định %':b.get('precision_pct'),'Giả thuyết chọn':p.get('selected'),'Mẫu ngoài tập học':h.get('n',0),'Tỷ lệ đúng ngoài tập học %':h.get('precision_pct'),'Vượt nền nghiên cứu':p.get('research_pass',False)})
                    st.dataframe(pd.DataFrame(summary),hide_index=True,use_container_width=True)
                    for market,p in report['panel'].items():
                        st.write(market+' — các đợt tăng mạnh trong panel')
                        if p.get('winners'):
                            st.dataframe(pd.DataFrame([{**r,'prior':str(r.get('prior'))} for r in p['winners'][-30:]]),hide_index=True,use_container_width=True)
                        case=report.get('cases',{}).get(market,{})
                        st.caption(f"Nhóm ca riêng: {case.get('symbols',0)} cặp, {case.get('strong_days',0)} ngày-cặp tăng ≥10%; không dùng làm mẫu đối chứng.")
                        if case.get('events'):st.dataframe(pd.DataFrame([{**r,'prior':str(r.get('prior'))} for r in case['events'][-30:]]),hide_index=True,use_container_width=True)
                    st.caption('Proxy ngày tiếp theo vào giá mở, ra giá đóng, chi phí giả định 0,50%; không có spread/funding lịch sử. Tín hiệu lịch sử chỉ gợi ý ưu tiên theo dõi; không phải lãi/lỗ khớp lệnh. V12 vẫn phải vượt tập kiểm chứng báo giá tương lai.')
                else:st.info('Chưa có báo cáo nến hoàn chỉnh. Worker tự xử lý từng cặp khi nguồn dữ liệu ổn định.')
            with st.expander('Top gainer MEXC đã lưu trong GitHub trước nâng cấp'):
                rows=[]
                seed=read(SEED)
                for snap in seed.get('snapshots',[]):
                    for market in ('spot','futures'):
                        for r in snap.get(market,[])[:3]:
                            rows.append({'UTC':snap['collected_at_utc'],'Thị trường':market.upper(),'Coin':r['coin'],'Hạng':r['rank'],'Tăng 24H %':r['change24_pct']})
                if rows:st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
                st.caption('Ảnh chụp 24H lăn, không phải nến ngày. Spot đã sửa đơn vị tỷ lệ → %. Không suy ra lợi nhuận giao dịch.')
                comparison=seed.get('comparison',{})
                if comparison:
                    st.write('Đối chiếu nhóm top 10 tăng ≥10% với ảnh chụp trước 24–48 giờ')
                    counts=[]
                    for market,v in comparison.get('summary',{}).items():
                        counts.append({'Thị trường':market,'Quan sát ghép':v['n'],'Top đạt':v['hits'],'Trước đó -3% đến 15%':v['pre'],'Trong số đó thành top':v['preHits'],'Trước đó ≥15%':v['rise'],'Trong số đó thành top ':v['riseHits']})
                    st.dataframe(pd.DataFrame(counts),hide_index=True,use_container_width=True)
                    st.caption('Mỗi coin × ảnh chụp là một quan sát; không phải các mẫu độc lập. Chỉ coin có ở cả hai thời điểm, không có lệnh mô phỏng.')
        else:st.caption('Web nhận tiến độ rút gọn; bảng nghiên cứu chi tiết nằm tại dashboard Windows.')
    if feed.get('collector_revision',0)>=2:
        total=len(feed.get('focus_coins',[]))
        cols=st.columns(4)
        cols[0].metric('Nến mới',f"{feed.get('fresh_candles',0)}/{total}")
        cols[1].metric('Dòng lệnh 3M mới',f"{feed.get('flow_ready',0)}/{total}")
        cols[2].metric('Đủ các trường số liệu',f"{feed.get('full_features',0)}/{total}")
        cols[3].metric('Lần kết nối lại WS',feed.get('ws_reconnects',0))
        if not remote and feed.get('rest_error'):st.warning('REST đang thử lại; dữ liệu lỗi không được dùng để mở lệnh.')
        if not remote and feed.get('ws_subscription_error'):st.warning('WS báo lỗi đăng ký kênh. Xem nhật ký worker.')
        st.caption('Dòng lệnh quan sát có thể không đầy đủ; bản tin không ID được chống trùng theo thời gian/giá/khối lượng/hướng. Không dùng dữ liệu cũ để giao dịch.')
    if feed.get('backup_folder_configured'):
        st.caption('Backup cùng thư mục đồng bộ: '+stamp(feed.get('last_backup'))+' VN')
        if feed.get('backup_error') or feed.get('backup_failed'):st.warning('Backup gần nhất lỗi. Kiểm tra log trên máy Windows.')
    else:st.warning('Chưa cấu hình thư mục sao lưu cloud. Nếu ổ đĩa hỏng, tài khoản có thể mất.')
    curve=[x for x in data.get('curve',[]) if x.get('complete')]
    if curve:
        df=pd.DataFrame(curve);df['Giờ VN']=pd.to_datetime(df['ts'],unit='s',utc=True).dt.tz_convert(VN);st.line_chart(df.set_index('Giờ VN')[['equity','cash']])
    if data.get('side_stats'):
        st.markdown('**Hiệu quả đã đóng theo chiều**')
        st.dataframe(pd.DataFrame([{'Chiều':side,'Lệnh đóng':r['closed'],'Tỷ lệ PnL dương %':round(r['wins']/r['closed']*100,2) if r['closed'] else None,'PnL ròng USDT':round(r['net_usdt'],4)} for side,r in data['side_stats'].items()]),hide_index=True,use_container_width=True)
    adaptive=a.get('adaptive_summary')
    if adaptive:
        st.markdown('**V10 Adaptive — kiểm chứng trước khi phân bổ vốn**')
        groups=adaptive.get('groups',[])
        counts={k:sum(r['stage']==k for r in groups) for k in ('collect','validate','active')}
        c=st.columns(4)
        # Display the policy actually reported by the worker, not the web code version.
        policy=adaptive.get('policy',{})
        target=policy.get('target_win',.75);lower=policy.get('min_lower',.60)
        c[0].metric('Mục tiêu PnL dương',f'{target:.0%}')
        c[1].metric('Đang thu mẫu',counts['collect'])
        c[2].metric('Kiểm chứng tương lai',counts['validate'])
        c[3].metric('Đạt cổng vào lệnh',counts['active'])
        if adaptive.get('frozen'):st.info('Đã khóa thay đổi cấu hình; tự ngừng nhóm suy giảm vẫn hoạt động.')
        if not counts['active']:st.warning('Chỉ chạy dự báo kiểm chứng, giữ tiền mặt; chưa nhóm nào đủ bằng chứng để phân bổ vốn.')
        st.caption(f'Từng chiến lược × trạng thái thị trường: tối thiểu 40 mẫu học và 40 mẫu tương lai, mỗi tập ≥5 ngày, ≥8 coin, tỷ lệ lời ≥{target:.0%}, giới hạn tin cậy dưới ≥{lower:.0%}, PnL ròng TB ≥0,10% và profit factor ≥1,3. Không phải xác suất thắng được bảo đảm.')
        if adaptive.get('compact_profiles'):st.caption('Bản web rút gọn bộ lọc để giới hạn dung lượng. Dashboard Windows có đầy đủ dữ liệu.')
        def percent(v):return round(v*100,1) if isinstance(v,(int,float)) else None
        rows=[]
        for g in groups:
            strategy,_,regime=g['group'].partition('|')
            training=(g.get('training') if g['stage']!='collect' else None) or max(g.get('training_profiles',{}).values(),key=lambda m:m.get('n',0),default={})
            validation=g.get('validation') or {}
            monitor=g.get('monitor') or {}
            actual=g.get('actual') or {}
            rows.append({'Chiến lược':strategy_name(strategy),'Thị trường':regime,'Trạng thái':{'collect':'Thu mẫu','validate':'Kiểm chứng mới','active':'Đã đạt'}[g['stage']],
                         'Bộ lọc':{**paper.adaptive_model.PROFILE_NAMES,**paper.adaptive_model.V12_PROFILE_NAMES,**paper.adaptive_model.V13_PROFILE_NAMES}.get(g.get('profile')),'Mẫu học':training.get('n',0),'Lời học %':percent(training.get('win_rate')),'PnL TB học %':training.get('mean'),'Ngày học':training.get('days',0),'Coin học':training.get('coins',0),'Thiếu chuỗi học %':percent(training.get('censor')),'Mẫu tương lai':validation.get('n',0),'Lời tương lai %':percent(validation.get('win_rate')),
                         'Cận dưới %':percent(validation.get('lower')),'PnL TB tương lai %':validation.get('mean'),'PF tương lai':validation.get('pf'),
                         'Lời theo dõi %':percent(monitor.get('win_rate')),'Lệnh sổ gần nhất (≤10)':actual.get('n',0),'PnL các lệnh đó USD':actual.get('net_usdt'),'Lý do':g.get('reason')})
        if rows:st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
        else:st.info('Đang chờ tín hiệu có đủ dữ liệu để bắt đầu thu mẫu; chưa tạo thành tích giả.')
        with st.expander('So sánh các bộ lọc trên từng nhóm (không đếm lặp thành mẫu mới)'):
            profiles=[]
            for g in groups:
                for name,m in g.get('training_profiles',{}).items():
                    profiles.append({'Nhóm':g['group'],'Bộ lọc':name,'Mẫu đo được':m.get('n',0),'Lãi':m.get('wins',0),
                                     'Lời %':percent(m.get('win_rate')),'PnL TB %':m.get('mean'),'PF':m.get('pf'),
                                     'Ngày UTC':m.get('days'),'Coin':m.get('coins'),'Thiếu chuỗi %':percent(m.get('censor'))})
            if profiles:st.dataframe(pd.DataFrame(profiles),hide_index=True,use_container_width=True)
            else:st.caption('Chưa có dữ liệu học.')
        if feed.get('engine_revision')==15:
            with st.expander('V13 — Challenger Price Action kiểm chứng tương lai',expanded=True):
                rows=[]
                for g in groups:
                    sh=g.get('v13_shadow') or {}
                    m=sh.get('validation') or sh.get('training') or max((sh.get('reports') or {}).values(),key=lambda x:x.get('n',0),default={})
                    rows.append({'Nhóm':g['group'],'Trạng thái':sh.get('stage'),'Ứng viên':sh.get('profile'),'Mẫu':m.get('n',0),'Ngày':m.get('days',0),'Coin':m.get('coins',0),'PnL stress %':m.get('stress_mean'),'Vượt chuẩn % điểm':m.get('edge_vs_standard'),'Lý do':sh.get('reason')})
                if rows:st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
                else:st.caption('Chưa có mẫu V13.')
                st.caption('Ứng viên mới: 60 mẫu, 10 ngày, 12 coin, 20 khung giờ riêng mỗi tập; vẫn giữ chuẩn V12.1 và thêm stress chi phí 0,15 điểm %. Chỉ đổi bộ lọc giả lập nếu kiểm chứng tương lai vượt chuẩn cùng nhóm; không đổi vốn, stop hay đòn bẩy.')
        if adaptive.get('events'):
            with st.expander('Nhật ký tự điều chỉnh V10'):
                st.dataframe(pd.DataFrame([{'Giờ VN':stamp(e['ts']),'Nhóm':e['group'],'Quyết định':{'select':'Chọn để kiểm chứng','activate':'Cho phép vốn thấp','disable':'Ngừng nhóm','renew':'Tái xác nhận','policy':'Đổi chuẩn'}.get(e['action'],e['action']),'Lý do':e['reason']} for e in reversed(adaptive['events'])]),hide_index=True,use_container_width=True)
        st.caption('Kiểm tra gần nhất: '+stamp(adaptive.get('reviewed_at'))+' VN. Báo cáo sổ bên dưới không gộp dự báo kiểm chứng vào số dư.')
    if not remote:
        with st.expander('Backtest V11 — nghiên cứu OHLCV riêng (30–90 ngày)'):
            st.caption('Chạy RUN_PAPER_RESEARCH.bat trong thư mục cài đặt; mặc định 30 ngày. Không dùng kết quả lịch sử để mở vị thế hoặc cộng vào mẫu V10.')
            try:
                # Local-only report; no upload or trading access.
                report=json.loads(RESEARCH_REPORT.read_text(encoding='utf-8'))
                if report.get('kind')!='ohlcv_proxy_only':raise ValueError('unknown report')
                st.caption(f"Nguồn: {report.get('source','')} · {stamp(report['start'])} – {stamp(report['end'])} VN · chi phí giả định {report['cost_pct']}%")
                st.warning('Chỉ là proxy nến 5M, không có CVD/OI/spread/funding lịch sử; không đồng nghĩa backtest V10. Không đảm bảo kết quả tương lai.')
                st.dataframe(pd.DataFrame(report['results']),hide_index=True,use_container_width=True)
                st.dataframe(pd.DataFrame([{'Coin':k,**v} for k,v in report['coverage'].items()]),hide_index=True,use_container_width=True)
                if report.get('errors'):st.warning('Một số dữ liệu không tải được: '+', '.join(report['errors']))
            except (OSError,ValueError,KeyError,TypeError):st.caption('Chưa có báo cáo hợp lệ. Chạy tác vụ nghiên cứu để tạo.')
    alerts=[r for r in a.get('decisions',[]) if r.get('alert') and 0<=heartbeat-(r.get('observed_ts') or 0)<=60]
    if alerts:
        st.markdown('**Radar tăng/giảm độc lập — không phải lệnh vào**')
        st.dataframe(pd.DataFrame([{'Coin':r['coin'],'Cảnh báo':r['alert'],'24H %':r.get('change24'),'3M %':r.get('r3'),'5M %':r.get('r5'),'Spread %':r.get('spread'),'Pump trước đỉnh %':r.get('pump_rise_pct'),'Giảm từ đỉnh %':r.get('pump_drawdown_pct'),'Giới hạn động %':r.get('spread_limit_pct'),'Quyết định':r.get('status'),'Lý do':r.get('reason')} for r in alerts]),hide_index=True,use_container_width=True)
    st.caption('SHORT sau pump: đỉnh tăng ≥8% từ đáy trước đó trong 60 phút hoặc 24H tăng ≥15%; cần phá hỗ trợ và lực bán ≥60% ở hai cửa sổ. Không bán đuổi khi giảm sâu. Đây là giả thuyết kiểm chứng riêng, chưa phải xác suất thắng.')
    tabs=st.tabs(['Ứng viên / Dự báo','Vị thế giả lập','Giao dịch đã đóng','Kiểm chứng dự báo','Nhật ký quyết định','Sau đóng lệnh'])
    with tabs[0]:
        rows=[]
        for c in a.get('candidates',[]):
            f=c.get('features') or {};cal=c.get('calibration') or {}
            rows.append({'Coin':c['coin'],'Chiều':paper.direction(c),'Chiến lược':strategy_name(c.get('strategy')),'Điểm /100':c['score'],'Mua chủ động %':round(100*f['buy_share'],2) if f.get('buy_share') is not None else None,'CVD 3M USDT':f.get('cvd_usdt'),'Mua 60s USDT':f.get('buy_usdt60'),'Mua 60s trước USDT':f.get('prev_buy_usdt60'),'Bán 60s USDT':f.get('sell_usdt60'),'Bán 60s trước USDT':f.get('prev_sell_usdt60'),'1M %':f.get('r1'),'60M %':f.get('r60'),'Pump trước đỉnh %':f.get('pump_rise_pct'),'Giảm từ đỉnh %':f.get('pump_drawdown_pct'),'ATR 1M %':f.get('atr_pct'),'RVOL 5M':f.get('rvol'),'OI 5M %':f.get('oi5'),'Spread %':f.get('spread'),'Mẫu kiểm chứng':cal.get('n'),'Tần suất mục tiêu %':cal.get('rate'),'Lý do':c['reason']})
        if rows:st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
        else:st.info('Chưa có ứng viên có đủ dữ liệu mới và điểm >=70. Không ép tạo lệnh.')
        st.caption('Tần suất có điều kiện chỉ hiện sau ít nhất 25 mẫu đã đo cùng nhóm điểm. Chưa phải xác suất đã hiệu chỉnh ngoài mẫu; dữ liệu WS CVD là phần giao dịch thu được, không cam kết đầy đủ toàn sàn.')
    with tabs[1]:
        rows=[]
        for c,p in a['positions'].items():
            est=paper.position_pnl(p,p['mark'])
            h=p.get('hold_state') or {}
            policy=p.get('exit_policy') or {}
            rows.append({'Coin':c,'Chiều':paper.direction(p),'Trạng thái giữ':h.get('reason') or ('Chờ đánh giá dòng tiền' if policy.get('trend_follow') else 'Quy tắc phiên bản cũ'),'Mua 60s USDT':h.get('buy_usdt60'),'Mua 60s trước USDT':h.get('prev_buy_usdt60'),'Bán 60s USDT':h.get('sell_usdt60'),'Bán 60s trước USDT':h.get('prev_sell_usdt60'),'Bán thay đổi %':round((h['sell_ratio60']-1)*100,2) if h.get('sell_ratio60') is not None else None,'Mua thay đổi %':round((h['buy_ratio60']-1)*100,2) if h.get('buy_ratio60') is not None else None,'Đỉnh PnL %':round(p['peak_net']*100,3) if p.get('peak_net',-1)>-1 else None,'Sàn bảo vệ %':round(h['profit_floor']*100,3) if h.get('profit_floor') is not None else None,'Chiến lược':strategy_name(p.get('strategy')),'Mở VN':stamp(p['opened']),'Giá vào':p['entry'],'Giá thoát quan sát':p['mark'],'Vốn USDT':p['notional'],'PnL ước tính USDT':est,'Giờ mark VN':stamp(p['mark_ts']),'Chế độ':p['mode'],'Điểm':p['score'],'Stop ròng %':round((p.get('exit_policy') or {}).get('stop',paper.STOP)*100,3),'Giữ cơ sở (phút)':(p.get('exit_policy') or {}).get('base_hold',paper.MAX_HOLD)//60,'Mốc thoát nếu chưa xác nhận (phút)':(p.get('exit_policy') or {}).get('max_hold',paper.MAX_HOLD)//60})
        if rows:st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
        else:st.info('Không có vị thế mở.')
        st.caption('V9.7: LONG và SHORT theo xu hướng giữ quy tắc V9.6. SHORT sau pump xét gãy EMA5/10 và hỗ trợ, không cần 60M âm; thoát khi hồi phục, lực bán yếu ≥15 giây hoặc chạm bảo vệ rủi ro.')
    with tabs[2]:
        recent=data.get('trades',[])[:20]
        if recent:
            net=sum(t.get('net_usdt',0) for t in recent);fees=sum(t.get('fee_in',0)+t.get('fee_out',0) for t in recent)
            wins=sum(t.get('net_usdt',0)>0 for t in recent);losses=sum(t.get('net_usdt',0)<0 for t in recent)
            st.markdown(f'**{len(recent)} lệnh đóng gần nhất:** {wins} lời · {losses} lỗ · PnL ròng {net:+.4f} USDT · phí {fees:.4f} USDT')
            st.caption('PnL đã trừ phí, trượt giá mô hình, spread qua bid/ask và funding. Không trừ phí lần thứ hai. Chưa đủ mẫu để kết luận lợi thế.')
        report=data.get('trade_report',[])
        if report:
            grouped={}
            for r in report:
                key=(r['strategy_version'],r['side'],r['strategy'])
                totals=grouped.setdefault(key,{'closed':0,'wins':0,'net':0.,'profit':0.,'loss':0.})
                totals['closed']+=r['closed'];totals['wins']+=r['wins'];totals['net']+=r['net_usdt']
                totals['profit']+=r.get('gross_wins',0.);totals['loss']+=r.get('gross_losses',0.)
            st.markdown('**Hiệu quả theo phiên bản và chiến lược**')
            st.dataframe(pd.DataFrame([{'Mã phiên bản':v,'Chiều':side,'Chiến lược':strategy_name(key),'Đóng':r['closed'],'Tỷ lệ lời %':round(100*r['wins']/r['closed'],2) if r['closed'] else None,'PnL ròng USDT':round(r['net'],4),'PnL TB/lệnh':round(r['net']/r['closed'],4) if r['closed'] else None,'Profit factor':round(r['profit']/r['loss'],2) if r['loss']>0 else None} for (v,side,key),r in grouped.items()]),hide_index=True,use_container_width=True)
            if remote:st.caption('Tổng hợp từ các nhóm đã đồng bộ (tối đa 30), có thể thiếu lịch sử; số liệu đầy đủ trên máy tính.')
            with st.expander('Phân tích nguyên nhân và hiệu quả theo phiên bản / chiều / chiến lược'):
                rr=pd.DataFrame([{'Phiên bản mã':r['strategy_version'],'Chiều':r['side'],'Chiến lược':strategy_name(r['strategy']),'Lý do đóng':r['reason'],'Lệnh':r['closed'],'Lời':r['wins'],'PnL ròng USDT':round(r['net_usdt'],4),'Phí':round(r['fees'],4),'Funding':round(r['funding'],6),'Trả lại từ đỉnh TB (điểm %)':round(r['giveback_sum_pct']/r['peak_samples'],3) if r['peak_samples'] else None} for r in report])
                st.dataframe(rr,hide_index=True,use_container_width=True)
                if remote:st.caption('Tóm tắt web tối đa 30 nhóm; bảng trên máy tính bao gồm toàn bộ nhóm đã lưu.')
        rows=[{'Coin':p['coin'],'Chiều':paper.direction(p),'Chiến lược':strategy_name(p.get('strategy')),'Mở VN':stamp(p['opened']),'Đóng VN':stamp(p['closed_at']),'Điểm':p['score'],'Giá vào':p['entry'],'Giá ra':p['exit'],'Vốn':p['notional'],'PnL ròng USD':p['net_usdt'],'PnL %':p['net_pct'],'Phí':p['fee_in']+p['fee_out'],'Funding mô hình':p['funding_usdt'],'Stop ròng %':round((p.get('exit_policy') or {}).get('stop',paper.STOP)*100,3),'Đỉnh PnL %':round(p['peak_net']*100,3) if p.get('peak_net',-1)>-1 else None,'Spread vào %':p.get('entry_spread_pct'),'Giới hạn spread %':p.get('spread_limit_pct'),'Spread ra %':p.get('exit_spread_pct'),'PnL thấp nhất %':round(p['worst_net']*100,3) if p.get('worst_net') is not None else None,'Phiên bản':p.get('strategy_version',1),'Hồ sơ V10':p.get('adaptive_profile'),'Nhóm V10':p.get('adaptive_group'),'Lý do đóng':p['exit_reason']} for p in data.get('trades',[])]
        if rows:
            df=pd.DataFrame(rows);st.dataframe(df,hide_index=True,use_container_width=True,column_config={k:st.column_config.NumberColumn(format='%.8f') for k in ('Giá vào','Giá ra')});st.download_button('Xuất giao dịch giả lập (CSV)',df.to_csv(index=False).encode('utf-8-sig'),'survival100_trades.csv','text/csv',key='survival_export')
        else:st.info('Chưa có lệnh đóng; không tạo số liệu thành tích giả.')
    with tabs[3]:
        counts=data.get('forecast_counts',{});st.write('**Kết quả tích lũy:**',counts)
        stats=data.get('strategy_stats',[])
        if stats:
            quality=[]
            for r in stats:
                if 'measured' not in r:continue
                measured=r['measured']
                quality.append({'Chiến lược':strategy_name(r.get('strategy')),'Phiên bản':r.get('strategy_version'),
                                'Hoàn tất':measured,'Lãi ròng > 0':r.get('positive',0),'Lỗ ròng':r.get('negative',0),'Hòa vốn':r.get('flat',0),
                                'Lãi ròng %':round(100*r.get('positive',0)/measured,1) if measured else None,
                                'PnL TB %':r.get('mean_net_pct'),'PF':r.get('pf'),
                                'Thiếu chuỗi':r.get('missing_gap',0),'Bỏ lỡ giá':r.get('missed_entry',0)})
            if quality:
                st.markdown('**Chất lượng dự báo hoàn tất — lãi/lỗ ròng thật sự trong mô phỏng**')
                st.dataframe(pd.DataFrame(quality),hide_index=True,use_container_width=True)
                st.caption('Không đạt +2,2% không đồng nghĩa lỗ. Thiếu chuỗi và bỏ lỡ giá không tính thắng/thua; không gộp phiên bản hoặc bộ lọc trùng nhau.')
                exits=[{'Chiến lược':strategy_name(r.get('strategy')),'Phiên bản':r.get('strategy_version'),
                        'Trạng thái thoát':kind,'Mẫu lỗ':count}
                       for r in stats for kind,count in r.get('loss_by_exit',{}).items()]
                with st.expander('Các mẫu bị lỗ — phân loại theo lý do thoát'):
                    if exits:st.dataframe(pd.DataFrame(exits),hide_index=True,use_container_width=True)
                    else:st.caption('Chưa có mẫu lỗ đã phân loại.')
                    st.caption('Trạng thái thoát không chứng minh nguyên nhân thị trường; hãy xem nhật ký từng tín hiệu.')
            summary=[{'Chiều':paper.direction(r),'Chiến lược':strategy_name(r.get('strategy')),'Phiên bản':r.get('strategy_version',1),'Kết quả ≥2,2%':r.get('target_net',r.get('target',0)),'Stop':r.get('stop',0),'Trailing cũ':r.get('trail',0),'Thoát dòng tiền':r.get('flow_exit',0),'Bảo vệ lợi nhuận':r.get('protect',0),'Thiếu dữ liệu quản lý':r.get('data_exit',0),'Hết hạn':r.get('timeout',0),'Bỏ lỡ giá':r.get('missed_entry',0),'Thiếu chuỗi':r.get('missing_gap',0),'Đang kiểm chứng':r.get('open',0)+r.get('queued',0)} for r in stats]
            st.dataframe(pd.DataFrame(summary),hide_index=True,use_container_width=True)
        rows=[{'Coin':f['coin'],'Chiều':paper.direction(f),'Chiến lược':strategy_name(f.get('strategy')),'Phiên bản':f.get('strategy_version',1),'Nhóm V10':f.get('adaptive_group'),'Bộ lọc đạt khi khớp':', '.join(f.get('adaptive_profiles') or []),'Quyết định vào':f.get('entry_decision'),'Bộ thu':{11:'V11',12:'V11.1',13:'V12',14:'V12.1',15:'V13'}.get(f.get('collector_engine'),'Chưa ghi phiên bản'),'Spread lúc bỏ lỡ %':f.get('miss_spread_pct'),'Giá lệch lúc bỏ lỡ %':f.get('miss_price_move_pct'),'Báo VN':stamp(f['signal_ts']),'Điểm':f['score'],'Kết quả':f['status'],'PnL mô phỏng %':f.get('return_pct'),'Đã mở vị thế giả lập':f.get('paper_opened',False),'Số mẫu lúc báo':f.get('calibration',{}).get('n')} for f in data.get('forecasts',[])]
        if rows:st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
        if remote:st.caption('Website hiển thị tối đa 100 giao dịch và 100 dự báo gần nhất (có thể ít hơn do giới hạn kích thước); chỉ số tổng hợp vẫn tính toàn bộ sổ.')
        st.caption('V9.6–V10: +2,2% ròng là mốc đánh giá, không phải lệnh chốt tự động; bảo vệ lợi nhuận bắt đầu tại +1,5% ròng. V9.4–V9.5 áp dụng mức cũ. Đếm tần suất theo lợi nhuận ròng khi kết thúc kiểm chứng. V9.3 trở về trước giữ quy tắc cũ. Mất chuỗi >40 giây: missing_gap, không tính thắng/thua. Điểm không phải xác suất thắng.')
    with tabs[4]:
        def display_decisions(records):
            return pd.DataFrame([{'Giờ VN':stamp(r.get('ts') or heartbeat),'Coin':r.get('coin'),'Chiều':paper.direction(r) if r.get('strategy') else '—','24h %':r.get('change24'),'3M %':r.get('r3'),'5M %':r.get('r5'),'GTGD 24h USDT':r.get('turnover'),'Nhóm':strategy_name(r.get('strategy')) if r.get('strategy') else '—','Điểm':r.get('score'),'Cảnh báo':r.get('alert'),'Spread %':r.get('spread'),'Pump trước đỉnh %':r.get('pump_rise_pct'),'Giảm từ đỉnh %':r.get('pump_drawdown_pct'),'Giới hạn động %':r.get('spread_limit_pct'),'Trạng thái':r.get('status'),'Lý do':r.get('reason')} for r in records])
        decisions=a.get('decisions',[])
        if decisions:
            st.caption('Coin trọng tâm, top tăng/giảm 24h và biến động gần đây. Ngoài trọng tâm không có nghĩa là đã kiểm tra đủ điều kiện vào lệnh.')
            st.dataframe(display_decisions(decisions),hide_index=True,use_container_width=True)
        else:st.info('Chưa nhận nhật ký quyết định V2 từ worker.')
        if not remote and data.get('decision_log'):
            with st.expander('Lịch sử quyết định (mẫu mỗi 5 phút)'):
                st.dataframe(display_decisions(data['decision_log']),hide_index=True,use_container_width=True)
        st.caption('V10/V11 chỉ thu mẫu thích nghi khi đạt ít nhất hồ sơ 85+ và điều kiện dòng lệnh, kể cả ở báo giá tiếp theo. Điểm ≥70 chỉ là ứng viên; không ép giao dịch.')
    with tabs[5]:
        rows=[]
        # Review observed exit-relative moves, not counterfactual PnL.
        for t in data.get('trades',[]):
            post=t.get('post_exit')
            row={'Coin':t['coin'],'Chiều':paper.direction(t),'Đóng VN':stamp(t['closed_at']),'Lý do':t['exit_reason'],'PnL đã chốt %':round(t['net_pct'],4)}
            for mins in paper.POST_MINUTES:
                pt=(post or {}).get('points',{}).get(str(mins))
                row[f'{mins}M từ giá thoát %']=round(pt['exit_pct'],4) if pt else ('Chưa theo dõi' if not post else 'Chờ' if heartbeat<t['closed_at']+mins*60+paper.POST_TOLERANCE else 'Thiếu báo giá')
            row['Cao nhất quan sát %']=round(post['high_pct'],4) if post and post.get('samples') else None
            row['Thấp nhất quan sát %']=round(post['low_pct'],4) if post and post.get('samples') else None
            row['Mẫu']=post.get('samples',0) if post else None
            row['Khoảng trống lớn nhất (s)']=post.get('max_gap') if post else None
            rows.append(row)
        if rows:st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
        else:st.info('Chưa có giao dịch đóng.')
        st.caption('Đo tại báo giá mới đầu tiên từ +15/30/60/120 phút (trễ tối đa 60 giây). Không hồi tố lệnh cũ; thiếu báo giá được đánh dấu rõ. Cực trị chỉ trên mẫu quan sát, không phải số lãi có thể đạt.')
    st.caption('Mô hình: phí 0,05% mỗi chiều, bid/ask quan sát, trượt giá thêm 0,08% mỗi chiều, funding dự phòng mô hình (không khẳng định phí khớp/settlement thật). Giới hạn 2 vị thế, tổng phơi nhiễm 40%, khóa ngày 2,5%, khóa bảo toàn khi drawdown >=10%. SHORT dự phòng vốn 1x, không cộng tiền bán vào vốn; giá tăng ngược có thể mất toàn bộ vốn phân bổ. Giá nhảy gap vẫn có thể lỗ vượt ngưỡng stop; PnL SHORT mô hình giới hạn ở tài sản ký quỹ giả lập.')

