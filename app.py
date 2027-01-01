import concurrent.futures
import datetime as dt
import math
import time
import threading

import httpx
import numpy as np
import pandas as pd
import streamlit as st

from accuracy import replay, metrics, breakdown
from market_flow import run_samples
from flow_history import read_archive, summarize_flow, historic_coverage
from signal_core import signal as score_signal_core
from dump_scanner import assess_dump, select_universe, aggregate_dump
from signal_archive import load_signals, tracking_table
from confirmation import confirmation_table
from simple_view import three_state_view, DOWN, RECOVER, BREAK
from mexc_fast import scan_fast
from mexc_velocity import read_latest as _local_velocity, read_early_latest as _local_early, read_quality_latest as _local_quality, MAX_LAG_SECONDS
from mexc_outcomes import read_events, outcomes_table, simple_summary
import continuous_tracker as tracker_v5
from continuous_tracker_ui import render as render_tracker_v5
from paper_ui import render as render_paper_survival, local_active as paper_worker_active
from validation_v3 import (
    collect_events, temporal_split, report_rows, report_groups, evaluate, summarize,
)

st.set_page_config(page_title="Survival100 V15 Adaptive | MEXC", layout="wide")
view=st.sidebar.radio("Màn hình",("Survival100 V15 Adaptive","Công cụ nghiên cứu thị trường"))
if view=="Survival100 V15 Adaptive":
    @st.fragment(run_every=15)
    def _v13_dashboard():
        render_paper_survival()
    _v13_dashboard()
    st.stop()
st.title("Công cụ nghiên cứu thị trường — MEXC")
st.caption("Quan sát dữ liệu công khai; không thuộc sổ giao dịch mô phỏng.")
_okx_lock = threading.Lock()
_okx_last_request = [0.0]

BASE = {"binance": "https://fapi.binance.com", "bybit": "https://api.bybit.com",
        "okx": "https://www.okx.com", "mexc": "https://api.mexc.com"}
# Block obvious traditional-asset derivatives; this is NOT a verified crypto-only registry.
EXCLUDE = ("XAU", "XAG", "OIL", "GOLD", "SILVER", "EUR", "GBP", "JPY",
           "USOIL", "UKOIL", "SOXS", "QQQ", "SPY", "SHELL", "STOCK")
EXACT_EXCLUDE = {"CL", "GC", "SI", "NG", "ES", "NQ", "YM", "DXY", "SPX",
                 "NVDA", "NVIDIA", "MU", "TSLA", "AAPL", "MSFT", "GOOGL",
                 "GOOG", "AMZN", "META", "NFLX", "AMD", "INTC", "COIN",
                 "MSTR", "QQQ", "SPY", "SHELL", "SOXS", "SOXL", "SKHYNIX",
                 "BABA", "PLTR", "HOOD", "XOM", "USO", "SLV", "GLD", "SNDK"}
# Symbol exclusions are only a temporary safeguard; a verified asset-type
# catalog is needed before labeling the universe as strictly crypto.

def number(value, default=np.nan):
    try:
        x = float(value)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default

def api(ex, path, params=None):
    # Conservative, process-local OKX pacing. Streamlit hosts may share public IPs.
    # No bypass of geographical restrictions.
    for attempt in range(3):
        if ex == "okx":
            with _okx_lock:
                pause = max(0.0, 0.24 - (time.monotonic() - _okx_last_request[0]))
                if pause:
                    time.sleep(pause)
                _okx_last_request[0] = time.monotonic()
        r = httpx.get(BASE[ex] + path, params=params, timeout=13.0,
                      headers={"User-Agent": "PrePumpScanner/3.2"})
        if r.status_code != 429:
            break
        if attempt == 2:
            raise RuntimeError(f"{ex.upper()}: HTTP 429, API giới hạn tốc độ. "
                               "Hãy thử quét ít hợp đồng hơn sau khi giới hạn hết hiệu lực.")
        retry_after = r.headers.get("Retry-After", "")
        try:
            delay = min(max(float(retry_after), 1.0), 8.0)
        except ValueError:
            delay = float(2 ** attempt)
        time.sleep(delay)
    if r.status_code in (403, 451):
        msg = ("Giới hạn khu vực/IP theo chính sách sàn (HTTP "
               + str(r.status_code) + "). Không thể truy cập từ hosting hiện tại.")
        raise RuntimeError(msg)
    r.raise_for_status()
    obj = r.json()
    if ex == "bybit" and obj.get("retCode", 0) != 0:
        raise ValueError(str(obj.get("retMsg")))
    if ex == "okx" and obj.get("code", "0") != "0":
        raise ValueError(str(obj.get("msg")))
    if ex == "mexc" and not obj.get("success", False):
        raise ValueError(str(obj.get("code")))
    return obj

def find_markets(ex):
    rows = []
    if ex == "binance":
        raw = api(ex, "/fapi/v1/ticker/24hr")
        for r in raw:
            sym = r.get("symbol", "")
            if sym.endswith("USDT") and "_" not in sym:
                rows.append((sym[:-4], sym, number(r.get("lastPrice")), number(r.get("quoteVolume")), number(r.get("priceChangePercent"))))
    elif ex == "bybit":
        # Pagination: each page has up to 1000 symbols.
        cursor = None
        for _ in range(5):
            params = {"category": "linear", "limit": "1000"}
            if cursor:
                params["cursor"] = cursor
            data = api(ex, "/v5/market/tickers", params)["result"]
            for r in data.get("list", []):
                sym = r.get("symbol", "")
                if sym.endswith("USDT"):
                    rows.append((sym[:-4], sym, number(r.get("lastPrice")), number(r.get("turnover24h")), 100*number(r.get("price24hPcnt"))))
            nxt = data.get("nextPageCursor")
            if not nxt or nxt == cursor:
                break
            cursor = nxt
    elif ex == "okx":
        raw = api(ex, "/api/v5/market/tickers", {"instType": "SWAP"})["data"]
        for r in raw:
            sym = r.get("instId", "")
            if sym.endswith("-USDT-SWAP"):
                px = number(r.get("last"))
                rows.append((sym.split("-")[0], sym, px, number(r.get("volCcy24h")) * px, 100*(px/number(r.get("open24h"))-1) if number(r.get("open24h"))>0 else np.nan))
    else:
        # MEXC ticker can include delisted, paused or non-kline-enabled contracts.
        # Fetch contract metadata ONCE per scan, not once per symbol.
        metadata = api(ex, "/api/v1/contract/detail")["data"]
        allowed = {m.get("symbol") for m in metadata
                   if m.get("state") == 0 and m.get("quoteCoin") == "USDT"
                   and m.get("futureType", 1) == 1}
        raw = api(ex, "/api/v1/contract/ticker")["data"]
        for r in raw if isinstance(raw, list) else [raw]:
            sym = r.get("symbol", "")
            if sym.endswith("_USDT") and sym in allowed:
                rows.append((sym[:-5], sym, number(r.get("lastPrice")), number(r.get("amount24")), 100*number(r.get("riseFallRate"))))
    return [r for r in rows if r[0] and r[0].upper() not in EXACT_EXCLUDE
            and not any(x in r[0].upper() for x in EXCLUDE)
            and np.isfinite(r[2]) and r[2] > 0 and np.isfinite(r[3])]

@st.cache_data(ttl=600, show_spinner=False)
def history(ex, native, lookback=120):
    """Fetch only closed 1H candles. Longer backtests need extended history."""
    lookback = int(max(90, min(lookback, 1200)))
    out = []
    if ex == "binance":
        cursor = None
        while len(out) < lookback:
            params = {"symbol": native, "interval": "1h", "limit": min(1000, lookback - len(out))}
            if cursor is not None:
                params["endTime"] = cursor
            x = api(ex, "/fapi/v1/klines", params)
            if not x:
                break
            out.extend([[int(v[0]), *map(float, [v[1], v[2], v[3], v[4], v[7]])] for v in x])
            cursor = int(x[0][0]) - 1
            if len(x) < params["limit"]:
                break
    elif ex == "bybit":
        cursor = None
        while len(out) < lookback:
            params = {"category": "linear", "symbol": native, "interval": "60",
                      "limit": str(min(1000, lookback - len(out)))}
            if cursor is not None:
                params["end"] = str(cursor)
            x = api(ex, "/v5/market/kline", params)["result"]["list"]
            if not x:
                break
            out.extend([[int(v[0]), *map(float, [v[1], v[2], v[3], v[4], v[6]])] for v in x])
            cursor = min(int(v[0]) for v in x) - 1
            if len(x) < int(params["limit"]):
                break
    elif ex == "okx":
        # OKX history-candles: <=100 per request, paginate using "after".
        # Cursor is the oldest timestamp returned; the endpoint excludes it.
        cursor = None
        pages = 0
        while len(out) < lookback and pages < 14:
            page_limit = min(100, lookback - len(out))
            params = {"instId": native, "bar": "1H",
                      "limit": str(page_limit)}
            if cursor is not None:
                params["after"] = str(cursor)
            x = api(ex, "/api/v5/market/history-candles", params)["data"]
            if not x:
                break
            parsed = [[int(v[0]), *map(float, [v[1], v[2], v[3], v[4], v[7]])]
                      for v in x if len(v) > 8 and str(v[8]) == "1"]
            out.extend(parsed)
            next_cursor = min(int(v[0]) for v in x)
            if cursor is not None and next_cursor >= cursor:
                break
            cursor = next_cursor
            pages += 1
            if len(x) < page_limit:
                break
    else:
        # MEXC Kline supports start/end Unix seconds and up to 2000 rows.
        x = api(ex, f"/api/v1/contract/kline/{native}",
                {"interval": "Min60",
                 "start": int(time.time() - (lookback + 3) * 3600),
                 "end": int(time.time())})["data"]
        out = [[int(t) * 1000, *[float(x[k][i]) for k in
               ("open", "high", "low", "close", "amount")]]
               for i, t in enumerate(x["time"])]
    df = pd.DataFrame(out, columns=["t", "open", "high", "low", "close", "turnover"])
    if df.empty:
        return df
    df = df.drop_duplicates("t").sort_values("t")
    current_hour = int(time.time() // 3600 * 3600000)
    return df[df["t"] < current_hour].tail(lookback).reset_index(drop=True)

def signal(ex, base, native, price, turnover, candles=None):
    # One shared ruleset for live dashboard, retrospective replay and archive.
    df = history(ex, native) if candles is None else candles
    return score_signal_core(ex, base, native, price, turnover, candles=df)

def directional_signal(ex,base,native,price,turnover):
    df=history(ex,native)
    result=signal(ex,base,native,price,turnover,candles=df)
    if result is not None:
        dump=assess_dump(df,int(time.time()*1000))
        result.update(dump or {'Dump trạng thái':'THIẾU DỮ LIỆU','Dump Score /100':None})
    return result

def scan(selected, top, min_turnover):
    jobs, errors = [], []
    status = {ex: "Chưa quét" for ex in selected}
    for ex in selected:
        try:
            choices = select_universe([m for m in find_markets(ex) if m[3]>=min_turnover],top)
            jobs.extend((ex, *m[:4]) for m in choices)
            status[ex] = f"Đã lấy danh sách ({len(choices)} hợp đồng)"
        except Exception as exc:
            status[ex] = "KHÔNG truy cập được dữ liệu"
            errors.append(f"{ex}: không lấy được danh sách — {exc}")
    results = []
    skipped = {ex: 0 for ex in selected}
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(directional_signal, *j): j for j in jobs}
        for fut in concurrent.futures.as_completed(futures):
            try:
                v = fut.result()
                if v is not None:
                    results.append(v)
            except Exception as exc:
                j = futures[fut]
                # Many MEXC symbols return 510 despite appearing in its ticker.
                # Count as unavailable rather than treating them as trading signals.
                skipped[j[0]] += 1
                if len([e for e in errors if e.startswith(j[0] + " ")]) < 5:
                    errors.append(f"{j[0]} {j[1]}: {str(exc)[:150]}")
    for ex in selected:
        if status[ex].startswith("Đã lấy"):
            success = sum(x["sàn"] == ex for x in results)
            status[ex] = f"{success} có dữ liệu; {skipped[ex]} lỗi/không hỗ trợ"
    results.sort(key=lambda x: (x["điểm 4H /100"], x["thời gian nén liên tục (giờ)"]), reverse=True)
    return pd.DataFrame(results), errors, status


