"""Closed-bar levels, zones and market-structure events."""
from collections import deque
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from .legacy import TA
from .models import Bar, STEP


@dataclass(frozen=True)
class Level:
    level_id: str
    source: str
    side: str
    timeframe: str
    price: float
    created_at: datetime
    known_at: datetime


@dataclass(frozen=True)
class Zone:
    zone_id: str
    lower_bound: float
    upper_bound: float
    zone_type: str
    timeframe: str
    created_at: datetime
    known_at: datetime
    last_touch_at: datetime | None
    touch_count: int
    break_count: int
    strength_score: float
    source_level_ids: tuple[str, ...]
    status: str = "active"
    last_reaction: float = 0
    flips: int = 0
    separated: bool = True

    def distance(self, price):
        return max(self.lower_bound - price, price - self.upper_bound, 0)

    def overlaps(self, other, gap=0):
        return max(self.lower_bound - other.upper_bound, other.lower_bound - self.upper_bound) <= gap


@dataclass(frozen=True)
class StructureEvent:
    at: datetime
    zone_id: str
    kind: str
    zone: Zone


@dataclass(frozen=True)
class ZoneRules:
    width: float = 5
    atr_width: float = 0
    cluster_gap: float = 5
    min_touch_bars: int = 3
    max_age_days: int = 40
    intraday_age_days: int = 5
    round_step: float = 0
    touch_weight: float = 1
    rejection_weight: float = 1
    confluence_weight: float = 1
    age_weight: float = 0.5
    recency_weight: float = 1
    flip_weight: float = 0.5
    separation_weight: float = 0.25


def level(source, side, timeframe, price, created, known):
    return Level(f"{source}/{side}/{timeframe}/{created.isoformat()}/{price:g}",
                 source, side, timeframe, price, created, known)


def extremes(source, bars, known):
    frame = {"PD": "D", "PW": "W", "PM": "M"}[source]
    high = max(bars, key=lambda b: b.h)
    low = min(bars, key=lambda b: b.l)
    return (level(source + "H", "resistance", frame, high.h, high.start, known),
            level(source + "L", "support", frame, low.l, low.start, known))


def aggregate_bars(group, minutes):
    return Bar(group[0].start, group[0].o, max(b.h for b in group),
               min(b.l for b in group), group[-1].c, timedelta(minutes=minutes))


def historical_swings(data, sessions):
    """Use full session-anchored candles and stop pivot confirmation across missing sessions."""
    candidates = []
    for minutes in (45, 60):
        runs = [[]]
        for session in sessions:
            if not data.complete(session):
                if runs[-1]:
                    runs.append([])
                continue
            bars = data.session_bars(session)
            count = minutes // session.interval
            runs[-1].extend(aggregate_bars(bars[i:i + count], minutes)
                            for i in range(0, len(bars) - count + 1, count))
        for run in runs:
            for pivot in TA.swings([b.as_ta() for b in run]):
                side = "resistance" if pivot["kind"] == "H" else "support"
                candidates.append(level("swing", side, f"{minutes}m", pivot["price"],
                                        pivot["t"], run[pivot["known"]].end))
    return candidates


def historical_level_rows(data, day, reference_prices):
    """Nearest chart references on either side of the prior session's close."""
    start = day - timedelta(days=60)
    prior = [s for s in data.sessions if start <= s.day < day]
    if not prior or not data.complete(prior[-1]):
        return []
    recent = data.session_bars(prior[-1])
    close = recent[-1].c
    daily = (max(b.h for b in recent), min(b.l for b in recent))
    anchors = (*reference_prices, *daily)
    gap = 2 * ZoneRules().width
    clusters = []
    for swing in sorted(historical_swings(data, prior), key=lambda s: s.price):
        if any(abs(swing.price - price) <= gap for price in anchors):
            continue
        if not clusters or swing.price - clusters[-1][0].price > gap:
            clusters.append([])
        clusters[-1].append(swing)
    supports, resistances = [], []
    for cluster in clusters:
        swing = max(cluster, key=lambda s: (s.timeframe == "60m", s.known_at))
        frames = {s.timeframe for s in cluster}
        side = "support" if swing.price <= close else "resistance"
        rows = supports if side == "support" else resistances
        rows.append({"type": "historical_swing", "side": side, "origin_side": swing.side, "price": swing.price,
                     "label": " / ".join(label for frame, label in (("45m", "45m"), ("60m", "1H")) if frame in frames),
                     "created_at": swing.created_at.isoformat(),
                     "origin_known_at": swing.known_at.isoformat(),
                     "known_at": max(s.known_at for s in cluster).isoformat(),
                     "status": "reference", "consumed_at": None})
    return [row for rows in (supports, resistances) for row in sorted(rows, key=lambda r: abs(r["price"] - close))[:2]]


