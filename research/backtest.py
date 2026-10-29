#!/usr/bin/env python3
"""The pre-registered test in PLAN.md: six variants, three periods, spot and real-premium modes.

    python3 research/backtest.py spot                 # all variants on ~2.5 years of NIFTY 5-min bars
    python3 research/backtest.py spot --levels wick   # sensitivity: PDH/PDL at wicks, not bodies
    python3 research/backtest.py option --from 2026-07-28 --to 2026-10-21 [--variants 1,2,6] [--prefetch]
    python3 research/backtest.py calibrate --from 2026-07-28 --to 2026-10-21

Spot mode scores R on the index (stop distance = 1R). Option mode replays the same
signals on Dhan's real expired-option premiums (ATM, fixed strike) with the exits in
PLAN.md. Data: research/data/nifty5m.json (index bars) and the time machine's cache.
"""

import argparse
import datetime
import importlib.util
import json
import math
import os
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import niftyopt as N  # noqa: E402

STEP = datetime.timedelta(minutes=5)
LOT = 65
FRICTION = 84.0          # ₹ per round trip per lot (playbook): brokerage, charges, spread
SLIP = 0.003
PERIODS = [("P1", datetime.date(2024, 7, 1), datetime.date(2026, 2, 28), "out of sample, before"),
           ("P2", datetime.date(2026, 3, 1), datetime.date(2026, 9, 4), "in sample (playbook built here)"),
           ("P3", datetime.date(2026, 9, 5), datetime.date(2026, 10, 22), "out of sample, after")]
NAMES = {1: "ORB baseline", 2: "ORB + playbook exits", 3: "ORB + narrow & gap", 4: "Setup A (breakout)",
         5: "Setup B (trap)", 6: "A/B tree + discipline"}


# ------------------------------------------------------------------ data

def load_days(path=os.path.join(ROOT, "research", "data", "nifty5m.json")):
    by = {}
    for t, o, h, l, c in json.load(open(path)):
        t = datetime.datetime.fromisoformat(t)
        if N.OPEN <= t.time() < N.CLOSE:
            by.setdefault(t.date(), []).append({"t": t, "o": o, "h": h, "l": l, "c": c})
    return {d: sorted(v, key=lambda b: b["t"]) for d, v in by.items() if len(v) >= 60}


def context(days):
    """Per-day facts known before the session opens (prior days only)."""
    ds = sorted(days)
    ctx = {}
    trs, ranges, ratios = [], [], []
    for n, d in enumerate(ds):
        bars = days[d]
        o, h, l, c = bars[0]["o"], max(b["h"] for b in bars), min(b["l"] for b in bars), bars[-1]["c"]
        prev = ds[n - 1] if n else None
        x = {"prev": prev, "atr": statistics.mean(trs[-14:]) if len(trs) >= 5 else None,
             "avg_range": statistics.mean(ranges[-20:]) if len(ranges) >= 5 else None,
             "ratio_median": statistics.median(ratios[-60:]) if len(ratios) >= 20 else None}
        orr = N.opening_range(bars, d, 15)
        x["or"] = orr
        x["ratio"] = (orr[0] - orr[1]) / x["atr"] if orr and x["atr"] else None
        ctx[d] = x
        if prev:
            pc = days[prev][-1]["c"]
            trs.append(max(h - l, abs(h - pc), abs(l - pc)))
        ranges.append(statistics.mean(b["h"] - b["l"] for b in bars))
        if x["ratio"] is not None:
            ratios.append(x["ratio"])
    exp = expiry_days(ds)
    for d in ds:
        ctx[d]["expiry"] = d in exp
    return ctx


def expiry_days(ds):
    """Thursdays before 1 Sep 2025, Tuesdays from then on, moved back to the previous day with bars."""
    have = set(ds)
    out = set()
    d, end = ds[0], ds[-1]
    while d <= end:
        wd = 1 if d >= datetime.date(2025, 9, 1) else 3
        if d.weekday() == wd:
            e = d
            while e not in have and e >= ds[0]:
                e -= datetime.timedelta(days=1)
            if e in have:
                out.add(e)
        d += datetime.timedelta(days=1)
    return out


# ------------------------------------------------------------------ signals

