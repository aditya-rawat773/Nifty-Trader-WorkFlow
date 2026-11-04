"""Research sweep rules. This module never generates a paper order."""
from dataclasses import dataclass, replace
from datetime import datetime

from .levels import Level, Zone
from .models import Bar, STEP

STRATEGY = "LIQUIDITY_SWEEP_SR_V1"
VARIANTS = ("LS-001", "LS-002", "LS-003", "LS-004", "LS-005")


@dataclass(frozen=True)
class SweepRules:
    penetration: float = 1
    stop_buffer: float = 1
    confirmation_bars: int = 2
    near: float = 5
    strength: float = 3
    target_r: float = 2


@dataclass(frozen=True)
class Pool:
    pool_id: str
    pool_type: str
    side: str
    price: float
    created_at: datetime
    known_at: datetime
    last_eligible_at: datetime
    consumed_at: datetime | None = None
    status: str = "eligible"


@dataclass(frozen=True)
class Candidate:
    pool: Pool
    sweep: Bar
    zones: tuple[Zone, ...]

    @property
    def side(self):
        return "CE" if self.pool.side == "support" else "PE"

    @property
    def signal_id(self):
        return f"{self.pool.pool_id}/{self.sweep.start.isoformat()}"


@dataclass(frozen=True)
class Signal:
    candidate: Candidate
    confirmation: Bar
    stop: float
    regime: str
    role_flip: bool = False

    @property
    def at(self):
        return self.confirmation.end


@dataclass(frozen=True)
class Decision:
    at: datetime
    signal_id: str
    reason: str


def as_pool(item: Level, last_eligible_at):
    return Pool(item.level_id, item.source, item.side, item.price,
                item.created_at, item.known_at, last_eligible_at)


def zone_pool(zone: Zone, expires):
    """Opt-in pool rule. Require two independent reactions, use the far edge."""
    if zone.status != "active" or zone.touch_count < 2 or zone.last_touch_at is None:
        return None
    price = zone.lower_bound if zone.zone_type == "support" else zone.upper_bound
    known = max(zone.known_at, zone.last_touch_at)
    return Pool(f"boundary/{zone.zone_id}/{known.isoformat()}/{price:g}", "zone_boundary", zone.zone_type,
                price, zone.created_at, known, expires)


class Sweeps:
    def __init__(self, rules=SweepRules()):
        self.rules = rules
        self.pools = {}
        self.pool_history = []
        self.pending = {}
        self.candidates = []
        self.signals = []
        self.rejections = []

    def add(self, pool):
        if pool.pool_id not in self.pools:
            self.set_pool(pool, pool.known_at)

    def set_pool(self, pool, at):
        self.pools[pool.pool_id] = pool
        self.pool_history.append((at, pool))

    def reject(self, candidate, at, reason):
        self.rejections.append(Decision(at, candidate.signal_id, reason))

    def end_session(self, at, reason="confirmation_expired"):
        for candidate in self.pending.values():
            self.reject(candidate, at, reason)
        self.pending.clear()
        for pool in tuple(self.pools.values()):
            if pool.status == "eligible":
                self.set_pool(replace(pool, status="expired", last_eligible_at=min(pool.last_eligible_at, at)), at)

    def update(self, bar, zones, regime="unclassified"):
        hits = []
        for pool in tuple(self.pools.values()):
            if pool.status != "eligible" or not pool.known_at < bar.start < pool.last_eligible_at:
                continue
            low_pool = pool.side == "support"
            penetration = pool.price - bar.l if low_pool else bar.h - pool.price
            if penetration < self.rules.penetration:
                continue
            consumed = replace(pool, status="consumed", consumed_at=bar.end, last_eligible_at=bar.start)
            self.set_pool(consumed, bar.end)
            reclaimed = bar.c >= pool.price if low_pool else bar.c <= pool.price
            if reclaimed:
                hits.append(consumed)
        pre_sweep_zones = zones() if hits else ()
        new = [Candidate(pool, bar, pre_sweep_zones) for pool in hits]
        self.candidates.extend(new)
        combined = list(self.pending.values()) + new
        if len({candidate.side for candidate in combined}) > 1:
            for candidate in combined:
                self.reject(candidate, bar.end, "opposing_candidate")
            self.pending.clear()
            return
        confirmed = []
        for key, candidate in tuple(self.pending.items()):
            elapsed = (bar.start - candidate.sweep.start) // STEP
            bullish = candidate.side == "CE"
            invalid = bar.l < candidate.sweep.l if bullish else bar.h > candidate.sweep.h
            confirms = bar.c > candidate.sweep.h if bullish else bar.c < candidate.sweep.l
            if elapsed > self.rules.confirmation_bars:
                self.reject(candidate, bar.end, "confirmation_expired")
            elif invalid:
                self.reject(candidate, bar.end, "sweep_extreme_invalidated")
            elif confirms:
                confirmed.append(candidate)
            elif elapsed == self.rules.confirmation_bars:
                self.reject(candidate, bar.end, "confirmation_expired")
            else:
                continue
            del self.pending[key]
        if confirmed:
            chosen, *duplicates = sorted(confirmed, key=lambda c: (c.pool.pool_type == "swing", c.signal_id))
            for candidate in duplicates:
                self.reject(candidate, bar.end, "duplicate_confirmation")
            stop = (chosen.sweep.l - self.rules.stop_buffer if chosen.side == "CE"
                    else chosen.sweep.h + self.rules.stop_buffer)
            self.signals.append(Signal(chosen, bar, stop, regime))
        self.pending.update((candidate.signal_id, candidate) for candidate in new)


def opposing_space(zones, spot, side):
    if side == "CE":
        distances = [max(z.lower_bound - spot, 0) for z in zones
                     if z.zone_type == "resistance" and z.upper_bound >= spot]
    else:
        distances = [max(spot - z.upper_bound, 0) for z in zones
                     if z.zone_type == "support" and z.lower_bound <= spot]
    return min(distances, default=float("inf"))


def filter_signal(signal, variant, rules):
    if variant == "LS-001":
        return None
    zones = signal.candidate.zones
    sweep = signal.candidate.sweep
    same_side = signal.candidate.pool.side
    near = [z for z in zones if z.zone_type == same_side
            and any(source != signal.candidate.pool.pool_id for source in z.source_level_ids)
            and z.distance(signal.candidate.pool.price) <= rules.near
            and sweep.h >= z.lower_bound - rules.near and sweep.l <= z.upper_bound + rules.near]
    if variant == "LS-002":
        return None if near else "no_near_zone"
    if variant == "LS-003":
        return None if any(z.timeframe in ("15m", "60m") for z in near) else "no_higher_timeframe_zone"
    if variant == "LS-004":
        return None if any(z.strength_score >= rules.strength for z in near) else "zone_strength_below_threshold"
    if variant == "LS-005":
        needed = abs(signal.confirmation.c - signal.stop) * rules.target_r
        return None if opposing_space(zones, signal.confirmation.c, signal.candidate.side) >= needed else "insufficient_price_space"
    if variant == "ROLE_FLIP":
        return None if signal.role_flip else "no_role_flip"
    raise ValueError(f"Unknown variant {variant}")
