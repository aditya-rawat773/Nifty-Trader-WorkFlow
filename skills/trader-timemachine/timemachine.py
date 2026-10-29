#!/usr/bin/env python3
"""Time Machine for NIFTY options buying. Standard library only, read-only data.

Re-runs the exact entry rule (opening-range breakout on NIFTY 5-minute bars:
a close above the range buys a CE, below buys a PE) on every past session, and
replays the trade on REAL option prices: Dhan's expired-options data (rolling
ATM +/- n strikes, 5-minute bars, last 5 years). The strike you bought stays
fixed even as the ATM moves, the same premium stop / target / spot stop /
flat-by rules apply, and a 0.3% slippage is taken on each side because past
bars have no bid/ask. Then it resamples the results 10,000 times to show what
your next 20 trades could look like, and gives one honest verdict.

    python3 timemachine.py                       # last 60 sessions, your plan's stop/target if there is one
    python3 timemachine.py --days 120 --side ce
    python3 timemachine.py --stop-pct 25 --target-r 2 --strike ITM1
    python3 timemachine.py --list                # every session, one line each
    python3 timemachine.py --write               # save odds.json

Expiry days follow your roll_on_expiry_day rule (the next weekly's prices).
First runs fetch about 1-2 seconds per strike per month; months are cached.
"""

import argparse
import datetime
import json
import math
import os
import random
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "lib")]
import niftyopt as N  # noqa: E402

MAX_OFF = 10  # Dhan serves ATM-10 .. ATM+10 for near-expiry index options


class Series:
    """(side, offset, expiry_code, day) -> {time: bar}, read per 10-day window from the disk cache."""

    def __init__(self, dh, progress=None, busy=None):
        self.dh, self.progress = dh, progress
        self.mem = {}
        self.busy = busy if busy is not None else set()   # windows Dhan would not serve

    def get(self, side, off, code, day):
        start, end = next(N.rolling_windows(day, day, N.now_ist().date()))
        key = (side, off, code, start)
        if key not in self.mem:
            if (start, end) in self.busy:
                self.mem[key] = {}
            else:
                bars = N.rolling(self.dh, side, off, start, end, code, progress=self.progress,
                                 on_busy=lambda s0, e0: self.busy.add((s0, e0)))
                self.mem[key] = {b["t"]: b for b in bars}
        return self.mem[key]

    def bar(self, side, strike, t, code):
        """The bar of a FIXED strike at time t, found through the rolling ATM."""
        at = self.get(side, 0, code, t.date()).get(t)
        if not at:
            return None
        off = int(round((strike - at["k"]) / N.STRIKE_STEP))
        if abs(off) > MAX_OFF:
            return None
        b = self.get(side, off, code, t.date()).get(t)
        return b if b and abs(b["k"] - strike) < 1e-6 else None


def needed(days, by_day, cfg, rule):
    """The (side, offset, code, window) series the replays will read: the rolling ATM
    plus every offset the held strike drifts to before flat-by, one strike of margin."""
    today = N.now_ist().date()
    out = set()
    for d in days:
        ib = by_day.get(d)
        if not ib:
            continue
        sig = N.signal(ib, datetime.datetime.combine(d, N.CLOSE), cfg, 5, rule["or_minutes"], rule["side"])
        if sig["status"] != "triggered":
            continue
        side = sig["side"]
        code = 2 if (rule["roll"] and d in rule["expiry_days"]) else 1
        k = N.pick_strike(sig["spot"], side, rule["strike"])
        flat = datetime.datetime.combine(d, N.parse_hhmm(cfg["flat_by"]))
        offs = {int(round((k - N.atm(px)) / N.STRIKE_STEP))
                for b in ib if sig["bar"] <= b["t"] < flat for px in (b["h"], b["l"], b["c"])}
        w = next(N.rolling_windows(d, d, today))
        out.add((side, 0, code, w))
        for o in range(max(min(offs) - 1, -MAX_OFF), min(max(offs) + 1, MAX_OFF) + 1):
            out.add((side, o, code, w))
    return out


def prefetch(dh, tasks, progress, workers=4):
    """Warm the disk cache for `tasks` with a few requests in flight at once (Dhan's
    expired-options endpoint is slow per request, not per second). Returns busy windows."""
    from concurrent.futures import ThreadPoolExecutor
    busy = set()

    def one(task):
        side, off, code, (start, end) = task
        N.rolling(dh, side, off, start, end, code, progress=progress, on_busy=lambda s0, e0: busy.add((s0, e0)))

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, sorted(tasks, key=lambda x: (x[3][0], x[0], x[2], x[1]))))
    return busy


