#!/usr/bin/env python3
"""The pre-registered test in LEVEL-PLAN.md: /trader-level's breakout / reversal triggers on every
past level test, spot mode, one trade at a time, with and without the price-only lean.

    python3 research/level_backtest.py

Data: the trader-analysis 5m history cache (topped up from Dhan), the analog-library episodes.
"""

import datetime
import math
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "skills", "trader-level")]
import playbook_month as P  # noqa: E402
import level as LV  # noqa: E402

N, ta, A = LV.N, LV.ta, LV.A
STEP = datetime.timedelta(minutes=5)
LOT, FRICTION, RR, WATCH, HOLD = 65, 84.0, 1.5, 12, 12
FLAT = datetime.time(15, 15)
HALVES = [("A", datetime.date(2024, 3, 1), datetime.date(2025, 6, 30)),
          ("B", datetime.date(2025, 7, 1), datetime.date(2026, 10, 27))]


def trade(e, bars, t, datr):
    """The skill's plan for one test, or None (sideways / no room)."""
    L, up = e["level"], e["side"] == "R"
    s, b = (1 if up else -1), 0.05 * datr
    touched = bars[t]["h"] >= L if up else bars[t]["l"] <= L
    for j in range(t + 1, min(t + 1 + WATCH, len(bars))):
        x = bars[j]
        if (x["t"] + STEP).time() >= FLAT:
            return None
        touched = touched or (x["h"] >= L if up else x["l"] <= L)
        c = x["c"]
        if s * (c - (L + s * b)) > 0:
            kind, d, stop = "breakout", s, L - s * 2 * b
            cancel = lambda y: s * (y - L) < 0
        elif touched and s * ((L - s * b) - c) > 0:
            kind, d, stop = "reversal", -s, L + s * 2 * b
            cancel = lambda y: s * (y - (L + s * b)) > 0
        else:
            continue
        dist = abs(c - stop)
        if dist <= 0:
            return None
        target = c + d * RR * dist
        px, why, k = bars[-1]["c"], "time", len(bars) - 1
        for k in range(j + 1, len(bars)):
            y = bars[k]
            adverse, fav = (y["l"], y["h"]) if d > 0 else (y["h"], y["l"])
            if (adverse <= stop) if d > 0 else (adverse >= stop):
                px, why = (min(stop, y["o"]) if d > 0 else max(stop, y["o"])), "stop"
            elif (fav >= target) if d > 0 else (fav <= target):
                px, why = (max(target, y["o"]) if d > 0 else min(target, y["o"])), "target"
            elif cancel(y["c"]):
                px, why = y["c"], "cancel"
            elif k - j >= HOLD or (y["t"] + STEP).time() >= FLAT:
                px, why = y["c"], "time"
            else:
                continue
            break
        r = d * (px - c) / dist
        return {"day": e["day"], "type": e["type"], "side": e["side"], "kind": kind, "level": L, "i_test": t,
                "entry_t": x["t"] + STEP, "exit_t": bars[k]["t"] + STEP, "entry": c, "exit": px, "dist": dist,
                "r": r, "r_net": r - FRICTION / (0.5 * dist * LOT), "why": why}
    return None


def price_lean(days, ds_index, day, bars, t, side, L, datr):
    """level.lean() from its price inputs only, at the test bar."""
    ds = sorted(days)
    n = ds_index[day]
    today = bars[:t + 1]
    b5 = [b for x in ds[max(0, n - 2):n] for b in days[x]] + today
    b15 = ta.resample([b for x in ds[max(0, n - 6):n] for b in days[x]] + today, 15)
    f5, f15 = A.frame(b5), A.frame(b15)
    s = 1 if side == "R" else -1
    votes = 0
    ap = LV.approach(today, side, datr)
    if ap and ap["kind"].startswith("impulsive"):
        votes += 1
    elif ap and ap["kind"].startswith("grinding"):
        votes -= 1
    for f in (f15, f5):
        if f["trend"]:
            votes += s if f["trend"] == "up" else -s
    dv = LV.divergence(f5, side)
    if dv and dv["kind"] in ("bearish", "bullish"):
        votes -= 1
    opp = "bear" if side == "R" else "bull"
    zones = LV.smc_at({"f5": f5, "f15": f15}, L, L, datr, side)["zones"]
    if any(z["kind"] == "OB" and z["dir"] == opp and z["state"] == "fresh" and z["where"] != "before it" for z in zones):
        votes -= 1
    return "breakout" if votes >= 2 else "reversal" if votes <= -2 else "mixed"


def one_at_a_time(cands):
    out, busy = [], None
    for c in sorted(cands, key=lambda c: (c["day"], c["entry_t"])):
        if busy and c["day"] == busy[0] and c["entry_t"] < busy[1]:
            continue
        out.append(c)
        busy = (c["day"], c["exit_t"])
    return out


