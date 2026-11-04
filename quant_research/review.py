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
from .models import Bar
from .replay import build_replay
from .strategy import VARIANTS, SweepRules, filter_signal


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
    sweep = SweepRules()
    frame, = build_replay(data, day, sweep, ZoneRules(), start=day)
    counts = {variant: 0 for variant in VARIANTS}
    confirmations = []
    for signal in frame.signals:
        passed = [variant for variant in VARIANTS if filter_signal(signal, variant, sweep) is None]
        for variant in passed:
            counts[variant] += 1
        confirmations.append({"candle": signal.confirmation.start.isoformat(), "known": signal.at.strftime("%H:%M"),
                              "side": signal.candidate.side, "price": signal.confirmation.c, "variants": passed})
    return {"candidates": frame.candidates, "counts": counts, "confirmations": confirmations,
            "rejections": dict(Counter(row.reason for row in frame.rejected))}


def completed_screen(day, now, bars):
    """Use the sweep job's already-fetched closed spot bars plus archived context."""
    spot = local_spot_paths(ROOT, Path(N.path("cache/history-5m.json")))
    data = read_dataset(spot, ROOT / "research/nse-sessions-2024-2026.json")
    session = completed_session(data, now, day)
    return session_screen(with_session_bars(data, session, bars), day)


def screen_caption(screen):
    counts = " · ".join(f"{variant} {count}" for variant, count in screen["counts"].items())
    return (f"Quant Research (spot only) · {screen['candidates']} candidates · "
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
