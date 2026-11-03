"""Prefix-by-prefix entry/stop diagnostic. Run with a scratch NIFTY_TRADER_HOME."""
import datetime
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "skills/trader-liquidity"), str(ROOT / "skills/trader-analysis"), str(ROOT / "lib")]
import niftyopt as N
import liquidity as L
import trail as T


def run(end, start=None, variants=None):
    dh = N.Dhan()
    history = N.history_5m(dh)
    if end not in history:
        history[end] = [b for b in N.index_bars(dh, end, end, 5) if N.OPEN <= b["t"].time() < N.CLOSE]
    days = sorted(d for d in history if start <= d <= end) if start else sorted(d for d in history if d <= end)[-7:]
    for day in days:
        expected = [datetime.datetime.combine(day, N.OPEN) + datetime.timedelta(minutes=5*i) for i in range(75)]
        if [b["t"] for b in history[day]] != expected:
            raise ValueError("incomplete or duplicate session: %s" % day)
    variants = variants or [("reclaim", "reclaim", "daily"), ("retest", "retest", "daily"),
                            ("retest_intraday_stop", "retest", "intraday")]
    results = {}
    for variant in variants:
        name, entry, stop = variant[:3]
        trades = []
        cfg = dict(N.config(), sweep_level_model="structure", sweep_entry_model=entry,
                   sweep_retest_stop=stop, sweep_pyramid="off", sweep_overlap="off")
        if len(variant) > 3:
            cfg.update(variant[3])
        for day in days:
            bars = history[day]
            prior = {d: b for d, b in history.items() if d < day}
            busy_until, count = -1, 0
            seen = set()
            for i, bar in enumerate(bars):
                now = bar["t"] + L.STEP
                clock = now.strftime("%H:%M")
                if i <= busy_until or count >= 3 or not cfg["no_entries_before"] <= clock < cfg["no_entries_after"]:
                    continue
                data = dict(day=day, today=bars[:i+1], prior=prior, now=now, live=False, dh=None, offline="Dhan cache")
                read, _ = L.read(data, cfg)
                signal = read["now"]
                if signal is None or signal["bar"] != N.stamp(bar["t"]):
                    continue
                key = (signal["bar"], signal["side"])
                if key in seen:
                    continue
                seen.add(key)
                setup = signal["setup"]
                outcome = T.outcome(bars, i, setup, style="atr", atr_mult=1.5)
                busy_until = outcome["i"]
                count += 1
                direction = 1 if setup["dir"] == "long" else -1
                trades.append(dict(day=str(day), time=clock, side=setup["option"], entry=setup["entry"],
                                   stop=setup["stop"], risk=setup["risk"], exit=round(outcome["exit"], 2),
                                   exit_time=(bars[outcome["i"]]["t"] + L.STEP).strftime("%H:%M"),
                                   reason=outcome["why"], R=round(outcome["R"], 4),
                                   points=round(direction*(outcome["exit"]-setup["entry"]), 2)))
            print(name, day, "done", file=sys.stderr, flush=True)
        results[name] = trades
    return dict(days=[str(d) for d in days], variants=results)


if __name__ == "__main__":
    output = run(datetime.date(2026, 11, 3))
    Path(sys.argv[1]).write_text(json.dumps(output, indent=2))
    lines = ["# Entry and stop review, 26 October–3 November 2026", "",
             "Seven complete Dhan sessions, checked candle by candle. Gross NIFTY spot results before costs. "
             "One position at a time, maximum three trades a day, 09:30–15:00 entry window, no pyramiding. "
             "Breakeven at +1R, then 1.5 ATR trailing stop, flat at 15:15. Option premiums and rupee risk limits are excluded.", "",
             "| Entry / stop model | Trades | Gross R | Spot points | Full-stop exits |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for name, trades in output["variants"].items():
        print(name, "trades", len(trades), "R", round(sum(t["R"] for t in trades), 3),
              "points", round(sum(t["points"] for t in trades), 2),
              "full stops", sum(t["reason"] == "stop" for t in trades))
        lines.append("| %s | %d | %+.3f | %+.2f | %d |" % (name, len(trades), sum(t["R"] for t in trades),
                     sum(t["points"] for t in trades), sum(t["reason"] == "stop" for t in trades)))
    lines += ["", "Retain the retest entry with the daily-ATR stop buffer as the default. The experimental intraday buffer "
              "made stops smaller and changed which trades passed the 40-point cap. It also triggered breakeven earlier on the "
              "30 October winner. The current retest result is dominated by that one +4.031R trade. "
              "This is a small development sample that includes previously reviewed sessions; independent validation is still needed.", "",
              "## Current retest entries", "", "| Day | Entry time | Side | Entry | Initial SL | Risk points | Exit time | Result | R |",
              "| --- | --- | --- | ---: | ---: | ---: | --- | --- | ---: |"]
    for t in output["variants"]["retest"]:
        lines.append("| {day} | {time} | {side} | {entry:.2f} | {stop:.2f} | {risk:.2f} | {exit_time} | {reason} | {R:+.3f} |".format(**t))
    lines += ["", "All trade records for all three variants are in the accompanying JSON. "
              "The experimental stop is selectable with sweep_retest_stop=intraday. The default remains daily."]
    Path(sys.argv[1]).with_suffix(".md").write_text("\n".join(lines) + "\n")