def replay_day(day, ibars, ser, cfg, rule):
    """One session. Returns a result dict, or {'day', 'skip': why}."""
    step = datetime.timedelta(minutes=5)
    end_of_day = datetime.datetime.combine(day, N.CLOSE)
    sig = N.signal(ibars, end_of_day, cfg, 5, rule["or_minutes"], rule["side"])
    if sig["status"] != "triggered":
        return {"day": day, "skip": "no trigger"}
    side = sig["side"]
    code = 2 if (rule["roll"] and day in rule["expiry_days"]) else 1
    strike = N.pick_strike(sig["spot"], side, rule["strike"])
    b0 = ser.bar(side, strike, sig["bar"], code)
    if not b0:
        return {"day": day, "skip": "no option data at the signal"}
    slip = rule["slip_pct"] / 100
    e = b0["c"] * (1 + slip)
    s = e * (1 - rule["stop_pct"] / 100)
    t = e * (1 + rule["target_pct"] / 100)
    spot_stop = None
    if rule["spot_stop"] == "orb-mid":
        spot_stop = sig["or"]["mid"]
    elif rule["spot_stop"] == "orb-far":
        spot_stop = sig["or"]["low"] if side == "CE" else sig["or"]["high"]
    flat = datetime.datetime.combine(day, N.parse_hhmm(cfg["flat_by"]))
    by_t = {b["t"]: b for b in ibars}
    reason, x, when, last = None, None, None, b0["c"]
    tt = sig["bar"] + step
    while tt < end_of_day:
        b = ser.bar(side, strike, tt, code)
        if b is None:
            reason, x, when = "data gap", last, tt
            break
        hit = N.bar_exit(b, s, t)
        if hit:
            reason, x, when = hit[0], hit[1], tt + step
            break
        ib = by_t.get(tt)
        if ib and N.spot_broken(side, ib["c"], spot_stop):
            reason, x, when = "spot stop", b["c"], tt + step
            break
        last = b["c"]
        if tt + step >= flat:
            reason, x, when = "time", b["c"], tt + step
            break
        tt += step
    if reason is None:
        reason, x, when = "time", last, end_of_day
    if reason not in ("stop", "target"):
        x = x * (1 - slip)
    r = (x - e) / (e - s)
    lot = rule["lot"]
    rupees = (x - e) * lot - N.charges(e * lot, x * lot, cfg)
    return {"day": day, "side": side, "strike": strike, "signal": sig["time"], "spot": sig["spot"],
            "entry": round(e, 2), "exit": round(x, 2), "reason": reason, "out": when, "r": round(r, 3),
            "rupees_per_lot": round(rupees, 2), "expiry_day": day in rule["expiry_days"], "code": code}


