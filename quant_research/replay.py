"""Replay closed spot bars once and reuse that signal stream across variants."""
from collections import defaultdict, deque
from dataclasses import dataclass, replace
from datetime import timedelta
from functools import cached_property
from statistics import mean

from .daily_liquidity import daily_pool_candidates, still_untaken
from .execution import Portfolio, simulate
from .levels import Frames, ZoneBook, extremes, historical_level_rows, level
from .market_structure import MarketStructure
from .models import timestamp
from .strategy import Decision, Sweeps, as_pool, filter_signal, zone_pool
from .liquidity_patterns import LiquidityPatterns


@dataclass(frozen=True)
class ReplayDay:
    session: object
    bars: tuple
    levels: tuple
    zones: tuple
    pools: tuple
    events: tuple
    candidates: tuple | int
    signals: tuple
    rejected: tuple
    patterns: dict | None = None
    structure: dict | None = None
    reference_levels: tuple = ()


def period_keys(day):
    monday = day - timedelta(days=day.weekday())
    month = day.replace(day=1)
    return monday, month


class SpotReplay:
    """Shared historical context for replay and the current live session."""

    def __init__(self, dataset, sweep_rules, zone_rules, *, boundary_pools=False, pattern_rules=None,
                 track_structure=False):
        self.dataset = dataset
        self.sweep_rules = sweep_rules
        self.zone_rules = zone_rules
        self.boundary_pools = boundary_pools
        self.pattern_rules = pattern_rules
        self.weeks, self.months = defaultdict(list), defaultdict(list)
        self.period_references = {}
        self.previous = None
        coverage = dataset.provenance.get("calendar_coverage")
        self.calendar_start = coverage[0] if coverage else None
        self.ranges = deque(maxlen=14)
        self.structure = {15: MarketStructure(), 60: MarketStructure()} if track_structure else {}

    def observe_structure(self, minutes, bar):
        self.structure[minutes].observe(bar)

    def period_levels(self, periods, prior, kind):
        key = (kind, prior)
        if key not in self.period_references:
            groups = periods.get(prior, ())
            levels = ()
            if self.calendar_start and self.calendar_start <= prior.isoformat() and groups and all(groups):
                levels = extremes(kind, [bar for group in groups for bar in group], groups[-1][-1].end)
            self.period_references[key] = levels
        return self.period_references[key]

    def begin(self, session, keep_history=False):
        return OpenSession(self, session, keep_history)

    def advance(self, dataset, session, keep_history=False):
        if not dataset.complete(session):
            week, month = period_keys(session.day)
            self.weeks[week].append(None)
            self.months[month].append(None)
            self.previous = None
            self.ranges.clear()
            if self.structure:
                self.structure = {15: MarketStructure(), 60: MarketStructure()}
            return None
        current = self.begin(session, keep_history)
        for bar in dataset.session_bars(session):
            current.observe(bar)
        return current.finish()


