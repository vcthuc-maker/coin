"""V11 research throughput governor. No changes to ledger or model eligibility."""
from dataclasses import dataclass

MIN_FOCUS = 18
START_FOCUS = 24
MAX_FOCUS = 40
MAX_RESEARCH_PENDING = 20
WARMUP = 420
REVIEW = 300

@dataclass
class Capacity:
    limit: int = START_FOCUS
    changed_at: int | None = None
    last_review: int | None = None
    reconnects: int = 0
    reason: str = 'Khởi động thận trọng (24 coin)'

    def update(self, now, *, focus, flow, candles, full, ws, rest_error,
               subscription_error, reconnects, pinned, liquidity_rotation=False):
        # A reduction NEVER evicts a real paper position or an active forecast.
        floor = min(MAX_FOCUS, max(MIN_FOCUS, pinned))
        self.limit = max(self.limit, floor)
        if self.changed_at is None:
            self.changed_at = self.last_review = now
            self.reconnects = reconnects
            return self.limit
        if now - self.changed_at < WARMUP or now - self.last_review < REVIEW:
            return self.limit
        self.last_review = now
        stable = ws and not rest_error and not subscription_error and reconnects == self.reconnects
        self.reconnects = reconnects
        ready = bool(focus) and min(flow, candles) / focus >= .75 and full / focus >= .5
        poor = not stable or bool(focus) and (min(flow, candles) / focus < .50 or full / focus < .25)
        old = self.limit
        if poor and stable and liquidity_rotation and focus and candles/focus>=.75 and flow/focus<.5:
            # Good transport/candles but sparse deals: reserve a bounded 24
            # slots for replacement instead of shrinking discovery further.
            self.limit=max(floor,min(self.limit,START_FOCUS))
            self.reason='Dòng lệnh thưa; luân chuyển coin, giữ tải thận trọng'
        elif poor:
            self.limit = max(floor, self.limit - 8)
            self.reason = 'Giảm tải: feed / nến / dữ liệu chưa ổn định'
        elif stable and ready and focus >= self.limit:
            self.limit = min(MAX_FOCUS, self.limit + 8)
            self.reason = 'Dữ liệu ổn định; mở rộng phạm vi' if self.limit > old else 'Đạt trần 40 coin'
        else:
            self.reason = 'Giữ tải; chờ đủ dữ liệu'
        if self.limit != old:
            self.changed_at = now
        return self.limit

    def pending_limit(self):
        # Reserve room for actual positions, recent stops and discovery.
        return max(8, min(MAX_RESEARCH_PENDING, self.limit - 8))

# Research scheduling only. These checks do not admit an entry or change V10.
QUALITY_DWELL = 420
QUALITY_COOLDOWN = 720
QUALITY_STREAK = 2

class FocusQuality:
    """Keep warmed liquid feeds; rotate repeatedly unproductive slots.

    State is deliberately transient. A cooldown only affects selection of
    discretionary focus slots, never a ledger position or active forecast.
    """
    def __init__(self):
        self.cooldown = {}
        self.streak = {}
        self.ready = set()
        self.quote_rank = {}
        self.rotations = 0
        self.reviewed_at = None

    def observe(self, now, *, focus, since, flows, detail, quotes, pinned, healthy):
        # At most one independent observation per 60 seconds; a reconnect or
        # subscription problem is infrastructure, not evidence against a coin.
        self.cooldown = {c:t for c,t in self.cooldown.items() if t>now}
        self.streak = {c:n for c,n in self.streak.items() if c in focus}
        self.quote_rank = {c:(2 if q['spread']<=.50 else 0) for c,q in quotes.items()}
        self.ready = {c for c in focus if self.quote_rank.get(c)==2
                      and flows.get(c,{}).get('flow_trades',0)>=20
                      and flows.get(c,{}).get('flow_usdt',0)>=1500}
        if not healthy:
            self.streak.clear()
            self.ready.clear()
            self.reviewed_at=now
            return
        if self.reviewed_at is not None and now-self.reviewed_at<60:
            return
        self.reviewed_at=now
        for c in focus:
            if c in pinned or c in self.ready:
                self.streak.pop(c,None);self.cooldown.pop(c,None)
                continue
            # Wait for observed subscription warm-up AND the normal dwell,
            # including new symbols after a reconnect. No stale data backfill.
            if now-since.get(c,now)<QUALITY_DWELL or detail.get(c,{}).get('age',0)<180:
                self.streak.pop(c,None);continue
            if c in self.cooldown:continue
            self.streak[c]=self.streak.get(c,0)+1
            if self.streak[c]>=QUALITY_STREAK:
                self.cooldown[c]=now+QUALITY_COOLDOWN
                self.streak.pop(c,None)
        for c in pinned:self.cooldown.pop(c,None)

    def allowed(self, coin):
        return coin not in self.cooldown and self.quote_rank.get(coin,1)>0

    def rank(self, coin):
        return self.quote_rank.get(coin,1)

    def record_rotation(self, old, new, pinned):
        self.rotations+=len((set(old)-set(new)) & (self.cooldown.keys()-set(pinned)))
