"""Read-only Quant Research review for a completed session."""
import argparse
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, time
from pathlib import Path
import sys

from .data import OPTION_EVIDENCE_BLOCKERS, local_spot_paths, read_dataset
from .daily_liquidity import add_daily_liquidity, daily_pool_candidates
from .legacy import N, ROOT
from .levels import ZoneRules, historical_level_rows
from .market_structure import structure_lines
from .models import Bar, MINUTE, STEP, timestamp
from .replay import SpotReplay, build_replay
from .strategy import VARIANTS, SweepRules, filter_signal
from .liquidity_patterns import PatternRules
from .paper_plan import PlanRules, caption as plan_caption, daily_range, plan as paper_plan


SCREEN_SWEEP_RULES = SweepRules(confirmation_bars=6)
CONFIRM_FROM, CONFIRM_THROUGH = time(9, 30), time(15, 0)


def completed_session(data, now, day=None):
    coverage = data.provenance.get("calendar_coverage")
    if day is None and (not coverage or not coverage[0] <= now.date().isoformat() <= coverage[1]):
        raise ValueError("The current date is outside the verified calendar. Pass --sessions with an updated manifest.")
    if day is None:
        session = next((s for s in reversed(data.sessions) if s.closes <= now), None)
        if session is None:
            raise ValueError("No completed session in the calendar.")
        return session
    session = next((s for s in data.sessions if s.day == day), None)
    if session is None:
        raise ValueError(f"No verified NSE session for {day}.")
    if session.closes > now:
        raise ValueError(f"The {day} session closes at {session.closes:%H:%M} IST.")
    return session


def minute_cache(day):
    return f"cache/quant-1m/{day}.json"


def with_session_bars(data, session, rows, *, step=None):
    original = session
    if step is not None:
        session = replace(session, step=step)
    fresh = {}
    for row in rows:
        start = timestamp(row["t"]) if isinstance(row["t"], str) else row["t"]
        bar = Bar(start, row["o"], row["h"], row["l"], row["c"], session.step)
        if not session.opens <= bar.start < session.closes:
            continue
        if bar.start in fresh:
            raise ValueError(f"Duplicate spot bar at {bar.start:%H:%M} IST.")
        fresh[bar.start] = bar
    if original.step == session.step:
        for bar in data.session_bars(original):
            if bar.start in fresh and bar != fresh[bar.start]:
                raise ValueError(f"Fresh spot conflicts with the cache at {bar.start:%H:%M} IST.")
    starts = session.starts()
    if tuple(sorted(fresh)) != starts:
        raise ValueError(f"No complete {session.interval}-minute session for {session.day}.")
    spot = {**data.spot, session.day: tuple(fresh[at] for at in starts)}
    sessions = tuple(session if s.day == session.day else s for s in data.sessions)
    return replace(data, spot=spot, sessions=sessions)


def prior_range(data, day):
    """Mean high-low of the 14 complete regular sessions before `day`, for the paper plan's stop floor.
    Special short sessions (Muhurat, mock or shortened days) are left out: their range is not a day's range."""
    prior = [s for s in data.sessions if s.day < day and s.opens.time() == time(9, 15)
             and s.closes.time() == time(15, 30) and data.complete(s)]
    return daily_range([data.session_bars(s) for s in prior[-14:]])


def session_screen(data, day, *, include_patterns=False, plan_rules=None):
    coverage = data.report(day, day, "quotes")
    blocks = set(coverage["blockers"]) - OPTION_EVIDENCE_BLOCKERS
    if blocks:
        raise ValueError("Cached spot evidence is incomplete for the review — " + ", ".join(sorted(blocks)))
    sweep = SCREEN_SWEEP_RULES
    frame, = build_replay(data, day, sweep, ZoneRules(), start=day, history_days=(day,),
                          pattern_rules=PatternRules() if include_patterns else None, track_structure=True)
    screen = summarize_frame(frame, sweep, frame.candidates, frame.session.closes)
    historical = historical_level_rows(data, day, (level.price for level in frame.reference_levels))
    daily, prior_close = daily_pool_candidates(data, day, sweep.penetration)
    bars = data.session_bars(frame.session)
    add_daily_liquidity(screen, historical, daily, prior_close, bars, sweep.penetration)
    screen["paper"] = paper_plan(screen, bars, prior_range(data, day), plan_rules or PlanRules())
    return screen


def candidate_levels(candidate):
    bullish = candidate.side == "CE"
    return {"side": candidate.side, "sweep_known_at": candidate.sweep.end.isoformat(), "pool": candidate.pool.price,
            "trigger": candidate.sweep.h if bullish else candidate.sweep.l,
            "invalidation": candidate.sweep.l if bullish else candidate.sweep.h}


