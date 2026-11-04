"""Replay closed spot bars once and reuse that signal stream across variants."""
from collections import defaultdict, deque
from dataclasses import dataclass, replace
from datetime import timedelta
from statistics import mean

from .execution import Portfolio, simulate
from .levels import Frames, ZoneBook, extremes, level
from .strategy import Decision, Sweeps, as_pool, filter_signal, zone_pool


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


def period_keys(day):
    monday = day - timedelta(days=day.weekday())
    month = day.replace(day=1)
    return monday, month


def build_replay(dataset, end, sweep_rules, zone_rules, *, boundary_pools=False, history_days=(), start=None):
    weeks, months = defaultdict(list), defaultdict(list)
    prev = None
    coverage = dataset.provenance.get("calendar_coverage")
    calendar_start = coverage[0] if coverage else None
    ranges = deque(maxlen=14)
    for session in dataset.sessions:
        if session.day > end:
            break
        d = session.day
        keep_history = d in history_days
        week, month = period_keys(d)
        bars = dataset.session_bars(session)
        if not dataset.complete(session):
            weeks[week].append(None)
            months[month].append(None)
            prev = None
            ranges.clear()
            continue
        atr = mean(ranges) if ranges else 1
        frames, sweeps = Frames(session), Sweeps(sweep_rules)
        # A zone book spans contiguous audited sessions.
        book = prev[2] if prev is not None else ZoneBook(zone_rules)
        book.keep_history = keep_history
        book.history.clear()
        book.events.clear()
        baseline = tuple((session.opens, z) for z in book.current.values() if z.status != "expired") if keep_history else ()
        book.expire(session.opens)
        levels = []
        if prev is not None:
            levels.extend(extremes("PD", prev[1], prev[1][-1].end))
        if not weeks[week]:
            period = week - timedelta(days=7)
            previous_week = weeks.get(period, ())
            if calendar_start and calendar_start <= period.isoformat() and previous_week and all(previous_week):
                levels.extend(extremes("PW", [b for group in previous_week for b in group], session.opens))
        if not months[month]:
            period = (month - timedelta(days=1)).replace(day=1)
            previous_month = months.get(period, ())
            if calendar_start and calendar_start <= period.isoformat() and previous_month and all(previous_month):
                levels.extend(extremes("PM", [b for group in previous_month for b in group], session.opens))
        if zone_rules.round_step and prev is not None:
            close = prev[1][-1].c
            center = round(close / zone_rules.round_step)
            for offset in range(-2, 3):
                price = (center + offset) * zone_rules.round_step
                levels.append(level("round", "support" if price <= close else "resistance",
                                    "5m", price, session.opens, session.opens))
        for item in levels:
            book.add(replace(item, known_at=session.opens), atr)
            if item.source in ("PDH", "PDL"):
                sweeps.add(as_pool(item, session.closes))
        recent_moves = deque(maxlen=12)
        for bar in bars:
            regime = "unclassified"
            if len(recent_moves) == recent_moves.maxlen and ranges:
                volatility = "high_vol" if sum(recent_moves) > 2 * atr else "normal_vol"
                trend = bar.o - bars[0].o
                direction = "up" if trend > atr else "down" if trend < -atr else "range"
                regime = f"{volatility}/{direction}"

            def pre_sweep_zones():
                book.score(bar.start)
                return book.active(bar.start)

            if boundary_pools:
                active = {pool.pool_id: pool for zone in book.active(bar.start)
                          if (pool := zone_pool(zone, session.closes)) is not None}
                for pool in tuple(sweeps.pools.values()):
                    if pool.pool_type == "zone_boundary" and pool.status == "eligible" and pool.pool_id not in active:
                        sweeps.set_pool(replace(pool, status="expired", last_eligible_at=bar.start), bar.start)
                for pool in active.values():
                    sweeps.add(pool)
            sweeps.update(bar, pre_sweep_zones, regime)
            pending_breaks = tuple(z for z in book.current.values() if z.status == "pending_break")
            book.observe(bar, atr)
            book.resolve_breaks(bar, pending_breaks)
            if sweeps.signals and sweeps.signals[-1].at == bar.end:
                signal = sweeps.signals[-1]
                desired = "resistance_to_support" if signal.candidate.side == "CE" else "support_to_resistance"
                flip = any(e.kind == desired and e.at > signal.candidate.sweep.start
                           and e.zone.distance(signal.candidate.pool.price) <= sweep_rules.near for e in book.events)
                if flip:
                    sweeps.signals[-1] = replace(signal, role_flip=True)
            for item in frames.update(bar):
                levels.append(item)
                book.add(item, atr)
                if item.timeframe == "5m":
                    sweeps.add(as_pool(item, session.closes))
            recent_moves.append(bar.h - bar.l)
        sweeps.end_session(session.closes)
        hi, lo = max(b.h for b in bars), min(b.l for b in bars)
        prior_close = prev[1][-1].c if prev else bars[0].o
        ranges.append(max(hi - lo, abs(hi - prior_close), abs(lo - prior_close)))
        weeks[week].append(bars)
        months[month].append(bars)
        prev = (d, bars, book)
        if start is None or d >= start:
            yield ReplayDay(session, bars if keep_history else (), tuple(levels) if keep_history else (),
                            baseline + tuple(book.history) if keep_history else (),
                            tuple(sweeps.pool_history) if keep_history else (), tuple(book.events) if keep_history else (),
                            tuple(sweeps.candidates) if keep_history else len(sweeps.candidates),
                            tuple(sweeps.signals), tuple(sweeps.rejections))
        # Expired versions are already in the replay history and cannot affect future bars.
        book.current = {key: z for key, z in book.current.items() if z.status != "expired"}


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
