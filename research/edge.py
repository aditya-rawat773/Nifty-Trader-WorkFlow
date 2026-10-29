#!/usr/bin/env python3
"""The pre-registered search in EDGE-PLAN.md.

    python3 research/edge.py h2-spot                    # intraday momentum (H2, H2b) on NIFTY 5-min bars
    python3 research/edge.py h1 [--prefetch] [--from D] [--to D]   # volatility timing on real premiums

Bars are stamped at their start, so "the 14:55 bar's close" is the 15:00 price.
Without a live Dhan token, h1 reads only the option windows already cached.
"""

import argparse
import datetime
import math
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backtest as B  # noqa: E402

HALVES = [("A", datetime.date(2024, 3, 1), datetime.date(2025, 6, 30)),
          ("B", datetime.date(2025, 7, 1), datetime.date(2026, 10, 22))]
REGIMES = [("to 19 Nov 2024", datetime.date(2024, 3, 1), datetime.date(2024, 11, 19)),
           ("20 Nov 2024 - 31 Aug 2025", datetime.date(2024, 11, 20), datetime.date(2025, 8, 31)),
           ("from 1 Sep 2025 (Tue expiry)", datetime.date(2025, 9, 1), datetime.date(2026, 10, 22))]
T_R1, T_IN, T_OUT = datetime.time(9, 40), datetime.time(14, 55), datetime.time(15, 25)
MEDIAN_N = 60
H1_IN, H1_OUT = datetime.time(9, 25), datetime.time(15, 10)
LEG_FRICTION = 84.0      # EDGE-PLAN: ₹84 per leg round trip, on top of the 0.3% slippage each side
RV_N, TERCILE_MIN = 10, 60
MAX_OFF = 10             # Dhan serves ATM-10 .. ATM+10 (timemachine.MAX_OFF)


def bar_at(bars, t):
    for b in bars:
        if b["t"].time() == t:
            return b
    return None


def close_at(bars, t):
    b = bar_at(bars, t)
    return b["c"] if b else None


def h2_days(days):
    """One row per session with r1 and the signed 15:00 -> 15:30 move; skipped days counted by reason."""
    ds = sorted(days)
    exp = B.expiry_days(ds)
    rows, skipped, past = [], {}, []
    for n, d in enumerate(ds[1:], 1):
        bars = days[d]
        pc = days[ds[n - 1]][-1]["c"]
        p1, pin, pout = close_at(bars, T_R1), close_at(bars, T_IN), close_at(bars, T_OUT)
        if None in (p1, pin, pout):
            skipped["missing bar"] = skipped.get("missing bar", 0) + 1
            continue
        r1 = (p1 - pc) / pc
        big = abs(r1) > statistics.median(past[-MEDIAN_N:]) if len(past) >= MEDIAN_N else None
        past.append(abs(r1))
        if r1 == 0:
            skipped["r1 = 0"] = skipped.get("r1 = 0", 0) + 1
            continue
        side = 1 if r1 > 0 else -1
        rows.append({"d": d, "r1": r1, "side": side, "pts": side * (pout - pin), "big": big,
                     "expiry": d in exp, "raw": pout - pin})
    return rows, skipped


def summary(rows):
    n = len(rows)
    if n < 2:
        return {"n": n}
    pts = [r["pts"] for r in rows]
    m, sd = statistics.mean(pts), statistics.stdev(pts)
    lo, hi = B.wilson(sum(1 for p in pts if p > 0), n)
    return {"n": n, "mean": m, "t": m / (sd / math.sqrt(n)), "hit": sum(1 for p in pts if p > 0) / n,
            "ci": (lo, hi), "sd": sd, "mean_abs": statistics.mean(abs(r["raw"]) for r in rows)}


def row(name, st):
    if st["n"] < 2:
        return "| %s | %d | | | | | |" % (name, st["n"])
    return "| %s | %d | %+.2f | %.1f | %+.2f | %.0f (%.0f-%.0f) | %.1f |" % (
        name, st["n"], st["mean"], st["sd"], st["t"], 100 * st["hit"], 100 * st["ci"][0], 100 * st["ci"][1],
        st["mean_abs"])