def aggregate_coin_signals(frame):
    """One row per pair. Never sum scores across exchanges or call this a probability."""
    columns = ["coin", "mức ưu tiên", "điểm tổng hợp /100", "trạng thái tổng hợp",
               "sàn có dữ liệu", "số sàn", "đồng thuận", "nén dài nhất (giờ)",
               "breakout gần nhất (giờ)", "RVOL cao nhất", "giá 4H trung vị %", "cảnh báo xu hướng",
               "chi tiết theo sàn"]
    if frame.empty:
        return pd.DataFrame(columns=columns)
    rows = []
    strongest = {"NÉN LÂU — ƯU TIÊN 4H", "VỪA BREAKOUT — CÓ THỂ TIẾP DIỄN"}
    watch = {"ĐANG TÍCH LŨY", "BREAKOUT CẦN XÁC NHẬN"}
    for coin, group in frame.groupby("coin", sort=False):
        statuses = set(group["trạng thái 4H"])
        qualifying = group[group["trạng thái 4H"].isin(strongest)]
        watching = group[group["trạng thái 4H"].isin(watch)]
        hot = bool("ĐÃ TĂNG NÓNG" in statuses)
        if not qualifying.empty:
            grade = 0
            status = "ỨNG VIÊN PRE-PUMP 4H"
            candidate = qualifying
        elif not watching.empty:
            grade = 1
            status = "THEO DÕI — CẦN XÁC NHẬN"
            candidate = watching
        else:
            grade = 2
            status = "CHƯA CÓ TÍN HIỆU"
            candidate = group
        # Score = best observed setup, NOT additive independent proof.
        raw_score = int(candidate["điểm 4H /100"].max())
        # A single exchange is unverified; cap confidence of the rank display.
        # Two exchanges may be discordant despite both having observations.
        modes = set()
        for label in statuses:
            if label in {"NÉN LÂU — ƯU TIÊN 4H", "ĐANG TÍCH LŨY"}:
                modes.add("nén")
            elif label in {"VỪA BREAKOUT — CÓ THỂ TIẾP DIỄN", "BREAKOUT CẦN XÁC NHẬN"}:
                modes.add("breakout")
            else:
                modes.add("khác")
        n = group["sàn"].nunique()
        if n == 1:
            consensus = "1 sàn — chưa xác nhận đa sàn"
            score = min(raw_score, 79)
        elif len(modes) == 1:
            consensus = "Cùng nhóm tín hiệu"
            score = raw_score
        else:
            consensus = "Không đồng thuận"
            score = min(raw_score, 69)
        trend_warnings = group["rủi ro xu hướng"].astype(str).str.startswith("DƯỚI EMA50")
        downtrend_exchanges = int(trend_warnings.sum())
        if downtrend_exchanges:
            # Keep historical technical score untouched; downgrade presentation only.
            consensus += f" / {downtrend_exchanges} sàn có EMA50 giảm"
            grade = max(grade, 1)
            status = "CẢNH BÁO XU HƯỚNG GIẢM — CHƯA XÁC NHẬN"
        if hot:
            consensus += " / có cảnh báo tăng nóng"
            score = min(score, 49)
            grade = max(grade, 1)
            status = "CẦN KIỂM TRA RỦI RO"
        details = " | ".join(
            f'{r["sàn"].upper()}: {r["trạng thái 4H"]} ({r["điểm 4H /100"]})'
            for _, r in group.sort_values("sàn").iterrows())
        recent = group["breakout cách đây (giờ)"].dropna()
        rows.append({
            "coin": coin, "mức ưu tiên": grade, "điểm tổng hợp /100": score,
            "trạng thái tổng hợp": status,
            "sàn có dữ liệu": ", ".join(sorted(group["sàn"].unique())),
            "số sàn": n, "đồng thuận": consensus,
            "nén dài nhất (giờ)": int(group["thời gian nén liên tục (giờ)"].max()),
            "breakout gần nhất (giờ)": int(recent.min()) if not recent.empty else None,
            "RVOL cao nhất": round(float(group["RVOL 1H"].max()), 2),
            "giá 4H trung vị %": round(float(group["giá 4H %"].median()), 2),
            "cảnh báo xu hướng": f"{downtrend_exchanges}/{len(group)} sàn có xu hướng giảm EMA50" if downtrend_exchanges else "Không có cảnh báo giảm EMA50",
            "chi tiết theo sàn": details,
        })
    return pd.DataFrame(rows, columns=columns).sort_values(
        ["mức ưu tiên", "điểm tổng hợp /100", "số sàn"],
        ascending=[True, False, False]).reset_index(drop=True)

with st.sidebar:
    st.header("Cấu hình quét")
    selected = st.multiselect("Sàn", ["mexc"], default=["mexc"])
    top = st.slider("Hợp đồng thanh khoản cao mỗi sàn", 5, 60, 15, 5)
    st.caption("Quét thêm tối đa 50% số hợp đồng giảm 24H; giữ nguyên mẫu thanh khoản cao.")
    minimum = st.number_input("Turnover 24h tối thiểu (USDT)", min_value=0,
                              value=10_000_000, step=1_000_000)
    threshold = st.slider("Điểm tối thiểu (/100)", 0, 100, 50, 5)
    minimum_compression = st.slider("Số giờ nén liên tục tối thiểu (nhóm tích lũy)", 0, 48, 6, 2)
    only_setups = st.checkbox("Chỉ hiển thị tích lũy / breakout gần đây", value=False)

st.info("V2.2: Đo thời gian nén liên tục trên nến 1H và phát hiện breakout xảy ra trong 4 nến 1H đã đóng. "
        "Hai nhóm: tích lũy lâu chưa breakout và vừa breakout có điều kiện tiếp diễn. "
        "Đây là điểm quy tắc chưa backtest, KHÔNG phải xác suất pump hay lời khuyên mua bán.")
st.caption("Bảng đầu tiên xếp hạng theo coin MEXC. "
           "Dữ liệu giới hạn 100–130 nến; chưa đo Spot CVD, OI hay xác suất 4H. "
           "Chưa bảo đảm lọc hết tài sản phi crypto.")
