#!/usr/bin/env python3
"""The pre-registered test in SWEEP-PLAN.md: the liquidity-sweep rule (skills/trader-liquidity/
sweep.py) on every past session, spot mode, one trade at a time, all sweeps and daily-level ones.

    python3 research/sweep_backtest.py

Data: the trader-analysis 5m history cache (no Dhan calls). Writes research/sweep-backtest.md.
"""

import datetime
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE]
import level_backtest as LB  # noqa: E402  (stats / row: the same t and table as LEVEL-PLAN)
import sweep_recall as SR  # noqa: E402

S, N, ta = SR.S, SR.N, LB.ta
TEST = ("test (out of sample)", datetime.date(2024, 3, 1), datetime.date(2025, 8, 31))
PDF = ("PDF period (in sample)", datetime.date(2025, 9, 1), datetime.date(2026, 10, 26))


def candidates(days, target_r=S.TARGET_R):
    """Every confirmed sweep with a setup, traded on its own (overlaps allowed), plus counts."""
    ds = sorted(days)
    datrs = ta.daily_atr(days)
    out, counts = [], {"sessions": 0, "sweeps": 0, "too_wide": 0, "too_late": 0, "pierces": 0, "accepted": 0}
    for n, d in enumerate(ds):
        if n < 15 or d > PDF[2]:
            continue
        bars = days[d]
        ctx = S.context(days, d, bars, datrs[d])
        ev, _ = S.scan(ctx, bars)
        counts["sessions"] += 1
        for e in ev:
            if e["kind"] != "sweep":
                counts[{"pierce": "pierces", "accepted": "accepted"}[e["kind"]]] += 1
                continue
            counts["sweeps"] += 1
            st = e["setup"] if target_r == S.TARGET_R else S.setup(e, bars[e["i"]], ctx["datr"], target_r)
            if "none" in st:
                counts["too_wide" if "ATR" in st["none"] else "too_late"] += 1
                continue
            oc = S.outcome(bars, e["i"], st)
            out.append({"day": d, "i": e["i"], "exit_i": oc["i"], "entry_t": e["t"] + S.STEP, "exit_t": bars[oc["i"]]["t"] + S.STEP,
                        "side": e["side"], "tier": e["zone"]["tier"], "kinds": e["zone"]["kinds"], "daily": e["zone"]["daily"],
                        "risk": st["risk"], "widened": st["widened"], "r": oc["R"], "why": oc["why"],
                        "r_net": oc["R"] - LB.FRICTION / (0.5 * st["risk"] * LB.LOT)})
    return out, counts


def one_at_a_time(cands):
    out, busy = [], None
    for c in sorted(cands, key=lambda c: (c["day"], c["i"])):
        if busy and c["day"] == busy[0] and c["i"] <= busy[1]:
            continue
        out.append(c)
        busy = (c["day"], c["exit_i"])
    return out


def first_of_day(cands):
    seen, out = set(), []
    for c in sorted(cands, key=lambda c: (c["day"], c["i"])):
        if c["day"] not in seen:
            seen.add(c["day"])
            out.append(c)
    return out


def period(tr, p):
    return [x for x in tr if p[1] <= x["day"] <= p[2]]


def main():
    days = SR.history()
    cands, counts = candidates(days)
    head = ["| slice | trades | days | win | target / stop | avg R after costs | t | total R |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    L = ["# Liquidity-sweep rule, spot backtest (SWEEP-PLAN.md)", "",
         "Run %s on %d sessions (cached 5m history). %d pierces of a pool; %d confirmed sweeps, %d accepted (the break held). "
         "Of the sweeps, %d had no setup because the stop was over 0.60 ATR and %d because they confirmed after 14:30. "
         "R after ₹84 per lot round trip at 0.5 delta. t on daily totals unless marked." % (
             datetime.date.today(), counts["sessions"], counts["pierces"], counts["sweeps"], counts["accepted"],
             counts["too_wide"], counts["too_late"]), ""]
    variants = (("1 all sweeps, one at a time", one_at_a_time(cands)),
                ("2 daily-level sweeps only, one at a time", one_at_a_time([c for c in cands if c["daily"]])))
    for name, tr in variants:
        L += ["## %s" % name, ""] + head
        st_test, st_pdf = LB.stats(period(tr, TEST)), LB.stats(period(tr, PDF))
        L += [LB.row(TEST[0], st_test), LB.row(PDF[0], st_pdf), LB.row("both", LB.stats(tr))]
        for side in ("BSL", "SSL"):
            L.append(LB.row("  %s sweeps (%s)" % (side, "short / PE" if side == "BSL" else "long / CE"),
                            LB.stats([x for x in tr if x["side"] == side])))
        ok = bool(st_test) and st_test["avg"] > 0 and st_test["t_daily"] >= 2 and bool(st_pdf) and st_pdf["avg"] > 0
        L += ["", "**%s: %s** (needs avg > 0 with t >= 2 on daily totals in the test period, and avg > 0 in the PDF period)." % (
            name, "PASSES" if ok else "fails"), ""]
    v1 = variants[0][1]
    L += ["## Reported, not judged", "", "Variant 1, test period, by zone tier and member type "
          "(a zone with several types counts in each):", ""] + head
    t1 = period(v1, TEST)
    for tier in ("weak", "medium", "strong"):
        L.append(LB.row("tier " + tier, LB.stats([x for x in t1 if x["tier"] == tier])))
    for k in ("PDH", "PDL", "PDC", "PWH", "PWL", "DH", "DL", "SWH", "SWL", "R100", "R500"):
        L.append(LB.row(k, LB.stats([x for x in t1 if k in x["kinds"]])))
    L += ["", "Variant 1, test period, by entry time:", ""] + head
    for name, a, b in (("before 10:30", "00:00", "10:30"), ("10:30-12:30", "10:30", "12:30"), ("after 12:30", "12:30", "23:59")):
        L.append(LB.row(name, LB.stats([x for x in t1 if a <= x["entry_t"].strftime("%H:%M") < b])))
    L += ["", "Variant 1 with other targets (test period / PDF period):", ""] + head
    for r in (1.0, 1.5, 3.0):
        alt = one_at_a_time(candidates(days, r)[0])
        L.append(LB.row("%gR, test" % r, LB.stats(period(alt, TEST))))
        L.append(LB.row("%gR, PDF period" % r, LB.stats(period(alt, PDF))))
    L += ["", "First sweep of the day only, and every sweep on its own (overlapping; t clustered by day):", ""] + head
    for p in (TEST, PDF):
        L.append(LB.row("first of day, " + p[0], LB.stats(period(first_of_day(cands), p))))
    for p in (TEST, PDF):
        L.append(LB.row("every sweep, " + p[0], LB.stats(period(cands, p)), "t_cluster"))
    wid = sum(1 for x in v1 if x["widened"])
    L += ["", "Stops widened to the floor (max(20, 0.10 ATR)): %d of %d variant-1 trades (%.0f%%). "
          "Average stop: %.1f pts." % (wid, len(v1), 100 * wid / max(1, len(v1)), sum(x["risk"] for x in v1) / max(1, len(v1))), ""]
    out = os.path.join(HERE, "sweep-backtest.md")
    open(out, "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    print("wrote", out, file=sys.stderr)


if __name__ == "__main__":
    main()
