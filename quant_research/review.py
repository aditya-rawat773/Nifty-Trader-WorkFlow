"""Read-only research appendix for a completed sweep day."""
import argparse
from collections import Counter
from dataclasses import replace
from datetime import date
from itertools import takewhile
from pathlib import Path
import sys

from .data import OPTION_EVIDENCE_BLOCKERS, local_spot_paths, read_dataset
from .legacy import N, ROOT
from .levels import ZoneRules
from .models import Bar, STEP
from .replay import SpotReplay, build_replay
from .strategy import VARIANTS, SweepRules, filter_signal


SCREEN_SWEEP_RULES = SweepRules(confirmation_bars=6)


def paper_trades(summary):
    """Read just the paper-trades section of the existing operational recap."""
    try:
        text = summary.read_text()
    except FileNotFoundError:
        return ()
    _, heading, body = text.partition("\n## Paper trades today\n")
    if not heading:
        return ()
    section = takewhile(lambda line: not line.startswith("## "), body.strip().splitlines())
    return tuple(line for line in section if line.startswith("- "))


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


def with_session_bars(data, session, rows):
    fresh = {}
    for row in rows:
        bar = Bar(row["t"], row["o"], row["h"], row["l"], row["c"])
        if not session.opens <= bar.start < session.closes:
            continue
        if bar.start in fresh:
            raise ValueError(f"Duplicate spot bar at {bar.start:%H:%M} IST.")
        fresh[bar.start] = bar
    for bar in data.session_bars(session):
        if bar.start in fresh and bar != fresh[bar.start]:
            raise ValueError(f"Fresh spot conflicts with the cache at {bar.start:%H:%M} IST.")
    if tuple(sorted(fresh)) != session.starts():
        raise ValueError(f"No complete five-minute session for {session.day}.")
    spot = {**data.spot, session.day: tuple(fresh[at] for at in session.starts())}
    return replace(data, spot=spot)


def session_screen(data, day):
    coverage = data.report(day, day, "quotes")
    blocks = set(coverage["blockers"]) - OPTION_EVIDENCE_BLOCKERS
    if blocks:
        raise ValueError("Cached spot evidence is incomplete for the review — " + ", ".join(sorted(blocks)))
    sweep = SCREEN_SWEEP_RULES
    frame, = build_replay(data, day, sweep, ZoneRules(), start=day, history_days=(day,))
    return summarize_frame(frame, sweep, frame.candidates)


def candidate_levels(candidate):
    bullish = candidate.side == "CE"
    return {"side": candidate.side, "sweep_known_at": candidate.sweep.end.isoformat(), "pool": candidate.pool.price,
            "trigger": candidate.sweep.h if bullish else candidate.sweep.l,
            "invalidation": candidate.sweep.l if bullish else candidate.sweep.h}


def watch_groups(candidates, rejected, closes):
    """Number watches in market order, including watches reconstructed after a restart."""
    groups = {}
    for candidate in sorted(candidates, key=lambda c: (c.sweep.start, c.pool.pool_type == "swing", c.signal_id)):
        decision = rejected.get(candidate.signal_id)
        if candidate.sweep.end >= closes or (decision and decision.at == candidate.sweep.end):
            continue  # This candidate never appeared as a watch on a closed bar.
        groups.setdefault((candidate.side, candidate.sweep.start), []).append(candidate)
    return groups


def summarize_frame(frame, sweep, candidates):
    counts = {variant: 0 for variant in VARIANTS}
    rejected = {decision.signal_id: decision for decision in frame.rejected}
    groups = watch_groups(candidates, rejected, frame.session.closes)
    numbers = {key: number for number, key in enumerate(groups, 1)}
    confirmed_keys = set()
    confirmations = []
    for signal in frame.signals:
        key = (signal.candidate.side, signal.candidate.sweep.start)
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
        decisions = [rejected.get(item.signal_id) for item in group]
        if all(decisions):
            decision = max(decisions, key=lambda item: item.at)
            closed.append({**watch, "closed_at": decision.at.isoformat(), "reason": decision.reason})
        else:
            deadline = min(frame.session.closes, candidate.sweep.end + sweep.confirmation_bars * STEP)
            pending.append({**watch, "deadline": deadline.isoformat()})
    return {"candidates": len(candidates), "counts": counts, "pending": pending, "confirmations": confirmations,
            "closed_watches": closed,
            "rejections": dict(Counter(row.reason for row in frame.rejected))}


def local_dataset():
    spot = local_spot_paths(ROOT, Path(N.path("cache/history-5m.json")))
    return read_dataset(spot, ROOT / "research/nse-sessions-2024-2026.json")