if st.button("🔄 QUÉT NGAY", type="primary"):
    if not selected:
        st.warning("Hãy chọn ít nhất một sàn.")
    else:
        with st.spinner("Đang lấy dữ liệu các sàn và tính chỉ báo 1H..."):
            frame, errors, status = scan(selected, top, minimum)
        st.session_state["frame"] = frame
        st.session_state["errors"] = errors
        st.session_state["status"] = status
        st.session_state["scan_time"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

@st.cache_data(ttl=45, show_spinner=False)
def _remote_mexc_snapshot(relative_path):
    import json
    import time
    url = "https://raw.githubusercontent.com/vcthuc-maker/coin/main/" + relative_path
    try:
        response = httpx.get(url, params={"refresh": int(time.time() // 60)},
                             headers={"Cache-Control": "no-cache"}, timeout=6)
        response.raise_for_status()
        payload = response.json()
        return payload if isinstance(payload, dict) else None
    except (httpx.HTTPError, ValueError):
        return None


def _newest_mexc_snapshot(relative_path, local_payload):
    remote = _remote_mexc_snapshot(relative_path)
    def stamp(payload):
        return pd.to_datetime((payload or {}).get("collected_at_utc"), utc=True, errors="coerce")
    rt, lt = stamp(remote), stamp(local_payload)
    if pd.notna(rt) and rt <= pd.Timestamp.now(tz="UTC") and (pd.isna(lt) or rt > lt):
        return remote
    return local_payload


@st.cache_data(ttl=15, show_spinner=False)
def _guard_live_tickers():
    from mexc_top_gainers import _futures_markets
    import time
    try:
        rows = _futures_markets(min_turnover=0)
        return int(time.time()), rows, None if rows else "API không trả ticker hợp lệ"
    except Exception as exc:
        return int(time.time()), {}, str(exc)[:160]


@st.fragment(run_every=15)
def _render_market_guard():
    from mexc_market_guard import detect, remember, snapshot, prune, candle_priority, load, LATEST, HISTORY
    import time
    now, markets, error = _guard_live_tickers()
    _v5_checkpoint = _remote_mexc_snapshot("data/mexc_top_gainers/tracker_v5.json")
    try:
        try:
            if not paper_worker_active(): tracker_v5.restore_checkpoint(_v5_checkpoint, int(time.time()))
        except Exception as exc:
            st.caption("Không đọc được nhật ký nền V5; vẫn tiếp tục theo dõi ticker hiện tại: " + str(exc)[:100])
        if not paper_worker_active() and markets and 0 <= int(time.time()) - now <= tracker_v5.TICK_FRESH:
            tracker_v5.tick(markets, now, source="web")
        render_tracker_v5(int(time.time()), remote=_v5_checkpoint)
    except Exception as exc:
        st.error("Tracker V5 chưa cập nhật được: " + str(exc)[:150] + ". Các bộ quét cũ vẫn hoạt động.")
    st.divider()
    st.subheader("🚨 CẢNH BÁO TICKER TOÀN THỊ TRƯỜNG FUTURES — BẢNG PHỤ")
    st.caption("Tầng ticker độc lập với AI, RVOL, nền giá và GTGD tối thiểu. Mục tiêu gọi API mỗi 15 giây khi trang mở; tác vụ nặng hoặc API có thể gây trễ.")
    remote = _remote_mexc_snapshot("data/mexc_guard/latest.json") or {}
    local = load(LATEST,{})
    saved = max((remote,local),key=lambda x:x.get("ts",0))
    history = _remote_mexc_snapshot("data/mexc_guard/history.json") or load(HISTORY,{})
    legacy = _remote_mexc_snapshot("data/mexc_top_gainers/history.json") or {}
    samples = prune(legacy.get("snapshots",[])+history.get("snapshots",[])+
                    st.session_state.get("_guard_samples",[]),now)
    events = dict(saved.get("events",{}))
    for c,r in st.session_state.get("_guard_events",{}).items():
        if r.get("ts",0)>=events.get(c,{}).get("ts",0):
            events[c]=r
    if markets:
        rows = detect(markets,samples,now)
        events = remember(events,rows,now)
        st.session_state["_guard_samples"]=prune(samples+[snapshot(markets,now)],now)
        st.session_state["_guard_events"]=events
        st.session_state["_guard_priority"]=candle_priority(rows)
        age=int(time.time())-now
        if age>60:
            st.warning(f"Ticker live chậm {age} giây; không coi là tức thời.")
        st.caption(f"Ticker Futures hợp lệ: {len(markets)} · {len(rows)} cảnh báo hiện tại · cập nhật VN: {pd.to_datetime(now,unit='s',utc=True).tz_convert('Asia/Ho_Chi_Minh').strftime('%H:%M:%S')}")
    else:
        st.warning("Ticker live không khả dụng: "+str(error)+". Chỉ hiển thị snapshot lịch sử GitHub.")
        rows=saved.get("rows",[])
        st.session_state["_guard_priority"]=[]
        if saved.get("ts"):
            st.caption(f"Snapshot đã lưu cách {(now-saved['ts'])/60:.1f} phút.")
    if saved.get("previous_gap_seconds") is not None and saved["previous_gap_seconds"]>600:
        st.warning(f"Khoảng trống giữa hai snapshot nền: {saved['previous_gap_seconds']/60:.1f} phút. Không suy diễn biến động 1–5 phút từ dữ liệu thiếu.")
    def table(items):
        frame=pd.DataFrame(items)
        if frame.empty:
            st.info("Chưa có dữ liệu đạt điều kiện.")
            return
        frame["Giờ quan sát VN"]=pd.to_datetime(frame["ts"],unit="s",utc=True).dt.tz_convert("Asia/Ho_Chi_Minh").dt.strftime("%d/%m %H:%M:%S")
        frame["Tuổi (phút)"]=((now-frame["ts"])/60).round(1)
        if "first_ts" in frame:
            frame["Lần đầu VN"]=pd.to_datetime(frame["first_ts"],unit="s",utc=True).dt.tz_convert("Asia/Ho_Chi_Minh").dt.strftime("%d/%m %H:%M:%S")
        cols=["coin","status","down_status","up_status","price","high24","drawdown24_pct","peak_observed","drawdown_recent_pct","r1m","r3m","r5m","r15m","r60m","change24_pct","turnover24_usdt","turnover_delta_proxy","reason","down_reason","up_reason","risk","Giờ quan sát VN","Tuổi (phút)","Lần đầu VN"]
        names={"coin":"Coin","status":"Cảnh báo","price":"Giá","r1m":"1M %","r3m":"3M %","r5m":"5M %","r15m":"15M %","r60m":"60M %","change24_pct":"24H %","turnover24_usdt":"GTGD 24H USDT","turnover_delta_proxy":"Chênh GTGD 24H (proxy)","reason":"Lý do","risk":"Rủi ro"}
        names.update({"down_status":"Cảnh báo giảm","up_status":"Nhịp tăng","high24":"Đỉnh 24H","drawdown24_pct":"Giảm từ đỉnh 24H (%)","peak_observed":"Đỉnh ticker ~70M","drawdown_recent_pct":"Giảm từ đỉnh quan sát (%)","down_reason":"Bằng chứng giảm","up_reason":"Bằng chứng tăng"})
        st.dataframe(frame[[c for c in cols if c in frame]].rename(columns=names),hide_index=True,use_container_width=True)
    with st.expander("Chi tiết cảnh báo ticker toàn thị trường (bảng cũ)", expanded=False):
        st.markdown("**🔴 TOP COIN SUY YẾU / GIẢM SAU PUMP — cảnh báo độc lập**")
        _down = sorted((r for r in rows if r.get("down_status") or r["priority"] in (2,4)),
                       key=lambda r:(-r.get("down_severity",0),-max(r.get("drawdown24_pct") or 0,r.get("drawdown_recent_pct") or 0),r["coin"]))
        table(_down)
        st.caption("Giảm từ đỉnh ≥2%: suy yếu; ≥3%: điều chỉnh; ≥5%: giảm mạnh (với bối cảnh đã tăng). Đỉnh 24H không có giờ đỉnh; không tự khẳng định đang xả hay đảo chiều. Nhịp hồi có thể cùng tồn tại với cảnh báo giảm từ đỉnh.")
        st.markdown("**🟢 Tăng tốc mới / GTGD tăng bất thường — ưu tiên xác minh nến**")
        table([r for r in rows if r["priority"] in (0,1) or r.get("up_status")])
        st.markdown("**TẤT CẢ COIN TĂNG TỪ +5% (24H) — không giới hạn TOP 30, không lọc volume**")
        table(sorted((r for r in rows if r["change24_pct"]>=5),key=lambda r:-r["change24_pct"]))
        st.markdown("**Lịch sử quan sát 24H**")
        table(sorted((r for r in events.values() if 0<=now-r["ts"]<=86400),key=lambda r:-r["ts"]))
        st.caption("1M ≥ 0,5%, 3M ≥ 1%, 5M ≥ 2%, 15M ≥ 4%, 60M ≥ 8% theo ticker quan sát, không phải nến. Cửa sổ thiếu dữ liệu để trống. GTGD 24H chênh lệch chỉ là proxy, không phải volume thực. Coin tăng nóng không đồng nghĩa còn tăng tiếp.")



@st.cache_data(ttl=15, show_spinner=False)
def _live_top_tickers():
    from mexc_top_gainers import _spot_markets
    def _futures_markets():
        _, rows, err = _guard_live_tickers()
        if err:
            raise RuntimeError(err)
        return rows
    from concurrent.futures import ThreadPoolExecutor
    import time
    markets, errors = {}, []
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = {name: pool.submit(fn) for name, fn in
                (("SPOT", _spot_markets), ("FUTURES", _futures_markets))}
        for name, job in jobs.items():
            try:
                markets[name] = job.result()
                if not markets[name]:
                    errors.append(name + ": không có ticker hợp lệ")
            except Exception as exc:
                errors.append(name + ": " + str(exc)[:120])
    return int(time.time()), markets, errors


@st.cache_data(ttl=60, show_spinner=False)
def _early_candle_details(pairs):
    from mexc_top_gainers import candle_momentum
    from concurrent.futures import ThreadPoolExecutor
    import time
    now = int(time.time())
    def one(item):
        market, pair = item
        try:
            return item, candle_momentum(market, pair, now), None
        except Exception as exc:
            return item, None, str(exc)[:100]
    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(one, pairs))


@st.cache_data(ttl=60, show_spinner=False, max_entries=16)
def _cached_live_probability(report, end, candidates=None):
    from pump_live_probability import live_predict
    return live_predict(report, end, candidates=candidates)


@st.cache_data(ttl=300, show_spinner=False, max_entries=12)
def _cached_v4(report, end, pairs):
    from pump_multitimeframe import live_scan
    return live_scan(report, end, pairs)


@st.cache_data(ttl=300, show_spinner=False)
def _v4_flow():
    frame = summarize_flow(read_archive())
    return {str(r["coin"]).upper().removesuffix("/USDT").removesuffix("_USDT"): r
            for r in frame.to_dict("records") if r.get("sàn") == "mexc" and 0 <= r.get("độ trễ (giờ)", 999) <= 2}


@st.fragment(run_every=60)
def _render_mexc_live():
    st.caption("Radar chi tiết làm mới mục tiêu mỗi 60 giây; tầng cảnh báo toàn thị trường ở trên chạy riêng. Một số radar dùng snapshot GitHub.")
    def read_latest():
        return _newest_mexc_snapshot("data/mexc_velocity/latest.json", _local_velocity())
    def read_early_latest():
        return _newest_mexc_snapshot("data/mexc_velocity/latest_early.json", _local_early())
    def read_quality_latest():
        return _newest_mexc_snapshot("data/mexc_velocity/latest_quality.json", _local_quality())
    _volume_slot = st.container()
    _prob_slot = st.container()
    _summary = []
    _focus_pairs = ()
    _futures = {}
    st.divider()
    st.subheader("🎯 RADAR KỸ THUẬT — CHUẨN BỊ PUMP / PUMP MẠNH")
    st.caption("Ưu tiên nền giá, phá cản, động lượng và khối lượng. Mốc 5–10% vẫn được ghi nhận riêng.")
    from pathlib import Path as _Path
    import json as _top_json
    _top_path = _Path(__file__).resolve().parent / "data" / "mexc_top_gainers" / "latest.json"
    try:
        _top_data = _top_json.loads(_top_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _top_data = None
    _top_data = _newest_mexc_snapshot("data/mexc_top_gainers/latest.json", _top_data)
    if _top_data and _top_data.get("spot_pct_version")!=2:_top_data=None
    from mexc_top_gainers import _rank, _merged, early_watch
    if st.session_state.get("_spot_pct_version")!=2:
        st.session_state.pop("_live_top_history",None)
        st.session_state.pop("_early_crossings",None)
        st.session_state["_spot_pct_version"]=2
    _live_ts, _live_markets, _live_errors = _live_top_tickers()
    if _live_errors:
        st.warning("API trực tiếp: " + " | ".join(_live_errors))
    if any(_live_markets.values()):
        # History has no collected_at_utc; use raw remote history if available.
        _history = _remote_mexc_snapshot("data/mexc_top_gainers/history.json") or {}
        _samples = {int(item["ts"]): item for item in (_history.get("snapshots", []) if _history.get("spot_pct_version")==2 else [])
                    if 0 < _live_ts - int(item["ts"]) <= 1800}
        for item in st.session_state.get("_live_top_history", []):
            if item.get("spot_pct_version")==2 and 0 < _live_ts - int(item["ts"]) <= 1800:
                _samples[int(item["ts"])] = item
        _saved_events = list((_top_data or {}).get("early_events", []))
        _saved_events += st.session_state.get("_early_crossings", [])
        _unique_events = {(e["market"], e["coin"], e["level"]): e
                          for e in sorted(_saved_events, key=lambda e: e["ts"], reverse=True)}
        _watch, _events = early_watch(_live_markets, list(_samples.values()), _live_ts,
                                      list(_unique_events.values()))
        st.session_state["_early_crossings"] = _events
        _a, _b, _c = st.columns(3)
        _a.metric("Spot đã quét", len(_live_markets.get("SPOT", {})))
        _b.metric("Futures đã quét", len(_live_markets.get("FUTURES", {})))
        _c.metric("Coin trong vùng 5–10%", len(_watch))
        from mexc_top_gainers import score_early, technical_phase, stable_phase, _change_since
        # Candidate discovery spans both markets, not just the 5–10% band.
        _watch_map = {(w["market"], w["coin"]): w for w in _watch}
        _fresh_keys = {(e["market"], e["coin"]) for e in _events if 0 <= _live_ts-e["ts"] <= 300}
        from pump_focus import choose
        _bucket = _live_ts // 300
        _held = st.session_state.get("_focus_held", {})
        _futures = _live_markets.get("FUTURES", {})
        if st.session_state.get("_focus_bucket") != _bucket:
            _selected, _evidence = choose(_futures, list(_samples.values()), _live_ts, _held)
            st.session_state["_focus_keys"] = _selected
            st.session_state["_focus_evidence"] = _evidence
            st.session_state["_focus_bucket"] = _bucket
        _selected = [c for c in st.session_state.get("_focus_keys", []) if c in _futures]
        _guard_keys = [c for c in st.session_state.get("_guard_priority",[]) if c in _futures]
        _focus_pairs = tuple(_futures[c]["pair"] for c in dict.fromkeys(_guard_keys + _selected))
        _keys = [("FUTURES",c) for c in _selected]
        _by_key = {("FUTURES",c): _watch_map.get(("FUTURES",c), {**_futures[c],"status":"THEO DÕI"}) for c in _selected}
        _minute = (_live_ts//60)%5
        _batch = _keys[_minute*16:(_minute+1)*16]
        _pairs = tuple((m,_futures[c]["pair"]) for m,c in _batch)
        _keys = _batch
        st.caption(f"Nhóm trọng tâm Futures: {len(_selected)}/80 coin; lượt chi tiết {len(_pairs)} coin. Chọn theo proxy biến động GTGD 24H, động lượng và khám phá; xác nhận volume bằng nến thật.")
        from volume_radar import priority, update_history, rank_alerts
        import time as _volume_time
        with _volume_slot:
            st.subheader("🔥 VOLUME RADAR — MEXC FUTURES")
            st.caption("Chỉ hiển thị volume đột biến so với nền của chính coin. GTGD 24H chỉ là thông tin thanh khoản, không tự tạo cảnh báo hay suất ưu tiên quét. BTC và coin lớn vẫn được xét nếu thật sự có biến động bất thường.")
            _spike_slot = st.container()
        _volume_minute = _live_ts // 60
        if st.session_state.get("_volume_minute") != _volume_minute:
            _default_keys = priority(_futures, list(_samples.values()), _live_ts)
            try:
                _v5_keys = [c for c in tracker_v5.priority_coins(_live_ts, limit=4) if c in _futures]
            except Exception:
                _v5_keys = []
            st.session_state["_volume_keys"] = list(dict.fromkeys(_v5_keys + _guard_keys + _default_keys))[:8]
            st.session_state["_volume_minute"] = _volume_minute
        _volume_pairs = tuple(("FUTURES", _futures[c]["pair"]) for c in
                              st.session_state.get("_volume_keys", []) if c in _futures)
        _combined_pairs = tuple(sorted(set(_pairs + _volume_pairs)))
        _details = _early_candle_details(_combined_pairs)
        _momentum = {key: value for key,value,error in _details}
        _volume_now = int(_volume_time.time())
        # Fetch/reuse a recent ticker after the slower detail batch. The V5
        # state machine never attaches fresh candle evidence to an old quote.
        try:
            _track_ts, _track_markets, _track_err = _guard_live_tickers()
            if not paper_worker_active() and _track_markets and not _track_err and 0 <= int(_volume_time.time())-_track_ts <= tracker_v5.TICK_FRESH:
                tracker_v5.tick(_track_markets, _track_ts, source="web")
                tracker_v5.ingest_candles(_track_markets, _momentum, int(_volume_time.time()), source="web")
        except Exception as exc:
            st.caption("Tracker V5: chưa đồng bộ được nến chi tiết — " + str(exc)[:120])
        _volume_history = update_history(st.session_state.get("_volume_history", {}),
                                        _futures, _momentum, _volume_now)
        st.session_state["_volume_history"] = _volume_history
        with _spike_slot:
            st.markdown("**TOP VOLUME ĐỘT BIẾN — xếp theo RVOL (60 phút gần nhất)**")
            st.caption("Xếp giảm dần: RVOL 1M → RVOL 5M → RVOL 15M → GTGD 5M → GTGD 24H. Thiếu dữ liệu xếp cuối ở từng tiêu chí. Xem Độ mới để phân biệt lịch sử.")
            st.caption(f"Nến chi tiết lượt này: {len(_combined_pairs)} cặp (tối đa 8 ưu tiên riêng, cộng nhóm kỹ thuật). "
                       "RVOL 1M ≥ 2 hoặc 5M/15M ≥ 3, GTGD cửa sổ ≥ 500 USDT. "
                       "Chỉ nến đã đóng; không chờ hai nến xác nhận.")
            _volume_rows = []
            for _rank_no, _event in enumerate(rank_alerts(_volume_history.values()), 1):
                _age = _volume_now - _event["ts"]
                _volume_rows.append({"Hạng": _rank_no, **{k:v for k,v in _event.items() if k != "ts"},
                                     "Giờ nến VN": pd.to_datetime(_event["ts"], unit="s", utc=True).tz_convert("Asia/Ho_Chi_Minh").strftime("%H:%M:%S"),
                                     "Phút từ nến": round(_age/60, 1),
                                     "Độ mới": "Mới" if _age <= 180 else "Lịch sử"})
            if _volume_rows:
                _volume_frame = pd.DataFrame(_volume_rows)
                _volume_columns = ["Hạng", "Coin", "Cảnh báo", "Độ mới", "RVOL 1M", "RVOL 5M",
                                   "RVOL 15M", "GTGD 5M USDT", "GTGD 24H USDT", "1M %", "5M %", "15M %",
                                   "24H %", "Phút từ nến", "Giờ nến VN", "Giá ticker lúc phát hiện"]
                _dump_frame = _volume_frame[_volume_frame["Cảnh báo"] == "DUMP VOLUME"]
                if not _dump_frame.empty:
                    st.markdown("**🔴 GIÁ GIẢM KÈM VOLUME ĐỘT BIẾN — kiểm tra rủi ro xả**")
                    st.dataframe(_dump_frame[_volume_columns], hide_index=True, use_container_width=True)
                    st.caption("DUMP VOLUME là giá giảm kèm volume cao, không phải bằng chứng bán ròng; xem tuổi nến để biết độ mới.")
                st.dataframe(_volume_frame[_volume_columns], hide_index=True, use_container_width=True)
            else:
                st.info("Chưa phát hiện volume đột biến trong các cặp đã quét ở phiên này.")
            _valid = sum(v is not None and 0 <= _volume_now-v["closed_ts"] <= 180 for v in _momentum.values())
            st.caption(f"Nến hợp lệ mới: {_valid}/{len(_combined_pairs)}. Lịch sử 60 phút trong phiên web, "
                       "không phải giám sát 24/7. Nến quét theo mẫu nên có thể bỏ lỡ biến động. "
                       "Cảnh báo volume không xác nhận lực mua hay giá sẽ tăng tiếp.")
            _volume_errors = [f"{key[1]}: {error}" for key,value,error in _details if error]
            if _volume_errors:
                with st.expander(f"Lỗi API nến ({len(_volume_errors)})"):
                    st.code("\n".join(_volume_errors[:30]))
        _prev = st.session_state.get("_technical_states", {})
        _states, _summary, _detail_rows = dict(_prev), [], []
        for key in _keys:
            if key not in _by_key:
                continue
            m,c = key
            w = _by_key[key]
            current = _live_markets[m][c]
            data = _momentum.get((m,current["pair"]))
            phase, reason = technical_phase(w, data, _live_ts)
            ident = m + ":" + c
            stable = stable_phase(_prev, ident, phase, data["closed_ts"] if data else None, _live_ts)
            _states[ident] = stable
            shown = stable["phase"]
            if phase in ("CẢNH BÁO SỚM PRE-PUMP","CHUẨN BỊ PUMP","BẮT ĐẦU PUMP","PUMP MẠNH"):
                _held[c] = _live_ts
            _summary.append({"Coin":c, "Sàn":m, "Trạng thái":shown,
                             "24H %":round(w["change24_pct"],2),
                             "Lý do":reason if shown == phase else "Chờ thêm nến đóng",
                             "RVOL":data["rvol"] if data else None,
                             "Sơ bộ":phase if shown == "CHỜ XÁC NHẬN" else "", "ts":data["closed_ts"] if data else 0})
            _detail_rows.append({**score_early(w,_events,_live_ts,data), "technical_phase":shown,
                                 "reason":reason, "buy_share_pct":round(data["buy_share"]*100,1) if data and data.get("buy_share") is not None else None})
        st.session_state["_technical_states"] = {k:v for k,v in _states.items() if 0<=_live_ts-v.get("since",0)<=900}
        st.session_state["_focus_held"] = {k:v for k,v in _held.items() if 0<=_live_ts-v<=900}
        _recent_rows = {r["Coin"]:r for r in st.session_state.get("_focus_rows",[]) if r["Coin"] in _selected and 0<=_live_ts-r.get("ts",0)<=360}
        _recent_rows.update({r["Coin"]:r for r in _summary if 0<=_live_ts-r.get("ts",0)<=180})
        _summary=[{**r, "Tuổi nến (phút)": round((_live_ts-r["ts"])/60, 1)} for r in _recent_rows.values()]
        st.session_state["_focus_rows"]=_summary
        _pending=[r for r in _summary if r.get("Sơ bộ")]
        if _pending:
            st.markdown("**CẢNH BÁO SƠ BỘ — chưa đủ hai nến xác nhận**")
            st.dataframe(pd.DataFrame(_pending),hide_index=True,use_container_width=True)
        st.caption("Bảng kỹ thuật: xác nhận hai nến đóng riêng biệt trước khi nâng trạng thái; suy yếu được cập nhật khi quét lại. Giữ quan sát tối đa 6 phút (xem tuổi nến); không dự báo chắc chắn pump.")
        for _phase in ("CẢNH BÁO SỚM PRE-PUMP", "CHUẨN BỊ PUMP", "BẮT ĐẦU PUMP", "PUMP MẠNH"):
            _group = sorted([x for x in _summary if x["Trạng thái"] == _phase], key=lambda x:(x["Coin"],x["Sàn"]))
            st.markdown("**" + _phase + "**")
            if _group:
                st.dataframe(pd.DataFrame(_group), hide_index=True, use_container_width=True)
            else:
                st.caption("Chưa có coin xác nhận.")
        with st.expander("Theo dõi / suy yếu / chưa xác nhận và dữ liệu kỹ thuật"):
            if _summary:
                st.dataframe(pd.DataFrame(_summary), hide_index=True, use_container_width=True)
            if _detail_rows:
                st.dataframe(pd.DataFrame(_detail_rows), hide_index=True, use_container_width=True)
            st.caption("Tỷ lệ mua chủ động chỉ hiển thị khi API Spot cung cấp dữ liệu hợp lệ; Futures chưa có chỉ số này. RVOL và GTGD không phải mua ròng.")
        with st.expander("Coin trong vùng 5–10% và lịch sử vượt mốc"):
            if _watch:
                st.dataframe(pd.DataFrame(_watch), hide_index=True, use_container_width=True)
            if _events:
                _event_frame = pd.DataFrame(_events)
                _event_frame["giờ VN"] = pd.to_datetime(_event_frame["ts"],unit="s",utc=True).dt.tz_convert("Asia/Ho_Chi_Minh").dt.strftime("%H:%M:%S")
                st.dataframe(_event_frame.drop(columns="ts"), hide_index=True, use_container_width=True)
        st.caption(f"Quét ticker toàn thị trường; phân tích nến tối đa {len(_pairs)} cặp mỗi lượt. Danh sách chi tiết thay đổi theo phút.")
        _ranked = _rank({f"{market}:{coin}": row for market, values in _live_markets.items()
                         for coin, row in values.items()}, list(_samples.values()), _live_ts)
        _samples[_live_ts] = {"ts": _live_ts, "spot_pct_version":2,"markets": {
            market: {coin: {"price": row["price"], "change24_pct": row["change24_pct"], "turnover24_usdt":row["turnover24_usdt"]}
                     for coin, row in values.items()} for market, values in _live_markets.items()}}
        st.session_state["_live_top_history"] = sorted(_samples.values(), key=lambda x: x["ts"])[-125:]
        _top_data = {"spot_pct_version":2,"collected_at_utc": pd.Timestamp(_live_ts, unit="s", tz="UTC").isoformat(),
                     "spot_universe": len(_live_markets.get("SPOT", {})),
                     "futures_universe": len(_live_markets.get("FUTURES", {})),
                     "spot_top30": [x for x in _ranked if x["market"] == "SPOT"],
                     "futures_top30": [x for x in _ranked if x["market"] == "FUTURES"],
                     "merged": _merged(_ranked), "new_alerts": []}
        st.caption("Nguồn: ticker MEXC trực tiếp; động lượng từ lịch sử quan sát.")
    else:
        with _volume_slot:
            st.warning("Volume Radar: không lấy được ticker trực tiếp; không hiển thị giá cũ như dữ liệu live.")
        st.warning("Không lấy được ticker trực tiếp. Ẩn bảng Top Gainers để tránh dùng giá cũ.")
        _top_data = None
    with _prob_slot:
        st.subheader("🧠 PUMP AI V4 — 1H / 4H / 12H / 24H")
        from pump_multitimeframe import LABELS as _v4_labels, candidates as _v4_candidates, LATEST as _v4_path
        from pump_probability import read as _v4_read
        import time as _v4_time
        _v4_remote = _remote_mexc_snapshot("data/mexc_velocity/probability_v4_latest.json") or {}
        _v4_report = max((_v4_remote, _v4_read(_v4_path) or {}), key=lambda r: r.get("ts",0))
        _v4_end = int(_v4_time.time())//300*300
        st.caption("Mục tiêu chạm đỉnh nến tương lai: +3%/1H, +5%/4H, +10%/12H, +20%/24H. Điểm kỹ thuật là quy tắc thử nghiệm, KHÔNG phải xác suất.")
        _horizon = st.selectbox("Khung xếp hạng", list(_v4_labels.values()), key="v4_horizon")
        _v4_pairs = tuple(_v4_candidates(_focus_pairs, _v4_end))
        if not _v4_report:
            st.info("Chưa có báo cáo huấn luyện V4. Chỉ hiển thị điểm kỹ thuật; không gán xác suất giả.")
        else:
            st.caption(f"Huấn luyện: tối đa {_v4_report.get('history_days',0)} ngày · {_v4_report.get('history_contracts',0)} hợp đồng · tuổi báo cáo {(int(_v4_time.time())-int(_v4_report.get('ts',0)))//60} phút.")
        _stats = _v4_report.get("targets", {})
        _metrics = st.columns(4)
        for _col, (_key, _label) in zip(_metrics, _v4_labels.items()):
            _s = _stats.get(_key, {})
            _col.metric(_label, {"validated":"Đạt nội bộ","failed_validation":"Chưa đạt"}.get(_s.get("status"),"Thiếu dữ liệu"))
        _v4_live = _cached_v4(_v4_report,_v4_end,_v4_pairs) if _v4_pairs else {"rows":[],"errors":[]}
        _v4_rows = _v4_live.get("rows",[]) if 0 <= int(_v4_time.time())-_v4_end < 300 else []
        st.caption(f"Độ phủ trực tiếp: {len(_v4_rows)}/{len(_v4_pairs)} cặp mẫu (tối đa 24/80 nhóm trọng tâm). Không phải toàn thị trường.")
        if _v4_rows:
            try:
                _flow = _v4_flow()
            except Exception:
                _flow = {}
                st.warning("Không đọc được lưu trữ OI/Spot; vẫn hiển thị dữ liệu nến.")
            _radar = {r["Coin"]:r for r in _summary}
            for _r in _v4_rows:
                _ticker = _futures.get(_r["Coin"], {})
                _f = _flow.get(_r["Coin"], {})
                _t = _radar.get(_r["Coin"], {})
                _r["Funding %"] = _ticker.get("funding_pct")
                _r["OI (hợp đồng)"] = _ticker.get("oi_contracts")
                _r["OI 4H % (mẫu)"] = _f.get("OI 4H % (ước tính)")
                _r["Spot imbalance % (mẫu)"] = _f.get("Spot imbalance % (mẫu)")
                _r["Tuổi OI/Spot (H)"] = _f.get("độ trễ (giờ)")
                _r["RVOL 5M Radar"] = _t.get("RVOL")
                _r["Tuổi Radar (phút)"] = _t.get("Tuổi nến (phút)")
                _r["Radar kỹ thuật"] = _t.get("Trạng thái","Chưa quét")
            _v4_frame = pd.DataFrame(_v4_rows)
            _by_probability = _horizon in _v4_frame and _v4_frame[_horizon].notna().any()
            if _by_probability:
                _v4_frame = _v4_frame[_v4_frame[_horizon].notna()].sort_values([_horizon,"Điểm kỹ thuật","Coin"],ascending=[False,False,True])
                st.markdown("**TOP 10 — theo xác suất đã qua kiểm định nội bộ cho khung chọn**")
            else:
                _v4_frame = _v4_frame.sort_values(["Điểm kỹ thuật","Coin"],ascending=[False,True])
                st.markdown("**TOP 10 — theo điểm kỹ thuật (chưa có xác suất hợp lệ cho khung chọn)**")
            _v4_frame.insert(0,"Hạng",range(1,len(_v4_frame)+1))
            _v4_frame["Đóng nến"] = pd.to_datetime(_v4_frame["Đóng nến"],unit="s",utc=True).dt.tz_convert("Asia/Ho_Chi_Minh").dt.strftime("%d/%m %H:%M")
            _cols=["Hạng","Coin","Điểm kỹ thuật",*_v4_labels.values(),"Nhận định","Rủi ro","RVOL 15M","RVOL 60M","1H %","4H %","24H %","RSI 5M","Funding %","OI (hợp đồng)","OI 4H % (mẫu)","Spot imbalance % (mẫu)","Tuổi OI/Spot (H)","Radar kỹ thuật","RVOL 5M Radar","Tuổi Radar (phút)","Nền 1H %","EMA 5/10 %","Giá đóng nến","Đóng nến"]
            _cfg={k:st.column_config.NumberColumn(k,format="%.2f%%") for k in _v4_labels.values()}
            st.dataframe(_v4_frame[[k for k in _cols if k in _v4_frame]].head(10),column_config=_cfg,hide_index=True,use_container_width=True)
            _choice=st.selectbox("Phân tích chi tiết coin",_v4_frame["Coin"].tolist(),key="v4_coin")
            _detail=_v4_frame[_v4_frame["Coin"]==_choice].iloc[0]
            st.write(f"**{_choice}:** {_detail['Nhận định']}. Rủi ro: {_detail['Rủi ro']}.")
            st.dataframe(_v4_frame[_v4_frame["Coin"]==_choice][[k for k in _cols if k in _v4_frame]],hide_index=True,use_container_width=True)
            _btc = _futures.get("BTC",{}).get("change24_pct")
            if _btc is not None:
                st.caption(f"Bối cảnh BTC Futures 24H: {_btc:+.2f}%.")
            st.caption("OI, Funding, Spot mẫu, BTC và Radar chỉ là bối cảnh bổ sung hiện tại, chưa đưa vào mô hình xác suất vì thiếu chuỗi lịch sử đồng bộ. Ô trống là thiếu dữ liệu. Không phải tín hiệu mua.")
        else:
            st.info("Chưa có nến 5M trực tiếp hợp lệ hoặc nến đã cũ; không dùng dự báo cũ.")
        with st.expander("Kiểm định V4 — tỷ lệ đúng/sai, recall, Brier"):
            st.json(_stats)
            st.caption("Chia thời gian 60/20/20, cửa sổ mục tiêu không chồng lấn, loại nhãn vượt ranh giới; đánh giá nội bộ ngoài mẫu. Precision là tỷ lệ cảnh báo đạt mục tiêu trong tập kiểm định. Mẫu hợp đồng hiện hành có thiên lệch sống sót; chưa kiểm chứng giao dịch thực tế.")
        if _v4_report.get("errors") or _v4_live.get("errors"):
            with st.expander("Lỗi dữ liệu V4"):
                st.write(_v4_report.get("errors",[]) + _v4_live.get("errors",[]))
        if st.checkbox("Hiện mô hình V3 cũ (15–60 phút)",value=False,key="v4_show_v3"):
            st.subheader("🧠 XÁC SUẤT PUMP — FUTURES V3 LIVE")
            from pump_probability import read as _read_prob, LATEST as _prob_path
            import time as _prob_time
            _remote_prob = _remote_mexc_snapshot("data/mexc_velocity/probability_latest.json") or {}
            _local_prob = _read_prob(_prob_path) or {}
            _prob = max((_remote_prob, _local_prob), key=lambda p: p.get("ts", 0))
            _end = int(_prob_time.time()) // 300 * 300
            st.caption("Mục tiêu: đỉnh nến 5M tương lai đạt +3%/15 phút, +5%/30 phút, +10%/60 phút so với giá đóng nến cuối. Không phải lợi nhuận giao dịch.")
            if _prob.get("model") != "candle-v3":
                st.info("Đang chờ GitHub huấn luyện và xuất mô hình V3 lần đầu.")
            else:
                st.caption(f"Huấn luyện: {_prob.get('historical_feature_rows', 0)} mẫu · {_prob.get('history_contracts', 0)} hợp đồng · tuổi mô hình: {(int(_prob_time.time())-int(_prob.get('ts',0)))//60} phút")
                _live_prob = _cached_live_probability(_prob, _end, _focus_pairs)
                _age = int(_prob_time.time()) - _end
                st.caption(f"Quét trực tiếp: {_live_prob.get('coverage', 0)}/{_live_prob.get('requested', 0)} hợp đồng trong nhóm trọng tâm (kiểm định lịch sử chưa xác nhận riêng nhóm này) · tuổi nến: {_age//60} phút")
                if _live_prob.get("status") == "model_unavailable":
                    st.warning("Mô hình hết hạn hoặc chưa khả dụng; chờ huấn luyện mới.")
                elif _live_prob.get("status") == "no_validated_targets":
                    st.info("Chưa có mục tiêu vượt kiểm định ngoài mẫu.")
                elif not 0 <= _age < 300 or _live_prob.get("status") == "stale":
                    st.info("Đang chuyển sang nến 5 phút mới; không dùng dự báo của nến cũ.")
                else:
                    from pump_display import probability_rows
                    _prob_rows = pd.DataFrame(probability_rows(_live_prob.get("rows", []), _prob.get("targets", {}), _summary, int(_prob_time.time())))
                    if _prob_rows.empty:
                        st.info("Chưa có nến trực tiếp hợp lệ để tính xác suất.")
                    else:
                        _prob_rows["Đóng nến"] = pd.to_datetime(_prob_rows["Đóng nến"],unit="s",utc=True).dt.tz_convert("Asia/Ho_Chi_Minh").dt.strftime("%d/%m %H:%M")
                        _order = ["Coin","+3% / 15p","+5% / 30p","+10% / 60p","Radar kỹ thuật","RVOL 5M (AI)","RVOL 5M (Radar)","So với nền +3% / 15p","So với nền +5% / 30p","So với nền +10% / 60p","Giá đóng nến","Đóng nến"]
                        _config = {k:st.column_config.NumberColumn(k,format="%.2f%%") for k in ("+3% / 15p","+5% / 30p","+10% / 60p")}
                        _config.update({k:st.column_config.NumberColumn(k,format="%.2f x") for k in _order if k.startswith("So với nền") or k.startswith("RVOL")})
                        st.dataframe(_prob_rows[[k for k in _order if k in _prob_rows]],column_config=_config,hide_index=True,use_container_width=True)
                        st.caption("Xác suất là khả năng đạt mục tiêu, không phải mức tăng dự kiến. So với nền = xác suất / tần suất pump thực tế trong tập kiểm định. RVOL AI: nến 5M cuối so với trung bình 60 nến 5M trước đó (bỏ qua 1 giờ gần nhất); RVOL Radar dùng nến 1M. Chưa quét chi tiết không có nghĩa là không pump. Giờ đóng nến: Việt Nam. Lọc tài sản phi crypto theo tên, chưa bảo đảm đầy đủ.")
                with st.expander("Kiểm định mô hình và hiệu chỉnh xác suất"):
                    st.json(_prob.get("targets", {}))
                    st.caption("Kiểm định lịch sử trên mẫu hợp đồng hiện đủ điều kiện, có thiên lệch sống sót; không đảm bảo kết quả tương lai.")
                if _prob.get("error_count") or _live_prob.get("errors"):
                    with st.expander("Lỗi tải nến lịch sử hoặc trực tiếp"):
                        st.write(_prob.get("errors", []) + _live_prob.get("errors", []))
    st.subheader("📡 MEXC RADAR — SPOT + FUTURES TOP 30 (BẢNG PHỤ)")
    if _top_data is None:
        st.info("Chưa có dữ liệu Top Gainers. Chạy workflow MEXC five-minute price acceleration watch để tạo snapshot đầu tiên.")
    else:
        _top_time = pd.to_datetime(_top_data.get("collected_at_utc"), utc=True, errors="coerce")
        _top_age = ((pd.Timestamp.now(tz="UTC") - _top_time).total_seconds()
                    if pd.notna(_top_time) else float("inf"))
        st.caption(f"Snapshot UTC: {str(_top_time)[:19]} | Spot đủ điều kiện: {_top_data.get('spot_universe', 0)} | Futures đủ điều kiện: {_top_data.get('futures_universe', 0)}")
        if _top_age < 0 or _top_age > 660:
            st.error("Dữ liệu Top Gainers đã cũ hơn 11 phút hoặc thời gian không hợp lệ. Không dùng làm tín hiệu hiện hành.")
        if _top_age < 0 or _top_age > 660:
            _top_data = {**_top_data, "new_alerts": [], "spot_top30": [], "futures_top30": [], "merged": []}
        _new_top_alerts = pd.DataFrame(_top_data.get("new_alerts", []))
        if not _new_top_alerts.empty:
            st.markdown("**🆕 Mới vào Top 30 / tăng tốc 5 phút**")
            st.dataframe(_new_top_alerts[["market", "coin", "rank", "status", "change24_pct", "change5m_pct", "price"]].head(20),
                         hide_index=True, use_container_width=True)
        _spot_top = pd.DataFrame(_top_data.get("spot_top30", []))
        _futures_top = pd.DataFrame(_top_data.get("futures_top30", []))
        _merged_top = pd.DataFrame(_top_data.get("merged", []))
        _m1, _m2, _m3 = st.columns(3)
        _m1.metric("Spot Top 30", len(_spot_top))
        _m2.metric("Futures Top 30", len(_futures_top))
        _m3.metric("Coin sau khi gộp trùng", len(_merged_top))
        _tab_spot, _tab_futures, _tab_merged = st.tabs(["SPOT TOP 30", "FUTURES TOP 30", "GỘP COIN TRÙNG"])
        _show_cols = ["rank", "coin", "change24_pct", "change5m_pct", "change15m_pct", "peak24_recent_pct", "drop_from_peak_pp", "price", "turnover24_usdt", "phase"]
        with _tab_spot:
            if _spot_top.empty:
                st.info("Spot chưa có mã đạt điều kiện thanh khoản.")
            else:
                st.dataframe(_spot_top[[c for c in _show_cols if c in _spot_top.columns]],
                             hide_index=True, use_container_width=True)
        with _tab_futures:
            if _futures_top.empty:
                st.info("Futures chưa có mã đạt điều kiện thanh khoản.")
            else:
                st.dataframe(_futures_top[[c for c in _show_cols if c in _futures_top.columns]],
                             hide_index=True, use_container_width=True)
        with _tab_merged:
            if _merged_top.empty:
                st.info("Chưa có coin để hợp nhất.")
            else:
                _merged_cols = ["coin", "markets", "best_24h_pct", "best_5m_pct", "best_rank", "turnover24_usdt", "phase"]
                st.dataframe(_merged_top[[c for c in _merged_cols if c in _merged_top.columns]],
                             hide_index=True, use_container_width=True)
        st.download_button("📥 Tải MEXC Spot + Futures Top 30 (CSV)",
                           pd.concat([_spot_top.assign(market="SPOT"), _futures_top.assign(market="FUTURES")], ignore_index=True).to_csv(index=False).encode("utf-8-sig"),
                           file_name="mexc_spot_futures_top30.csv", mime="text/csv")
    st.caption("Top 30 được xếp theo % thay đổi 24H do MEXC cung cấp; 5M là chênh lệch giữa hai snapshot thực nếu có lịch sử. Workflow 5 phút có thể bỏ lỡ biến động nhanh. Không phải xác suất pump hay khuyến nghị mua.")
    st.divider()

    # Main-screen early-warning panel: keep pre-pump candidates separate from 24H gainers.
    st.subheader("🎯 MEXC PRE-PUMP RADAR — COIN ĐANG TÍCH LŨY / MỚI CÓ DÒNG TIỀN")
    st.caption("Ưu tiên dấu hiệu sớm: nền giá co hẹp, volume nền giảm rồi tăng trở lại, giá áp sát vùng cản và động lượng 1–3 phút mới xuất hiện. Không yêu cầu coin phải tăng 25%, 50% hay 100%.")
    _quality_main = read_quality_latest() or {}
    _early_main = read_early_latest() or {}
    _now_main = pd.Timestamp.now(tz="UTC")
    def _feed_fresh(payload):
        stamp = pd.to_datetime(payload.get("collected_at_utc"), utc=True, errors="coerce")
        age = (_now_main - stamp).total_seconds() if pd.notna(stamp) else float("inf")
        return stamp, age, 0 <= age <= MAX_LAG_SECONDS
    _qstamp, _qage, _qfresh = _feed_fresh(_quality_main)
    _estamp, _eage, _efresh = _feed_fresh(_early_main)
    _pm1, _pm2, _pm3 = st.columns(3)
    _pm1.metric("Hợp đồng có dữ liệu", int(_quality_main.get("universe_size", 0)))
    _pm2.metric("Mẫu phân tích nền 5M", int(_quality_main.get("scanned_5m", 0)))
    _pm3.metric("Mẫu phân tích động lượng 1M", int(_early_main.get("scanned_1m", 0)))
    st.caption(f"Quét xoay vòng toàn bộ thị trường: 5M dự kiến phủ hết sau {_quality_main.get('estimated_full_cycle_minutes', '—')} phút; 1M dự kiến phủ hết sau {_early_main.get('estimated_full_cycle_minutes', '—')} phút. Mỗi lượt không thể gọi mọi nến của mọi hợp đồng cùng lúc.")
    st.caption("Nền 5M: " + (f"cập nhật {str(_qstamp)[:19]} UTC" if pd.notna(_qstamp) else "chưa có dữ liệu") +
               (" · ĐANG CẬP NHẬT" if _qfresh else " · DỮ LIỆU CŨ / KHÔNG DÙNG LÀM TÍN HIỆU") +
               " | Động lượng 1M: " +
               (f"cập nhật {str(_estamp)[:19]} UTC" if pd.notna(_estamp) else "chưa có dữ liệu") +
               (" · ĐANG CẬP NHẬT" if _efresh else " · DỮ LIỆU CŨ / KHÔNG DÙNG LÀM TÍN HIỆU"))
    _main_candidates = []
    if _qfresh:
        for _r in _quality_main.get("rows", []):
            _state = str(_r.get("trạng thái", ""))
            if _state.startswith(("1.", "2.", "0.")):
                _main_candidates.append({
                    "coin": _r.get("coin"), "nguồn": "NỀN 5M",
                    "trạng thái": _state, "giá": _r.get("giá"),
                    "RVOL": _r.get("RVOL 5m"), "24H %": _r.get("24H %"),
                    "đến đỉnh nền %": _r.get("đến đỉnh nền %"),
                    "tăng từ đáy 1H %": _r.get("tăng từ đáy 1H %"),
                    "lý do": _r.get("lý do"),
                })
    if _efresh:
        for _r in _early_main.get("rows", []):
            _state = str(_r.get("trạng thái", ""))
            if _state in ("CẢNH BÁO SỚM PRE-PUMP", "MỚI BẬT LÊN — 1–2 NẾN", "DÒNG TIỀN NHÍCH LÊN — THEO DÕI"):
                _main_candidates.append({
                    "coin": _r.get("coin"), "nguồn": "ĐỘNG LƯỢNG 1M",
                    "trạng thái": _state, "giá": _r.get("giá"),
                    "RVOL": _r.get("RVOL 1m"), "24H %": _r.get("24h %"),
                    "đến đỉnh nền %": _r.get("so với đỉnh trước %"),
                    "tăng từ đáy 1H %": _r.get("tăng từ đáy 30m %"),
                    "lý do": f"1M {_r.get('1m %')}% · 3M {_r.get('3m %')}% · 15M {_r.get('15m %')}%",
                })
    if _main_candidates:
        _main_df = pd.DataFrame(_main_candidates)
        _main_df["_priority"] = _main_df["trạng thái"].map({
            "CẢNH BÁO SỚM PRE-PUMP": -1,
            "MỚI BẬT LÊN — 1–2 NẾN": 0,
            "1. NÉN GIÁ — CHỜ DÒNG TIỀN": 1,
            "DÒNG TIỀN NHÍCH LÊN — THEO DÕI": 2,
            "2. BREAKOUT GIỮ GIÁ — CHƯA ĐUỔI": 3,
        }).fillna(9)
        _main_df = _main_df.sort_values(["_priority", "RVOL"], ascending=[True, False]).drop(columns="_priority")
        st.metric("Ứng viên PRE-PUMP đang còn dữ liệu mới", len(_main_df))
        st.dataframe(_main_df.head(35), hide_index=True, use_container_width=True)
        st.download_button("📥 Tải danh sách PRE-PUMP MEXC (CSV)",
                           _main_df.to_csv(index=False).encode("utf-8-sig"),
                           file_name="mexc_prepump_candidates.csv", mime="text/csv")
    else:
        st.info("Chưa có ứng viên đạt tiêu chí PRE-PUMP trong snapshot mới. Bộ lọc không tự gắn nhãn chỉ vì giá tăng.")
    if _quality_main.get("errors") or _early_main.get("errors"):
        with st.expander("Lỗi API của bộ quét PRE-PUMP"):
            st.code("\n".join(((_quality_main.get("errors") or []) + (_early_main.get("errors") or []))[:30]))

    st.divider()

    st.subheader("🔔 MEXC — VỪA VƯỢT +5% / +10% (24H)")
    st.caption("Cảnh báo ghi nhận lần đầu vượt ngưỡng theo ticker 24H của MEXC. "
               "Chỉ xác nhận việc vượt mốc, KHÔNG dự báo giá sẽ tăng tiếp hay điểm mua an toàn.")
    from mexc_threshold import read_events as read_threshold_events, recent_events as recent_threshold_events
    _recent = recent_threshold_events(read_threshold_events(), int(pd.Timestamp.now(tz="UTC").timestamp()))
    _vel_now = read_latest()
    if _vel_now is None:
        st.info("Chưa có snapshot MEXC. Cần chạy bộ thu thập ít nhất hai lần cách nhau khoảng 5 phút.")
    else:
        _vt = pd.to_datetime(_vel_now.get("collected_at_utc"), utc=True, errors="coerce")
        _age = (pd.Timestamp.now(tz="UTC") - _vt).total_seconds() if pd.notna(_vt) else float("inf")
        if _age < 0 or _age > MAX_LAG_SECONDS:
            st.warning("Bộ thu thập MEXC đang chậm / lỗi, các cảnh báo dưới đây là lịch sử.")
        if _recent:
            _alert_frame = pd.DataFrame([{
                "coin": e["coin"], "vừa vượt": f'+{e["mốc"]}% (24H)',
                "giá phát hiện": e["giá lần đầu"], "tăng 24H lúc báo %": e["tăng 24H %"],
                "tăng giữa 2 lần quét %": e["tăng từ snapshot trước %"],
                "thời điểm UTC": e["lúc UTC"],
                "trạng thái": e["trạng thái"]
            } for e in _recent])
            st.dataframe(_alert_frame.head(20), use_container_width=True, hide_index=True)
            st.caption("Danh sách lưu 60 phút để theo dõi. Không phát lại một ngưỡng của cùng coin trong 24 giờ.")
        else:
            st.info("Chưa có coin lần đầu vượt +5% hoặc +10% đủ điều kiện trong 60 phút gần nhất.")
    st.caption("Quét tất cả hợp đồng Futures USDT hợp lệ có turnover >=100.000 USDT mỗi lượt; "
               "lịch 5 phút có thể trễ hoặc bỏ qua một lần vượt mốc. "
               "Telegram chỉ gửi nếu đã thiết lập hai GitHub Actions Secrets; mặc định chỉ hiển thị trên web.")
    st.divider()

    st.subheader("🎯 MEXC — LỌC NÉN TRƯỚC PUMP / TRÁNH XẢ 15 PHÚT")
    st.caption("Thay đổi cách chọn: ưu tiên nền giá nén và volume nền suy giảm, sau đó mới "
               "xem breakout giữ vùng giá. Cảnh báo xả hoặc tăng nóng không phải lệnh bán.")
    quality_state = read_quality_latest()
    if quality_state is None:
        st.info("Chưa có lần quét theo bộ lọc mới. Mở GitHub Actions và chạy "
                "MEXC five-minute price acceleration watch để bắt đầu thu thập.")
    else:
        qt = pd.to_datetime(quality_state.get("collected_at_utc"), utc=True, errors="coerce")
        lag = ((pd.Timestamp.now(tz="UTC") - qt).total_seconds()
               if pd.notna(qt) else float("inf"))
        st.caption(f"Bộ lọc đã xem {quality_state.get('scanned_5m', 0)} hợp đồng trong "
                   f"{quality_state.get('universe_size', 0)} hợp đồng có dữ liệu, "
                   f"lần quét UTC: {str(qt)[:19]}. Đây là một tập chọn mẫu.")
        if lag < 0 or lag > MAX_LAG_SECONDS:
            st.error("Dữ liệu quá cũ (>11 phút) hoặc thời gian không hợp lệ. "
                     "Không coi trạng thái đang hiển thị là tín hiệu hiện hành.")
        # Preserve first alerts for up to 15 minutes even if subsequent scans
        # no longer show the one-candle breakout pattern.
        from mexc_fresh import FRESH
        recent_alerts = []
        if 0 <= lag <= MAX_LAG_SECONDS:
            for ev in read_events():
                event_age = (pd.Timestamp.now(tz="UTC") -
                             pd.to_datetime(ev["ts"], unit="s", utc=True)).total_seconds()
                if ev.get("trạng thái") == FRESH and 0 <= event_age <= 15*60:
                    recent_alerts.append({
                        "coin":ev["coin"],
                        "báo lần đầu UTC":pd.to_datetime(ev["ts"],unit="s",utc=True),
                        "giá lúc báo":ev["entry_snapshot_price"],
                        "phút từ lúc báo":round(event_age/60,1),
                        "trạng thái":"MỚI PHÁ NỀN — CHƯA XÁC NHẬN TIẾP DIỄN",
                    })
        if recent_alerts:
            st.caption("Cảnh báo mới trong 15 phút gần nhất (giữ lại từ nhật ký, không gửi lệnh).")
            st.dataframe(pd.DataFrame(recent_alerts).drop_duplicates("coin").head(15),
                         hide_index=True, use_container_width=True)
        qr = pd.DataFrame(quality_state.get("rows", []))
        if qr.empty:
            st.info("Chưa có đồng nào đạt nền nén / breakout giữ giá; "
                    "không tạo tín hiệu chỉ vì volume tăng đột biến.")
        else:
            newly = qr[(qr["trạng thái"].astype(str).str.startswith("0.")) &
                       (qr["mới phát"].fillna(False) == True)] if "mới phát" in qr else qr.iloc[:0]
            st.metric("Phá nền MỚI phát trong lượt quét", len(newly))
            if not newly.empty:
                st.dataframe(newly.head(10), hide_index=True, use_container_width=True)
            good = qr[qr["trạng thái"].astype(str).str.startswith(("1.", "2."))]
            if good.empty and newly.empty:
                st.info("Chưa có coin vừa phá nền hoặc tích lũy/giữ giá đạt điều kiện.")
            elif not good.empty:
                st.caption("Theo dõi nền nén / xác nhận giữ giá (không phải tín hiệu mua)")
                st.dataframe(good.head(15), hide_index=True, use_container_width=True)
            with st.expander("Xem những coin có cảnh báo xả / dữ liệu quét", expanded=False):
                st.dataframe(qr, hide_index=True, use_container_width=True)
                st.download_button("📥 Xuất bảng nén / breakout",
                                   qr.to_csv(index=False).encode("utf-8-sig"),
                                   file_name="mexc_quality_watch.csv", mime="text/csv")
        with st.expander("📊 Tự kiểm chứng: giá sau 15 / 30 / 60 phút", expanded=False):
            events = read_events()
            evaluation = simple_summary(events)
            st.caption("So sánh giá ticker chụp tại tín hiệu với giá ticker chụp về sau. "
                       "Không phải TP/SL, chưa tính phí, có thể thiếu mốc và không đại diện toàn thị trường.")
            st.write(f"Tín hiệu đã đủ quan sát sau 15 phút: {evaluation['evaluated_15']}.")
            if evaluation["evaluated_15"]:
                st.write(f"Tỷ lệ giá cao hơn sau ~15 phút: {evaluation['positive_15_pct']}%; "
                         f"biến động trung bình: {evaluation['avg_15_pct']}%; "
                         f"tỷ lệ giảm sâu từ 2%: {evaluation.get('dump_15_pct')}%.")
                by_state = pd.DataFrame(evaluation.get("by_state", []))
                if not by_state.empty:
                    st.dataframe(by_state, use_container_width=True, hide_index=True)
            detail = outcomes_table(events)
            if not detail.empty:
                st.dataframe(detail, hide_index=True, use_container_width=True)
        if quality_state.get("errors"):
            with st.expander(f"Lỗi API bộ quét mới ({len(quality_state['errors'])})"):
                st.code("\n".join(quality_state["errors"][:20]))
        if quality_state.get("evaluation_error"):
            st.warning("Chưa lưu được báo cáo kiểm chứng: " +
                       quality_state["evaluation_error"])
    st.caption("Tín hiệu phá nền mới yêu cầu 48H lịch sử hợp lệ, chỉ cảnh báo lần đầu. "
               "Các ngưỡng là giả thuyết chưa kiểm định. Quét 5 phút có thể bỏ lỡ "
               "các biến động ngắn; tiêu chuẩn nghiêm ngặt làm giảm cả tín hiệu giả lẫn số tín hiệu.")
    st.divider()

    with st.expander("📁 Bộ quét cũ: Early-Pump 1M và gia tốc 5–15M (đối chứng)", expanded=False):
        st.subheader("🚀 MEXC EARLY-PUMP — NẾN 1M / 3M")
        st.caption("Ưu tiên 1–2 nến xanh đầu, khối lượng mới tăng và giá chưa xa đáy gần nhất. "
                   "Không phải xác suất pump; lịch quét mỗi 5 phút có thể bỏ lỡ biến động dưới 5 phút.")
        early_payload = read_early_latest()
        if early_payload is None:
            st.info("Chưa có lần quét MEXC 1M hoàn tất. Chạy workflow MEXC five-minute "
                    "price acceleration watch trên GitHub Actions.")
        else:
            e_time = pd.to_datetime(early_payload.get("collected_at_utc"), utc=True, errors="coerce")
            e_age = ((pd.Timestamp.now(tz="UTC") - e_time).total_seconds()
                     if pd.notna(e_time) else float("inf"))
            st.caption(f"Đã kiểm tra {early_payload.get('scanned_1m', 0)}/"
                       f"{early_payload.get('universe_size', 0)} hợp đồng (danh sách chọn mẫu); "
                       f"lúc {str(e_time)[:19]} UTC.")
            if e_age < 0 or e_age > MAX_LAG_SECONDS:
                st.warning("Lần quét 1M đã cũ hoặc đồng hồ không hợp lệ. "
                           "Dữ liệu dưới đây chỉ để xem lại, không phải tín hiệu đang hoạt động.")
            early_df = pd.DataFrame(early_payload.get("rows", []))
            if early_df.empty:
                st.info("Chưa có mẫu 1–2 nến xanh đầu đạt các bộ lọc giá/volume tại thời điểm quét.")
            else:
                first_candles = early_df[early_df["trạng thái"] == "MỚI BẬT LÊN — 1–2 NẾN"]
                st.metric("Mới bật lên 1–2 nến (quan sát)", len(first_candles))
                if not first_candles.empty:
                    st.dataframe(first_candles.head(20), use_container_width=True, hide_index=True)
                with st.expander("Các mã đang nhích lên hoặc đã tăng quá xa", expanded=False):
                    st.dataframe(early_df, use_container_width=True, hide_index=True)
                    st.download_button("📥 Tải kết quả Early-Pump 1M",
                                       early_df.to_csv(index=False).encode("utf-8-sig"),
                                       file_name="mexc_early_1m.csv", mime="text/csv")
            err = early_payload.get("errors", [])
            if err:
                with st.expander(f"API / dữ liệu Min1 thiếu ({len(err)})"):
                    st.code("\n".join(err[:20]))
        st.caption("Bộ lọc thử nghiệm: 1M +0,2–1,5%, 3M +0,3–2%, RVOL >=1,5; "
                   "không tăng quá 2,5% từ đáy 30 phút đã quan sát, số nến xanh 1–2. "
                   "Đáy 30 phút chỉ tính từ dữ liệu đã xảy ra; không dùng đáy tương lai.")
        st.divider()

        st.subheader("⚡ MEXC — COIN ĐANG TĂNG TỐC 5–15 PHÚT")
        velocity = read_latest()
        if velocity is None:
            st.info("Chưa có dữ liệu từ bộ quét MEXC theo chu kỳ 5 phút. "
                    "Mở GitHub Actions → MEXC five-minute price acceleration watch → Run workflow. "
                    "Cần ít nhất 2–4 lần quan sát hợp lệ để đo biến động 5–15 phút.")
        else:
            timestamp = pd.to_datetime(velocity.get("collected_at_utc"), utc=True, errors="coerce")
            age = ((pd.Timestamp.now(tz="UTC") - timestamp).total_seconds()
                   if pd.notna(timestamp) else float("inf"))
            st.caption(f"Đã theo dõi {velocity.get('universe_size', 0)} hợp đồng MEXC; "
                       f"{velocity.get('history_intervals', 0)} lần chụp giá; "
                       f"bản ghi UTC: {str(timestamp)[:19]}. "
                       "Dữ liệu có thể chậm do lịch GitHub Actions.")
            if age < 0 or age > MAX_LAG_SECONDS:
                st.warning("Dữ liệu MEXC đã cũ (>11 phút) hoặc đồng hồ không hợp lệ. "
                           "Không sử dụng các trạng thái như tín hiệu đang xảy ra lúc này.")
            ticks = pd.DataFrame(velocity.get("rows", []))
            if ticks.empty:
                st.info("Chưa xuất hiện coin đạt tiêu chí tăng tốc trong các lần chụp hợp lệ.")
            else:
                new_burst = ticks[ticks["trạng thái"] == "MỚI TĂNG TỐC — THEO DÕI"]
                st.metric("Coin mới tăng tốc (quan sát, không phải dự báo)", len(new_burst))
                if not new_burst.empty:
                    st.dataframe(new_burst.head(15), use_container_width=True, hide_index=True)
                with st.expander("Xem cả coin đang nhích lên và đã tăng nóng", expanded=False):
                    st.dataframe(ticks, use_container_width=True, hide_index=True)
                    st.download_button("📥 Tải dữ liệu tăng tốc MEXC",
                                       ticks.to_csv(index=False).encode("utf-8-sig"),
                                       file_name="mexc_velocity.csv", mime="text/csv")
        st.caption("Biến động 5/15/60 phút so sánh các giá snapshot đã lưu; "
                   "không phải chứng cứ lệnh mua, không tính volume 5m toàn thị trường, "
                   "không chứng minh khả năng phát hiện pump tương lai.")
        st.divider()


st.subheader("🔴 PRE-DUMP / BREAKDOWN / PANIC SELL — 4 sàn")
st.caption("Quét nến 1H đã đóng, khối lượng nến giảm là proxy (không phải CVD). PANIC SELL chỉ cảnh báo, không mở SHORT đuổi. Điểm Dump là giả thuyết, không phải xác suất.")
if "frame" in st.session_state:
    dump=aggregate_dump(st.session_state["frame"])
    if dump.empty:st.info("Chưa có cảnh báo giảm từ dữ liệu đã quét; kiểm tra lại trạng thái API hoặc quét mới.")
    else:
        c1,c2,c3=st.columns(3)
        c1.metric("Pre-dump",int((dump['Trạng thái']=='PRE-DUMP').sum()))
        c2.metric("Breakdown",int((dump['Trạng thái']=='BREAKDOWN').sum()))
        c3.metric("Panic Sell",int((dump['Trạng thái']=='PANIC SELL').sum()))
        selected_dump=st.radio("Nhóm giảm",["Tất cả","PRE-DUMP","BREAKDOWN","PANIC SELL"],horizontal=True,key="dump_kind")
        display=dump[(dump['Dump Score /100']>=threshold)|(dump['Trạng thái']=='PANIC SELL')]
        if selected_dump!="Tất cả":display=display[display['Trạng thái']==selected_dump]
        st.dataframe(display,hide_index=True,use_container_width=True)
        st.download_button("Tải CSV Dump Scanner",display.to_csv(index=False).encode("utf-8-sig"),"dump_scanner.csv","text/csv")
else:st.info("Nhấn QUÉT NGAY để nhận bảng LONG và cảnh báo giảm.")
_render_market_guard()
_render_mexc_live()

if "frame" in st.session_state:
    frame = st.session_state["frame"]
    st.caption("Quét gần nhất (UTC): " + st.session_state["scan_time"])
    st.subheader("🎯 3 TRẠNG THÁI COIN — DỄ THEO DÕI")
    st.caption("Tín hiệu kỹ thuật, không phải xác suất pump. Breakout chỉ được xác nhận khi "
               "có dữ liệu OI + Spot mẫu đồng thuận ít nhất 2 sàn. Dữ liệu thiếu sẽ không được xác nhận.")
    simplified = three_state_view(
        frame, read_archive(), min_score=threshold,
        min_compression=minimum_compression)
    g1, g2, g3 = st.columns(3)
    g1.metric("Nén trong xu hướng giảm",
              int((simplified["trạng thái"] == DOWN).sum()))
    g2.metric("Tích lũy / theo dõi đảo chiều",
              int((simplified["trạng thái"] == RECOVER).sum()))
    g3.metric("Breakout có xác nhận dòng tiền",
              int((simplified["trạng thái"] == BREAK).sum()))
    if simplified.empty:
        st.info("Chưa có coin nào đạt điều kiện hiển thị. Có thể điều chỉnh ngưỡng lọc.")
    else:
        st.dataframe(simplified, use_container_width=True, hide_index=True)
        st.download_button("📥 Tải bảng 3 trạng thái",
                           simplified.to_csv(index=False).encode("utf-8-sig"),
                           file_name="prepump_3_states.csv", mime="text/csv")
    st.caption("Trạng thái 2 chỉ là ứng viên nghiên cứu, không phải đảo chiều đã xác nhận. "
               "Trạng thái 3 là xác nhận sơ bộ của bộ quy tắc, chưa được chứng minh lợi thế giao dịch.")
    with st.expander("⚡ MEXC FAST-MOVER — Phát hiện biến động sớm 5–15 phút",
                     expanded=False):
        st.caption("Fast-Mover 5–15 phút giữ nguyên điểm hoạt động, nhưng bổ sung giá tăng "
                   "24–48 giờ và khoảng cách từ đáy 48H để phân biệt mới tăng với "
                   "đã tăng xa. Thiếu lịch sử sẽ hiển thị chưa xác nhận. "
                   "Điểm hoạt động KHÔNG phải xác suất pump.")
        fm1, fm2 = st.columns(2)
        with fm1:
            fm_count = st.slider("Hợp đồng MEXC cần kiểm tra", 15, 70, 35, 5,
                                 key="fast_count")
        with fm2:
            fm_liq = st.number_input("Turnover 24h tối thiểu (USDT)",
                                     min_value=100000, max_value=10000000,
                                     value=250000, step=250000, key="fast_liq")
        if st.button("⚡ QUÉT BIẾN ĐỘNG NHANH MEXC", key="fast_run"):
            with st.spinner("Đang kiểm tra nến 5 phút và lịch sử 48H..."):
                fast_data, fast_errors, checked = scan_fast(
                    min_turnover_usdt=fm_liq, max_candidates=fm_count)
            st.session_state["fast_result"] = (fast_data, fast_errors, checked,
                                              pd.Timestamp.now(tz="UTC"))
        if "fast_result" in st.session_state:
            data, errors, count, scanned_at = st.session_state["fast_result"]
            st.caption(f"Đã kiểm tra {count} hợp đồng, lúc {scanned_at:%Y-%m-%d %H:%M UTC}. "
                       "Kết quả chỉ cập nhật khi nhấn nút quét; không tự giám sát liên tục.")
            if data.empty:
                st.info("Chưa có hợp đồng thỏa điều kiện volume/giá trong mẫu đã quét.")
            else:
                st.dataframe(data, use_container_width=True, hide_index=True)
                st.download_button("📥 Tải MEXC Fast-Mover CSV",
                                   data.to_csv(index=False).encode("utf-8-sig"),
                                   file_name="mexc_fast_mover.csv", mime="text/csv")
            if errors:
                with st.expander(f"Lỗi dữ liệu MEXC ({len(errors)})"):
                    st.code("\n".join(errors[:30]))
        st.caption("Nguồn: MEXC Futures ticker 24H + nến 5M và 1H đã đóng. "
                   "Ngưỡng lọc chống mua đuổi: 24H nến +9%, 48H +10%, "
                   "hoặc giá cao hơn đáy 48H +15%. Chỉ quét mẫu hợp đồng, "
                   "không dự báo xác suất tăng giá.")
    with st.expander("⚙️ Phân tích nâng cao: dữ liệu sàn, OI, nhật ký, kiểm định, lỗi API",
                     expanded=False):
        st.subheader("Trạng thái kết nối 4 sàn")
        for ex, info in st.session_state.get("status", {}).items():
            if "KHÔNG" in info:
                st.error(f"{ex.upper()}: {info}")
            else:
                st.caption(f"{ex.upper()}: {info}")
        a, b, c = st.columns(3)
        a.metric("Quan sát", len(frame))
        b.metric("Coin riêng biệt", frame["coin"].nunique() if not frame.empty else 0)
        c.metric("Điểm 4H cao nhất (/100)", int(frame["điểm 4H /100"].max()) if not frame.empty else 0)
        st.subheader("✅ V3.2 — PRE-PUMP CONFIRMATION (SƠ BỘ)")
        st.caption("Điều kiện: setup nén hoặc breakout sớm, dữ liệu OI lưu mới, OI tăng "
                   "ít nhất 3% trong khoảng 3–5 giờ, mẫu giao dịch Spot có mua chủ động "
                   "ít nhất +10%, cùng đạt trên TỐI THIỂU 2 sàn. Đây KHÔNG phải CVD 4H, "
                   "không phải xác suất pump hay tín hiệu vào lệnh.")
        archive_for_confirm = read_archive()
        confirm = confirmation_table(frame, archive_for_confirm)
        if confirm.empty:
            st.info("Chưa có coin hoặc chưa có dữ liệu để đánh giá.")
        else:
            verified = confirm[confirm["xác nhận sơ bộ"].str.startswith("ĐỒNG THUẬN")]
            if verified.empty:
                st.info("Chưa có coin nào đủ xác nhận sơ bộ từ 2 sàn. "
                        "Các trường hợp không đạt được ghi rõ lý do bên dưới.")
            else:
                st.dataframe(verified, use_container_width=True, hide_index=True)
            with st.expander("Xem tất cả coin và lý do chưa xác nhận", expanded=False):
                st.dataframe(confirm, use_container_width=True, hide_index=True)
            st.download_button("📥 Tải kết quả xác nhận", confirm.to_csv(index=False).encode("utf-8-sig"),
                               file_name="pre_pump_confirmation_v32.csv", mime="text/csv")
        st.divider()
        st.subheader("🔥 TOP COIN CÓ TÍN HIỆU PRE-PUMP 4H")
        st.caption("Mỗi coin một dòng. Nhóm ưu tiên được đưa lên đầu; điểm tổng hợp là điểm kỹ thuật, KHÔNG phải xác suất pump. Dữ liệu khác sàn có thể chưa đồng thuận.")
        ranked = aggregate_coin_signals(frame)
        if ranked.empty:
            st.warning("Chưa có dữ liệu để xếp hạng.")
        else:
            candidates = ranked[ranked["mức ưu tiên"] <= 1].copy()
            if only_setups:
                candidates = candidates[candidates["mức ưu tiên"] == 0]
            candidates = candidates[candidates["điểm tổng hợp /100"] >= threshold]
            if candidates.empty:
                st.info("Chưa có coin đạt mức điểm và điều kiện ưu tiên hiện tại. Có thể hạ bộ lọc để xem nhóm theo dõi, nhưng không coi đó là lệnh mua.")
            else:
                st.dataframe(candidates.drop(columns=["mức ưu tiên"]), use_container_width=True,
                             hide_index=True)
            st.download_button("📥 Tải bảng Pre-Pump tổng hợp (CSV)",
                               ranked.drop(columns=["mức ưu tiên"]).to_csv(index=False).encode("utf-8-sig"),
                               file_name="prepump_4h_ranked.csv", mime="text/csv")
        st.divider()
        st.subheader("🕐 V3.1 — LỊCH SỬ DÒNG TIỀN (THU THẬP THEO GIỜ)")
        st.caption("Kho dữ liệu được GitHub Actions cố gắng cập nhật mỗi giờ. "
                   "Tác vụ có thể trễ, thất bại hoặc bị tạm dừng; dữ liệu không liên tục "
                   "không được coi là Spot CVD. Lịch sử mới chỉ bắt đầu khi tác vụ chạy thành công.")
        archived = read_archive()
        cov = historic_coverage(archived)
        if cov["rows"] == 0:
            st.info("Chưa có bản ghi trên repository. Xem tab Actions → Archive public market-flow snapshots; "
                    "cần workflow chạy thành công và có quyền ghi nội dung.")
        else:
            col1, col2, col3 = st.columns(3)
            col1.metric("Số bản ghi OI/Spot mẫu", cov["rows"])
            col2.metric("Số coin được lưu", cov["coins"])
            col3.metric("Bản ghi cuối UTC", str(cov["last"])[:19])
            summary = summarize_flow(archived)
            fresh = summary[summary["độ trễ (giờ)"].between(0, 3)]
            if fresh.empty:
                st.error("Không có dữ liệu mới trong 3 giờ gần nhất. "
                         "Không dùng OI thay đổi 4H cũ để giao dịch.")
            else:
                st.dataframe(fresh, use_container_width=True, hide_index=True)
                st.caption("OI 4H chỉ xuất hiện khi đủ hai quan sát cùng sàn/coin/đơn vị cách nhau 3–5 giờ. "
                           "Spot imbalance là mẫu giao dịch gần nhất của từng lần chụp, "
                           "KHÔNG phải CVD 4 giờ.")
            with st.expander("Lịch sử dữ liệu được lưu"):
                st.dataframe(archived.tail(300), use_container_width=True, hide_index=True)
            st.download_button("📥 Tải dữ liệu quan sát gần đây", archived.to_csv(index=False).encode("utf-8-sig"),
                               file_name="market_flow_observations.csv", mime="text/csv")
        st.divider()
        st.subheader("📓 V3.1 — NHẬT KÝ TÍN HIỆU SAU KHI PHÁT")
        st.caption("Tín hiệu được tác vụ GitHub Actions ghi theo giờ khi chạy thành công. "
                   "Kết quả ~4H là chênh lệch giữa hai giá snapshot cách nhau gần 4 giờ, "
                   "KHÔNG phải backtest TP/SL hoặc tỷ lệ giao dịch khớp thật.")
        log = load_signals()
        if log.empty:
            st.info("Chưa có tín hiệu nào được lưu trên GitHub. Kiểm tra workflow theo giờ. "
                    "Dữ liệu sẽ chỉ xuất hiện kể từ lần thu thập thành công đầu tiên.")
        else:
            st.metric("Số lần chụp tín hiệu được lưu", len(log))
            followed = tracking_table(log, archived)
            st.dataframe(followed, use_container_width=True, hide_index=True)
            st.download_button("📥 Xuất nhật ký tín hiệu", followed.to_csv(index=False).encode("utf-8-sig"),
                               file_name="prepump_31_live_signal_log.csv", mime="text/csv")
            st.caption("Chỉ những bản ghi có giá sau khoảng 4 giờ mới hiện biến động 4H; "
                       "dữ liệu chưa có được để trống. Không suy ra tỷ lệ pump từ các snapshot chưa đủ mẫu.")
        st.divider()
        st.subheader("🌊 DÒNG TIỀN HIỆN TẠI — OI và giao dịch Spot mẫu")
        st.caption("Dữ liệu này KHÔNG phải OI thay đổi 4H hoặc Spot CVD 4H. "
                   "OI là snapshot hiện tại, Spot chỉ là mẫu giao dịch gần nhất. "
                   "Không được sử dụng để tính tỷ lệ thành công lịch sử.")
        if st.button("🔍 Kiểm tra dòng tiền top 8 quan sát", key="flow_probe"):
            with st.spinner("Đang kiểm tra nguồn dữ liệu công khai OKX/MEXC..."):
                flow_frame, flow_errors = run_samples(frame, limit=8)
                st.session_state["flow_frame"] = flow_frame
                st.session_state["flow_errors"] = flow_errors
        if "flow_frame" in st.session_state:
            flow_frame = st.session_state["flow_frame"]
            if flow_frame.empty:
                st.warning("Không có dữ liệu flow hỗ trợ từ nguồn hiện tại.")
            else:
                st.dataframe(flow_frame, use_container_width=True, hide_index=True)
                st.caption("OI OKX có thể hiển thị theo USD hoặc base coin; MEXC theo hợp đồng. "
                           "KHÔNG so sánh/cộng trực tiếp OI giữa sàn. "
                           "Spot imbalance dương là mua chủ động trội trong tập trades được trả về, không phải tín hiệu mua.")
            if st.session_state.get("flow_errors"):
                with st.expander("Nguồn dữ liệu flow không khả dụng"):
                    st.code("\n".join(st.session_state["flow_errors"]))
        st.divider()
        st.subheader("🧪 V3.0 — KIỂM ĐỊNH 4H / 8H / 24H, MFE / MAE")
        st.warning("Thử nghiệm theo thời gian, KHÔNG phải AI đã huấn luyện hoặc win rate đã xác nhận. "
                   "Dùng bộ quy tắc vốn đã được điều chỉnh trên dữ liệu trước đây; "
                   "phần kiểm định cuối kỳ chưa phải mẫu ngoài tập tuyệt đối. "
                   "Chưa dùng Spot CVD, OI lịch sử hoặc funding trong thuật toán.")
        p1, p2, p3 = st.columns(3)
        with p1:
            v3_count = st.slider("V3: cặp sàn–coin", 5, 40, 20, 5, key="v3_pairs")
        with p2:
            v3_cost = st.number_input("V3: phí + trượt giá 2 chiều %", 0.0, 5.0,
                                      0.25, 0.05, key="v3_cost")
        with p3:
            v3_stop = st.number_input("V3: cắt lỗ %", 0.5, 20.0,
                                      2.0, 0.5, key="v3_stop")
        if st.button("🔬 CHẠY KIỂM ĐỊNH V3", key="v3_run"):
            chosen = (frame.sort_values("turnover 24h USDT", ascending=False)
                           .drop_duplicates(["sàn", "coin"]).head(v3_count))
            jobs = []
            for _, item in chosen.iterrows():
                ex = item["sàn"]
                base = item["coin"].removesuffix("/USDT")
                native = (base + "USDT" if ex in ("binance", "bybit") else
                          base + "-USDT-SWAP" if ex == "okx" else base + "_USDT")
                jobs.append((ex, item["coin"], native,
                             float(item["turnover 24h USDT"])))
            windows, cover, errors_v3 = [], [], []
            def run_one(job):
                ex, pair, native, turnover = job
                candles = history(ex, native, lookback=900)
                events = collect_events(candles, signal, ex, pair, native, turnover)
                return len(candles), events
            with st.spinner("Đang kiểm định 24 giờ không chồng lấn theo từng cặp..."):
                with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                    pending = {pool.submit(run_one, job): job for job in jobs}
                    for future in concurrent.futures.as_completed(pending):
                        job = pending[future]
                        try:
                            count, events = future.result()
                            windows.extend(events)
                            cover.append({"sàn": job[0], "coin": job[1],
                                          "nến lịch sử": count, "cửa sổ 24H": len(events),
                                          "sự kiện Scanner": sum(e["nhóm"] is not None for e in events)})
                        except Exception as exc:
                            errors_v3.append(f"{job[0]} {job[1]}: {str(exc)[:140]}")
            dev, hold, boundary = temporal_split(windows, .30, 24)
            st.session_state["v3_data"] = {
                "development": report_rows(dev, "Phát triển", v3_stop, v3_cost),
                "holdout": report_rows(hold, "Cuối kỳ", v3_stop, v3_cost),
                "groups": report_groups(hold, v3_stop, v3_cost),
                "boundary": boundary,
                "coverage": pd.DataFrame(cover),
                "errors": errors_v3,
                "dev_n": len(dev),
                "hold_n": len(hold),
                "dev_signals": sum(e["nhóm"] is not None for e in dev),
                "hold_signals": sum(e["nhóm"] is not None for e in hold),
                "hold_coins": len({e["coin"] for e in hold if e["nhóm"] is not None}),
                "stop": v3_stop,
                "cost": v3_cost,
            }
        if "v3_data" in st.session_state:
            data = st.session_state["v3_data"]
            st.caption(f"Cắt theo thời gian UTC tại: {data['boundary']}; "
                       f"loại 24H quanh ranh giới ở phần phát triển. "
                       "Mỗi cặp chỉ lấy một cửa sổ 24H để tránh tín hiệu chồng lấn trong cùng cặp.")
            n1, n2, n3 = st.columns(3)
            n1.metric("Tín hiệu phần phát triển", data["dev_signals"])
            n2.metric("Tín hiệu phần cuối kỳ", data["hold_signals"])
            n3.metric("Coin có tín hiệu cuối kỳ", data["hold_coins"])
            if data["hold_signals"] < 200 or data["hold_coins"] < 10:
                st.error("KHÔNG ĐỦ CƠ SỞ ĐÁNH GIÁ GIAO DỊCH THỰC: "
                         "cần thêm tín hiệu độc lập và nhiều coin trên giai đoạn chưa dùng chỉnh tham số.")
            st.markdown("**Đánh giá cuối kỳ (70/30 theo thời gian, có khoảng cách 24H)**")
            st.dataframe(data["holdout"], use_container_width=True, hide_index=True)
            st.markdown("**So sánh nhóm tín hiệu tại 4H / TP +4% / SL theo cấu hình**")
            if data["groups"].empty:
                st.info("Chưa có tín hiệu đủ điều kiện ở phần cuối kỳ.")
            else:
                st.dataframe(data["groups"], use_container_width=True, hide_index=True)
            with st.expander("Xem kết quả phần phát triển và độ phủ dữ liệu"):
                st.dataframe(data["development"], use_container_width=True, hide_index=True)
                st.dataframe(data["coverage"], use_container_width=True, hide_index=True)
            if data["errors"]:
                with st.expander(f"Lỗi dữ liệu kiểm định V3 ({len(data['errors'])})"):
                    st.code("\n".join(data["errors"][:40]))
            if not data["holdout"].empty:
                st.download_button("📥 Tải báo cáo V3 (CSV)",
                                   data["holdout"].to_csv(index=False).encode("utf-8-sig"),
                                   file_name="pre_pump_v3_temporal_validation.csv",
                                   mime="text/csv")
        st.divider()
        st.subheader("📊 PRE-PUMP ACCURACY TRACKER — Kiểm định lịch sử 4H")
        st.warning("KIỂM ĐỊNH HỒI TƯỞNG, CHƯA PHẢI WIN RATE THỰC TẾ. "
                   "Chỉ dùng dữ liệu nến 1H gần đây và bộ quy tắc hiện tại. "
                   "Kết quả có thể sai lệch do chọn mẫu, quá ít dữ liệu, phí ước tính "
                   "và chưa tính funding. Không dùng như lời khuyên mua.")
        h1, h2, h3, h4 = st.columns(4)
        with h1:
            take_pct = st.number_input("Chốt lời (%)", min_value=0.5, max_value=30.0,
                                       value=4.0, step=0.5, key="bt_take")
        with h2:
            stop_pct = st.number_input("Cắt lỗ (%)", min_value=0.5, max_value=20.0,
                                       value=2.0, step=0.5, key="bt_stop")
        with h3:
            costs_pct = st.number_input("Phí + trượt giá hai chiều (%)",
                                        min_value=0.0, max_value=5.0,
                                        value=0.25, step=0.05, key="bt_cost")
        with h4:
            sample_count = st.slider("Số quan sát để thử", 5, 40, 20, 5, key="bt_symbols")
        if st.button("🧪 CHẠY KIỂM ĐỊNH 4H", type="secondary"):
            to_test = (frame.drop_duplicates(["sàn", "coin"])
                           .sort_values("turnover 24h USDT", ascending=False)
                           .head(sample_count))
            jobs = []
            for _, item in to_test.iterrows():
                ex = item["sàn"]
                base = item["coin"].removesuffix("/USDT")
                native = (base + "USDT" if ex in ("binance", "bybit")
                          else base + "-USDT-SWAP" if ex == "okx"
                          else base + "_USDT")
                jobs.append((ex, item["coin"], native, float(item["turnover 24h USDT"])))
            parts, errors_bt, coverage = [], [], []
            with st.spinner("Đang tải nến đóng, phát lại các tín hiệu lịch sử và kiểm tra 4H..."):
                def one_test(job):
                    ex, pair, native, turnover = job
                    candles = history(ex, native, lookback=600)
                    out = replay(candles, signal, ex, pair, turnover,
                                  take_pct=take_pct, stop_pct=stop_pct,
                                  roundtrip_cost_pct=costs_pct, stride=4)
                    return out, len(candles)
                with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                    futures = {pool.submit(one_test, job): job for job in jobs}
                    for future in concurrent.futures.as_completed(futures):
                        try:
                            result, candle_count = future.result()
                            coverage.append({"sàn": futures[future][0], "coin": futures[future][1],
                                             "nến 1H đóng": candle_count,
                                             "tín hiệu lịch sử": len(result)})
                            if not result.empty:
                                parts.append(result)
                        except Exception as err:
                            job = futures[future]
                            errors_bt.append(f"{job[0]} {job[1]}: {str(err)[:130]}")
            st.session_state["accuracy_trades"] = (
                pd.concat(parts, ignore_index=True) if parts else pd.DataFrame())
            st.session_state["accuracy_errors"] = errors_bt
            st.session_state["accuracy_coverage"] = pd.DataFrame(coverage)
            st.session_state["accuracy_params"] = (take_pct, stop_pct, costs_pct)
        if "accuracy_trades" in st.session_state:
            trades = st.session_state["accuracy_trades"]
            coverage = st.session_state.get("accuracy_coverage", pd.DataFrame())
            if not coverage.empty:
                st.caption(f"Đã tải {len(coverage)} cặp sàn-coin; "
                           f"trung vị {int(coverage['nến 1H đóng'].median())} nến 1H đóng mỗi cặp.")
                with st.expander("Kiểm tra độ phủ dữ liệu kiểm định"):
                    st.dataframe(coverage, use_container_width=True, hide_index=True)
            if trades.empty:
                st.info("Không tìm được tín hiệu lịch sử đủ điều kiện theo bộ quy tắc hiện tại. "
                        "Không thể tính tỷ lệ dự đoán đúng.")
            else:
                distinct_assets = trades["coin"].nunique()
                distinct_exchange_pairs = trades[["sàn", "coin"]].drop_duplicates().shape[0]
                st.caption(f"Kiểm định gồm {distinct_assets} mã tài sản, "
                           f"{distinct_exchange_pairs} cặp sàn–mã, {len(trades)} tín hiệu.")
                if distinct_assets < 5:
                    st.error("MẪU KHÔNG ĐẠI DIỆN: Quá ít mã tài sản. "
                             "Không dùng tỷ lệ thắng/Profit Factor này để suy luận về khả năng pump của thị trường crypto.")
                m = metrics(trades)
                a, b, c, d = st.columns(4)
                a.metric("Tín hiệu mẫu", str(m["số tín hiệu"]))
                b.metric("Đạt +4% trước -2%*" if st.session_state["accuracy_params"][:2] == (4.0, 2.0)
                         else "Đạt take-profit trước stop", f'{m["tỷ lệ đạt mục tiêu %"]:.1f}%')
                c.metric("Lợi nhuận TB sau phí*", f'{m["lợi nhuận TB sau chi phí %"]:.3f}%')
                d.metric("Profit factor", str(m["profit factor"]) if m["profit factor"] is not None else "N/A")
                if len(trades) < 200:
                    st.warning(f"Chỉ {len(trades)} tín hiệu lịch sử: mẫu nhỏ, không đủ để kết luận hiệu quả dự báo.")
                st.caption("*Giả định: giá vào = mở cửa nến sau tín hiệu, kiểm tra tối đa 4 nến 1H đã đóng; "
                           "TP/SL theo cấu hình; nếu nến chạm cả TP và SL thì tính SL trước. "
                           "Các sự kiện không chồng lấn trong cùng hợp đồng, nhưng cùng coin đa sàn có tương quan. "
                           "Chưa tính funding; không có dữ liệu lệnh khớp thực.")
                st.dataframe(breakdown(trades), use_container_width=True, hide_index=True)
                with st.expander("Xem từng tín hiệu đã kiểm định"):
                    st.dataframe(trades, use_container_width=True, hide_index=True)
                st.download_button("📥 Xuất CSV kiểm định 4H",
                                   trades.to_csv(index=False).encode("utf-8-sig"),
                                   file_name="accuracy_4h_exploratory.csv",
                                   mime="text/csv")
            if st.session_state.get("accuracy_errors"):
                with st.expander("Lỗi lấy dữ liệu kiểm định"):
                    st.code("\n".join(st.session_state["accuracy_errors"][:25]))
        st.divider()
        filtered = frame[frame["điểm 4H /100"] >= threshold] if not frame.empty else frame
        setup_names = ["NÉN LÂU — ƯU TIÊN 4H", "ĐANG TÍCH LŨY",
                       "VỪA BREAKOUT — CÓ THỂ TIẾP DIỄN", "BREAKOUT CẦN XÁC NHẬN"]
        if only_setups and not filtered.empty:
            filtered = filtered[filtered["trạng thái 4H"].isin(setup_names)]
        st.subheader("🕒 Nén lâu — chuẩn bị breakout trong 4 giờ")
        if frame.empty:
            st.warning("Không có dữ liệu từ các sàn. Kiểm tra API.")
        else:
            compressed = frame[
                frame["trạng thái 4H"].isin(["NÉN LÂU — ƯU TIÊN 4H", "ĐANG TÍCH LŨY"]) &
                (frame["thời gian nén liên tục (giờ)"] >= minimum_compression)
            ]
            priority = compressed[compressed["trạng thái 4H"] == "NÉN LÂU — ƯU TIÊN 4H"]
            st.metric("Ứng viên nén lâu ưu tiên", len(priority))
            st.dataframe(compressed, use_container_width=True, hide_index=True)
            if compressed.empty:
                st.caption("Chưa có setup nén lâu đạt điều kiện. Không tự tạo tín hiệu.")
            st.subheader("🚀 Vừa breakout — kiểm tra khả năng tiếp diễn")
            continuation = frame[frame["trạng thái 4H"].isin(
                ["VỪA BREAKOUT — CÓ THỂ TIẾP DIỄN", "BREAKOUT CẦN XÁC NHẬN"])]
            st.metric("Breakout trong 4 nến 1H gần nhất", len(continuation))
            st.dataframe(continuation, use_container_width=True, hide_index=True)
            if continuation.empty:
                st.caption("Chưa phát hiện breakout đạt định nghĩa kiểm thử.")
            st.subheader("Toàn bộ kết quả đã lọc")
            st.dataframe(filtered, use_container_width=True, hide_index=True)
            st.caption("Thời gian tính từ các nến đóng; không phải bằng chứng cá voi tích trữ. "
                       "Hai sàn có thể ghi nhận cùng một coin dưới hai dòng khác nhau.")
        if not frame.empty:
            st.download_button("📥 Tải CSV", filtered.to_csv(index=False).encode("utf-8-sig"),
                               file_name="prepump_scanner.csv", mime="text/csv")
        errors = st.session_state.get("errors", [])
        if errors:
            with st.expander(f"Ví dụ lỗi API / thiếu dữ liệu ({len(errors)} thông báo; xem số lượng theo sàn ở trên)"):
                st.code("\n".join(errors[:60]))
else:
    st.write("Chọn cấu hình và nhấn **QUÉT NGAY** để lấy dữ liệu thực từ bốn sàn.")