def orb_signal(bars, d, cfg_window, x, filt=False):
    cfg = dict(N.DEFAULTS, no_entries_before=cfg_window[0], no_entries_after=cfg_window[1])
    sig = N.signal(bars, datetime.datetime.combine(d, N.CLOSE), cfg, 5, 15, calendar=False)
    if sig["status"] != "triggered":
        return None
    i = next(n for n, b in enumerate(bars) if b["t"] == sig["bar"])
    if filt:
        if x["ratio"] is None or x["ratio_median"] is None or not x["ratio"] < x["ratio_median"]:
            return None
        gap = bars[0]["o"] - x["prev_close"]
        if (sig["side"] == "CE" and not gap > 0) or (sig["side"] == "PE" and not gap < 0):
            return None
    return {"setup": "ORB", "side": sig["side"], "i": i, "bar": sig["bar"], "time": sig["time"],
            "spot": sig["spot"], "or": sig["or"]}


def window(variant, x):
    if variant == 1:
        return ("09:30", "14:30")
    return ("09:30", "12:00" if x["expiry"] else "13:00")


# ------------------------------------------------------------------ exits on the index

def walk_spot(bars, i, side, entry, stop, target, flat, be=None):
    """(reason, exit spot, exit time, bar index) walking closed bars after i."""
    up = side == "CE"
    cur = stop
    armed = False
    half = entry + (target - entry) * be if be else None
    for j in range(i + 1, len(bars)):
        b = bars[j]
        adverse, fav = (b["l"], b["h"]) if up else (b["h"], b["l"])
        if (adverse <= cur) if up else (adverse >= cur):
            px = min(cur, b["o"]) if up else max(cur, b["o"])
            return ("breakeven" if armed else "stop"), px, b["t"] + STEP, j
        if (fav >= target) if up else (fav <= target):
            px = max(target, b["o"]) if up else min(target, b["o"])
            return "target", px, b["t"] + STEP, j
        if half is not None and not armed and ((fav >= half) if up else (fav <= half)):
            armed = True
            cur = entry                 # from the next bar on
        if (b["t"] + STEP).time() >= flat:
            return "time", b["c"], b["t"] + STEP, j
    return "time", bars[-1]["c"], bars[-1]["t"] + STEP, len(bars) - 1


def spot_trade(bars, sig, variant, x):
    up = sig["side"] == "CE"
    sign = 1 if up else -1
    e = sig["spot"]
    if sig["setup"] == "ORB":
        mid = sig["or"]["mid"]
        dist = abs(e - mid)
        if variant != 1:
            dist = max(40.0, dist)
        rr = 2.0 if variant == 1 else 1.5
        stop, target = e - sign * dist, e + sign * rr * dist
    else:
        stop, target, dist = sig["stop"], sig["target"], sig["dist"]
    flat = N.parse_hhmm("15:15" if variant == 1 else "14:00")
    be = None if variant == 1 else 0.5
    reason, px, out, j = walk_spot(bars, sig["i"], sig["side"], e, stop, target, flat, be)
    r = sign * (px - e) / dist
    return {"day": sig["bar"].date(), "setup": sig["setup"], "side": sig["side"], "time": sig["time"],
            "entry": e, "stop": stop, "target": target, "dist": dist, "exit": px, "reason": reason,
            "out": out, "j": j, "r": r, "r_net": r - FRICTION / (0.5 * dist * LOT), "sig": sig}


def day_trades(variant, d, bars, x, levels="body", trader=None):
    """Trades for one session under a variant. trader(sig) -> trade dict (spot or option)."""
    trader = trader or (lambda s: spot_trade(bars, s, variant, x))
    if variant in (1, 2, 3):
        sig = orb_signal(bars, d, window(variant, x), x, filt=variant == 3)
        if not sig:
            return []
        t = trader(sig)
        return [t] if t else []
    hi, lo = N.day_levels(x["prev_bars"], levels)
    if hi - lo < 40:
        return []
    setups = {4: ("A",), 5: ("B",), 6: ("A", "B")}[variant]
    last = N.parse_hhmm(window(variant, x)[1])
    attempts, i, out = {}, 0, []
    while len(out) < 2:
        sig, i = N.level_signal(bars, i, hi, lo, x["avg_range"], attempts, setups, last)
        if not sig:
            break
        t = trader(sig)
        if not t:
            break
        out.append(t)
        if t["r"] <= 0:          # trade 1 loses (or scratches): day over
            break
        i = t["j"] + 1           # the next signal only after this trade is out
    return out


