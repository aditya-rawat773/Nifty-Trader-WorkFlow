#!/usr/bin/env python3
"""Recall check: does skills/trader-liquidity/sweep.py find the dated examples in the
"LIQUIDITY SWEEP" PDF (pages 4-24)? Run before SWEEP-PLAN.md was frozen; this is where the
thresholds were learned, so it says nothing about profit.

    python3 research/sweep_recall.py

A hit is a confirmed sweep on the same side whose confirming 5m bar starts within 20 minutes
before to 15 minutes after the PDF's entry candle (TradingView labels a candle by its start;
several examples are 3-minute charts).
"Early" is a confirmed sweep 20 to 45 minutes before it: the PDF often waits for another
candle of structure after the close back, which this rule does not.

    python3 research/sweep_recall.py [CONFIRM_BARS=8 DH_AGE=3 ...]   # try other constants
"""

import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "skills", "trader-liquidity"),
                os.path.join(HERE, "..", "skills", "trader-analysis"), os.path.join(HERE, "..", "lib")]
import niftyopt as N  # noqa: E402
import sweep as S  # noqa: E402

# (date, entry time on the chart, BSL = bearish sweep / short, SSL = bullish / long, chart minutes, page)
EXAMPLES = [
    ("2026-10-19", "09:20", "BSL", 5, 4), ("2026-10-16", "09:40", "SSL", 5, 4),
    ("2026-10-05", "09:55", "BSL", 5, 5), ("2026-09-30", "13:40", "BSL", 5, 5),
    ("2026-09-23", "09:20", "BSL", 5, 6), ("2026-09-22", "14:09", "SSL", 3, 6),
    ("2026-10-07", "09:40", "SSL", 5, 7), ("2026-09-16", "09:48", "SSL", 3, 7),
    ("2026-09-11", "13:48", "SSL", 3, 8), ("2026-09-01", "12:51", "BSL", 3, 8),
    ("2026-09-01", "10:15", "SSL", 5, 9), ("2026-08-20", "10:15", "BSL", 3, 9),
    ("2026-08-14", "09:30", "SSL", 5, 10), ("2026-08-10", "12:18", "BSL", 3, 10),
    ("2026-07-20", "12:50", "SSL", 5, 11), ("2026-07-17", "12:50", "BSL", 5, 11),
    ("2026-07-16", "11:10", "BSL", 5, 12), ("2026-07-06", "10:10", "BSL", 5, 12),
    ("2026-07-02", "11:40", "SSL", 5, 13), ("2026-06-30", "15:15", "SSL", 5, 13),
    ("2026-06-18", "10:36", "BSL", 3, 14), ("2026-06-12", "13:25", "SSL", 5, 14),
    ("2026-06-08", "13:15", "BSL", 5, 15), ("2026-05-21", "11:25", "SSL", 5, 15),
    ("2026-05-19", "11:00", "BSL", 5, 16), ("2026-05-15", "11:36", "SSL", 3, 16),
    ("2026-05-13", "13:15", "BSL", 3, 17), ("2026-05-11", "14:10", "BSL", 5, 17),
    ("2026-05-07", "12:50", "BSL", 5, 18), ("2026-05-05", "12:10", "SSL", 5, 18),
    ("2026-03-20", "11:30", "BSL", 5, 19), ("2026-02-25", "10:40", "BSL", 5, 19),
    ("2026-02-18", "10:15", "SSL", 5, 20), ("2026-02-17", "10:40", "BSL", 5, 20),
    ("2026-02-01", "11:10", "BSL", 5, 21), ("2026-01-27", "09:35", "SSL", 5, 21),
    ("2026-01-06", "10:15", "BSL", 5, 22), ("2025-09-24", "09:55", "SSL", 5, 22),
    ("2025-12-11", "09:45", "SSL", 5, 23), ("2025-12-10", "10:39", "BSL", 3, 23),
    ("2025-11-21", "10:55", "SSL", 5, 24), ("2025-11-19", "09:20", "SSL", 5, 24),
]
BEFORE, AFTER = datetime.timedelta(minutes=20), datetime.timedelta(minutes=15)


def history():
    rows = json.load(open(os.path.join(N.HOME, "cache", "history-5m.json")))["bars"]
    by = {}
    for t, o, h, l, c in rows:
        t = datetime.datetime.fromisoformat(t)
        if N.OPEN <= t.time() < N.CLOSE:
            by.setdefault(t.date(), []).append({"t": t, "o": o, "h": h, "l": l, "c": c})
    return {d: v for d, v in sorted(by.items()) if len(v) >= 60}


def main(argv):
    for a in argv:
        k, v = a.split("=")
        setattr(S, k, type(getattr(S, k))(v))
    days = history()
    hits, early, rows = 0, 0, []
    for ds, hhmm, side, tf, page in EXAMPLES:
        d = datetime.date.fromisoformat(ds)
        at = datetime.datetime.combine(d, N.parse_hhmm(hhmm))
        if d not in days:
            rows.append((ds, hhmm, side, tf, page, "not in the cache", "", ""))
            continue
        bars = days[d]
        ctx = S.context(days, d, bars)
        ev, _ = S.scan(ctx, bars)
        sw = [e for e in ev if e["kind"] == "sweep" and e["side"] == side]
        near = [e for e in sw if at - BEFORE <= e["t"] <= at + AFTER]
        if near:
            e = min(near, key=lambda e: abs(e["t"] - at))
            hits += 1
            st = e["setup"]
            res = ""
            if "none" not in st:
                oc = S.outcome(bars, e["i"], st)
                res = "%s %+.2fR" % (oc["why"], oc["R"])
            else:
                res = "no setup: " + st["none"]
            rows.append((ds, hhmm, side, tf, page, "HIT %s (%s, %s bars)" % (
                e["t"].strftime("%H:%M"), ", ".join(e["zone"]["labels"][:3]), e["bars"]),
                "entry %.2f stop %.2f" % (st["entry"], st["stop"]), res))
            continue
        why = "miss"
        before = [e for e in sw if at - datetime.timedelta(minutes=45) <= e["t"] < at - BEFORE]
        if before:
            early += 1
            why = "early"
        pi = [e for e in ev if e["side"] == side and abs(e["t"] - at) <= datetime.timedelta(minutes=45)]
        if pi:
            why += ": " + "; ".join("%s %s %s" % (e["kind"], e["t"].strftime("%H:%M"),
                                                   ",".join(e["zone"]["labels"][:2])) for e in pi[:3])
        else:
            why += ": no pool event within 45 min"
        rows.append((ds, hhmm, side, tf, page, why, "", ""))
    print("| date | PDF entry | side | chart | page | detector | plan | rule's result |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for r in rows:
        print("| %s | %s | %s | %dm | %d | %s | %s | %s |" % r)
    print("\n%d of %d found at the PDF's entry time, %d more 20-45 min before it" % (hits, len(EXAMPLES), early))


if __name__ == "__main__":
    main(sys.argv[1:])
