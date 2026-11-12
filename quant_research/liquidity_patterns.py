"""Experimental liquidity episodes; closed-bar observations only, no fills or P&L."""
from dataclasses import asdict, dataclass, field
from datetime import datetime, time
from math import isfinite

from .models import STEP
from .strategy import opposing_space

VERSION = "LIQUIDITY_PATTERNS_V1"
FAMILIES = ("LP-BREAKOUT", "LP-PULLBACK", "LP-SWEPT-PULLBACK", "LP-REVERSAL")


@dataclass(frozen=True)
class PatternRules:
    penetration: float = 1
    break_buffer: float = 2
    band: float = 5
    acceptance_closes: int = 2
    break_bars: int = 6
    retest_bars: int = 6
    confirmation_bars: int = 3
    failure_bars: int = 6
    stop_buffer: float = 1

    def __post_init__(self):
        for name in ("penetration", "break_buffer", "band", "stop_buffer"):
            value = getattr(self, name)
            if not isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
        for name in ("acceptance_closes", "break_bars", "retest_bars", "confirmation_bars", "failure_bars"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if self.acceptance_closes < 2:
            raise ValueError("Acceptance requires at least two distinct closed candles")


@dataclass
class Episode:
    pool: object
    penetration: object
    first_break: object = None
    accepted: object = None
    failure: object = None
    streak: int = 0
    retest: object = None
    reversal_retest: object = None
    fresh_pool: object = None
    done: set = field(default_factory=set)
    closed: bool = False

    @property
    def direction(self):
        return 1 if self.pool.side == "resistance" else -1

    @property
    def episode_id(self):
        return f"{self.pool.pool_id}/{self.penetration.start.isoformat()}"


def eligible(pool, bar):
    return pool.status == "eligible" and pool.known_at < bar.start < pool.last_eligible_at


def penetration(pool, bar):
    return bar.h - pool.price if pool.side == "resistance" else pool.price - bar.l


def adverse(bar, direction):
    return bar.l if direction == 1 else bar.h


def trigger(bar, direction):
    return bar.h if direction == 1 else bar.l


class LiquidityPatterns:
    def __init__(self, session, rules=PatternRules()):
        self.session, self.rules = session, rules
        self.cutoff = min(session.closes, datetime.combine(session.day, time(15, 0)))
        self.first = max(session.opens + session.step, datetime.combine(session.day, time(9, 30)))
        self.episodes, self.signals, self.decisions = {}, [], []
        self.last = None

    def deadline(self, at, bars):
        # The existing rule windows are measured in five-minute units, even on a finer feed.
        return min(at + bars * STEP, self.cutoff)

    def close_family(self, e, family, at, reason):
        if family not in e.done:
            e.done.add(family)
            self.decisions.append({"episode_id": e.episode_id, "family": family,
                                   "closed_at": at.isoformat(), "reason": reason})

    def finish(self, at, reason="session_ended"):
        for e in self.episodes.values():
            if not e.closed:
                for family in FAMILIES:
                    self.close_family(e, family, at, reason)
                e.closed = True

    def emit(self, e, family, bar, anchor, direction, pools, zones):
        if family in e.done:
            return
        if not self.first <= bar.end <= self.cutoff:
            self.close_family(e, family, bar.end, "outside_confirmation_window")
            return
        stop = adverse(anchor, direction) - direction * self.rules.stop_buffer
        risk = direction * (bar.c - stop)
        if risk <= 0:
            self.close_family(e, family, bar.end, "invalid_structure_stop")
            return
        side = "CE" if direction == 1 else "PE"
        ahead = [p for p in pools if eligible(p, bar) and p.pool_id != e.pool.pool_id
                 and p.side == ("resistance" if direction == 1 else "support")
                 and direction * (p.price - bar.c) > 0
                 and penetration(p, bar) < self.rules.penetration]
        destination = min(ahead, key=lambda p: (direction * (p.price - bar.c), p.pool_id), default=None)
        space = opposing_space(zones, bar.c, side)
        record = {"pattern_id": f"{e.episode_id}/{family}", "episode_id": e.episode_id,
                  "family": family, "side": side, "pool_id": e.pool.pool_id,
                  "pool": e.pool.price, "pool_type": e.pool.pool_type,
                  "pool_side": e.pool.side, "pool_known_at": e.pool.known_at.isoformat(),
                  "penetrated_at": e.penetration.end.isoformat(), "confirmed_at": bar.end.isoformat(),
                  "candle": bar.start.isoformat(), "price": bar.c,
                  "trigger": e.pool.price + direction * self.rules.break_buffer if family == "LP-BREAKOUT"
                  else trigger(anchor, direction),
                  "stop": stop, "risk_points_at_close": risk,
                  "destination": None if destination is None else {
                      "pool_id": destination.pool_id, "price": destination.price,
                      "known_at": destination.known_at.isoformat(),
                      "room_at_close": direction * (destination.price - bar.c)},
                  "opposing_zone_space": space if isfinite(space) else None,
                  "fresh_pool_id": e.fresh_pool.pool_id if family == "LP-SWEPT-PULLBACK" else None}
        self.signals.append(record)
        e.done.add(family)

    def confirm_retest(self, e, family, bar, anchor, direction, pools, zones):
        if family in e.done:
            return
        deadline = self.deadline(anchor.end, self.rules.confirmation_bars)
        if bar.end > deadline:
            self.close_family(e, family, bar.end, "confirmation_expired")
        elif direction * (adverse(bar, direction) - adverse(anchor, direction)) < 0:
            self.close_family(e, family, bar.end, "retest_extreme_invalidated")
        elif direction * (bar.c - trigger(anchor, direction)) > 0:
            self.emit(e, family, bar, anchor, direction, pools, zones)
        elif bar.end == deadline:
            self.close_family(e, family, bar.end, "confirmation_expired")

    def advance(self, e, bar, pools, zones):
        r, d, level = self.rules, e.direction, e.pool.price
        if e.closed:
            return
        if e.first_break is None:
            if bar.end > self.deadline(e.penetration.end, r.break_bars):
                for family in FAMILIES:
                    self.close_family(e, family, bar.end, "break_expired")
                e.closed = True
                return
            if d * (bar.c - level) > r.break_buffer:
                e.first_break, e.streak = bar, 1
            return
        if e.failure is not None:
            direction = -d
            if d * (bar.c - level) > r.break_buffer:
                self.close_family(e, "LP-REVERSAL", bar.end, "original_break_reclaimed")
                e.closed = True
            elif e.reversal_retest is not None:
                self.confirm_retest(e, "LP-REVERSAL", bar, e.reversal_retest, direction, pools, zones)
                e.closed = "LP-REVERSAL" in e.done
            elif bar.end > self.deadline(e.failure.end, r.retest_bars):
                self.close_family(e, "LP-REVERSAL", bar.end, "reversal_retest_expired")
                e.closed = True
            elif bar.l <= level + r.band and bar.h >= level - r.band and direction * (bar.c - level) > r.break_buffer:
                e.reversal_retest = bar
            return
        failure_deadline = self.deadline(e.first_break.end, r.failure_bars)
        if bar.end <= failure_deadline and d * (bar.c - level) < -r.break_buffer:
            e.failure = bar
            for family in FAMILIES[:-1]:
                self.close_family(e, family, bar.end, "break_failed")
            return
        if bar.end > failure_deadline:
            self.close_family(e, "LP-REVERSAL", bar.end, "failure_window_expired")
        if e.accepted is None:
            if bar.end > self.deadline(e.first_break.end, r.break_bars):
                for family in FAMILIES[:-1]:
                    self.close_family(e, family, bar.end, "acceptance_expired")
                e.closed = "LP-REVERSAL" in e.done
                return
            e.streak = e.streak + 1 if d * (bar.c - level) > r.break_buffer else 0
            if e.streak >= r.acceptance_closes:
                e.accepted = bar
                self.emit(e, "LP-BREAKOUT", bar, e.first_break, d, pools, zones)
            return
        if e.retest is not None:
            for family in ("LP-PULLBACK", "LP-SWEPT-PULLBACK"):
                self.confirm_retest(e, family, bar, e.retest, d, pools, zones)
        elif any(family not in e.done for family in ("LP-PULLBACK", "LP-SWEPT-PULLBACK")):
            reason = None
            if bar.end > self.deadline(e.accepted.end, r.retest_bars):
                reason = "pullback_expired"
            elif d * (adverse(bar, d) - level) < -r.band:
                reason = "pullback_band_invalidated"
            if reason:
                for family in ("LP-PULLBACK", "LP-SWEPT-PULLBACK"):
                    self.close_family(e, family, bar.end, reason)
            elif bar.l <= level + r.band and bar.h >= level - r.band and d * (bar.c - level) > r.break_buffer:
                e.retest = bar
                fresh = [p for p in pools if eligible(p, bar) and p.side != e.pool.side
                         and abs(p.price - level) <= r.band and penetration(p, bar) >= r.penetration
                         and (bar.c >= p.price if p.side == "support" else bar.c <= p.price)]
                e.fresh_pool = min(fresh, key=lambda p: (p.pool_type == "swing", p.pool_id), default=None)
                if e.fresh_pool is None:
                    self.close_family(e, "LP-SWEPT-PULLBACK", bar.end, "no_fresh_opposite_pool")
        if all(family in e.done for family in FAMILIES):
            e.closed = True

    def update(self, bar, pools, zones, *, origins=None):
        if (bar.duration != self.session.step or not self.session.opens <= bar.start < self.session.closes
                or (bar.start - self.session.opens) % self.session.step):
            raise ValueError("Pattern bar is outside the session candle grid")
        if self.last is not None and bar.start != self.last:
            raise ValueError("Pattern bars must be contiguous and strictly increasing")
        if self.last is None and bar.start != self.session.opens:
            raise ValueError("Pattern stream must start at the session open")
        self.last = bar.end
        if bar.end > self.cutoff:
            self.finish(self.cutoff, "confirmation_window_ended")
            return
        pools, zones = tuple(pools), tuple(zones)
        for pool in sorted(pools if origins is None else origins, key=lambda p: (p.pool_type == "swing", p.pool_id)):
            if pool.pool_id not in self.episodes and eligible(pool, bar) and penetration(pool, bar) >= self.rules.penetration:
                self.episodes[pool.pool_id] = Episode(pool, bar)
        for e in self.episodes.values():
            self.advance(e, bar, pools, zones)
        if bar.end == self.cutoff:
            self.finish(self.cutoff, "confirmation_window_ended")

    def snapshot(self):
        pending = []
        for e in self.episodes.values():
            if e.closed:
                continue
            watches = []
            if e.retest is not None:
                watches.extend((f, e.retest, e.direction) for f in ("LP-PULLBACK", "LP-SWEPT-PULLBACK"))
            if e.reversal_retest is not None:
                watches.append(("LP-REVERSAL", e.reversal_retest, -e.direction))
            for family, anchor, direction in watches:
                if family not in e.done:
                    pending.append({"pattern_id": f"{e.episode_id}/{family}", "family": family,
                                    "side": "CE" if direction == 1 else "PE", "pool": e.pool.price,
                                    "pool_type": e.pool.pool_type,
                                    "opened_at": anchor.end.isoformat(),
                                    "deadline": self.deadline(anchor.end, self.rules.confirmation_bars).isoformat(),
                                    "trigger": trigger(anchor, direction), "invalidation": adverse(anchor, direction)})
        result = {"version": VERSION, "rules": asdict(self.rules), "episodes": len(self.episodes),
                  "counts": {f: sum(s["family"] == f for s in self.signals) for f in FAMILIES},
                  "confirmations": list(self.signals), "pending": pending, "closed": list(self.decisions)}
        if self.session.interval == 1:
            failed = []
            for signal in self.signals:
                if signal["family"] == "LP-BREAKOUT" and (failure := self.episodes[signal["pool_id"]].failure):
                    failed.append({"at": failure.end.isoformat(), "pool": signal["pool"], "side": signal["side"]})
            result["failed_breakouts"] = failed
        return result
