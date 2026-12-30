"""Unified MEXC Spot + Futures Top-30 gainers radar.

Ranks each market independently by the exchange's rolling 24h percentage change,
then merges matching base assets for one compact dashboard. Snapshot deltas are
observed ticker-to-ticker changes, not predictions or trade instructions.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from mexc_fast import EXCLUDE as FUTURES_EXCLUDE, get_json as futures_get_json

ROOT = Path(__file__).resolve().parent / "data" / "mexc_top_gainers"
HISTORY = ROOT / "history.json"
LATEST = ROOT / "latest.json"
SPOT_BASE = "https://api.mexc.com"
MIN_SPOT_TURNOVER = 100_000
MIN_FUTURES_TURNOVER = 100_000
MAX_HISTORY = 36
TOP_N = 30
COOLDOWN_SECONDS = 45 * 60


def _read(path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return fallback


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def _number(value):
    try:
        n = float(value)
        return n if n == n and abs(n) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _spot_markets():
    headers = {"User-Agent": "MEXC-RADAR/1.0"}
    with httpx.Client(headers=headers, timeout=15) as client:
        info = client.get(SPOT_BASE + "/api/v3/exchangeInfo")
        info.raise_for_status()
        info_data = info.json()
        allowed = {
            item.get("symbol") for item in info_data.get("symbols", [])
            if str(item.get("status")) == "1"
            and item.get("quoteAsset") == "USDT"
            and item.get("isSpotTradingAllowed", True)
        }
        tick = client.get(SPOT_BASE + "/api/v3/ticker/24hr")
        tick.raise_for_status()
        tickers = tick.json()

    rows = {}
    for item in tickers if isinstance(tickers, list) else [tickers]:
        symbol = item.get("symbol", "")
        if not symbol.endswith("USDT") or symbol not in allowed:
            continue
        base = symbol[:-4].upper()
        if not base or base in FUTURES_EXCLUDE:
            continue
        price = _number(item.get("lastPrice"))
        change = _number(item.get("priceChangePercent"))
        turnover = _number(item.get("quoteVolume"))
        if price is None or price <= 0 or change is None or turnover is None:
            continue
        if turnover < MIN_SPOT_TURNOVER:
            continue
        rows[base] = {
            "market": "SPOT", "coin": base, "pair": symbol,
            "price": price, "change24_pct": change * 100,
            "turnover24_usdt": turnover,
        }
    return rows


def _futures_markets(min_turnover=MIN_FUTURES_TURNOVER):
    metadata = futures_get_json("/api/v1/contract/detail")
    tickers = futures_get_json("/api/v1/contract/ticker")
    permitted = {
        item.get("symbol") for item in metadata
        if str(item.get("state")) == "0"
        and item.get("quoteCoin") == "USDT"
        and str(item.get("futureType", 1)) == "1"
    }
    rows = {}
    for item in tickers if isinstance(tickers, list) else [tickers]:
        pair = item.get("symbol", "")
        if not pair.endswith("_USDT") or pair not in permitted:
            continue
        base = pair[:-5].upper()
        if not base or base in FUTURES_EXCLUDE:
            continue
        price = _number(item.get("lastPrice"))
        change = _number(item.get("riseFallRate"))
        turnover = _number(item.get("amount24"))
        if price is None or price <= 0 or change is None or turnover is None:
            continue
        if turnover < min_turnover:
            continue
        rows[base] = {
            "market": "FUTURES", "coin": base, "pair": pair,
            "price": price, "change24_pct": change * 100,
            "turnover24_usdt": turnover,
            "high24": _number(item.get("high24Price")),
            "low24": _number(item.get("lower24Price")),
            "oi_contracts": _number(item.get("holdVol")),
            "funding_pct": (_number(item.get("fundingRate")) * 100 if _number(item.get("fundingRate")) is not None else None),
        }
    return rows


def _change_since(history, market, coin, price, now, seconds=300):
    target = now - seconds
    candidates = []
    for snap in history:
        age = now - int(snap.get("ts", 0))
        if age <= 0 or abs(age - seconds) > 240:
            continue
        old = snap.get("markets", {}).get(market, {}).get(coin)
        if old and old.get("price", 0) > 0:
            candidates.append((abs(int(snap["ts"]) - target), old["price"]))
    if not candidates:
        return None
    old_price = min(candidates, key=lambda x: x[0])[1]
    return round((price / old_price - 1) * 100, 2)


EARLY_THRESHOLDS = (5, 7, 10)

def early_watch(markets, history, now, previous_events=()):
    """Observed upward crossings, independent of Top 30; no synthetic events."""
    events = [e for e in previous_events if 0 <= now - e["ts"] <= 3600]
    watch = []
    for market, rows in markets.items():
        for coin, row in rows.items():
            current = row["change24_pct"]
            prior = [(int(s["ts"]), s["markets"][market][coin])
                     for s in history if 0 < now - int(s["ts"]) <= 660
                     and coin in s.get("markets", {}).get(market, {})]
            old = max(prior, key=lambda x: x[0])[1] if prior else None
            ch5 = _change_since(history, market, coin, row["price"], now)
            rising = old is not None and row["price"] > old["price"]
            if rising:
                for level in EARLY_THRESHOLDS:
                    if old["change24_pct"] < level <= current:
                        if not any(e["market"] == market and e["coin"] == coin
                                   and e["level"] == level for e in events):
                            events.append({"ts": now, "market": market, "coin": coin,
                                           "level": level, "detected_pct": current,
                                           "detected_price": row["price"]})
            if 5 <= current <= 10:
                status = ("ĐANG SUY YẾU" if (old is not None and
                          (row["price"] < old["price"] or current < old["change24_pct"]))
                          or (ch5 is not None and ch5 < -0.5)
                          else "ĐANG TĂNG" if rising else "CHỜ XÁC NHẬN")
                watch.append({"market": market, "coin": coin, "change24_pct": current,
                              "change5m_pct": ch5, "price": row["price"],
                              "turnover24_usdt": row["turnover24_usdt"], "status": status})
    watch.sort(key=lambda x: (x["status"] != "ĐANG TĂNG", -x["change24_pct"]))
    return watch, sorted(events, key=lambda e: e["ts"], reverse=True)

def score_early(row, events, now, momentum=None):
    """Rules-based screening score, not a probability or buy recommendation."""
    out = dict(row)
    event = max((e for e in events if e["market"] == row["market"]
                 and e["coin"] == row["coin"] and e["level"] in (5, 7, 10)
                 and 0 <= now - e["ts"] <= 3600),
                key=lambda e: (e["ts"], e["level"]), default=None)
    m = momentum or {}
    c1, c5, c15, rv = (m.get(k) for k in ("1m", "5m", "15m", "rvol"))
    gap = (row["price"] / event["detected_price"] - 1) * 100 if event else None
    age = (now - event["ts"]) / 60 if event else None
    out.update({"change1m_pct": c1, "change5m_pct": c5, "change15m_pct": c15,
                "rvol5m": rv, "volume5m_usdt": m.get("volume5m"),
                "event_ts": event["ts"] if event else None,
                "event_level": event["level"] if event else None,
                "event_price": event["detected_price"] if event else None,
                "since_event_pct": round(gap, 2) if gap is not None else None,
                "score": None, "priority": "CHƯA ĐỦ DỮ LIỆU"})
    if row["status"] == "ĐANG SUY YẾU" or any(v is not None and v < 0 for v in (c5, c15)):
        out.update(score=0, priority="SUY YẾU")
    elif all(v is not None for v in (c1, c5, c15, rv)):
        points = (15 * (0 < c1 <= 1.5) + 20 * (0.5 <= c5 <= 2)
                  + 20 * (1 <= c15 <= 4) + 20 * (rv >= 1.5)
                  + 15 * (age is not None and age <= 5)
                  + 10 * (gap is not None and 0 <= gap <= 1.5))
        priority = "THEO DÕI"
        if c5 > 2 or c15 > 4 or (gap is not None and gap > 1.5):
            priority = "ĐÃ TĂNG XA"
        elif points >= 75 and age is not None and age <= 5 and gap is not None and 0 <= gap <= 1.5 and c1 > 0 and 0.5 <= c5 <= 2 and 1 <= c15 <= 4 and rv >= 1.5:
            priority = "ƯU TIÊN THEO DÕI"
        out.update(score=points, priority=priority)
    return out


def candle_momentum(market, pair, now):
    """Closed minute bars, quote turnover, and actual Spot taker-buy flow."""
    if market == "SPOT":
        response = httpx.get(SPOT_BASE + "/api/v3/klines",
                             params={"symbol": pair, "interval": "1m", "limit": 70}, timeout=8)
        response.raise_for_status()
        raw = response.json()
        bars = [(int(x[0]) // 1000, float(x[4]), float(x[7]), float(x[2]),
                 float(x[3]), float(x[1]), _number(x[10]) if len(x) > 10 else None) for x in raw]
    else:
        raw = futures_get_json("/api/v1/contract/kline/" + pair,
                               {"interval": "Min1", "start": now - 70 * 60, "end": now})
        bars = [(int(t), float(c), float(a), float(h), float(l), float(o), None)
                for t, c, a, h, l, o in zip(raw["time"], raw["close"], raw["amount"],
                                            raw["high"], raw["low"], raw["open"])]
    bars = sorted({x[0]: x for x in bars if x[0] + 60 <= now}.values())
    if len(bars) < 65 or now - bars[-1][0] > 180:
        return None
    bars = bars[-65:]
    if any(b[0] - a[0] != 60 for a, b in zip(bars, bars[1:])):
        return None
    if any(any(_number(v) is None for v in x[1:6]) or min(x[1], x[3], x[4], x[5]) <= 0
           or x[2] < 0 or x[3] < max(x[1], x[5], x[4]) or x[4] > min(x[1], x[5])
           for x in bars):
        return None
    recent = sum(x[2] for x in bars[-5:])
    baseline = sum(x[2] for x in bars[:-5]) / 12
    if baseline <= 0:
        return None
    base = bars[-35:-5]
    ceiling = max(x[3] for x in base)
    floor = min(x[4] for x in base)
    last = bars[-1]
    buy = [x[6] for x in bars[-5:]]
    # Some exchange responses use placeholders; never call unknown values flow.
    buy_share = None
    if recent > 0 and all(v is not None and 0 <= v <= x[2] for v, x in zip(buy, bars[-5:])) and sum(buy) > 0:
        buy_share = sum(buy) / recent
    from pump_focus import pattern
    extra = pattern([x[1] for x in bars], [x[3] for x in bars], [x[4] for x in bars], [x[2] for x in bars])
    from volume_radar import ratios
    volume = ratios([x[2] for x in bars])
    return {**extra, **volume, "1m": round((last[1] / bars[-2][1] - 1) * 100, 3),
            "3m": round((last[1] / bars[-4][1] - 1) * 100, 3),
             "5m": round((last[1] / bars[-6][1] - 1) * 100, 3),
            "15m": round((last[1] / bars[-16][1] - 1) * 100, 3),
             "30m": round((last[1] / bars[-31][1] - 1) * 100, 3),
             "60m": round((last[1] / bars[-61][1] - 1) * 100, 3),
             "close_price": last[1], "base_high": ceiling, "base_low": floor,
            "rvol": round(recent / baseline, 2), "volume5m": round(recent, 2),
            "base_width": (ceiling / floor - 1) * 100,
            "distance": (last[1] / ceiling - 1) * 100,
            "held": sum(x[1] >= ceiling for x in bars[-3:]),
            "wick": (last[3] - max(last[1], last[5])) / max(last[3] - last[4], last[1]*1e-9),
            "buy_share": buy_share, "closed_ts": last[0] + 60}


def technical_phase(row, m, now):
    """Explainable observations; no prediction of a future pump."""
    if not m or now - m["closed_ts"] > 180 or now < m["closed_ts"]:
        return "CHƯA XÁC NHẬN", "Thiếu nến mới"
    c1, c5, c15, rv = (m[k] for k in ("1m", "5m", "15m", "rvol"))
    if row.get("status") == "ĐANG SUY YẾU" or c5 <= -.5 or c15 <= -1 or (m["wick"] >= .55 and rv >= 2):
        return "SUY YẾU", "Giá giảm hoặc râu trên lớn kèm volume"
    if m.get("buy_share") is not None and m["buy_share"] < .45:
        return "THEO DÕI", "Lực bán chủ động chiếm ưu thế"
    if c5 >= 1 and c15 >= 2 and rv >= 2 and m["held"] >= 2 and m["distance"] >= 0:
        return "PUMP MẠNH", "Phá đỉnh nền, giữ giá, volume tăng"
    # Early research signal: volume expansion before material price movement.
    # Spot buy_share is observed; Futures volume alone is not directional flow.
    if (m["base_width"] <= 2.5 and -1 <= m["distance"] <= .3
            and -.15 <= c5 < .15 and -.2 <= c15 <= 1
            and c1 >= -.15 and rv >= 2 and m.get("volume5m", 0) >= 3000
            and m["wick"] < .4 and row.get("change24_pct", 0) < 15
            and (m.get("buy_share") is None or m["buy_share"] >= .55)):
        evidence = ("Lực mua Spot chiếm ưu thế" if m.get("buy_share") is not None
                    else "Volume bất thường; chưa có dữ liệu lực mua chủ động")
        return "CẢNH BÁO SỚM PRE-PUMP", evidence + "; giá còn đi ngang sát đỉnh nền"
    if (m.get("volume_early") and m.get("volume5m",0)>=3000 and m["wick"]<.4
            and (m.get("ema_expanding") or (m["base_width"]<=4 and -2<=m["distance"]<=1))
            and c15>=-.2):
        return "CẢNH BÁO SỚM PRE-PUMP", "Volume mở rộng; nền giá hoặc EMA 1M hội tụ"
    if m["base_width"] <= 3 and -1 <= m["distance"] <= .8 and .15 <= c5 <= 1.5 and 1.5 <= rv and c15 >= 0:
        return "CHUẨN BỊ PUMP", "Nền hẹp, sát đỉnh nền, volume mở rộng"
    if c5 >= .5 and c15 > 0 and rv >= 1.5 and m["distance"] >= 0:
        return "BẮT ĐẦU PUMP", "Vượt đỉnh nền và volume tăng"
    return "THEO DÕI", "Chưa hội đủ điều kiện kỹ thuật"


def stable_phase(previous, key, phase, closed_ts, now):
    """Two distinct closed bars for positive changes; invalidation is immediate."""
    old = previous.get(key, {})
    if phase in ("SUY YẾU", "CHƯA XÁC NHẬN", "THEO DÕI"):
        return {"phase": phase, "pending": None, "count": 0, "bar": closed_ts, "since": now}
    if old.get("phase") == phase:
        return {**old, "pending": None, "count": 0, "bar": closed_ts}
    count = old.get("count", 0) if old.get("pending") == phase else 0
    if old.get("bar") != closed_ts:
        count += 1
    if count >= 2:
        return {"phase": phase, "pending": None, "count": 0, "bar": closed_ts, "since": now}
    return {"phase": "CHỜ XÁC NHẬN", "pending": phase, "count": count, "bar": closed_ts, "since": now}


def _rank(rows, history, now):
    ranked = []
    for market in ("SPOT", "FUTURES"):
        current = [dict(row) for row in rows.values() if row["market"] == market]
        current.sort(key=lambda x: (x["change24_pct"], x["turnover24_usdt"]), reverse=True)
        for rank, row in enumerate(current[:TOP_N], 1):
            row["rank"] = rank
            row["change5m_pct"] = _change_since(
                history, market, row["coin"], row["price"], now
            )
            recent = [old["change24_pct"] for snap in history
                      if 0 < now - int(snap.get("ts", 0)) <= 20 * 60
                      for old in [snap.get("markets", {}).get(market, {}).get(row["coin"], {})]
                      if _number(old.get("change24_pct")) is not None]
            peak = max([row["change24_pct"]] + recent)
            row["peak24_recent_pct"] = round(peak, 2)
            row["drop_from_peak_pp"] = round(peak - row["change24_pct"], 2)
            row["change15m_pct"] = _change_since(history, market, row["coin"], row["price"], now, 900)
            row["phase"] = (
                "SUY YẾU — GIẢM TỪ ĐỈNH"
                if peak > 0 and peak - row["change24_pct"] >= max(2, peak * 0.3)
                else "SUY YẾU — GIÁ ĐANG GIẢM"
                if any(v is not None and v <= -0.5 for v in (row["change5m_pct"], row["change15m_pct"]))
                else "CHƯA ĐỦ DỮ LIỆU ĐỘNG LƯỢNG"
                if row["change5m_pct"] is None
                else
                "ĐÃ TĂNG NÓNG — CẨN TRỌNG"
                if row["change24_pct"] >= 25 or
                   (row["change5m_pct"] is not None and row["change5m_pct"] >= 5)
                else "TĂNG TỐC"
                if row["change5m_pct"] is not None and row["change5m_pct"] >= 0.8
                else "TOP GAINER — THEO DÕI"
            )
            ranked.append(row)
    return ranked


def _merged(ranked):
    grouped = {}
    for row in ranked:
        grouped.setdefault(row["coin"], []).append(row)
    output = []
    for coin, rows in grouped.items():
        rows.sort(key=lambda x: x["change24_pct"], reverse=True)
        output.append({
            "coin": coin,
            "markets": " + ".join(sorted({x["market"] for x in rows})),
            "best_24h_pct": round(max(x["change24_pct"] for x in rows), 2),
            "best_5m_pct": max(
                (x["change5m_pct"] for x in rows if x["change5m_pct"] is not None),
                default=None,
            ),
            "best_rank": min(x["rank"] for x in rows),
            "turnover24_usdt": int(max(x["turnover24_usdt"] for x in rows)),
            "phase": "SUY YẾU — ÍT NHẤT MỘT THỊ TRƯỜNG"
                     if any(x["phase"].startswith("SUY YẾU") for x in rows)
                     else "CHƯA ĐỦ DỮ LIỆU ĐỘNG LƯỢNG"
                     if any(x["phase"].startswith("CHƯA ĐỦ") for x in rows)
                     else "ĐÃ TĂNG NÓNG — CẨN TRỌNG"
                     if any(x["phase"] == "ĐÃ TĂNG NÓNG — CẨN TRỌNG" for x in rows)
                     else "TĂNG TỐC" if any(x["phase"] == "TĂNG TỐC" for x in rows)
                     else "TOP GAINER — THEO DÕI",
            "detail": rows,
        })
    return sorted(output, key=lambda x: (x["best_24h_pct"], x["best_5m_pct"] or -999),
                  reverse=True)


def _new_alerts(ranked, previous_latest, now):
    old_keys = set(previous_latest.get("top_keys", []))
    old_alerts = previous_latest.get("alert_log", [])
    alerts = []
    for row in ranked:
        key = f'{row["market"]}:{row["coin"]}'
        if row["phase"].startswith(("SUY YẾU", "CHƯA ĐỦ")):
            continue
        newly_ranked = key not in old_keys
        accelerating = row["change5m_pct"] is not None and row["change5m_pct"] >= 1.0
        if not newly_ranked and not accelerating:
            continue
        if any(a.get("key") == key and now - int(a.get("ts", 0)) < COOLDOWN_SECONDS
               for a in old_alerts):
            continue
        alerts.append({
            "key": key, "coin": row["coin"], "market": row["market"],
            "rank": row["rank"], "change24_pct": row["change24_pct"],
            "change5m_pct": row["change5m_pct"], "price": row["price"],
            "ts": now,
            "status": "MỚI VÀO TOP 30" if newly_ranked else "TĂNG TỐC 5 PHÚT",
        })
    return alerts


def _notify(alerts):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not alerts or not token or not chat:
        return "No alerts or Telegram is not configured"
    sent = 0
    with httpx.Client(timeout=8) as client:
        for item in alerts[:20]:
            msg = (
                f"📡 MEXC RADAR {item['market']} — {item['coin']}\n"
                f"{item['status']} | Top {item['rank']}\n"
                f"24H: {item['change24_pct']:+.2f}% | "
                f"5M quan sát: {item['change5m_pct'] if item['change5m_pct'] is not None else 'N/A'}%\n"
                f"Giá: {item['price']} USDT\n"
                "Theo dõi biến động, không phải khuyến nghị mua."
            )
            response = client.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                data={"chat_id": chat, "text": msg},
            )
            response.raise_for_status()
            if not response.json().get("ok"):
                break
            sent += 1
    return f"Telegram alerts sent: {sent}"


def run(now=None):
    now = int(time.time()) if now is None else int(now)
    errors = []
    try:
        spot = _spot_markets()
    except Exception as exc:
        spot = {}
        errors.append(f"Spot: {type(exc).__name__}: {str(exc)[:180]}")
    try:
        all_futures = _futures_markets(min_turnover=0)
        tracker_ts = int(time.time())
        futures = {c: r for c, r in all_futures.items() if r["turnover24_usdt"] >= MIN_FUTURES_TURNOVER}
    except Exception as exc:
        all_futures = {}
        tracker_ts = 0
        futures = {}
        errors.append(f"Futures: {type(exc).__name__}: {str(exc)[:180]}")
    if not spot and not futures:
        raise RuntimeError("Both MEXC Spot and Futures returned no eligible USDT markets")

    markets = {"SPOT": spot, "FUTURES": futures}
    old_history = _read(HISTORY, {"snapshots": []})
    history = old_history.get("snapshots", []) if isinstance(old_history, dict) and old_history.get("spot_pct_version")==2 else []
    history = [s for s in history if 0 < now - int(s.get("ts", now)) <= 4 * 3600]
    history.append({"ts": now, "markets": {
        market: {coin: {"price": row["price"], "change24_pct": row["change24_pct"], "turnover24_usdt": row["turnover24_usdt"]}
                 for coin, row in values.items()}
        for market, values in markets.items()
    }})
    history = history[-MAX_HISTORY:]

    previous = _read(LATEST, {})
    if previous.get("spot_pct_version")!=2:previous={}
    ranked = _rank(
        {f"{market}:{coin}": row for market, values in markets.items()
         for coin, row in values.items()}, history[:-1], now
    )
    merged = _merged(ranked)
    early_rows, early_events = early_watch(markets, history[:-1], now, previous.get("early_events", []))
    alerts = _new_alerts(ranked, previous, now)
    alert_log = (previous.get("alert_log", []) + alerts)[-500:]
    payload = {
        "spot_pct_version": 2,
        "collected_at_utc": datetime.fromtimestamp(now, timezone.utc).isoformat(),
        "spot_universe": len(spot), "futures_universe": len(futures),
        "spot_top30": [x for x in ranked if x["market"] == "SPOT"],
        "futures_top30": [x for x in ranked if x["market"] == "FUTURES"],
        "merged": merged,
        "early_watch": early_rows,
        "early_events": early_events,
        "new_alerts": alerts,
        "errors": errors,
        "alert_log": alert_log,
        "top_keys": [f'{x["market"]}:{x["coin"]}' for x in ranked],
        "note": "Top 30 theo % thay đổi 24H của từng thị trường. 5M là chênh lệch snapshot thực; không dự báo pump.",
    }
    _write(HISTORY, {"spot_pct_version":2,"snapshots": history})
    _write(LATEST, payload)
    # V5 checkpoint rides the existing data/mexc_top_gainers commit. Failure here
    # must never stop the legacy radar or its historical snapshots.
    if all_futures:
        try:
            from continuous_tracker import background_once
            _tracker = background_once(all_futures, history[:-1], tracker_ts)
            print(f"Tracker V5: {len(_tracker.get('episodes', []))} episodes saved", flush=True)
        except Exception as exc:
            print(f"Tracker V5 non-blocking error: {type(exc).__name__}: {str(exc)[:150]}", flush=True)
    print(_notify(alerts))
    print(f"MEXC Top Gainers: spot={len(spot)} futures={len(futures)} "
          f"top30={len(ranked)} merged={len(merged)} new_alerts={len(alerts)}")
    return payload


if __name__ == "__main__":
    run()

