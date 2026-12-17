"""Streamlit view for the V5 observation journal. No network IO in the renderer."""
from __future__ import annotations
import time
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st
from continuous_tracker import (read_state, change, WATCH_SECONDS, CANDLE_FRESH, TICK_FRESH,
                                INVALID, WAIT, BASE, EARLY, BREAK, TREND, HOT, PAUSE)

VN=ZoneInfo('Asia/Ho_Chi_Minh')


def vn(ts):
    return datetime.fromtimestamp(ts,VN).strftime('%d/%m %H:%M:%S') if ts else '—'


def age(ts,now):
    return round(max(0,now-ts)/60,1) if ts else None


def _row(e,now):
    m=e['metrics']; r=m.get('returns',{}); c=e.get('last_candle') or {}
    is_fresh=0<=now-e['last']<=TICK_FRESH
    candle_fresh=0<=now-c.get('closed_ts',0)<=CANDLE_FRESH
    phase=e['phase'] if is_fresh else 'DỮ LIỆU CŨ — '+e['phase']
    if is_fresh and not candle_fresh and e['phase'] in (BASE,EARLY,BREAK,TREND):
        phase='CHỜ NẾN MỚI — '+e['phase']
    risk=[]
    if m.get('turnover24') is not None and m['turnover24']<100_000: risk.append('Thanh khoản 24H thấp')
    if m.get('change24') is not None and m['change24']>=15: risk.append('Đã tăng xa 24H')
    if m.get('change24') is not None and m['change24']<=-10: risk.append('Bối cảnh giảm 24H')
    if m.get('drawdown24') is not None and m['drawdown24']>=10: risk.append('Cách xa đỉnh 24H (không rõ giờ đỉnh)')
    if not is_fresh: risk.append('Ticker cũ')
    return {'Coin':e['coin'],'Trạng thái':phase,'Rủi ro':' · '.join(risk) or '—','Điểm bằng chứng':e['score'] if is_fresh else None,
            'Dữ liệu /100':e['coverage'] if is_fresh else None,
            'Giá lúc báo':e['entry'],'Giá quan sát':e['price'],'Từ lúc báo %':change(e['price'],e['entry']),
            'Đỉnh từ lúc báo %':change(e['peak'],e['entry']),'Từ đỉnh %':change(e['price'],e['peak']),
            '1M %':r.get('1'),'3M %':r.get('3'),'5M %':r.get('5'),'15M %':r.get('15'),'30M %':r.get('30'),'60M %':r.get('60'),
            '24H %':m.get('change24'),'RVOL 1M':c.get('rvol1m') if candle_fresh else None,
            'RVOL 5M':c.get('rvol') if candle_fresh else None,'RVOL 15M':c.get('rvol15m') if candle_fresh else None,
            'OI 5M %':m.get('oi5'),'OI hợp đồng':m.get('oi'),'Funding %':m.get('funding'),
            'GTGD 24H USDT':m.get('turnover24'),'Nền giá %':c.get('base_width') if candle_fresh else None,
            'Cách cản %':c.get('distance') if candle_fresh else None,
            'Từ lúc báo (p)':age(e['start'],now),'Tuổi ticker (p)':age(e['last'],now),'Tuổi nến (p)':age(c.get('closed_ts'),now),
            'Giờ phát hiện VN':vn(e['start']),'Cập nhật VN':vn(e['last']),
            'Giá qua các mẫu':[float(p[1]) for p in e['points'][-60:]], 'Lý do':e['reason'],
            'Nguồn phát hiện':{'web':'Web đang mở','worker':'Worker','background':'Quét nền'}.get(e.get('source'),e.get('source')),
            'Nguồn giá cuối':{'web':'Web đang mở','worker':'Worker','background':'Quét nền'}.get(e.get('last_source',e.get('source'))),
            'Mẫu giá':e.get('observations',0),'Gap lớn nhất (p)':round(e.get('max_gap',0)/60,1)}


def _fmt():
    cols={k:st.column_config.NumberColumn(k,format='%.2f%%') for k in ('Từ lúc báo %','Đỉnh từ lúc báo %','Từ đỉnh %','1M %','3M %','5M %','15M %','30M %','60M %','24H %','OI 5M %','Funding %','Nền giá %','Cách cản %')}
    cols['Giá qua các mẫu']=st.column_config.LineChartColumn('Giá qua các mẫu',width='medium',help='Các giá ticker đã ghi nhận, không nội suy khoảng trống.')
    return cols


