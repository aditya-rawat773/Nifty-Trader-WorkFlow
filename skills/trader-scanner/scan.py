#!/usr/bin/env python3
"""Market context for NIFTY options buyers. Standard library only, read-only data.

One report before and during the session, from Dhan:
  - NIFTY spot, change from the last close, today's open and gap, day range so far
  - levels: previous day high / low / close, 20-day high / low, ATR(14)
  - your playbook's levels for the session: PDH / PDL at the prior day's candle body,
    and whether the width (40+ points) makes it a trade day
  - expiry: the nearest weekly, days left, which expiry an entry today would buy
  - the option chain for that expiry: ATM strike, CE and PE premium and IV, the
    ATM straddle (the market's priced move to expiry), put-call ratio by OI,
    max pain, the biggest OI walls (calls above = resistance, puts below =
    support) and today's biggest OI additions
It describes the day; it does not predict it. Writes context.json.

    python3 scan.py
    python3 scan.py --expiry 2026-11-03
    python3 scan.py --json
"""

import argparse
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "lib")]
import niftyopt as N  # noqa: E402


def atr(days, n=14):
    trs = []
    for i in range(1, len(days)):
        h, l, pc = days[i]["h"], days[i]["l"], days[i - 1]["c"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    if not trs:
        return None
    k = trs[-n:]
    return sum(k) / len(k)


def main(argv=None):
    ap = argparse.ArgumentParser(description="NIFTY options market context")
    ap.add_argument("--expiry", help="YYYY-MM-DD (default: the one an entry today would buy)")
    ap.add_argument("--now")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args(argv)
    try:
        cfg = N.config()
        now = N.now_ist(a.now)
        today = now.date()
        dh = N.Dhan()
        ms = N.market_status(now)
        daily = N.daily_bars(dh, today - datetime.timedelta(days=45), today)
        done = [d for d in daily if d["day"] < today]
        if len(done) < 2:
            raise N.NiftyError("not enough daily history from Dhan")
        prev = done[-1]
        last20 = done[-20:]
        tbars = N.index_bars(dh, today, today, 5) if N.trading_day(today)[0] and now.time() >= N.OPEN else []
        tbars = [b for b in tbars if b["t"] + datetime.timedelta(minutes=5) <= now]
        live = N.ltp(dh)["spot"] if not a.now else None
        spot = live or (tbars[-1]["c"] if tbars else prev["c"])
        exps = N.expiries(dh)
        near = [e for e in exps if e >= today]
        trade_exp = datetime.date.fromisoformat(a.expiry) if a.expiry else N.pick_expiry(exps, today, cfg["roll_on_expiry_day"])
        ch = N.chain(dh, trade_exp)
        cs = N.chain_stats(ch, ch["spot"] or spot)
        session = today if N.trading_day(today)[0] else N.next_trading_day(today)
        prior = N.prior_session(dh, session)
    except N.NiftyError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1

    orr = N.opening_range(tbars, today, cfg["or_minutes"]) if tbars else None
    ctx = {
        "at": N.stamp(now), "market": ms["phase"], "spot": spot, "prev": {k: prev[k] for k in ("o", "h", "l", "c")},
        "prev_day": prev["day"].isoformat(), "change": round(spot - prev["c"], 2),
        "change_pct": round(100 * (spot - prev["c"]) / prev["c"], 2),
        "high20": max(d["h"] for d in last20), "low20": min(d["l"] for d in last20),
        "atr14": round(atr(done), 2) if atr(done) else None,
        "today": {"open": tbars[0]["o"], "high": max(b["h"] for b in tbars), "low": min(b["l"] for b in tbars),
                  "gap": round(tbars[0]["o"] - prev["c"], 2)} if tbars else None,
        "opening_range": {"high": orr[0], "low": orr[1], "complete": orr[2] >= cfg["or_minutes"] // 5} if orr else None,
        "expiries": [e.isoformat() for e in near[:4]], "trade_expiry": trade_exp.isoformat(),
        "days_to_expiry": (trade_exp - today).days, "expiry_today": bool(near and near[0] == today),
        "chain": {k: v for k, v in cs.items() if k not in ("atm_ce", "atm_pe")},
        "atm_ce": {k: cs.get("atm_ce", {}).get(k) for k in ("ltp", "bid", "ask", "iv", "delta", "theta", "security_id")},
        "atm_pe": {k: cs.get("atm_pe", {}).get(k) for k in ("ltp", "bid", "ask", "iv", "delta", "theta", "security_id")},
    }
    phi, plo = N.session_levels(prior, cfg["levels"])
    ctx["playbook"] = {"session": session.isoformat(), "pdh": phi, "pdl": plo, "levels": cfg["levels"],
                       "width": round(phi - plo, 2), "trade_day": phi - plo >= cfg["pdh_min_range"],
                       "from": prior["prev_day"], "avg_range": prior["avg_range"],
                       "last_entry": cfg["pdh_last_entry_expiry"] if N.is_expiry_day(session) else cfg["pdh_last_entry"]}
    notes = []
    if ctx["today"]:
        g = ctx["today"]["gap"]
        if ctx["today"]["open"] > prev["h"]:
            notes.append("opened above yesterday's high (gap up %s)" % N.num(g))
        elif ctx["today"]["open"] < prev["l"]:
            notes.append("opened below yesterday's low (gap down %s)" % N.num(-g))
        elif abs(g) >= 0.3 * (ctx["atr14"] or 1e9):
            notes.append("a %s gap of %s points inside yesterday's range" % ("up" if g > 0 else "down", N.num(abs(g))))
    if spot > ctx["high20"]:
        notes.append("above the 20-day high")
    elif spot < ctx["low20"]:
        notes.append("below the 20-day low")
    if cs.get("pcr"):
        notes.append("PCR %.2f (%s)" % (cs["pcr"], "more put OI than call OI" if cs["pcr"] > 1 else "more call OI than put OI"))
    if ctx["expiry_today"]:
        notes.append("today is expiry day: premiums decay fast; entries use %s" % trade_exp)
    ctx["notes"] = notes
    if not a.no_write:
        N.write_json("context.json", ctx)
    if a.json:
        print(json.dumps(ctx, indent=2, default=str))
        return 0

    print("NIFTY 50  %s  %+.2f (%+.2f%%) vs %s close %s   [%s IST, market %s]" % (
        N.num(spot), ctx["change"], ctx["change_pct"], prev["day"].strftime("%a %d %b"), N.num(prev["c"]),
        now.strftime("%H:%M"), ms["phase"]))
    if ctx["today"]:
        t = ctx["today"]
        print("  today    open %s (gap %+.2f), high %s, low %s" % (N.num(t["open"]), t["gap"], N.num(t["high"]), N.num(t["low"])))
    if orr:
        print("  opening range %s - %s%s" % (N.num(orr[1]), N.num(orr[0]), "" if ctx["opening_range"]["complete"] else " (still forming)"))
    print("  levels   prev high %s, low %s | 20-day high %s, low %s | ATR(14) %s" % (
        N.num(prev["h"]), N.num(prev["l"]), N.num(ctx["high20"]), N.num(ctx["low20"]),
        N.num(ctx["atr14"]) if ctx["atr14"] else "-"))
    pb = ctx["playbook"]
    print("  playbook %s: PDH %s / PDL %s (%s of %s), width %s: %s; entries until %s, flat 14:00" % (
        datetime.date.fromisoformat(pb["session"]).strftime("%a %d %b"), N.num(pb["pdh"]), N.num(pb["pdl"]), pb["levels"],
        pb["from"], N.num(pb["width"]), "a trade day" if pb["trade_day"] else "NO-TRADE DAY (under %s)" % cfg["pdh_min_range"],
        pb["last_entry"]))
    print("  expiry   %s (%d days)%s; next %s" % (
        trade_exp.strftime("%a %d %b"), ctx["days_to_expiry"], " - entries roll here from today's expiry" if ctx["expiry_today"] else "",
        ", ".join(datetime.date.fromisoformat(x).strftime("%d %b") for x in ctx["expiries"][1:3])))
    if cs:
        ce, pe = cs["atm_ce"], cs["atm_pe"]
        print("  ATM %g  CE %s (IV %.1f%%)  PE %s (IV %.1f%%)  straddle %s = +/-%.1f%% to expiry" % (
            cs["atm"], N.num(ce.get("ltp") or 0), ce.get("iv") or 0, N.num(pe.get("ltp") or 0), pe.get("iv") or 0,
            N.num(cs["straddle"]), 100 * cs["straddle"] / spot))
        print("  OI       PCR %s, max pain %g" % (cs["pcr"], cs["max_pain"]))
        print("           call walls (resistance) %s" % ", ".join("%g (%s)" % (k, "{:,.0f}".format(v)) for k, v in cs["call_walls"]))
        print("           put walls (support)     %s" % ", ".join("%g (%s)" % (k, "{:,.0f}".format(v)) for k, v in cs["put_walls"]))
        print("           biggest OI added today  %s" % ", ".join("%g%s %s" % (k, sd, "{:+,.0f}".format(d)) for k, sd, d in cs["oi_adds"]))
    for n_ in notes:
        print("  - " + n_)
    print("Context, not a forecast. Next: /trader-entry to watch the opening-range breakout.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