# ------------------------------------------------------------------ stats

def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (mid - half, mid + half)


def stats(trades, key="r"):
    n = len(trades)
    if not n:
        return {"n": 0}
    rs = [t[key] for t in trades]
    wins = sum(1 for r in rs if r > 0)
    tgt = sum(1 for t in trades if t["reason"] == "target")
    sd = statistics.pstdev(rs) if n > 1 else 0
    streak = worst = 0
    for r in rs:
        streak = streak + 1 if r <= 0 else 0
        worst = max(worst, streak)
    lo, hi = wilson(wins, n)
    return {"n": n, "win": wins / n, "ci": (lo, hi), "target": tgt / n, "avg": statistics.mean(rs),
            "t": statistics.mean(rs) / (sd / math.sqrt(n)) if sd else 0.0, "streak": worst}


def verdict(st, be=0.426):
    if st["n"] < 20:
        return "too few"
    if st["ci"][0] > be or st["t"] >= 2:
        return "above break-even"
    if st["ci"][1] < be or st["t"] <= -2:
        return "RULED OUT"
    return "not distinguishable"


# ------------------------------------------------------------------ commands

def run_spot(a):
    days = load_days()
    ctx = context(days)
    for d, x in ctx.items():
        x["prev_bars"] = days[x["prev"]] if x["prev"] else None
        x["prev_close"] = days[x["prev"]][-1]["c"] if x["prev"] else None
    rows, all_trades = [], {}
    for v in a.variants:
        tr = []
        for d in sorted(days):
            x = ctx[d]
            if not x["prev"] or d < PERIODS[0][1]:
                continue
            tr += day_trades(v, d, days[d], x, a.levels)
        all_trades[v] = tr
    lines = ["| variant | period | trades | win % (95% CI) | target % | avg R | avg R after ₹84 | t | worst streak | verdict |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for v in a.variants:
        tr = all_trades[v]
        groups = [(p, [t for t in tr if s <= t["day"] <= e]) for p, s, e, _ in PERIODS]
        groups.append(("P1+P3", [t for t in tr if t["day"] < PERIODS[1][1] or t["day"] > PERIODS[1][2]]))
        for p, g in groups:
            st = stats(g, "r_net")
            if not st["n"]:
                continue
            raw = statistics.mean(t["r"] for t in g)
            lines.append("| %d %s | %s | %d | %.0f (%.0f-%.0f) | %.0f | %+.2f | %+.2f | %+.1f | %d | %s |" % (
                v, NAMES[v], p, st["n"], 100 * st["win"], 100 * st["ci"][0], 100 * st["ci"][1], 100 * st["target"],
                raw, st["avg"], st["t"], st["streak"], verdict(st) if p == "P1+P3" else ""))
    print("\n".join(lines))
    # breakdowns for the headline sample
    print()
    for v in a.variants:
        g = [t for t in all_trades[v] if t["day"] < PERIODS[1][1] or t["day"] > PERIODS[1][2]]
        if not g:
            continue
        dow = {}
        for t in g:
            dow.setdefault(t["day"].strftime("%a"), []).append(t["r_net"])
        sides = {s: [t["r_net"] for t in g if t["side"] == s] for s in ("CE", "PE")}
        reasons = {}
        for t in g:
            reasons[t["reason"]] = reasons.get(t["reason"], 0) + 1
        print("%d %s (P1+P3): %s | CE %d avg %+.2f, PE %d avg %+.2f | days %s" % (
            v, NAMES[v], ", ".join("%s %d" % kv for kv in sorted(reasons.items())),
            len(sides["CE"]), statistics.mean(sides["CE"]) if sides["CE"] else 0,
            len(sides["PE"]), statistics.mean(sides["PE"]) if sides["PE"] else 0,
            ", ".join("%s %d %+.2f" % (k, len(dow[k]), statistics.mean(dow[k]))
                      for k in ("Mon", "Tue", "Wed", "Thu", "Fri") if k in dow)))
    if a.save:
        with open(os.path.join(ROOT, "research", "spot-%s.md" % a.levels), "w") as f:
            f.write("\n".join(lines) + "\n")
    return all_trades, days, ctx


def load_tm():
    p = os.path.join(ROOT, "skills", "trader-timemachine", "timemachine.py")
    spec = importlib.util.spec_from_file_location("tm", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def option_trade(bars, sig, variant, x, ser, cfg, tm):
    """Same signal, real premiums. Variant 1 = the current skill rule (time machine replay)."""
    d = sig["bar"].date()
    side = sig["side"]
    code = 2 if x["expiry"] else 1
    k = N.atm(sig["spot"])
    b0 = ser.bar(side, k, sig["bar"], code)
    if not b0:
        return None
    e = b0["c"] * (1 + SLIP)
    up = side == "CE"
    sign = 1 if up else -1
    if variant == 1:
        rule = {"side": "both", "strike": "ATM", "stop_pct": 30, "target_pct": 60, "spot_stop": "orb-mid",
                "or_minutes": 15, "slip_pct": 0.3, "roll": True, "expiry_days": {d} if x["expiry"] else set(), "lot": LOT}
        r = tm.replay_day(d, bars, ser, cfg, rule)
        if "skip" in r:
            return None
        return {"day": d, "setup": "ORB", "side": r["side"], "entry": r["entry"], "exit": r["exit"],
                "reason": r["reason"], "r": r["r"], "rupees": r["rupees_per_lot"], "j": len(bars), "sig": sig}
    st = spot_trade(bars, sig, variant, x)            # same geometry as spot mode
    stop, dist = st["stop"], st["dist"]
    tgt_prem = e + 0.5 * abs(st["target"] - st["entry"])
    half = st["entry"] + (st["target"] - st["entry"]) * 0.5
    flat = N.parse_hhmm("14:00")
    cur, armed, last = stop, False, b0["c"]
    reason = px = None
    j = sig["i"]
    for j in range(sig["i"] + 1, len(bars)):
        sb = bars[j]
        ob = ser.bar(side, k, sb["t"], code)
        if ob is None:
            reason, px = "data gap", last * (1 - SLIP)
            break
        adverse, fav = (sb["l"], sb["h"]) if up else (sb["h"], sb["l"])
        if (adverse <= cur) if up else (adverse >= cur):
            reason, px = ("breakeven" if armed else "stop"), ob["l"] * (1 - SLIP)
            break
        if ob["h"] >= tgt_prem:
            reason, px = "target", max(tgt_prem, ob["o"])
            break
        if not armed and ((fav >= half) if up else (fav <= half)):
            armed, cur = True, st["entry"]
        last = ob["c"]
        if (sb["t"] + STEP).time() >= flat:
            reason, px = "time", ob["c"] * (1 - SLIP)
            break
    if reason is None:
        reason, px = "time", last * (1 - SLIP)
    rupees = (px - e) * LOT - N.charges(e * LOT, px * LOT, cfg)
    return {"day": d, "setup": sig["setup"], "side": side, "entry": e, "exit": px, "reason": reason,
            "r": (px - e) / (0.5 * dist), "rupees": rupees, "j": j, "sig": sig, "spot_reason": st["reason"],
            "spot_r": st["r"]}


def option_setup(a):
    days = load_days()
    ctx = context(days)
    for d, x in ctx.items():
        x["prev_bars"] = days[x["prev"]] if x["prev"] else None
        x["prev_close"] = days[x["prev"]][-1]["c"] if x["prev"] else None
    span = [d for d in sorted(days) if a.frm <= d <= a.to]
    return days, ctx, span


def needed_tasks(days, ctx, span, variants, levels):
    """Option series windows every candidate trade could read (ATM at the signal, +/- drift to 14:00/15:15)."""
    today = N.now_ist().date()
    tasks = set()
    for v in variants:
        for d in span:
            x = ctx[d]
            for t in day_trades(v, d, days[d], x, levels):
                code = 2 if x["expiry"] else 1
                k = N.atm(t["sig"]["spot"])
                end = N.parse_hhmm("15:15" if v == 1 else "14:00")
                offs = {int(round((k - N.atm(px)) / N.STRIKE_STEP)) for b in days[d]
                        if t["sig"]["bar"] <= b["t"] and b["t"].time() < end for px in (b["h"], b["l"])}
                w = next(N.rolling_windows(d, d, today))
                tasks.add((t["side"], 0, code, w))
                for o in range(max(min(offs) - 1, -10), min(max(offs) + 1, 10) + 1):
                    tasks.add((t["side"], o, code, w))
    return tasks


def run_option(a):
    tm = load_tm()
    days, ctx, span = option_setup(a)
    dh = N.Dhan()
    cfg = N.config()
    if a.prefetch:
        tasks = needed_tasks(days, ctx, span, a.variants, a.levels)
        print("prefetching up to %d option windows (cached ones are instant)..." % len(tasks), file=sys.stderr, flush=True)
        busy = tm.prefetch(dh, tasks, lambda m: print("  fetching " + m, file=sys.stderr, flush=True))
    else:
        busy = set()
    ser = tm.Series(dh, None, busy)
    lines = ["| variant | period | trades | win % (95% CI) | target % | avg R | ₹/lot after charges | total ₹/lot | t | worst streak |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    res = {}
    for v in a.variants:
        tr = []
        for d in span:
            x = ctx[d]
            tr += day_trades(v, d, days[d], x, a.levels,
                             trader=lambda s, d=d, x=x, v=v: option_trade(days[d], s, v, x, ser, cfg, tm))
        res[v] = tr
        for p, s, e, _ in PERIODS + [("all", a.frm, a.to, "")]:
            g = [t for t in tr if s <= t["day"] <= e]
            st = stats(g, "rupees")
            if not st["n"]:
                continue
            avg_r = statistics.mean(t["r"] for t in g)
            lines.append("| %d %s | %s | %d | %.0f (%.0f-%.0f) | %.0f | %+.2f | %s | %s | %+.1f | %d |" % (
                v, NAMES[v], p, st["n"], 100 * st["win"], 100 * st["ci"][0], 100 * st["ci"][1], 100 * st["target"],
                avg_r, N.money(st["avg"]), N.money(sum(t["rupees"] for t in g)), st["t"], st["streak"]))
    print("option mode, real Dhan premiums, %s .. %s (%d sessions)" % (a.frm, a.to, len(span)))
    print("\n".join(lines))
    if a.save:
        with open(os.path.join(ROOT, "research", "option-%s-%s.md" % (a.frm, a.to)), "w") as f:
            f.write("\n".join(lines) + "\n")
    return res


def run_calibrate(a):
    """Same signals in both modes: do spot outcomes predict the real option outcome?"""
    res = run_option(a)
    print("\ncalibration (variants 2-6): spot outcome vs real-premium outcome, same signal")
    for v, tr in res.items():
        if v == 1 or not tr:
            continue
        same = sum(1 for t in tr if (t["spot_r"] > 0) == (t["rupees"] > 0))
        reason = sum(1 for t in tr if t["spot_reason"] == t["reason"])
        print("  %d %s: %d trades; win/loss agrees %d (%.0f%%), exit reason agrees %d (%.0f%%); "
              "mean spot R %+.2f vs option R %+.2f" % (
                  v, NAMES[v], len(tr), same, 100 * same / len(tr), reason, 100 * reason / len(tr),
                  statistics.mean(t["spot_r"] for t in tr), statistics.mean(t["r"] for t in tr)))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=("spot", "option", "calibrate"))
    ap.add_argument("--variants", default="1,2,3,4,5,6")
    ap.add_argument("--levels", choices=("body", "wick"), default="body")
    ap.add_argument("--from", dest="frm", default="2026-07-28")
    ap.add_argument("--to", default="2026-10-21")
    ap.add_argument("--prefetch", action="store_true")
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args(argv)
    a.variants = [int(x) for x in a.variants.split(",")]
    a.frm = datetime.date.fromisoformat(a.frm)
    a.to = datetime.date.fromisoformat(a.to)
    if a.mode == "spot":
        run_spot(a)
    elif a.mode == "option":
        run_option(a)
    else:
        run_calibrate(a)


if __name__ == "__main__":
    main()
