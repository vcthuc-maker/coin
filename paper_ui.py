"""Read-only Streamlit view. A web session NEVER starts a paper worker or creates an account."""
import os,time
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st
import paper_survival as paper
VN=ZoneInfo('Asia/Ho_Chi_Minh')
DOWNLOAD='https://github.com/vcthuc-maker/coin/archive/refs/heads/main.zip'
README='https://github.com/vcthuc-maker/coin/blob/main/SURVIVAL100_WINDOWS.md'

def stamp(t):return datetime.fromtimestamp(t,VN).strftime('%d/%m %H:%M:%S') if t else '—'

def local_active():
    try:
        if not paper.DB.exists():return False
        with paper.connect() as db:a=paper.load_account(db)
        return 0<=time.time()-a.get('heartbeat',0)<=120
    except Exception:return False

def _public_snapshot():
    # Optional future always-on server; only user-configured HTTPS read endpoint.
    url=os.getenv('PAPER_SNAPSHOT_URL','')
    if not url.startswith('https://'):return None
    try:
        import httpx
        headers={};token=os.getenv('PAPER_READ_TOKEN')
        if token:headers['Authorization']='Bearer '+token
        r=httpx.get(url,headers=headers,timeout=4,follow_redirects=False);r.raise_for_status();data=r.json()
        return data if data.get('model')==paper.MODEL and isinstance(data.get('account'),dict) else None
    except Exception:return None