def stats(tr):
    if len(tr) < 2:
        return None
    rs = [x["r_net"] for x in tr]
    by = {}
    for x in tr:
        by.setdefault(x["day"], []).append(x["r_net"])
    daily = [sum(v) for v in by.values()]
    m = statistics.mean(rs)
    dm, dsd = statistics.mean(daily), statistics.stdev(daily) if len(daily) > 1 else 0
    se_c = math.sqrt(sum(sum(r - m for r in v) ** 2 for v in by.values())) / len(rs)
    return {"n": len(tr), "days": len(daily), "win": sum(1 for r in rs if r > 0) / len(rs), "avg": m,
            "t_daily": dm / (dsd / math.sqrt(len(daily))) if dsd else 0.0, "t_cluster": m / se_c if se_c else 0.0,
            "target": sum(1 for x in tr if x["why"] == "target") / len(tr), "stop": sum(1 for x in tr if x["why"] == "stop") / len(tr),
            "total": sum(rs)}


def row(name, st, t_key="t_daily"):
    if not st:
        return "| %s | 0 | | | | | | |" % name
    return "| %s | %d | %d | %.0f%% | %.0f%% / %.0f%% | %+.3f | %+.1f | %+.1f |" % (
        name, st["n"], st["days"], 100 * st["win"], 100 * st["target"], 100 * st["stop"], st["avg"], st[t_key], st["total"])


def main():
    days = P.load(HALVES[-1][2])
    days = {d: v for d, v in days.items() if d <= HALVES[-1][2]}
    ds = sorted(days)
    idx = {d: n for n, d in enumerate(ds)}
    datrs = ta.daily_atr(days)
    print("building episodes from %d sessions..." % len(ds), file=sys.stderr, flush=True)
    eps = [e for e in ta.episodes(days) if HALVES[0][1] <= e["day"] <= HALVES[-1][2]]
    pos = {d: {b["t"]: i for i, b in enumerate(days[d])} for d in ds}
    cands = []
    for e in eps:
        t = pos[e["day"]][e["t"]]
        c = trade(e, days[e["day"]], t, datrs[e["day"]])
        if c:
            cands.append(c)
    print("%d tests, %d triggered; computing the price-only lean..." % (len(eps), len(cands)), file=sys.stderr, flush=True)
    for n, c in enumerate(cands):
        c["lean"] = price_lean(days, idx, c["day"], days[c["day"]], c["i_test"], c["side"], c["level"], datrs[c["day"]])
        if n % 2000 == 0:
            print("  %d / %d" % (n, len(cands)), file=sys.stderr, flush=True)
    v1 = one_at_a_time(cands)
    v2 = one_at_a_time([c for c in cands if c["lean"] == c["kind"]])
    head = ["| slice | trades | days | win | target / stop | avg R after costs | t | total R |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    L = ["# /trader-level triggers, spot backtest (LEVEL-PLAN.md)", "",
         "Run %s. %d sessions, %d level tests (09:30-14:55); %d triggered within 12 bars (%.0f%%), the rest sideways. "
         "R after ₹84 per lot round trip at 0.5 delta. t on daily totals unless marked." % (
             datetime.date.today(), len({e["day"] for e in eps}), len(eps), len(cands), 100 * len(cands) / len(eps)), ""]
    verdict = {}
    for name, tr in (("1 triggers, one at a time", v1), ("2 + price-only lean filter", v2)):
        L += ["## %s" % name, ""] + head
        ok = True
        for h, a, b in HALVES:
            st = stats([x for x in tr if a <= x["day"] <= b])
            L.append(row("half " + h, st))
            ok = ok and bool(st) and st["avg"] > 0 and st["t_daily"] >= 2
        L.append(row("both", stats(tr)))
        for k in ("breakout", "reversal"):
            L.append(row("  %s trades" % k, stats([x for x in tr if x["kind"] == k])))
        verdict[name] = ok
        L += ["", "**%s: %s** (needs avg > 0 with t >= 2 on daily totals in half A and in half B)." % (
            name, "PASSES" if ok else "fails"), ""]
    L += ["## Reported, not judged", "", "Every test traded independently (overlapping trades; t clustered by day):", ""] + head
    for h, a, b in HALVES:
        L.append(row("half " + h, stats([x for x in cands if a <= x["day"] <= b]), "t_cluster"))
    for k in ("breakout", "reversal"):
        L.append(row("  %s" % k, stats([x for x in cands if x["kind"] == k]), "t_cluster"))
    L += ["", "Variant 1 by level type:", ""] + head
    for ty in ("PDH", "PDL", "DH", "DL", "ORH", "ORL", "SWH", "SWL", "R100", "S100"):
        L.append(row(ty, stats([x for x in v1 if x["type"] == ty])))
    lean_n = {k: sum(1 for c in cands if c["lean"] == k) for k in ("breakout", "reversal", "mixed")}
    L += ["", "Price-only lean at the test bar, over triggered tests: %s." % ", ".join("%s %d" % kv for kv in lean_n.items()),
          "How often the lean agreed with the trigger that fired: %d of %d." % (
              sum(1 for c in cands if c["lean"] == c["kind"]), len(cands)), ""]
    out = os.path.join(HERE, "level-backtest.md")
    open(out, "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    print("wrote", out, file=sys.stderr)


if __name__ == "__main__":
    main()