def in_span(rows, a, b):
    return [r for r in rows if a <= r["d"] <= b]


def run_h2_spot(a):
    days = B.load_days()
    rows, skipped = h2_days(days)
    head = ["| slice | trades | mean pts | sd | t | 15:00 move with r1 % (95% CI) | mean abs move |",
            "| --- | --- | --- | --- | --- | --- | --- |"]
    L = ["# H2 intraday momentum, spot (EDGE-PLAN.md)", "",
         "Run %s. NIFTY 5-min bars %s to %s. Entry 15:00 (14:55 bar close), exit 15:30 (15:25 bar close), "
         "side = sign of the previous close -> 09:45 return. Skipped: %s." % (
             datetime.date.today(), min(days), max(days),
             ", ".join("%d %s" % (v, k) for k, v in skipped.items()) or "none"), ""]
    verdicts = {}
    for name, sub in (("H2", rows), ("H2b", [r for r in rows if r["big"]])):
        L += ["## %s%s" % (name, "" if name == "H2" else " (|r1| above the prior 60-session median)"), ""] + head
        halves = {}
        for h, d0, d1 in HALVES:
            halves[h] = summary(in_span(sub, d0, d1))
            L.append(row("half " + h, halves[h]))
        L.append(row("both", summary(sub)))
        L += ["", "Breakdowns (reported, not used to judge):", ""] + head
        for label, d0, d1 in REGIMES:
            L.append(row(label, summary(in_span(sub, d0, d1))))
        L.append(row("expiry days", summary([r for r in sub if r["expiry"]])))
        L.append(row("other days", summary([r for r in sub if not r["expiry"]])))
        ok = all(halves[h]["n"] >= 2 and halves[h]["mean"] > 0 and halves[h]["t"] >= 2 for h, _, _ in HALVES)
        verdicts[name] = "PASSES the spot bar" if ok else "fails the spot bar"
        L += ["", "**%s %s** (needs mean > 0 with t >= 2 in half A and in half B)." % (name, verdicts[name]), ""]
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "edge-h2-spot.md")
    open(out, "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    print("wrote", out, file=sys.stderr)


# ------------------------------------------------------------------ H1

class Offline:
    """Stands in for N.Dhan() without a token: cached windows read, anything else fails."""
    fixtures = False

    def post(self, *a, **k):
        raise B.N.DhanError("not cached, and no live Dhan token")


def realised_vol(days, ds, n):
    """Annualised % vol of the RV_N sessions before ds[n]: 5-min close-to-close, overnight gaps excluded."""
    if n < RV_N:
        return None
    ss = 0.0
    for d in ds[n - RV_N:n]:
        c = [b["c"] for b in days[d]]
        ss += sum(math.log(c[i] / c[i - 1]) ** 2 for i in range(1, len(c)))
    return 100 * math.sqrt(ss / RV_N * 252)


def h1_tasks(days, span, exp):
    """Option windows H1 reads: the rolling ATM, and the offsets the 09:30 strike can sit at by 15:15."""
    N, today = B.N, B.N.now_ist().date()
    tasks = set()
    for d in span:
        b_in, b_out = bar_at(days[d], H1_IN), bar_at(days[d], H1_OUT)
        if not (b_in and b_out):
            continue
        code, k = 2 if d in exp else 1, N.atm(b_in["c"])
        offs = {int(round((k - N.atm(px)) / N.STRIKE_STEP)) for px in (b_out["o"], b_out["h"], b_out["l"], b_out["c"])}
        w = next(N.rolling_windows(d, d, today))
        for side in ("CE", "PE"):
            for o in {0} | set(range(min(offs) - 1, max(offs) + 2)):
                if abs(o) <= MAX_OFF:
                    tasks.add((side, o, code, w))
    return tasks


def h1_rows(days, span, exp, ser):
    ds, want, exps = sorted(days), set(span), sorted(exp)
    rows, skipped = [], {}

    def skip(why):
        skipped[why] = skipped.get(why, 0) + 1

    for n, d in enumerate(ds):
        if d not in want:
            continue
        b_in, b_out = bar_at(days[d], H1_IN), bar_at(days[d], H1_OUT)
        rv = realised_vol(days, ds, n)
        if not (b_in and b_out and rv):
            skip("index bars or RV history missing")
            continue
        code, k = 2 if d in exp else 1, B.N.atm(b_in["c"])
        t_in, t_out = datetime.datetime.combine(d, H1_IN), datetime.datetime.combine(d, H1_OUT)
        try:
            legs = [(ser.bar(s, k, t_in, code), ser.bar(s, k, t_out, code)) for s in ("CE", "PE")]
            atm_out = ser.get("CE", 0, code, d).get(t_out)
        except B.N.DhanError:
            skip("option window not available")
            continue
        far = bool(atm_out) and abs(round((k - atm_out["k"]) / B.N.STRIKE_STEP)) > MAX_OFF
        if far and all(leg[0] for leg in legs):     # Amendment 1: beyond ATM±10 at 15:15
            spot = b_out["c"]
            legs = [(e, x or {"c": max(spot - k if s == "CE" else k - spot, 0.0) or 0.05})
                    for s, (e, x) in zip(("CE", "PE"), legs)]
        if any(o is None for leg in legs for o in leg):
            skip("option bar missing")
            continue
        if any(not leg[0]["iv"] or leg[0]["iv"] <= 0 for leg in legs):
            skip("no IV at 09:30")
            continue
        pnl = [(x["c"] * (1 - B.SLIP) - e["c"] * (1 + B.SLIP)) * B.LOT - LEG_FRICTION for e, x in legs]
        iv = statistics.mean(leg[0]["iv"] for leg in legs)
        held = [e for e in exps if e > d] if d in exp else [e for e in exps if e >= d]
        rows.append({"d": d, "k": k, "expiry": d in exp, "iv": iv, "rv": rv, "ratio": iv / rv, "far": far,
                     "dte": (held[0] - d).days if held else None,
                     "ce": pnl[0], "pe": pnl[1], "carry": statistics.mean(pnl)})
    prior = []
    for r in rows:                      # terciles against earlier sessions only
        r["tercile"] = None
        if len(prior) >= TERCILE_MIN:
            q1, q2 = statistics.quantiles(prior, n=3)
            r["tercile"] = "cheap" if r["ratio"] < q1 else "dear" if r["ratio"] > q2 else "middle"
        prior.append(r["ratio"])
    return rows, skipped


def carry_stats(rows):
    n = len(rows)
    if n < 2:
        return {"n": n}
    c = [r["carry"] for r in rows]
    m, sd = statistics.mean(c), statistics.stdev(c)
    return {"n": n, "mean": m, "t": m / (sd / math.sqrt(n)) if sd else 0.0,
            "pos": sum(1 for x in c if x > 0) / n, "ratio": statistics.median(r["ratio"] for r in rows)}


def carry_row(name, st):
    if st["n"] < 2:
        return "| %s | %d | | | | |" % (name, st["n"])
    return "| %s | %d | %s | %+.2f | %.0f | %.2f |" % (
        name, st["n"], B.N.money(st["mean"]), st["t"], 100 * st["pos"], st["ratio"])


def run_h1(a):
    N = B.N
    days = B.load_days()
    ds = sorted(days)
    exp = B.expiry_days(ds)
    span = [d for d in ds if a.frm <= d <= a.to]
    try:
        dh = N.Dhan()
    except N.DhanError as e:
        print("no live token (%s): cached option windows only" % str(e).split(".")[0], file=sys.stderr)
        dh = Offline()
    tm = B.load_tm()
    busy = set()
    if a.prefetch and not isinstance(dh, Offline):
        tasks = h1_tasks(days, span, exp)
        print("prefetching up to %d option windows (cached ones are instant)..." % len(tasks), file=sys.stderr, flush=True)
        busy = tm.prefetch(dh, tasks, lambda m: print("  fetching " + m, file=sys.stderr, flush=True))
    rows, skipped = h1_rows(days, span, exp, tm.Series(dh, None, busy))
    head = ["| slice | sessions | mean carry ₹/lot | t | carry > 0 % | median IV/RV |",
            "| --- | --- | --- | --- | --- | --- |"]
    L = ["# H1 volatility timing, real premiums (EDGE-PLAN.md)", "",
         "Run %s for %s to %s. Carry = mean of the ATM CE and ATM PE bought at 09:30 and sold at 15:15, "
         "0.3%% slippage each side and ₹84 per leg. Sessions with a carry: %d%s. Skipped: %s." % (
             datetime.date.today(), a.frm, a.to, len(rows),
             " (%s to %s)" % (rows[0]["d"], rows[-1]["d"]) if rows else "",
             ", ".join("%d %s" % (v, k) for k, v in skipped.items()) or "none"),
         "Busy windows Dhan would not serve: %d." % len(busy),
         "Amendment 1 days (a leg beyond ATM±10 at 15:15, priced at intrinsic / 0.05): %s." % (
             ", ".join(str(r["d"]) for r in rows if r["far"]) or "none"), ""]
    verdicts = []
    for label, sel in (("with Amendment 1 days", rows), ("without them", [r for r in rows if not r["far"]])):
        ok = True
        L += ["# %s" % label.capitalize(), ""]
        for h, d0, d1 in HALVES:
            sub = [r for r in sel if d0 <= r["d"] <= d1]
            L += ["## Half %s (%s to %s)" % (h, d0, d1), ""] + head
            L.append(carry_row("all sessions", carry_stats(sub)))
            st = {}
            for t in ("cheap", "middle", "dear"):
                st[t] = carry_stats([r for r in sub if r["tercile"] == t])
                L.append(carry_row(t + " tercile", st[t]))
            cheap, dear = st["cheap"], st["dear"]
            if cheap["n"] >= 2 and dear["n"] >= 2:
                diff = cheap["mean"] - dear["mean"]
                L += ["", "cheap minus dear: %s per lot" % N.money(diff)]
                ok = ok and cheap["mean"] > 0 and cheap["t"] >= 2 and diff > 0
            else:
                L += ["", "too few sessions with a tercile to judge this half"]
                ok = False
            L.append("")
        verdicts.append(ok)
        L += ["H1 %s: %s" % (label, "passes" if ok else "fails or cannot be judged"), ""]
    L += ["## By days to expiry of the held contract (both halves, reported, not judged)", ""] + head
    for name, lo, hi in (("1 day", 1, 1), ("2-3 days", 2, 3), ("4-5 days", 4, 5), ("6+ days", 6, 99)):
        L.append(carry_row(name, carry_stats([r for r in rows if r["dte"] is not None and lo <= r["dte"] <= hi])))
    for name, tag in (("cheap tercile, 1 day", "cheap"), ("dear tercile, 1 day", "dear")):
        L.append(carry_row(name, carry_stats([r for r in rows if r["tercile"] == tag and r["dte"] == 1])))
    L += ["", "**H1 %s** (needs cheapest-tercile carry > 0 with t >= 2, and cheap > dear, in half A and in half B, "
          "with and without the Amendment 1 days)." % ("PASSES" if all(verdicts) else "fails or cannot be judged")]
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "edge-h1.md")
    open(out, "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    print("wrote", out, file=sys.stderr)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("h2-spot").set_defaults(fn=run_h2_spot)
    h1 = sub.add_parser("h1")
    h1.add_argument("--from", dest="frm", type=datetime.date.fromisoformat, default=HALVES[0][1])
    h1.add_argument("--to", type=datetime.date.fromisoformat, default=HALVES[-1][2])
    h1.add_argument("--prefetch", action="store_true")
    h1.set_defaults(fn=run_h1)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