class OpenSession:
    def __init__(self, replay, session, keep_history):
        self.replay = replay
        self.session = session
        self.keep_history = keep_history
        self.week, self.month = period_keys(session.day)
        self.atr = mean(replay.ranges) if replay.ranges else 1
        self.frames = Frames(session)
        self.setup_timeframe = f"{session.interval}m"
        self.observe_structure = replay.observe_structure if replay.structure else None
        self.sweeps = Sweeps(replay.sweep_rules)
        self.patterns = LiquidityPatterns(session, replay.pattern_rules) if replay.pattern_rules is not None else None
        self.book = replay.previous[1] if replay.previous is not None else ZoneBook(replay.zone_rules)
        if replay.previous is not None and replay.previous[0][0].duration != session.step:
            self.book.current = {key: zone for key, zone in self.book.current.items()
                                 if zone.timeframe not in ("1m", "5m")}
        self.book.keep_history = keep_history
        self.book.history.clear()
        self.book.events.clear()
        self.baseline = (tuple((session.opens, z) for z in self.book.current.values() if z.status != "expired")
                         if keep_history else ())
        self.book.expire(session.opens)
        self.bars = []
        self.levels = []
        self.recent_moves = deque(maxlen=60 // session.interval)
        if replay.previous is not None:
            prior = replay.previous[0]
            self.levels.extend(extremes("PD", prior, prior[-1].end))
        weekly = replay.period_levels(replay.weeks, self.week - timedelta(days=7), "PW")
        monthly = replay.period_levels(replay.months, (self.month - timedelta(days=1)).replace(day=1), "PM")
        self.reference_levels = weekly + monthly
        if not replay.weeks[self.week]:
            self.levels.extend(weekly)
        if not replay.months[self.month]:
            self.levels.extend(monthly)
        round_step = replay.zone_rules.round_step
        if round_step and replay.previous is not None:
            close = replay.previous[0][-1].c
            center = round(close / round_step)
            for offset in range(-2, 3):
                price = (center + offset) * round_step
                self.levels.append(level("round", "support" if price <= close else "resistance",
                                         self.setup_timeframe, price, session.opens, session.opens))
        for item in self.levels:
            self.book.add(replace(item, known_at=session.opens), self.atr)
            if item.source in ("PDH", "PDL"):
                self.sweeps.add(as_pool(item, session.closes))
        self.major_pools = None
        if session.interval == 1:
            self.major_pools = self.prepare_one_minute_levels()

    @cached_property
    def historical(self):
        return historical_level_rows(self.replay.dataset, self.session.day, (p.price for p in self.reference_levels))

    @cached_property
    def daily_context(self):
        return daily_pool_candidates(self.replay.dataset, self.session.day, self.sweeps.rules.penetration)

    def prepare_one_minute_levels(self):
        if self.replay.previous is None:
            return ()
        previous_bar = self.replay.previous[0][-1]
        daily, _ = self.daily_context
        daily_levels = [level(p["type"], p["side"], "D", p["price"], timestamp(p["created_at"]),
                              timestamp(p["known_at"])) for p in daily]
        historical = [level(p["type"], p["origin_side"], p["label"], p["price"],
                            timestamp(p["created_at"]), timestamp(p["origin_known_at"])) for p in self.historical]
        # Major levels can change roles after a prior break. Sweeps keep the original
        # high/low side and require evidence that the liquidity is still untaken.
        for item in (*daily_levels, *self.reference_levels, *historical):
            if item.source == "daily_swing" or still_untaken(
                    self.replay.dataset, self.session.day, item.price, item.side, item.known_at,
                    self.sweeps.rules.penetration):
                if any((p.side, p.price) == (item.side, item.price) for p in self.sweeps.pools.values()):
                    continue
                pool = as_pool(item, self.session.closes)
                self.sweeps.add(replace(pool, known_at=min(pool.known_at, previous_bar.end)))

        major = []
        daily_extremes = [item for item in self.levels if item.source in ("PDH", "PDL")]
        gap = 2 * self.replay.zone_rules.width
        for item in (*daily_extremes, *self.reference_levels, *daily_levels, *historical):
            if any(abs(p.price - item.price) <= gap for p in major):
                continue
            side = item.side
            if item.price != previous_bar.c:
                side = "support" if item.price < previous_bar.c else "resistance"
            pool = as_pool(item, self.session.closes)
            major.append(replace(pool, side=side, known_at=min(pool.known_at, previous_bar.end)))
        return tuple(major)

    def observe(self, bar):
        self.bars.append(bar)
        book, sweeps, replay = self.book, self.sweeps, self.replay
        regime = "unclassified"
        if len(self.recent_moves) == self.recent_moves.maxlen and replay.ranges:
            volatility = "high_vol" if sum(self.recent_moves) > 2 * self.atr else "normal_vol"
            trend = bar.o - self.bars[0].o
            direction = "up" if trend > self.atr else "down" if trend < -self.atr else "range"
            regime = f"{volatility}/{direction}"

        def pre_sweep_zones():
            book.score(bar.start)
            return book.active(bar.start)

        if replay.boundary_pools:
            active = {pool.pool_id: pool for zone in book.active(bar.start)
                      if (pool := zone_pool(zone, self.session.closes)) is not None}
            for pool in tuple(sweeps.pools.values()):
                if pool.pool_type == "zone_boundary" and pool.status == "eligible" and pool.pool_id not in active:
                    sweeps.set_pool(replace(pool, status="expired", last_eligible_at=bar.start), bar.start)
            for pool in active.values():
                sweeps.add(pool)
        if self.patterns is not None:
            self.patterns.update(bar, tuple(sweeps.pools.values()), book.active(bar.start), origins=self.major_pools)
        sweeps.update(bar, pre_sweep_zones, regime)
        pending_breaks = tuple(z for z in book.current.values() if z.status == "pending_break")
        book.observe(bar, self.atr)
        book.resolve_breaks(bar, pending_breaks)
        if sweeps.signals and sweeps.signals[-1].at == bar.end:
            signal = sweeps.signals[-1]
            desired = "resistance_to_support" if signal.candidate.side == "CE" else "support_to_resistance"
            flip = any(e.kind == desired and e.at > signal.candidate.sweep.start
                       and e.zone.distance(signal.candidate.pool.price) <= replay.sweep_rules.near for e in book.events)
            if flip:
                sweeps.signals[-1] = replace(signal, role_flip=True)
        for item in self.frames.update(bar, observe_frame=self.observe_structure):
            self.levels.append(item)
            book.add(item, self.atr)
            if item.timeframe == self.setup_timeframe:
                sweeps.add(as_pool(item, self.session.closes))
        self.recent_moves.append(bar.h - bar.l)

    def frame(self):
        book, sweeps, history = self.book, self.sweeps, self.keep_history
        return ReplayDay(self.session, tuple(self.bars) if history else (), tuple(self.levels) if history else (),
                         self.baseline + tuple(book.history) if history else (),
                         tuple(sweeps.pool_history) if history else (), tuple(book.events) if history else (),
                         tuple(sweeps.candidates) if history else len(sweeps.candidates),
                         tuple(sweeps.signals), tuple(sweeps.rejections),
                         self.patterns.snapshot() if self.patterns is not None else None,
                         {str(n): state.snapshot() for n, state in self.replay.structure.items()}
                         if self.replay.structure else None, self.reference_levels)

    def finish(self):
        self.sweeps.end_session(self.session.closes)
        if self.patterns is not None:
            self.patterns.finish(min(self.session.closes, self.patterns.cutoff))
        replay, bars, book = self.replay, tuple(self.bars), self.book
        hi, lo = max(b.h for b in bars), min(b.l for b in bars)
        prior_close = replay.previous[0][-1].c if replay.previous else bars[0].o
        replay.ranges.append(max(hi - lo, abs(hi - prior_close), abs(lo - prior_close)))
        replay.weeks[self.week].append(bars)
        replay.months[self.month].append(bars)
        replay.previous = (bars, book)
        result = self.frame()
        book.current = {key: z for key, z in book.current.items() if z.status != "expired"}
        return result


def build_replay(dataset, end, sweep_rules, zone_rules, *, boundary_pools=False, history_days=(), start=None,
                 pattern_rules=None, track_structure=False):
    replay = SpotReplay(dataset, sweep_rules, zone_rules, boundary_pools=boundary_pools,
                        pattern_rules=pattern_rules, track_structure=track_structure)
    for session in dataset.sessions:
        if session.day > end:
            break
        result = replay.advance(dataset, session, session.day in history_days)
        if result is not None and (start is None or session.day >= start):
            yield result


def run_variant(replay, dataset, start, end, variant, sweep_rules, execution, risk, scenario):
    portfolio = Portfolio(risk)
    rejects, unresolved = [], []
    session_dates = []
    counts = {"candidate_sweeps": 0, "confirmed_setups": 0, "passed_variant": 0}
    for frame in replay:
        session = frame.session
        if not start <= session.day <= end:
            continue
        session_dates.append(session.day)
        counts["candidate_sweeps"] += frame.candidates if isinstance(frame.candidates, int) else len(frame.candidates)
        counts["confirmed_setups"] += len(frame.signals)
        rejects.extend(frame.rejected)
        for signal in frame.signals:
            reason = filter_signal(signal, variant, sweep_rules)
            decision_at = signal.at
            if not reason:
                counts["passed_variant"] += 1
                result = simulate(signal, dataset, session, portfolio, execution, scenario, sweep_rules.target_r)
                reason = result.reason
                decision_at = result.decision_at or signal.at
                if result.unresolved:
                    unresolved.append(result.unresolved)
            if reason:
                rejects.append(Decision(decision_at, signal.candidate.signal_id, reason))
    return {"counts": counts, "sessions": session_dates, "trades": portfolio.trades,
            "rejected": sorted(rejects, key=lambda r: (r.at, r.signal_id, r.reason)), "unresolved": unresolved}