def render():
    st.subheader('🛡️ SURVIVAL 100 — TÀI KHOẢN MÔ PHỎNG ĐỘC LẬP')
    st.caption('Vốn giả định $100 · Không API key giao dịch · Không đặt lệnh thực · Không đòn bẩy. Worker chạy riêng khỏi trình duyệt.')
    col1,col2=st.columns(2)
    col1.link_button('Tải bộ phần mềm Windows',DOWNLOAD,use_container_width=True)
    col2.link_button('Hướng dẫn cài / chuyển máy / sao lưu',README,use_container_width=True)
    try:data=paper.read_snapshot()
    except Exception as e:st.warning('Không đọc được nhật ký cục bộ: '+str(e)[:120]);data=None
    origin='Worker cục bộ'
    if data is None:data=_public_snapshot();origin='Worker máy chủ đã cấu hình'
    if not data:
        st.info('Chưa nhận được heartbeat tài khoản. Website công khai không thể tự nhìn thấy dữ liệu trên máy Windows. Cài và chạy RUN_PAPER_WORKER.bat; mở RUN_PAPER_DASHBOARD.bat để theo dõi trên máy. Khi chuyển máy, dùng RESTORE_PAPER_WINDOWS.bat cùng thư mục cloud đã đồng bộ.')
        return
    a=data['account'];now=int(time.time());heartbeat=data.get('ts',0);fresh=0<=now-heartbeat<=45;feed=a.get('feed',{})
    if fresh:st.success(f'{origin} · heartbeat {stamp(heartbeat)} VN ({now-heartbeat}s)')
    else:st.warning(f'Worker đã cũ / ngừng báo ({stamp(heartbeat)} VN). Số liệu là ảnh chụp lịch sử, không suy diễn giao dịch đang hoạt động.')
    if not a.get('equity_complete'):st.warning('Có vị thế thiếu bid/ask mới. Equity là ước tính từ giá đã quan sát, không phải giá trị hiện hành.')
    if a.get('halt'):st.error(a.get('halt_reason') or 'Khóa bảo toàn vốn')
    elif a.get('daily_lock'):st.warning('Khóa mở vị thế trong ngày UTC; tiếp tục quản lý vị thế có giá mới.')
    cols=st.columns(4)
    cols[0].metric('Equity giả lập',f"${a['equity']:.3f}",f"{a['equity']-100:+.3f} USD")
    cols[1].metric('Tiền mặt',f"${a['cash']:.3f}")
    cols[2].metric('PnL đã chốt',f"${a['realized']:+.3f}")
    cols[3].metric('Sụt vốn từ đỉnh',f"{max(0,1-a['equity']/max(a['peak'],.0001))*100:.2f}%")
    cols=st.columns(4);cols[0].metric('Vị thế đang mở',len(a['positions']));cols[1].metric('Lệnh đã đóng',a['closed']);cols[2].metric('Phí giả lập',f"${a['fees']:.3f}");cols[3].metric('Funding đã ghi',f"${a['funding']:.3f}")
    st.caption(f"WS: {'đang nhận' if feed.get('ws') else 'chưa ổn định'} · Hợp đồng: {feed.get('universe',0)} · Coin trọng tâm: {len(feed.get('focus_coins',[]))} · Có đặc trưng: {feed.get('complete_features',0)} · {a.get('last_reason','')}")
    if feed.get('backup_folder_configured'):
        st.caption('Backup cùng thư mục đồng bộ: '+stamp(feed.get('last_backup'))+' VN')
        if feed.get('backup_error'):st.warning('Backup gần nhất lỗi: '+feed['backup_error'])
    else:st.warning('Chưa cấu hình thư mục sao lưu cloud. Nếu ổ đĩa hỏng, tài khoản có thể mất.')
    curve=[x for x in data.get('curve',[]) if x.get('complete')]
    if curve:
        df=pd.DataFrame(curve);df['Giờ VN']=pd.to_datetime(df['ts'],unit='s',utc=True).dt.tz_convert(VN);st.line_chart(df.set_index('Giờ VN')[['equity','cash']])
    tabs=st.tabs(['Ứng viên / Dự báo','Vị thế giả lập','Giao dịch đã đóng','Kiểm chứng dự báo'])
    with tabs[0]:
        rows=[]
        for c in a.get('candidates',[]):
            f=c.get('features') or {};cal=c.get('calibration') or {}
            rows.append({'Coin':c['coin'],'Điểm /100':c['score'],'Mua chủ động %':round(100*f['buy_share'],2) if f.get('buy_share') is not None else None,'CVD 3M USDT':f.get('cvd_usdt'),'RVOL 5M':f.get('rvol'),'OI 5M %':f.get('oi5'),'Spread %':f.get('spread'),'Mẫu kiểm chứng':cal.get('n'),'Tần suất mục tiêu %':cal.get('rate'),'Lý do':c['reason']})
        if rows:st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
        else:st.info('Chưa có ứng viên có đủ dữ liệu mới và điểm >=70. Không ép tạo lệnh.')
        st.caption('Tần suất có điều kiện chỉ hiện sau ít nhất 25 mẫu đã đo cùng nhóm điểm. Chưa phải xác suất đã hiệu chỉnh ngoài mẫu; dữ liệu WS CVD là phần giao dịch thu được, không cam kết đầy đủ toàn sàn.')
    with tabs[1]:
        rows=[]
        for c,p in a['positions'].items():
            est=p['qty']*p['mark']*(1-paper.FEE)-p['notional']-p['fee_in']-p['funding_usdt']
            rows.append({'Coin':c,'Mở VN':stamp(p['opened']),'Giá vào':p['entry'],'Giá thoát quan sát':p['mark'],'Vốn USDT':p['notional'],'PnL ước tính USDT':est,'Giờ mark VN':stamp(p['mark_ts']),'Chế độ':p['mode'],'Điểm':p['score']})
        if rows:st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
        else:st.info('Không có vị thế mở.')
    with tabs[2]:
        rows=[{'Coin':p['coin'],'Mở VN':stamp(p['opened']),'Đóng VN':stamp(p['closed_at']),'Điểm':p['score'],'Giá vào':p['entry'],'Giá ra':p['exit'],'Vốn':p['notional'],'PnL ròng USD':p['net_usdt'],'PnL %':p['net_pct'],'Phí':p['fee_in']+p['fee_out'],'Funding mô hình':p['funding_usdt'],'Lý do đóng':p['exit_reason']} for p in data.get('trades',[])]
        if rows:
            df=pd.DataFrame(rows);st.dataframe(df,hide_index=True,use_container_width=True);st.download_button('Xuất giao dịch giả lập (CSV)',df.to_csv(index=False).encode('utf-8-sig'),'survival100_trades.csv','text/csv',key='survival_export')
        else:st.info('Chưa có lệnh đóng; không tạo số liệu thành tích giả.')
    with tabs[3]:
        counts=data.get('forecast_counts',{});st.write('**Kết quả tích lũy:**',counts)
        rows=[{'Coin':f['coin'],'Báo VN':stamp(f['signal_ts']),'Điểm':f['score'],'Kết quả':f['status'],'PnL mô phỏng %':f.get('return_pct'),'Đã mở vị thế giả lập':f.get('paper_opened',False),'Số mẫu lúc báo':f.get('calibration',{}).get('n')} for f in data.get('forecasts',[])]
        if rows:st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
        st.caption('Target +2,2% hoặc stop −1,2% ròng trong 30 phút, vào ở báo giá tiếp theo. Mất chuỗi quan sát >40 giây: missing_gap, không tính thắng/thua. Mô hình nghiên cứu, không bảo đảm dự đoán đúng hoặc sinh lời.')
    st.caption('Mô hình: phí 0,05% mỗi chiều, bid/ask quan sát, trượt giá thêm 0,08% mỗi chiều, funding dự phòng mô hình (không khẳng định phí khớp/settlement thật). Giới hạn 2 vị thế, tổng phơi nhiễm 40%, khóa ngày 2,5%, khóa bảo toàn khi drawdown >=10%. Giá nhảy gap vẫn có thể lỗ vượt ngưỡng.')