def watch_groups(candidates, rejected, first_close, cutoff, confirmation_span):
    """Number watches in market order, including watches reconstructed after a restart."""
    groups = {}
    for candidate in sorted(candidates, key=lambda c: (c.sweep.start, c.pool.pool_type == "swing", c.signal_id)):
        decision = rejected.get(candidate.signal_id)
        opened = candidate.sweep.end
        if opened >= cutoff or opened + confirmation_span < first_close or (decision and decision.at == opened):
            continue  # This candidate never appeared as a watch on a closed bar.
        groups.setdefault((candidate.side, candidate.sweep.start), []).append(candidate)
    return groups


def pool_rows(pools):
    """The pools the strategy watches today (latest state of each), for the chart: time, then price order."""
    rows = [{"type": p.pool_type, "side": p.side, "price": p.price, "created_at": p.created_at.isoformat(),
             "known_at": p.known_at.isoformat(), "status": p.status,
             "consumed_at": p.consumed_at.isoformat() if p.consumed_at else None} for p in pools]
    return sorted(rows, key=lambda r: (r["known_at"], r["price"], r["type"]))


def summarize_frame(frame, sweep, candidates, through, pools=None):
    counts = {variant: 0 for variant in VARIANTS}
    rejected = {decision.signal_id: decision for decision in frame.rejected}
    session = frame.session
    first_close = max(session.opens + session.step, datetime.combine(session.day, CONFIRM_FROM))
    cutoff = min(session.closes, datetime.combine(session.day, CONFIRM_THROUGH))
    confirmation_span = sweep.confirmation_bars * STEP
    groups = watch_groups(candidates, rejected, first_close, cutoff, confirmation_span)
    numbers = {key: number for number, key in enumerate(groups, 1)}
    early_confirmations = {}
    confirmed_keys = set()
    confirmations = []
    for signal in frame.signals:
        key = (signal.candidate.side, signal.candidate.sweep.start)
        if key not in numbers or signal.at > cutoff:
            continue
        if signal.at < first_close:
            early_confirmations[key] = signal.at
            continue
        confirmed_keys.add(key)
        passed = [variant for variant in VARIANTS if filter_signal(signal, variant, sweep) is None]
        for variant in passed:
            counts[variant] += 1
        confirmations.append({**candidate_levels(signal.candidate), "trade_number": numbers[key],
                              "candle": signal.confirmation.start.isoformat(),
                              "known": signal.at.strftime("%H:%M"), "confirmed_at": signal.at.isoformat(),
                              "price": signal.confirmation.c, "stop": signal.stop, "variants": passed})
    pending, closed = [], []
    for key, group in groups.items():
        if key in confirmed_keys:
            continue
        candidate = group[0]
        watch = {**candidate_levels(candidate), "trade_number": numbers[key]}
        deadline = min(cutoff, candidate.sweep.end + confirmation_span)
        decisions = [rejected.get(item.signal_id) for item in group]
        decision = max(decisions, key=lambda item: item.at) if all(decisions) else None
        if key in early_confirmations:
            closed.append({**watch, "closed_at": early_confirmations[key].isoformat(),
                           "reason": "before_confirmation_window"})
        elif decision and decision.at <= deadline:
            closed.append({**watch, "closed_at": decision.at.isoformat(), "reason": decision.reason})
        elif through >= deadline:
            closed.append({**watch, "closed_at": deadline.isoformat(), "reason": "confirmation_expired"})
        else:
            pending.append({**watch, "deadline": deadline.isoformat(), "valid_from": first_close.isoformat()})
    result = {"interval": session.interval, "candidates": len(candidates), "counts": counts,
              "pending": pending, "confirmations": confirmations,
            "closed_watches": closed,
            "rejections": dict(Counter(row.reason for row in frame.rejected))}
    if frame.patterns is not None:
        result["patterns"] = frame.patterns
    if frame.structure is not None:
        result["structure"] = frame.structure
    if frame.reference_levels:
        result["reference_levels"] = [
            {"type": level.source, "side": level.side, "price": level.price,
             "created_at": level.created_at.isoformat(), "known_at": level.known_at.isoformat(),
             "status": "reference", "consumed_at": None}
            for level in frame.reference_levels
        ]
    if pools is None and frame.pools:          # a replay with history: the last state of each pool
        last = {}
        for _, pool in frame.pools:
            last[pool.pool_id] = pool
        pools = last.values()
    if pools is not None:
        result["pools"] = pool_rows(pools)
    return result


def local_dataset():
    spot = local_spot_paths(ROOT, Path(N.path("cache/history-5m.json")))
    return read_dataset(spot, ROOT / "research/nse-sessions-2024-2026.json")


