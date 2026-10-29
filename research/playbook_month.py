#!/usr/bin/env python3
"""Exploratory, NOT pre-registered: the playbook (PLAN.md variants 4-6) on a short span,
with the no-trade-day range rule and the per-level attempt limit switchable.

    python3 research/playbook_month.py --from 2026-10-01 --to 2026-10-27

Spot mode, the same mechanics as backtest.py (R on the index, ₹84 friction per lot).
Index bars: the trader-analysis history cache, topped up from Dhan for days it lacks.
A month is ~20 sessions: read it as a description of that month, not as evidence.
"""

import argparse
import datetime
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backtest as B  # noqa: E402

N = B.N
HIST = os.path.join(N.HOME, "cache", "history-5m.json")
SETTINGS = [("rules on (40-pt range, 2 attempts)", 40, 2), ("rules off (no range rule, no attempt limit)", 0, 0)]


def load(to):
    rows = json.load(open(HIST))["bars"]
    by = {}
    for t, o, h, l, c in rows:
        t = datetime.datetime.fromisoformat(t)
        if N.OPEN <= t.time() < N.CLOSE:
            by.setdefault(t.date(), []).append({"t": t, "o": o, "h": h, "l": l, "c": c})
    last = max(by)
    if last < to:
        dh = N.Dhan()
        for b in N.index_bars(dh, last + datetime.timedelta(days=1), to, 5):
            if N.OPEN <= b["t"].time() < N.CLOSE:
                by.setdefault(b["t"].date(), []).append({k: b[k] for k in "tohlc"})
    return {d: sorted(v, key=lambda b: b["t"]) for d, v in by.items() if len(v) >= 60}


def day_trades(variant, d, bars, x, min_range, max_attempts, trader=None):
    """backtest.day_trades with the two rules as parameters (40 / 2 reproduces it exactly)."""
    trader = trader or (lambda s: B.spot_trade(bars, s, variant, x))
    hi, lo = N.day_levels(x["prev_bars"], "body")
    if hi - lo < min_range:
        return []
    setups = {4: ("A",), 5: ("B",), 6: ("A", "B")}[variant]
    last = N.parse_hhmm(B.window(variant, x)[1])
    attempts, i, out = {}, 0, []
    while len(out) < 2:
        sig, i = N.level_signal(bars, i, hi, lo, x["avg_range"], attempts, setups, last, max_attempts=max_attempts)
        if not sig:
            break
        t = trader(sig)
        if not t:
            break
        t["narrow"], t["attempt"] = hi - lo < 40, sig["attempt"]
        out.append(t)
        if t["r"] <= 0:
            break
        i = t["j"] + 1
    return out


def summary(tr, key="r_net"):
    if not tr:
        return "0 trades"
    rs = [t[key] for t in tr]
    wins = sum(1 for t in tr if t["r"] > 0)
    streak = worst = 0
    for t in tr:
        streak = streak + 1 if t["r"] <= 0 else 0
        worst = max(worst, streak)
    return "%d trades, %d wins (%.0f%%), target hit %d, avg %+.2fR, total %+.2fR, worst losing streak %d" % (
        len(tr), wins, 100 * wins / len(tr), sum(1 for t in tr if t["reason"] == "target"),
        statistics.mean(rs), sum(rs), worst)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--from", dest="frm", type=datetime.date.fromisoformat, required=True)
    p.add_argument("--to", type=datetime.date.fromisoformat, required=True)
    a = p.parse_args(argv)
    days = load(a.to)
    ctx = B.context(days)
    span = [d for d in sorted(days) if a.frm <= d <= a.to]
    for d in span:
        ctx[d]["prev_bars"] = days[ctx[d]["prev"]]
        ctx[d]["prev_close"] = days[ctx[d]["prev"]][-1]["c"]
    L = ["# Playbook, %s to %s (exploratory, spot mode)" % (a.frm, a.to), "",
         "%d sessions. R after ₹84 friction per lot. Same rules as research/PLAN.md variants 4-6, "
         "with only the range rule and the attempt limit changed." % len(span), ""]
    narrow = [(d, N.day_levels(ctx[d]["prev_bars"], "body")) for d in span]
    narrow = ["%s (%.1f pts)" % (d, hi - lo) for d, (hi, lo) in narrow if hi - lo < 40]
    L += ["Days the range rule calls no-trade (PDH - PDL < 40): %s" % (", ".join(narrow) or "none"), ""]
    for v in (4, 5, 6):
        L += ["## %d %s" % (v, B.NAMES[v]), ""]
        base = None
        for label, mr, ma in SETTINGS:
            tr = [t for d in span for t in day_trades(v, d, days[d], ctx[d], mr, ma)]
            if base is None:
                base = {(t["day"], t["time"]) for t in tr}
                ref = [t for d in span for t in B.day_trades(v, d, days[d], ctx[d])]
                assert [(t["day"], t["time"], t["r"]) for t in ref] == [(t["day"], t["time"], t["r"]) for t in tr], \
                    "rules-on run does not reproduce backtest.py"
            L += ["**%s**: %s" % (label, summary(tr)), "",
                  "| day | setup | side | signal | entry | stop | target | exit | at | R after costs | why it is new |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
            for t in tr:
                new = "" if (t["day"], t["time"]) in base else (
                    "narrow day" if t["narrow"] else "attempt %d" % t["attempt"] if t["attempt"] > 2 else "follows a new trade")
                L.append("| %s | %s | %s | %s | %.2f | %.2f | %.2f | %s | %s | %+.2f | %s |" % (
                    t["day"], t["setup"], t["side"], t["time"].strftime("%H:%M"), t["entry"], t["stop"], t["target"],
                    t["reason"], t["out"].strftime("%H:%M"), t["r_net"], new))
            L.append("")
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "playbook-%s-%s.md" % (a.frm, a.to))
    open(out, "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    print("wrote", out, file=sys.stderr)


if __name__ == "__main__":
    main()