class IntradayScreen:
    """Warm historical context once and append validated closed bars as they arrive."""

    def __init__(self, data, day):
        session = next((s for s in data.sessions if s.day == day), None)
        if session is None:
            raise ValueError(f"No verified NSE session for {day}.")
        prior = [s for s in data.sessions if s.day < day]
        if not prior or not data.complete(prior[-1]):
            raise ValueError("The prior NSE session's spot bars are incomplete.")
        blockers = set(data.report(day, day, "quotes")["blockers"]) - OPTION_EVIDENCE_BLOCKERS
        blockers.discard("calendar_or_spot_coverage_incomplete")  # Today's spot comes from the live feed.
        if blockers:
            raise ValueError("Research data quality check failed — " + ", ".join(sorted(blockers)))
        self.sweep = SCREEN_SWEEP_RULES
        replay = SpotReplay(data, self.sweep, ZoneRules())
        for past in prior:
            replay.advance(data, past)
        self.current = replay.begin(session)
        self.closed = False

    def update(self, now, rows):
        session = self.current.session
        if self.closed or now.date() != session.day:
            raise ValueError("The research screen is outside its session.")
        starts = session.starts()
        bars = [Bar(r["t"], r["o"], r["h"], r["l"], r["c"]) for r in rows
                if session.opens <= r["t"] < session.closes and r["t"] + STEP <= now]
        if tuple(b.start for b in bars) != starts[:len(bars)]:
            raise ValueError("Closed spot bars have a gap, duplicate or ordering error.")
        seen = self.current.bars
        if bars[:len(seen)] != seen:
            raise ValueError("Previously observed spot bars were revised or removed.")
        for bar in bars[len(seen):]:
            self.current.observe(bar)
        self.closed = len(bars) == len(starts)
        frame = self.current.finish() if self.closed else self.current.frame()
        screen = summarize_frame(frame, self.sweep, self.current.sweeps.candidates)
        screen["through"] = bars[-1].end if bars else session.opens
        screen["complete"] = self.closed
        return screen


def completed_screen(day, now, bars):
    """Use the sweep job's already-fetched closed spot bars plus archived context."""
    data = local_dataset()
    session = completed_session(data, now, day)
    return session_screen(with_session_bars(data, session, bars), day)


def screen_caption(screen):
    counts = " · ".join(f"{variant} {count}" for variant, count in screen["counts"].items())
    through = screen.get("through")
    as_of = f" through {through:%H:%M}" if through and not screen["complete"] else ""
    return (f"Quant Research (spot only){as_of} · {screen['candidates']} candidates · "
            f"{len(screen['confirmations'])} confirmations\n{counts}")


def report(data, day, trades):
    screen = session_screen(data, day)
    rejected = screen["rejections"]
    lines = [f"NIFTY sweep-day review | {day} IST", "", "Paper trades from the existing sweep-day recap"]
    lines.extend(trades or ("Paper recap or trade section unavailable.",))
    lines.extend(("", "Quant Research | completed spot replay",
                  f"{screen['candidates']} sweep candidates · {len(screen['confirmations'])} confirmations"))
    lines.extend(f"- {variant}  {count} passed" for variant, count in screen["counts"].items())
    if rejected:
        lines.extend(("", "Confirmation rejections"))
        lines.extend(f"- {reason.replace('_', ' ')}  {count}" for reason, count in sorted(rejected.items()))
    lines.extend(("", "Research evidence is spot-only. Counts contain no simulated option fills or P&L."))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day", type=date.fromisoformat, help="IST session date. Defaults to the latest closed session.")
    parser.add_argument("--spot", action="append", type=Path, help="Dhan spot archive or cache. Repeat to combine sources.")
    parser.add_argument("--fetch-spot", action="store_true", help="Fetch a missing completed session from Dhan into memory.")
    parser.add_argument("--sessions", type=Path, default=ROOT / "research/nse-sessions-2024-2026.json")
    args = parser.parse_args(argv)
    try:
        spot = args.spot or local_spot_paths(ROOT, Path(N.path("cache/history-5m.json")))
        data = read_dataset(spot, args.sessions)
        session = completed_session(data, N.now_ist(), args.day)
        if not data.complete(session) and args.fetch_spot:
            rows = N.index_bars(N.Dhan(), session.day, session.day, 5)
            data = with_session_bars(data, session, rows)
        summary = Path(N.path(f"sweepday/{session.day}.md"))
        print(report(data, session.day, paper_trades(summary)))
    except (N.NiftyError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"Research review unavailable — {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
