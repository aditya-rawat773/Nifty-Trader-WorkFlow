"""Evaluate the registered prospective Quant spot confirmation study."""

import argparse
from collections import Counter
from datetime import date, datetime, time
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean
import sys

from quant_research.data import OPTION_EVIDENCE_BLOCKERS, local_spot_paths, read_dataset
from quant_research.experiments.runner import source_version
from quant_research.legacy import N, ROOT, SKILLS
from quant_research.levels import ZoneRules
from quant_research.replay import build_replay
from quant_research.review import SCREEN_SWEEP_RULES, summarize_frame
from quant_research.statistics import cluster_draws, quantile

sys.path.insert(0, str(SKILLS / "trader-analysis"))
sys.path.insert(0, str(SKILLS / "trader-liquidity"))
from sweep import outcome  # noqa: E402

FIRST_DAY = date(2026, 11, 5)
SESSION_COUNT = 40
SEED = 20261104
MIN_TARGET_HIT_RATE = 0.40


def directional_close(bar, side):
    if bar.h == bar.l:
        return False
    fraction = (bar.c - bar.l) / (bar.h - bar.l)
    return fraction >= 0.75 if side == "CE" else fraction <= 0.25


def sample_sessions(data, now):
    sessions = [s for s in data.sessions if s.day >= FIRST_DAY and s.opens.time() == time(9, 15)
                and s.closes.time() == time(15, 30)][:SESSION_COUNT]
    if len(sessions) < SESSION_COUNT:
        raise ValueError(f"Need {SESSION_COUNT} verified regular sessions from {FIRST_DAY}. The calendar has {len(sessions)}.")
    if now < sessions[-1].closes:
        raise ValueError(f"Scoring opens after the prospective sample closes on {sessions[-1].day}.")
    coverage = data.report(FIRST_DAY, sessions[-1].day, "quotes")
    blockers = set(coverage["blockers"]) - OPTION_EVIDENCE_BLOCKERS - {"calendar_or_spot_coverage_incomplete"}
    if blockers:
        raise ValueError("Spot evidence failed validation — " + ", ".join(sorted(blockers)))
    missing = [str(s.day) for s in sessions if not data.complete(s)]
    if missing:
        raise ValueError("Missing or incomplete Dhan sessions — " + ", ".join(missing))
    required = {s.day for s in sessions}
    for prior, current in zip(data.sessions, data.sessions[1:]):
        if current.day in required and not data.complete(prior):
            raise ValueError(f"Missing prior-session context for {current.day}.")
    return sessions


def score_session(frame, confirmations, *, filtered):
    bars = frame.bars
    spot = [b.as_ta() for b in bars]
    indexes = {b.start.isoformat(): i for i, b in enumerate(bars)}
    flat = frame.session.flat
    exits = []
    open_until = frame.session.opens
    for signal in sorted(confirmations, key=lambda s: (s["confirmed_at"], s["trade_number"])):
        at = datetime.fromisoformat(signal["confirmed_at"])
        idx = indexes[signal["candle"]]
        side = signal["side"]
        if at < open_until or at >= flat or (filtered and not directional_close(bars[idx], side)):
            continue
        entry, stop = bars[idx + 1].o, signal["stop"]
        direction = 1 if side == "CE" else -1
        risk = direction * (entry - stop)
        if risk <= 0:
            continue
        setup = {"dir": "long" if side == "CE" else "short", "entry": entry, "stop": stop, "risk": risk,
                 "target_r": SCREEN_SWEEP_RULES.target_r}
        result = outcome(spot, idx, setup, flat_by=flat.time())
        open_until = bars[result["i"]].end
        exits.append((result["why"], result["R"], result["R"] - (0.0004 * entry / risk)))
    return exits


def paired_difference(control, filtered, index):
    deltas = [sum(t[index] for t in right) - sum(t[index] for t in left) for left, right in zip(control, filtered)]
    draws = [mean(deltas[i] for i in sample) for sample in cluster_draws(len(deltas), SEED, samples=5000, block=5)]
    return {"mean_spot_r_difference_per_session": mean(deltas),
            "paired_95_percent_interval": [quantile(draws, 0.025), quantile(draws, 0.975)]}


def target_hit_rate(rows):
    daily = [(sum(trade[0] == "target" for trade in day), len(day)) for day in rows]
    hits, entries = map(sum, zip(*daily)) if daily else (0, 0)
    if not entries:
        return {"target_hit_rate": None, "target_hit_rate_ci_95": None,
                "meets_target_rate": False, "supports_minimum_rate": False}
    samples = []
    for sample in cluster_draws(len(daily), SEED, samples=5000, block=5):
        total = sum(daily[i][1] for i in sample)
        if total:
            samples.append(sum(daily[i][0] for i in sample) / total)
    rate = hits / entries
    low, high = quantile(samples, 0.025), quantile(samples, 0.975)
    return {"target_hit_rate": rate, "target_hit_rate_ci_95": [low, high],
            "meets_target_rate": rate >= MIN_TARGET_HIT_RATE,
            "supports_minimum_rate": low is not None and low >= MIN_TARGET_HIT_RATE}


def study(data, now):
    sessions = sample_sessions(data, now)
    days = {s.day for s in sessions}
    rules = SCREEN_SWEEP_RULES
    control, filtered = [], []
    for frame in build_replay(data, sessions[-1].day, rules, ZoneRules(), history_days=days, start=FIRST_DAY):
        if frame.session.day not in days:
            continue
        screen = summarize_frame(frame, rules, frame.candidates, frame.session.closes)
        control.append(score_session(frame, screen["confirmations"], filtered=False))
        filtered.append(score_session(frame, screen["confirmations"], filtered=True))
    if len(control) != SESSION_COUNT or len(filtered) != SESSION_COUNT:
        raise ValueError("Replay did not produce the complete registered sample.")
    base_n, filtered_n = sum(map(len, control)), sum(map(len, filtered))
    primary, stressed = paired_difference(control, filtered, 1), paired_difference(control, filtered, 2)
    arms = {name: {"entries": sum(map(len, rows)), "active_sessions": sum(bool(day) for day in rows),
                   "outcomes": Counter(t[0] for day in rows for t in day), **target_hit_rate(rows)}
            for name, rows in (("control", control), ("directional_close", filtered))}
    advance = (base_n >= 60 and filtered_n >= 40 and primary["paired_95_percent_interval"][0] > 0
               and stressed["mean_spot_r_difference_per_session"] > 0 and arms["directional_close"]["meets_target_rate"])
    return {"sessions": [s.day.isoformat() for s in sessions], "data_checksums": data.checksums, **source_version(),
            "runner_checksum": sha256(Path(__file__).read_bytes()).hexdigest(),
            "spot_exit_checksum": sha256((SKILLS / "trader-liquidity/sweep.py").read_bytes()).hexdigest(), **arms,
            "minimum_target_hit_rate": MIN_TARGET_HIT_RATE, "primary": primary, "stress": stressed,
            "decision": "advance_to_quote_study" if advance else "unvalidated"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spot", action="append", type=Path)
    parser.add_argument("--sessions", type=Path, default=ROOT / "research/nse-sessions-2024-2026.json")
    args = parser.parse_args(argv)
    spot = args.spot or local_spot_paths(ROOT, Path(N.path("cache/history-5m.json")))
    try:
        data = read_dataset(spot, args.sessions)
        result = study(data, N.now_ist())
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
