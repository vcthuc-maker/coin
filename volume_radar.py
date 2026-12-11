"""Independent MEXC Futures volume observations; no trading signals."""
import math

HIGH_TURNOVER = 1_000_000
HISTORY_SECONDS = 3600
FRESH_SECONDS = 180
MIN_SPIKE_USDT = 500

def ratios(amounts):
    """Compare closed 1m quote turnover to preceding equal-duration mean (50+ bars)."""
    out = {}
    for n in (1, 5, 15):
        base = amounts[:-n]
        recent = sum(amounts[-n:])
        expected = sum(base) / len(base) * n if base else 0
        out[f"rvol{n}m"] = round(recent / expected, 2) if expected > 0 else None
        out[f"volume{n}m"] = round(recent, 2)
    return out

def high_volume(markets):
    return sorted(({"Coin": c, "Giá": r["price"], "24H %": round(r["change24_pct"], 2),
                    "GTGD 24H USDT": round(r["turnover24_usdt"], 2),
                    "Trạng thái": "HIGH VOLUME — TĂNG NÓNG" if r["change24_pct"] >= 25 else "HIGH VOLUME"}
                   for c, r in markets.items() if r["turnover24_usdt"] >= HIGH_TURNOVER),
                  key=lambda r: (-r["GTGD 24H USDT"], r["Coin"]))

def priority(markets, snapshots, now, limit=8):
    """Small independent candle budget, refreshed each minute; never a full candle scan."""
    if limit <= 0:
        return []
    recent = [s for s in snapshots if 180 <= now-int(s.get("ts", 0)) <= 420]
    old = min(recent, key=lambda s: abs(now-s["ts"]-300)).get("markets", {}).get("FUTURES", {}) if recent else {}
    def activity(c):
        r, p = markets[c], old.get(c, {})
        ret = abs(r["price"]/p["price"]-1)*100 if p.get("price", 0)>0 else 0
        delta = max(0, r["turnover24_usdt"]-p["turnover24_usdt"]) if p.get("turnover24_usdt", 0)>0 else 0
        return ret + min(20, delta/max(p.get("turnover24_usdt", 0), 1)*100)
    chosen = []
    def add(items, n):
        for c in items:
            if c not in chosen and n > 0 and len(chosen) < limit:
                chosen.append(c)
                n -= 1
    # Reserve discovery slots for real relative activity and large price moves,
    # not for contracts whose normal turnover is high.
    active = [(c, activity(c)) for c in markets]
    add([c for c, score in sorted(active, key=lambda x: (-x[1], x[0])) if score > 0], max(1, limit//2))
    movers = [c for c in markets if abs(markets[c]["change24_pct"]) >= 5]
    add(sorted(movers, key=lambda c: (-abs(markets[c]["change24_pct"]), c)), max(1, limit//4))
    pool = sorted(c for c in markets if c not in chosen)
    if pool:
        start = (now//60) % len(pool)
        add(pool[start:]+pool[:start], limit-len(chosen))
    return chosen

def classify(m, now):
    if not m or not 0 <= now-m.get("closed_ts", 0) <= FRESH_SECONDS:
        return None
    rv = [m.get("rvol1m"), m.get("rvol5m", m.get("rvol")), m.get("rvol15m")]
    vol = [m.get("volume1m", 0), m.get("volume5m", 0), m.get("volume15m", 0)]
    spike = any(r is not None and math.isfinite(r) and r >= t and v >= MIN_SPIKE_USDT
                for r, t, v in zip(rv, (2, 3, 3), vol))
    if not spike:
        return None
    c1, c5, c15 = (m.get(k, 0) for k in ("1m", "5m", "15m"))
    if c1 <= -1 or c5 <= -1 or c15 <= -3:
        return "DUMP VOLUME"
    if c5 >= 3 or c15 >= 5:
        return "PUMP STRONG"
    if c5 >= 1 or c15 >= 3:
        return "PUMP START"
    if abs(c1) < .5 and abs(c5) < 1 and abs(c15) < 3:
        return "VOLUME EARLY"
    return "VOLUME SPIKE"

def update_history(previous, markets, details, now):
    """Latest observed spike per coin, retained 60 minutes; same candle never renews it."""
    out = {c: r for c, r in previous.items() if 0 <= now-r["ts"] <= HISTORY_SECONDS}
    for c, row in markets.items():
        m = details.get(("FUTURES", row["pair"]))
        status = classify(m, now)
        if not status:
            continue
        ts = m["closed_ts"]
        if ts <= out.get(c, {}).get("ts", 0):
            continue
        out[c] = {"Coin": c, "Cảnh báo": status, "Giá ticker lúc phát hiện": row["price"],
                  "24H %": round(row["change24_pct"], 2), "GTGD 24H USDT": round(row["turnover24_usdt"], 2),
                  "1M %": m["1m"], "5M %": m["5m"], "15M %": m["15m"],
                  "RVOL 1M": m.get("rvol1m"), "RVOL 5M": m.get("rvol5m", m.get("rvol")),
                  "RVOL 15M": m.get("rvol15m"), "GTGD 5M USDT": m.get("volume5m"),
                  "ts": ts}
    return out


def rank_alerts(events):
    """Rank recorded spikes by 1m, 5m, 15m RVOL, then quote turnover."""
    def descending(row, key):
        value = row.get(key)
        return -value if isinstance(value, (int, float)) and math.isfinite(value) else math.inf

    columns = ("RVOL 1M", "RVOL 5M", "RVOL 15M", "GTGD 5M USDT", "GTGD 24H USDT")
    return sorted(events, key=lambda r: (
        *(descending(r, key) for key in columns),
        -r.get("ts", 0), r.get("Coin", "")
    ))