class Frames:
    """Only contiguous, session-anchored full buckets and 2+2 pivots enter the stream."""

    def __init__(self, session):
        self.session = session
        self.windows = {n: deque(maxlen=5) for n in (session.interval, 15, 60)}
        self.raw = deque(maxlen=60 // session.interval)

    def update(self, bar, *, observe_frame=None):
        if self.raw and self.raw[-1].end != bar.start:
            self.raw.clear()
            for window in self.windows.values():
                window.clear()
        self.raw.append(bar)
        elapsed = (bar.end - self.session.opens) // self.session.step
        for n, window in self.windows.items():
            count = n // self.session.interval
            if elapsed % count or len(self.raw) < count:
                continue
            group = list(self.raw)[-count:]
            frame = aggregate_bars(group, n)
            if observe_frame is not None and n != self.session.interval:
                observe_frame(n, frame)
            window.append(frame)
            for pivot in TA.swings([b.as_ta() for b in window]):
                side = "resistance" if pivot["kind"] == "H" else "support"
                yield level("swing", side, f"{n}m", pivot["price"], pivot["t"], bar.end)


class ZoneBook:
    def __init__(self, rules=ZoneRules()):
        self.rules = rules
        self.current = {}
        self.history = []
        self.keep_history = True
        self.events = []

    def put(self, zone, at):
        self.current[zone.zone_id] = zone
        if self.keep_history:
            self.history.append((at, zone))

    def add(self, item, atr):
        width = max(self.rules.width, self.rules.atr_width * atr)
        incoming = Zone(item.level_id, item.price - width, item.price + width, item.side,
                        item.timeframe, item.known_at, item.known_at, None, 0, 0, 0, (item.level_id,))
        if any(item.level_id in z.source_level_ids for z in self.current.values()):
            return
        eligible = [z for z in self.current.values()
                    if z.status == "active" and z.zone_type == item.side and z.timeframe == item.timeframe
                    and z.overlaps(incoming, self.rules.cluster_gap)
                    and max(z.upper_bound, incoming.upper_bound) - min(z.lower_bound, incoming.lower_bound)
                    <= 2 * width + 2 * self.rules.cluster_gap]
        if eligible:
            old = min(eligible, key=lambda z: (z.distance(item.price), z.zone_id))
            lower, upper = min(old.lower_bound, incoming.lower_bound), max(old.upper_bound, incoming.upper_bound)
            known = item.known_at if (lower, upper) != (old.lower_bound, old.upper_bound) else old.known_at
            incoming = replace(old, lower_bound=lower, upper_bound=upper, known_at=known,
                               source_level_ids=old.source_level_ids + (item.level_id,))
        self.put(incoming, item.known_at)

    def active(self, at):
        return tuple(z for z in self.current.values() if z.status == "active" and z.known_at <= at)

    def expire(self, at):
        for z in tuple(self.current.values()):
            age_limit = self.rules.intraday_age_days if z.timeframe in ("1m", "5m") else self.rules.max_age_days
            if z.status != "expired" and at - z.created_at >= timedelta(days=age_limit):
                self.put(replace(z, status="expired"), at)

    def observe(self, bar, atr):
        for zone in self.active(bar.start):
            updated, kinds = self.reaction(zone, bar, atr)
            if updated != zone:
                self.put(updated, bar.end)
            self.events.extend(StructureEvent(bar.end, zone.zone_id, kind, updated) for kind in kinds)

    def score(self, at):
        active = self.active(at)
        weights = self.rules
        for zone in active:
            confluence = len({z.timeframe for z in active if z.timeframe != zone.timeframe
                              and z.zone_type == zone.zone_type and z.overlaps(zone)})
            age = (at - zone.created_at).total_seconds() / 86400
            since = (at - zone.last_touch_at).total_seconds() / 86400 if zone.last_touch_at else None
            recency = 0 if since is None else 1 / (1 + since)
            separation = max(0, zone.touch_count - 1)
            score = (weights.touch_weight * zone.touch_count + weights.rejection_weight * zone.last_reaction
                     + weights.confluence_weight * confluence + weights.recency_weight * recency
                     + weights.flip_weight * zone.flips + weights.separation_weight * separation
                     - weights.age_weight * age / weights.max_age_days)
            updated = replace(zone, strength_score=round(score, 6))
            if updated != zone:
                self.put(updated, at)

    def reaction(self, z, bar, atr):
        support = z.zone_type == "support"
        lo, hi = z.lower_bound, z.upper_bound
        outside = bar.c < lo if support else bar.c > hi
        rejected = bar.c > hi if support else bar.c < lo
        intersects = bar.l <= hi and bar.h >= lo
        kinds = []
        updated = z
        if outside:
            if z.status == "active":
                kinds.append("support_breakdown" if support else "resistance_breakout")
                updated = replace(z, status="pending_break", break_count=z.break_count + 1, separated=False)
        elif rejected and intersects:
            enough_time = z.last_touch_at is None or bar.end - z.last_touch_at >= self.rules.min_touch_bars * STEP
            if z.separated and enough_time:
                move = bar.c - hi if support else lo - bar.c
                updated = replace(z, last_touch_at=bar.end, touch_count=z.touch_count + 1,
                                  last_reaction=min(move / max(1, atr), 5))
                kinds.append("support_rejection" if support else "resistance_rejection")
            updated = replace(updated, separated=False)
        elif rejected:
            updated = replace(z, separated=True)
        return updated, kinds

    def resolve_breaks(self, bar, pending):
        for z in pending:
            support = z.zone_type == "support"
            crossed_back = bar.c > z.upper_bound if support else bar.c < z.lower_bound
            outside = bar.c < z.lower_bound if support else bar.c > z.upper_bound
            intersects = bar.l <= z.upper_bound and bar.h >= z.lower_bound
            if crossed_back:
                changed = replace(z, status="active", separated=False)
                kinds = ("failed_breakout",)
            elif outside and intersects:
                changed = replace(z, status="active", zone_type="resistance" if support else "support",
                                  flips=z.flips + 1, separated=False, last_touch_at=bar.end, known_at=bar.end,
                                  touch_count=z.touch_count + 1)
                kinds = ("breakout_retest", "support_to_resistance" if support else "resistance_to_support")
            else:
                continue
            self.put(changed, bar.end)
            self.events.extend(StructureEvent(bar.end, z.zone_id, kind, changed) for kind in kinds)