class IntradayScreen:
    """Warm historical context once and append validated closed bars as they arrive."""

    def __init__(self, data, day, *, include_patterns=False, plan_rules=None, interval=None):
        session = next((s for s in data.sessions if s.day == day), None)
        if session is None:
            raise ValueError(f"No verified NSE session for {day}.")
        if interval is not None:
            session = replace(session, step=interval * MINUTE)
        prior = [s for s in data.sessions if s.day < day]
        if not prior or not data.complete(prior[-1]):
            raise ValueError("The prior NSE session's spot bars are incomplete.")
        blockers = set(data.report(day, day, "quotes")["blockers"]) - OPTION_EVIDENCE_BLOCKERS
        blockers.discard("calendar_or_spot_coverage_incomplete")  # Today's spot comes from the live feed.
        if blockers:
            raise ValueError("Research data quality check failed — " + ", ".join(sorted(blockers)))
        self.sweep = SCREEN_SWEEP_RULES
        replay = SpotReplay(data, self.sweep, ZoneRules(), track_structure=True)
        for past in prior:
            replay.advance(data, past)
        replay.pattern_rules = PatternRules() if include_patterns else None
        self.current = replay.begin(session)
        self.historical = historical_level_rows(data, day, (level.price for level in self.current.reference_levels))
        self.daily_pools, self.prior_close = daily_pool_candidates(data, day, self.sweep.penetration)
        self.closed = False
        self.plan_rules = plan_rules or PlanRules()
        self.day_range = prior_range(data, day)

    def update(self, now, rows):
        session = self.current.session
        if self.closed or now.date() != session.day:
            raise ValueError("The research screen is outside its session.")
        starts = session.starts()
        bars = [Bar(r["t"], r["o"], r["h"], r["l"], r["c"], session.step) for r in rows
                if session.opens <= r["t"] < session.closes and r["t"] + session.step <= now]
        if tuple(b.start for b in bars) != starts[:len(bars)]:
            raise ValueError("Closed spot bars have a gap, duplicate or ordering error.")
        seen = self.current.bars
        if bars[:len(seen)] != seen:
            raise ValueError("Previously observed spot bars were revised or removed.")
        for bar in bars[len(seen):]:
            self.current.observe(bar)
        self.closed = len(bars) == len(starts)
        frame = self.current.finish() if self.closed else self.current.frame()
        through = bars[-1].end if bars else session.opens
        screen = summarize_frame(frame, self.sweep, self.current.sweeps.candidates, through,
                                 self.current.sweeps.pools.values())
        add_daily_liquidity(screen, self.historical, self.daily_pools, self.prior_close, bars, self.sweep.penetration)
        screen["through"] = through
        screen["complete"] = self.closed
        screen["paper"] = paper_plan(screen, bars, self.day_range, self.plan_rules)
        return screen


def completed_screen(day, now, bars, *, include_patterns=False, plan_rules=None):
    """Use the sweep job's already-fetched closed spot bars plus archived context."""
    data = local_dataset()
    session = completed_session(data, now, day)
    return session_screen(with_session_bars(data, session, bars), day, include_patterns=include_patterns,
                          plan_rules=plan_rules)


def screen_caption(screen):
    counts = " · ".join(f"{variant} {count}" for variant, count in screen["counts"].items())
    through = screen.get("through")
    as_of = f" through {through:%H:%M}" if through and not screen["complete"] else ""
    text = (f"Quant Research (spot only){as_of} · {screen['candidates']} candidates · "
            f"{len(screen['confirmations'])} confirmations\n{counts}")
    if "patterns" in screen:
        text += "\nLiquidity patterns (experimental) · " + " · ".join(
            f"{family} {count}" + (" watches" if family == "LP-BREAKOUT" and screen.get("interval") == 1 else "")
            for family, count in screen["patterns"]["counts"].items())
    if "paper" in screen:
        text += "\n" + plan_caption(screen["paper"])
    return text


def plan_lines(paper):
    r = paper["rules"]
    lines = ["", f"Paper plan | 1:{r['target_r']:g} | spot only, no option orders",
             f"Stop at least max({r['floor_pts']:g} pts, {r['floor_range']:g} x daily range {paper['daily_range']}) = "
             f"{paper['floor']} pts; skip above {r['max_stop']:g} pts; {r['max_trades']} trades a day; "
             f"stop once more than {r['day_loss_r']:g}R down; flat by {r['flat_by']}",
             plan_caption(paper)]
    for t in paper["trades"]:
        res = (f"{t['status']} {t['exit']:.2f} ({t['R']:+.2f}R)" if t["status"] in ("target", "stop", "time")
               else t["status"].replace("_", " "))
        lines.append(f"- {t['number']}. {t['confirmed_at'][11:16]} {t['side']} {'/'.join(t['families'])} "
                     f"entry {t['entry']:.2f} stop {t['stop']:.2f} ({t['risk']:.1f} pts) target {t['target']:.2f} -> {res}")
    for k in paper["skipped"]:
        lines.append(f"- skipped {k['confirmed_at'][11:16]} {k['side']} {'/'.join(k['families'])}: {k['reason'].replace('_', ' ')}")
    return lines