def summarize(results, sims, horizon, seed=7):
    trades = [x for x in results if "skip" not in x]
    out = {"sessions": len(results), "trades": len(trades),
           "no_trigger": sum(1 for x in results if x.get("skip") == "no trigger"),
           "no_data": sum(1 for x in results if x.get("skip", "").startswith("no option"))}
    if not trades:
        return out
    rs = [x["r"] for x in trades]
    reasons = {}
    for x in trades:
        reasons[x["reason"]] = reasons.get(x["reason"], 0) + 1
    streak = worst = 0
    for r in rs:
        streak = streak + 1 if r < 0 else 0
        worst = max(worst, streak)
    gains = sum(r for r in rs if r > 0)
    losses = -sum(r for r in rs if r < 0)
    mean = statistics.mean(rs)
    sd = statistics.pstdev(rs) if len(rs) > 1 else 0
    tstat = mean / (sd / math.sqrt(len(rs))) if sd > 0 else 0
    out.update({
        "reasons": reasons, "win_rate": round(sum(1 for r in rs if r > 0) / len(rs), 3),
        "avg_r": round(mean, 3), "median_r": round(statistics.median(rs), 3),
        "rupees_per_lot": round(statistics.mean(x["rupees_per_lot"] for x in trades), 2),
        "total_rupees_per_lot": round(sum(x["rupees_per_lot"] for x in trades), 2),
        "best": max(trades, key=lambda x: x["r"]), "worst": min(trades, key=lambda x: x["r"]),
        "losing_streak": worst, "profit_factor": round(gains / losses, 2) if losses else None, "t": round(tstat, 2),
        "by_side": {sd_: {"n": len([x for x in trades if x["side"] == sd_]),
                          "avg_r": round(statistics.mean([x["r"] for x in trades if x["side"] == sd_]), 3)
                          if any(x["side"] == sd_ for x in trades) else None} for sd_ in ("CE", "PE")},
    })
    rnd = random.Random(seed)
    sums, dds = [], []
    for _ in range(sims):
        tot = peak = dd = 0.0
        for _ in range(horizon):
            tot += rnd.choice(rs)
            peak = max(peak, tot)
            dd = max(dd, peak - tot)
        sums.append(tot)
        dds.append(dd)
    sums.sort()
    dds.sort()
    out["monte_carlo"] = {"sims": sims, "horizon": horizon,
                          "p_loss": round(sum(1 for x in sums if x < 0) / sims, 3),
                          "median_r": round(sums[sims // 2], 2), "p5_r": round(sums[int(sims * 0.05)], 2),
                          "p95_r": round(sums[int(sims * 0.95)], 2), "median_dd_r": round(dds[sims // 2], 2),
                          "p95_dd_r": round(dds[int(sims * 0.95)], 2)}
    if len(trades) < 20:
        out["verdict"] = "too few trades (%d) to judge this rule" % len(trades)
    elif tstat >= 2:
        out["verdict"] = "a positive edge in this sample (t = %.1f), which can still fade" % tstat
    elif tstat <= -2:
        out["verdict"] = "this rule lost money in this sample (t = %.1f): do not trade it as is" % tstat
    else:
        out["verdict"] = ("no clear edge: over %d trades the result is within luck (t = %.1f). "
                          "Treat it as a coin flip with costs" % (len(trades), tstat))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Replay the NIFTY ORB options rule on real past option prices")
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--side", choices=("both", "ce", "pe"), default="both")
    ap.add_argument("--strike")
    ap.add_argument("--stop-pct", type=float)
    ap.add_argument("--target-pct", type=float)
    ap.add_argument("--target-r", type=float)
    ap.add_argument("--spot-stop", choices=("orb-mid", "orb-far", "none"))
    ap.add_argument("--or-minutes", type=int)
    ap.add_argument("--slip-pct", type=float, default=0.3)
    ap.add_argument("--sims", type=int, default=10000)
    ap.add_argument("--horizon", type=int, default=20)
    ap.add_argument("--now")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    try:
        cfg = N.config()
        plan = (N.read_json("plan.json") or {}).get("plan")
        entry = N.read_json("plan.json") or {}
        stop_pct = a.stop_pct if a.stop_pct is not None else (plan["stop_pct"] if plan else cfg["stop_pct"])
        if a.target_pct is not None:
            target_pct = a.target_pct
        elif a.target_r is not None:
            target_pct = stop_pct * a.target_r
        elif plan and a.stop_pct is None:
            target_pct = plan["target_pct"]
        else:
            target_pct = stop_pct * cfg["target_r"]
        strike = (a.strike or (entry.get("contract") or {}).get("strike_choice") or cfg["strike"]).upper()
        N.strike_offset(strike, "CE")
        spot_rule = a.spot_stop or (plan or {}).get("spot_rule") or cfg["spot_stop"]
        if spot_rule not in ("orb-mid", "orb-far", "none"):
            spot_rule = "none"
        now = N.now_ist(a.now)
        end = now.date()
        if not (N.trading_day(end)[0] and now.time() >= N.CLOSE):
            end = N.prev_trading_day(end)
        days = [end]
        while len(days) < a.days:
            days.append(N.prev_trading_day(days[-1]))
        days.reverse()
        dh = N.Dhan()
        rule = {"side": a.side, "strike": strike, "stop_pct": stop_pct, "target_pct": target_pct,
                "spot_stop": spot_rule, "or_minutes": a.or_minutes or int(cfg["or_minutes"]),
                "slip_pct": a.slip_pct, "roll": bool(cfg["roll_on_expiry_day"]),
                "expiry_days": N.weekly_expiry_days(days[0], days[-1]), "lot": N.lot_size(cfg, dh)}
        if not a.json:
            print("fetching %d sessions %s .. %s (cached months are instant)..." % (len(days), days[0], days[-1]),
                  file=sys.stderr, flush=True)
        ibars = N.index_bars(dh, days[0], days[-1], 5)
        by_day = {}
        for b in ibars:
            by_day.setdefault(b["t"].date(), []).append(b)
        def progress(msg):
            if not a.json:
                print("  fetching " + msg, file=sys.stderr, flush=True)
        busy = prefetch(dh, needed(days, by_day, cfg, rule), progress)
        if busy and not a.json:
            print("  Dhan kept timing out on %d window(s); those sessions are skipped this run" % len(busy),
                  file=sys.stderr)
        ser = Series(dh, progress, busy)
        results = []
        for d in days:
            if d not in by_day:
                results.append({"day": d, "skip": "no index data"})
                continue
            results.append(replay_day(d, by_day[d], ser, cfg, rule))
        for x in results:
            if x.get("skip") == "no option data at the signal" and any(s0 <= x["day"] <= s1 for s0, s1 in ser.busy):
                x["skip"] = "no option data (Dhan timed out; rerun later)"
        summ = summarize(results, a.sims, a.horizon)
    except N.NiftyError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1

    head = ("NIFTY ORB %d-min: buy %s %s, stop -%g%%, target +%g%%, spot stop %s, flat by %s, slippage %g%% a side"
            % (rule["or_minutes"], strike, {"both": "CE above / PE below", "ce": "CE above", "pe": "PE below"}[a.side],
               round(stop_pct, 1), round(target_pct, 1), spot_rule, cfg["flat_by"], a.slip_pct))
    rec = {"rule": dict(rule, expiry_days=sorted(str(x) for x in rule["expiry_days"])), "summary": summ,
           "results": results, "computed_at": N.stamp(N.now_ist()), "api_calls": dh.calls}
    if a.write:
        N.write_json("odds.json", rec)
    if a.json:
        print(json.dumps(rec, indent=2, default=str))
        return 0
    print(head)
    print("%d sessions %s .. %s: %d trades, %d without a trigger%s" % (
        summ["sessions"], days[0], days[-1], summ["trades"], summ["no_trigger"],
        ", %d without option data (Dhan posts option bars a day late, or timed out: rerun later, fetched data is cached)" % summ["no_data"] if summ["no_data"] else ""))
    if not summ["trades"]:
        return 0
    if a.list:
        for x in results:
            if "skip" in x:
                print("  %s  -  %s" % (x["day"], x["skip"]))
            else:
                print("  %s  %s %g @%s  %-9s %s -> %s at %s  %+.2fR  %s/lot%s" % (
                    x["day"], x["side"], x["strike"], x["signal"].strftime("%H:%M"), x["reason"], N.num(x["entry"]),
                    N.num(x["exit"]), x["out"].strftime("%H:%M"), x["r"], N.money(x["rupees_per_lot"]),
                    "  (expiry day)" if x["expiry_day"] else ""))
    n = summ["trades"]
    for k in ("target", "stop", "spot stop", "time", "data gap"):
        if summ["reasons"].get(k):
            print("  %-10s %3d  (%.0f%%)" % (k, summ["reasons"][k], 100 * summ["reasons"][k] / n))
    print("  win rate %.0f%%, average %+.2fR, median %+.2fR, profit factor %s" % (
        100 * summ["win_rate"], summ["avg_r"], summ["median_r"], summ["profit_factor"]))
    print("  per lot after charges: average %s a trade, %s over all %d" % (
        N.money(summ["rupees_per_lot"]), N.money(summ["total_rupees_per_lot"]), n))
    b, w = summ["best"], summ["worst"]
    print("  best %+.2fR (%s %s), worst %+.2fR (%s %s), longest losing streak %d" % (
        b["r"], b["day"], b["side"], w["r"], w["day"], w["side"], summ["losing_streak"]))
    print("  CE: %(n)s trades" % summ["by_side"]["CE"] + (", avg %+.2fR" % summ["by_side"]["CE"]["avg_r"] if summ["by_side"]["CE"]["n"] else "")
          + "; PE: %(n)s trades" % summ["by_side"]["PE"] + (", avg %+.2fR" % summ["by_side"]["PE"]["avg_r"] if summ["by_side"]["PE"]["n"] else ""))
    mc = summ["monte_carlo"]
    print("next %d trades (%s resamples): %.0f%% chance of a net loss; median %+.1fR, 5%% worst %+.1fR, "
          "5%% best %+.1fR; typical drawdown %.1fR, 1-in-20 %.1fR" % (
              mc["horizon"], "{:,}".format(mc["sims"]), 100 * mc["p_loss"], mc["median_r"], mc["p5_r"],
              mc["p95_r"], mc["median_dd_r"], mc["p95_dd_r"]))
    print("verdict: " + summ["verdict"])
    print("Past sessions do not promise the next one. Next: /trader-budget to size it, if you still want it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