def render(now=None,remote=None):
    now=int(time.time() if now is None else now)
    state=read_state(now); rows=state['episodes']
    st.subheader('🎯 PRE-PUMP & TREND TRACKER V5 — MEXC FUTURES')
    st.caption('Một hồ sơ cho mỗi chu kỳ quan sát. Giữ coin 2 giờ, theo dõi kết quả tới 4 giờ; lịch sử SQLite tối đa 7 ngày. Không phải lệnh mua/bán hoặc xác suất pump. Lọc tên tài sản phi crypto cơ bản, chưa phải danh mục đã xác minh.')
    last=state.get('ts',0); remote_ts=(remote or {}).get('ts',0)
    if last and 0<=now-last<=TICK_FRESH:
        st.caption(f"Ticker quan sát: {vn(last)} VN · {state['universe']} hợp đồng hợp lệ · cách hiện tại {now-last}s · Nguồn: {state.get('source')}")
    else:
        st.warning(f"Chưa có ticker mới ({'lần gần nhất '+vn(last) if last else 'chưa ghi nhận'}). Chỉ xem lịch sử, không suy diễn trạng thái hiện tại.")
    if remote_ts:
        st.caption(f"Bản ghi quét nền GitHub: {vn(remote_ts)} VN ({age(remote_ts,now)} phút trước); lịch nền không bảo đảm đúng chu kỳ.")
    gap=state.get('last_gap')
    if gap is not None and gap>90:
        st.warning(f'Khoảng trống ticker gần nhất: {gap/60:.1f} phút. Cửa sổ thiếu để trống; đỉnh/đáy chỉ là giá đã quan sát.')
    active=[e for e in rows if 0<=now-e['start']<=WATCH_SECONDS]
    live=[e for e in active if 0<=now-e['last']<=TICK_FRESH]
    valid=[e for e in live if e['phase'] in (BASE,EARLY,BREAK,TREND) and 0<=now-(e.get('last_candle') or {}).get('closed_ts',0)<=CANDLE_FRESH]
    cols=st.columns(4)
    cols[0].metric('Nén / Pre-pump',sum(e['phase'] in (BASE,EARLY) for e in valid))
    cols[1].metric('Breakout / Duy trì tăng',sum(e['phase'] in (BREAK,TREND) for e in valid))
    cols[2].metric('Suy yếu / Vô hiệu',sum(e['phase']==INVALID for e in live))
    cols[3].metric('Hồ sơ 2H',len(active))
    order={EARLY:0,BASE:1,BREAK:2,TREND:3,WAIT:4,PAUSE:5,HOT:6,INVALID:7}
    active.sort(key=lambda e:(now-e['last']>TICK_FRESH, order.get(e['phase'],99),-e['score'],-e['start']))
    filt=st.radio('Nhóm quan sát',('Tất cả','Nén / Pre-pump','Breakout / Đang tăng','Chờ xác minh','Suy yếu / Tăng nóng'),horizontal=True,key='tracker_v5_group')
    groups={'Nén / Pre-pump':(BASE,EARLY),'Breakout / Đang tăng':(BREAK,TREND),'Chờ xác minh':(WAIT,PAUSE),'Suy yếu / Tăng nóng':(INVALID,HOT)}
    chosen=[e for e in active if filt=='Tất cả' or e['phase'] in groups[filt]]
    if chosen:
        frame=pd.DataFrame([_row(e,now) for e in chosen]); primary=['Coin','Trạng thái','Điểm bằng chứng','Dữ liệu /100','Giá lúc báo','Giá quan sát','Từ lúc báo %','Đỉnh từ lúc báo %','Từ đỉnh %','Rủi ro','Giá qua các mẫu','1M %','3M %','5M %','15M %','30M %','60M %','RVOL 1M','RVOL 5M','RVOL 15M','OI 5M %','Funding %','24H %','GTGD 24H USDT','Từ lúc báo (p)','Tuổi ticker (p)','Tuổi nến (p)','Lý do']
        st.dataframe(frame[primary],hide_index=True,use_container_width=True,column_config=_fmt())
        st.download_button('📥 Tải nhật ký chu kỳ (CSV)',frame.drop(columns=['Giá qua các mẫu']).to_csv(index=False).encode('utf-8-sig'),file_name='prepump_tracker_v5.csv',mime='text/csv',key='tracker_v5_export')
    else: st.info('Chưa có hồ sơ trong nhóm này. Tracker cần các mẫu ticker thực hoặc nến đủ mới để tạo ứng viên.')
    st.caption('Điểm bằng chứng là tổng điểm quy tắc đạt được (không phải % xác suất); Dữ liệu /100 là trọng số đã có dữ liệu. RVOL lấy từ nến 1M đã đóng. 1–60M lấy từ ticker có mốc thời gian thực. OI chỉ là thay đổi số hợp đồng; chưa có chuỗi CVD và lực mua chủ động Futures đủ tin cậy.')
    with st.expander('🔍 Chi tiết từng coin: diễn biến, chuyển trạng thái, kết quả thực tế',expanded=bool(chosen)):
        options=(chosen or active or rows[:100])
        if options:
            by_id={e['id']:e for e in options}; selected=st.selectbox('Coin và thời điểm phát hiện',list(by_id),format_func=lambda key:f"{by_id[key]['coin']} · {vn(by_id[key]['start'])}",key='tracker_v5_detail')
            e=by_id[selected]; data=_row(e,now)
            st.write(f"**{e['coin']}** · {data['Trạng thái']} · {e['reason']}")
            m1,m2,m3,m4=st.columns(4)
            m1.metric('Giá phát hiện',f"{e['entry']:.8g}"); m2.metric('Giá quan sát',f"{e['price']:.8g}",f"{change(e['price'],e['entry']):+.2f}%")
            m3.metric('Tăng cao nhất',f"{change(e['peak'],e['entry']):+.2f}%"); m4.metric('Từ đỉnh quan sát',f"{change(e['price'],e['peak']):+.2f}%")
            if e['points']:
                df=pd.DataFrame(e['points'],columns=['ts','Giá']); df['Phút kể từ lúc báo']=((df['ts']-e['start'])/60).clip(lower=0).round(3)
                df['Biến động từ giá báo (%)']=(df['Giá']/e['entry']-1)*100; df['Mốc phát hiện (0%)']=0.0
                st.line_chart(df.set_index('Phút kể từ lúc báo')[['Biến động từ giá báo (%)','Mốc phát hiện (0%)']])
                st.caption('Biểu đồ % thay đổi từ giá phát hiện; đường nối giữa các mẫu đã thu không chứng minh đường đi giá trong khoảng trống.')
            st.dataframe(pd.DataFrame([{'Giờ VN':vn(x['ts']),'Trạng thái':x['phase'],'Lý do':x['reason']} for x in e['transitions']]),hide_index=True,use_container_width=True)
            outcomes=[]
            for minutes,v in e['outcomes'].items():
                status='Chờ quan sát' if v is None and now-e['start']<=int(minutes)*60+900 else 'Thiếu dữ liệu' if v is None or v.get('missing') else 'Đã đo'
                outcomes.append({'Mốc (phút)':minutes,'Biến động %':v.get('return') if v else None,'Giờ đo VN':vn(v.get('ts')) if v else '—','Trạng thái':status})
            st.dataframe(pd.DataFrame(outcomes),hide_index=True,use_container_width=True)
        else: st.caption('Chưa có hồ sơ để xem.')
    with st.expander('📊 Nhật ký kiểm chứng & lịch sử 24H'):
        recent=[e for e in rows if 0<=now-e['start']<=86400]
        stats=[]
        for horizon in (5,15,30,60,240):
            evaluated=[e['outcomes'].get(str(horizon)) for e in recent]
            valid=[v['return'] for v in evaluated if v and v.get('return') is not None]
            stats.append({'Mốc phút':horizon,'Số đã đo':len(valid),'Tăng %':round(100*sum(v>0 for v in valid)/len(valid),2) if valid else None,'Giảm ≥2%':round(100*sum(v<=-2 for v in valid)/len(valid),2) if valid else None,'TB %':round(sum(valid)/len(valid),3) if valid else None})
        st.dataframe(pd.DataFrame(stats),hide_index=True,use_container_width=True)
        st.caption('Kết quả là thay đổi giá ticker quan sát gần mốc, không phải win rate hoặc lợi nhuận khớp lệnh; thiếu không tính là đúng/sai.')
        if recent:
            hist=pd.DataFrame([_row(e,now) for e in recent]); st.dataframe(hist.drop(columns=['Giá qua các mẫu']),hide_index=True,use_container_width=True,column_config=_fmt())