def report(data, day, *, include_patterns=False, plan_rules=None):
    screen = session_screen(data, day, include_patterns=include_patterns, plan_rules=plan_rules)
    rejected = screen["rejections"]
    lines = [f"NIFTY Quant Research review | {day} IST"]
    lines.extend(("", f"Quant Research | completed {screen.get('interval', 5)}-minute spot replay",
                  f"{screen['candidates']} sweep candidates · {len(screen['confirmations'])} confirmations"))
    lines.extend(f"- {variant}  {count} passed" for variant, count in screen["counts"].items())
    if screen.get("structure"):
        lines.extend(("", *structure_lines(screen["structure"])))
    if "daily_liquidity_pools" in screen:
        daily = Counter(p["side"] for p in screen["daily_liquidity_pools"])
        lines.extend(("", f"Untaken daily pools · {daily['resistance']} buy-side · {daily['support']} sell-side"))
        lines.extend(f"- {p['label']}  {p['price']:,.2f}  from {p['created_at'][:10]}"
                     for p in screen.get("reference_levels", ()) if p["type"] == "daily_swing")
    if rejected:
        lines.extend(("", "Confirmation rejections"))
        lines.extend(f"- {reason.replace('_', ' ')}  {count}" for reason, count in sorted(rejected.items()))
    if "patterns" in screen:
        patterns = screen["patterns"]
        lines.extend(("", f"Liquidity patterns | experimental | {patterns['version']}",
                      f"{patterns['episodes']} liquidity episodes"))
        for family, count in patterns["counts"].items():
            state = "watches" if family == "LP-BREAKOUT" and screen.get("interval") == 1 else "confirmations"
            lines.append(f"- {family}  {count} {state}")
        for signal in patterns["confirmations"]:
            lines.append(f"- {signal['confirmed_at'][11:16]} {signal['family']} {signal['side']} "
                         f"close {signal['price']:.2f}; pool {signal['pool']:.2f}; stop ref {signal['stop']:.2f}")
    if "paper" in screen:
        lines.extend(plan_lines(screen["paper"]))
    lines.extend(("", "Research evidence is spot-only. Counts contain no simulated option fills or P&L."))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day", type=date.fromisoformat, help="IST session date. Defaults to the latest closed session.")
    parser.add_argument("--spot", action="append", type=Path,
                        help="Five-minute Dhan spot history for warmup. Repeat to combine sources.")
    parser.add_argument("--fetch-spot", action="store_true", help="Fetch a missing completed session from Dhan into memory.")
    parser.add_argument("--interval", type=int, choices=(1, 5), default=1,
                        help="Spot candle interval. Use 5 for legacy research reviews.")
    parser.add_argument("--liquidity-patterns", dest="liquidity_patterns", action="store_true", default=True,
                        help="LS-SWEEP plus the LP families (the default; kept for old command lines).")
    parser.add_argument("--ls-only", dest="liquidity_patterns", action="store_false",
                        help="LS-SWEEP only, without the LP breakout/pullback/reversal families.")
    parser.add_argument("--sessions", type=Path, default=ROOT / "research/nse-sessions-2024-2026.json")
    args = parser.parse_args(argv)
    try:
        spot = args.spot or local_spot_paths(ROOT, Path(N.path("cache/history-5m.json")))
        data = read_dataset(spot, args.sessions)
        session = completed_session(data, N.now_ist(), args.day)
        if args.interval == 1:
            rows = N.read_json(minute_cache(session.day))
            if rows is None and args.fetch_spot:
                rows = N.index_bars(N.Dhan(), session.day, session.day, 1)
            if rows is None:
                raise ValueError(f"No cached one-minute session for {session.day}. Pass --fetch-spot.")
            data = with_session_bars(data, session, rows, step=MINUTE)
        elif not data.complete(session) and args.fetch_spot:
            rows = N.index_bars(N.Dhan(), session.day, session.day, 5)
            data = with_session_bars(data, session, rows)
        print(report(data, session.day, include_patterns=args.liquidity_patterns, plan_rules=PlanRules.from_config(N.config())))
    except (N.NiftyError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"Research review unavailable — {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
