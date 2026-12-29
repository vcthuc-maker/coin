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
               subscription_error, reconnects, pinned):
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
        if poor:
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
