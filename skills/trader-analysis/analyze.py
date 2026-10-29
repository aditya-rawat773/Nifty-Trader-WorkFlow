#!/usr/bin/env python3
"""Full NIFTY 50 market read for a manual options trader. Standard library only, read-only data.

From Dhan: NIFTY 5-minute bars (and 15-minute, resampled), ~2.5 years of history, the
near-month future (volume, OI, VWAP), the option chain. Computes:

  levels      PDH / PDL / PDC, CPR and pivots, opening range, day high / low, prior week,
              round numbers, OI walls and max pain, VWAP and its bands, grouped by confluence
  trend       5m and 15m structure (swings, BOS / CHoCH), EMA 9 / 21, RSI, ATR, VWAP side,
              futures OI build-up, CPR position, premium / discount of the dealing range
  SMC         fair value gaps, order blocks, equal highs / lows (liquidity), recent sweeps
  patterns    inside bar, NR7, compression, double top / bottom, triangles, tight range
  options     PCR, OI walls, today's OI additions, ATM IV, straddle (priced move)
  odds        at the nearest resistance and support: what happened next in the most similar
              past tests of that kind of level (research/ANALOGS.md, validated walk-forward)

    python3 analyze.py                          # now (completed bars only)
    python3 analyze.py --chart                  # also an HTML chart in ~/dayT/trader/charts/
    python3 analyze.py --json                   # everything as JSON
    python3 analyze.py --now "2026-10-22 11:00" # replay a recent session (no option chain)

It describes; it does not predict or trade. Odds are historical frequencies.
"""

import argparse
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "lib")]
import niftyopt as N  # noqa: E402
import ta  # noqa: E402

STEP = datetime.timedelta(minutes=5)
LIB_VERSION = 1
# research/analogs_validate.py, run 2026-10-23 (pre-registered in research/ANALOGS.md)
VALIDATION = {"skill": 0.023, "ci": (0.009, 0.037), "test_n": 4905, "sessions": 158, "library": "Jul 2024 - Feb 2026",
              "test": "Mar - Oct 2026", "run": "2026-10-23", "display": "knn"}


class AnalysisError(N.NiftyError):
    pass


# ------------------------------------------------------------------ data

def analog_library(hist):
    """Every level-test episode in the history (cached per last history day)."""
    last = max(hist).isoformat()
    c = N.read_json("cache/analog-library.json")
    if c and c.get("through") == last and c.get("version") == LIB_VERSION:
        eps = c["episodes"]
        for e in eps:
            e["day"] = datetime.date.fromisoformat(e["day"])
            e["t"] = datetime.datetime.fromisoformat(e["t"])
        return eps
    sys.stderr.write("building the analog library from %d sessions (once a day, ~20 s)...\n" % len(hist))
    eps = ta.episodes(hist)
    N.write_json("cache/analog-library.json", {"through": last, "version": LIB_VERSION, "episodes": [
        dict(e, day=e["day"].isoformat(), t=e["t"].isoformat()) for e in eps]})
    return eps


def load(dh, now, live):
    day = now.date()
    hist = {d: v for d, v in N.history_5m(dh).items() if d < day}
    if len(hist) < 30:
        raise AnalysisError("not enough history from Dhan")
    today = []
    if N.trading_day(day)[0] and now.time() >= N.OPEN:
        allb = [b for b in N.index_bars(dh, day, day, 5) if N.OPEN <= b["t"].time() < N.CLOSE]
        today = [b for b in allb if b["t"] + STEP <= now]
        forming = next((b for b in allb if b["t"] <= now < b["t"] + STEP), None)
    else:
        forming = None
    pre_open = not today
    sess = day if not pre_open else max(hist)
    if pre_open:                                   # read the last session as of its close
        today = hist[sess]
        hist = {d: v for d, v in hist.items() if d < sess}
    prev_day = max(hist)
    sid, fexp = N.nifty_future(dh, sess)
    fb = N.intraday(dh, sid, N.FNO_SEG, "FUTIDX", prev_day, sess, 5, oi=True)
    fb = [b for b in fb if N.OPEN <= b["t"].time() < N.CLOSE and (b["t"] + STEP <= now or pre_open)]
    fut_prev = [b for b in fb if b["t"].date() == prev_day]
    fut_today = [b for b in fb if b["t"].date() == sess]
    d = {"day": day, "session": sess, "pre_open": pre_open, "hist": hist, "today": today, "forming": forming,
         "prev_day": prev_day, "fut_id": sid, "fut_expiry": fexp, "fut_prev": fut_prev, "fut_today": fut_today,
         "spot": None, "fut_q": None, "chain": None}
    if live:
        d["spot"] = N.ltp(dh)["spot"]
        d["fut_q"] = N.quotes(dh, [sid]).get(sid)
        exps = N.expiries(dh)
        cfg = N.config()
        exp = N.pick_expiry(exps, day if N.trading_day(day)[0] else N.next_trading_day(day), cfg["roll_on_expiry_day"])
        d["chain"] = N.chain(dh, exp)
        d["chain_expiry"] = exp
    return d


# ------------------------------------------------------------------ analysis

def frame(bars):
    """Indicators and structure for one timeframe."""
    closes = [b["c"] for b in bars]
    atrs = ta.atr(bars)
    sw = ta.swings(bars, 2)
    events, trend = ta.structure(bars, sw)
    st, hs, ls = ta.swing_trend(sw, len(bars) - 1)
    e9, e21 = ta.ema(closes, 9), ta.ema(closes, 21)
    r = ta.rsi(closes)
    return {"bars": bars, "atr": atrs, "swings": sw, "events": events, "trend": trend, "swing_trend": st,
            "ema9": e9[-1], "ema21": e21[-1], "ema21_series": e21, "rsi": r[-1], "close": closes[-1],
            "fvgs": ta.fvgs(bars, atrs), "obs": ta.order_blocks(bars, events, atrs),
            "patterns": ta.patterns(bars, sw, atrs)}


def oi_buildup(dp, doi):
    if dp >= 0 and doi >= 0:
        return "long build-up"
    if dp < 0 and doi >= 0:
        return "short build-up"
    if dp >= 0 and doi < 0:
        return "short covering"
    return "long unwinding"


def analyse(d, cfg):
    hist, today = d["hist"], d["today"]
    ds = sorted(hist)
    pre = d["pre_open"]
    ref = today if pre else hist[d["prev_day"]]     # pre-open: yesterday's levels are today's PDH / PDL
    ph, pl, pc = max(b["h"] for b in ref), min(b["l"] for b in ref), ref[-1]["c"]
    days_all = dict(hist)
    days_all[d["session"]] = today
    datr = ta.daily_atr(days_all)[d["session"]]
    last = today[-1]
    spot = d["spot"] if d["spot"] and not d["pre_open"] else last["c"]
    ref_day = d["session"] if pre else d["prev_day"]
    out = {"session": d["session"].isoformat(), "pre_open": pre, "as_of": N.stamp(last["t"] + STEP),
           "for_day": d["day"].isoformat(), "spot": spot,
           "prev": {"day": ref_day.isoformat(), "h": ph, "l": pl, "c": pc},
           "change": round(spot - (hist[d["prev_day"]][-1]["c"]), 2), "datr": round(datr, 2),
           "change_vs": {"day": d["prev_day"].isoformat(), "c": hist[d["prev_day"]][-1]["c"]}}
    dh_, dl_ = max(b["h"] for b in today), min(b["l"] for b in today)
    out["day"] = {"open": today[0]["o"], "high": dh_, "low": dl_, "range": round(dh_ - dl_, 2),
                  "range_atr": round((dh_ - dl_) / datr, 2)}
    orr = (max(b["h"] for b in today[:3]), min(b["l"] for b in today[:3])) if len(today) >= 3 else None
    out["opening_range"] = {"high": orr[0], "low": orr[1]} if orr else None
    if d["forming"]:
        f = d["forming"]
        out["forming"] = {"t": N.stamp(f["t"]), "o": f["o"], "h": f["h"], "l": f["l"], "c": f["c"]}

    # frames: 5m = last 2 sessions + today, 15m = last 6 sessions + today
    b5 = [b for x in ds[-2:] for b in hist[x]] + today
    b15 = ta.resample([b for x in ds[-6:] for b in hist[x]] + today, 15)
    f5, f15 = frame(b5), frame(b15)
    out["tf"] = {}
    for name, f in (("5m", f5), ("15m", f15)):
        ev = f["events"][-1] if f["events"] else None
        out["tf"][name] = {"trend": f["trend"], "swings": f["swing_trend"], "ema9": round(f["ema9"], 2),
                           "ema21": round(f["ema21"], 2), "rsi": round(f["rsi"], 1) if f["rsi"] else None,
                           "atr": round(f["atr"][-1], 2),
                           "last_event": {"kind": ev["kind"], "dir": ev["dir"], "level": ev["level"],
                                          "t": N.stamp(ev["t"])} if ev else None,
                           "events_today": [{"kind": e["kind"], "dir": e["dir"], "level": e["level"], "t": N.stamp(e["t"])}
                                            for e in f["events"] if e["t"].date() == d["session"]][-4:],
                           "patterns": f["patterns"]}

    # pivots and CPR from the prior session
    P = (ph + pl + pc) / 3
    BC = (ph + pl) / 2
    TC = 2 * P - BC
    piv = {"P": P, "TC": max(TC, BC), "BC": min(TC, BC), "R1": 2 * P - pl, "S1": 2 * P - ph,
           "R2": P + (ph - pl), "S2": P - (ph - pl)}
    out["cpr"] = {k: round(v, 2) for k, v in piv.items()}
    out["cpr"]["width_pct"] = round(100 * (piv["TC"] - piv["BC"]) / P, 3)
    out["cpr"]["position"] = "above" if spot > piv["TC"] else "below" if spot < piv["BC"] else "inside"

    # futures: VWAP, basis, OI build-up
    ft = d["fut_today"]
    fut = {}
    if ft:
        vw, sd = ta.vwap(ft)[-1]
        fl = (d["fut_q"] or {}).get("ltp") or ft[-1]["c"]
        basis = fl - spot
        fut = {"id": d["fut_id"], "expiry": d["fut_expiry"].isoformat(), "ltp": fl, "basis": round(basis, 2),
               "vwap": round(vw, 2), "sd": round(sd, 2), "atp": (d["fut_q"] or {}).get("atp"),
               "vwap_spot": round(vw - basis, 2), "bands_spot": {k: round(vw - basis + m * sd, 2) for k, m in
                                                                 (("+2sd", 2), ("+1sd", 1), ("-1sd", -1), ("-2sd", -2))},
               "vs_vwap": "above" if fl > vw else "below", "vs_vwap_sd": round((fl - vw) / sd, 2) if sd else None}
        fp = d["fut_prev"]
        if fp:
            dp, doi = fl - fp[-1]["c"], ft[-1]["oi"] - fp[-1]["oi"]
            fut["session"] = {"price": round(dp, 2), "oi": int(doi), "read": oi_buildup(dp, doi), "oi_now": int(ft[-1]["oi"])}
        if len(ft) >= 7:
            dp6, doi6 = ft[-1]["c"] - ft[-7]["c"], ft[-1]["oi"] - ft[-7]["oi"]
            fut["last_30m"] = {"price": round(dp6, 2), "oi": int(doi6), "read": oi_buildup(dp6, doi6)}
        vols = [b["v"] for b in ft]
        if len(vols) >= 4:
            avg = sum(vols[:-1]) / len(vols[:-1])
            fut["last_bar_volume_x"] = round(vols[-1] / avg, 2) if avg else None
        fut["vwap_series_spot"] = [(N.stamp(b["t"]), round(v - basis, 2)) for b, (v, _) in zip(ft, ta.vwap(ft))]
    out["futures"] = fut

    # option chain
    opt = {}
    if d["chain"]:
        cs = N.chain_stats(d["chain"], d["chain"]["spot"] or spot)
        atm_k = cs.get("atm")
        near = []
        for k in sorted(d["chain"]["rows"]):
            if atm_k and abs(k - atm_k) <= 2 * N.STRIKE_STEP:
                r = d["chain"]["rows"][k]
                near.append({"strike": k, "ce_oi_chg": (r.get("CE") or {}).get("oi", 0) - (r.get("CE") or {}).get("prev_oi", 0),
                             "pe_oi_chg": (r.get("PE") or {}).get("oi", 0) - (r.get("PE") or {}).get("prev_oi", 0)})
        opt = {"expiry": d["chain_expiry"].isoformat(), "pcr": cs.get("pcr"), "max_pain": cs.get("max_pain"),
               "call_walls": cs.get("call_walls"), "put_walls": cs.get("put_walls"), "oi_adds": cs.get("oi_adds"),
               "atm": atm_k, "atm_ce": {k: cs["atm_ce"].get(k) for k in ("ltp", "iv", "delta")},
               "atm_pe": {k: cs["atm_pe"].get(k) for k in ("ltp", "iv", "delta")}, "straddle": cs.get("straddle"),
               "near_atm_oi_change": near}
    out["options"] = opt

    # smart-money concepts (5m and 15m), only zones near price that still matter
    win = 1.0 * datr
    zones = []
    for name, f in (("5m", f5), ("15m", f15)):
        for z in f["fvgs"]:
            if z["state"] != "filled" and abs((z["top"] + z["bottom"]) / 2 - spot) <= win:
                zones.append({"tf": name, "kind": "FVG", "dir": z["dir"], "top": z["top"], "bottom": z["bottom"],
                              "state": z["state"], "t": N.stamp(z["t"])})
        for z in f["obs"]:
            if z["state"] != "broken" and abs((z["top"] + z["bottom"]) / 2 - spot) <= win:
                zones.append({"tf": name, "kind": "OB", "dir": z["dir"], "top": z["top"], "bottom": z["bottom"],
                              "state": z["state"], "t": N.stamp(z["t"]), "from": z["from"]})
    mid = lambda z: (z["top"] + z["bottom"]) / 2
    up = sorted((z for z in zones if mid(z) > spot), key=mid)[:4]
    dn = sorted((z for z in zones if mid(z) <= spot), key=mid, reverse=True)[:4]
    zones = sorted(up + dn, key=lambda z: -mid(z))
    extra = [(ph, "PDH", "H"), (pl, "PDL", "L")]
    pools5, sweeps5 = ta.liquidity(f5["bars"], f5["swings"], extra)
    pools15, sweeps15 = ta.liquidity(f15["bars"], f15["swings"], extra, recent=3)
    pools = [dict(p, tf="5m") for p in pools5 if abs(p["level"] - spot) <= win] + \
            [dict(p, tf="15m") for p in pools15 if abs(p["level"] - spot) <= win]
    pu = sorted((p for p in pools if p["level"] > spot), key=lambda p: p["level"])[:3]
    pd = sorted((p for p in pools if p["level"] <= spot), key=lambda p: -p["level"])[:3]
    pools = pu + pd
    sweeps = [dict(s, tf="5m") for s in sweeps5] + [dict(s, tf="15m") for s in sweeps15]
    hs = [s for s in f15["swings"] if s["kind"] == "H" and s["known"] <= len(f15["bars"]) - 1]
    ls = [s for s in f15["swings"] if s["kind"] == "L" and s["known"] <= len(f15["bars"]) - 1]
    dr = None
    if hs and ls:
        hi, lo = hs[-1]["price"], ls[-1]["price"]
        if hi > lo:
            pos = (spot - lo) / (hi - lo)
            dr = {"high": hi, "low": lo, "position": round(pos, 2),
                  "zone": "premium" if pos > 0.5 else "discount", "equilibrium": round((hi + lo) / 2, 2)}
    out["smc"] = {"zones": zones, "liquidity": [dict(p, t1=N.stamp(p["t1"]), t2=N.stamp(p["t2"])) for p in pools],
                  "sweeps": [dict(s, t=N.stamp(s["t"])) for s in sweeps], "dealing_range": dr}

    # levels, grouped by confluence
    lv = [("PDH", ph), ("PDL", pl), ("PDC", pc), ("CPR TC", piv["TC"]), ("CPR BC", piv["BC"]), ("pivot P", P),
          ("R1", piv["R1"]), ("S1", piv["S1"]), ("R2", piv["R2"]), ("S2", piv["S2"])]
    if not pre:
        lv += [("day high", dh_), ("day low", dl_)]
        if orr:
            lv += [("OR high", orr[0]), ("OR low", orr[1])]
    wk = (d["session"] - datetime.timedelta(days=7)).isocalendar()[:2]
    pw = [b for x in ds if x.isocalendar()[:2] == wk for b in hist[x]]
    if pw:
        lv += [("prev week high", max(b["h"] for b in pw)), ("prev week low", min(b["l"] for b in pw))]
    base = int(spot // 100) * 100
    lv += [("round %d" % x, float(x)) for x in range(base - 300, base + 400, 100)]
    if opt:
        for k, oi in opt["call_walls"][:2]:
            lv.append(("CE OI wall %s" % lakh(oi), float(k)))
        for k, oi in opt["put_walls"][:2]:
            lv.append(("PE OI wall %s" % lakh(oi), float(k)))
        if opt["max_pain"]:
            lv.append(("max pain", float(opt["max_pain"])))
    if fut:
        lv.append(("VWAP", fut["vwap_spot"]))
        lv += [("VWAP %s" % k, v) for k, v in fut["bands_spot"].items()]
    lv += [("15m swing high", s["price"]) for s in hs[-3:]] + [("15m swing low", s["price"]) for s in ls[-3:]]
    lv += [(p["kind"] + " (" + p["tf"] + ")", p["level"]) for p in pools]
    lv = [(k, v) for k, v in lv if abs(v - spot) <= 1.2 * datr]
    out["levels"] = group_levels(lv, spot, max(5.0, 0.03 * datr), datr)

    # odds at the nearest analog levels
    out["odds"] = odds(d, days_all, today, spot, datr, (ph, pl), f5)

    # leaning (a tally, not a probability)
    out["read"] = leaning(out, spot)
    return out, {"b5": b5, "f5": f5, "f15": f15}


def lakh(x):
    return ("%.1f cr" % (x / 1e7)) if abs(x) >= 1e7 else ("%.1f L" % (x / 1e5))


def group_levels(lv, spot, tol, datr):
    lv = sorted(lv, key=lambda kv: kv[1])
    groups = []
    for k, v in lv:
        if groups and v - groups[-1]["hi"] <= tol:
            g = groups[-1]
            g["labels"].append(k)
            g["hi"] = v
            g["values"].append(v)
        else:
            groups.append({"labels": [k], "lo": v, "hi": v, "values": [v]})
    out = []
    for g in groups:
        mid = sum(g["values"]) / len(g["values"])
        out.append({"level": round(mid, 2), "labels": g["labels"], "dist": round(mid - spot, 2),
                    "dist_atr": round((mid - spot) / datr, 2), "confluence": len(g["labels"])})
    return out


def odds(d, days_all, today, spot, datr, prev_hl, f5):
    """Historical-analog outcomes at the nearest resistance and support (research/ANALOGS.md)."""
    hist = d["hist"]
    lib = analog_library(hist)
    if not lib:
        return {}
    zs = ta.zstats([e for e in lib])
    series = ta.build_series(days_all)
    C = today[-1]["c"]
    res = {}
    for side in ("R", "S"):
        if d["pre_open"]:                          # today's candidates: yesterday's high / low, swings, round numbers
            kind_sw = "H" if side == "R" else "L"
            recent = [s["price"] for s in f5["swings"] if s["kind"] == kind_sw and s["known"] <= len(f5["bars"]) - 1][-3:]
            hl = (max(b["h"] for b in today), min(b["l"] for b in today))
            lvl = ta.nearest_level(side, C, ta.candidates(side, C, [], 0, hl, recent), datr)
            q = {"type": lvl[0], "level": lvl[1], "testing": False, "f": None} if lvl else None
        else:
            q = ta.live_query(side, hist[d["prev_day"]], today, datr, series)
        if not q:
            continue
        kind, L, testing, f = q["type"], q["level"], q["testing"], q["f"]
        base = ta.base_rates(lib, side, kind)
        r = {"type": kind, "level": L, "dist": round(L - C, 2), "dist_atr": round((L - C) / datr, 2),
             "testing_now": testing, "base": base}
        tm = today[-1]["t"].time()
        if f and VALIDATION["display"] == "knn" and datetime.time(9, 30) <= tm <= datetime.time(14, 55):
            near = nearest(lib, side, kind, f, zs)
            n = len(near)
            days_used = len({e["day"] for e in near})
            p = {oc: sum(1 for e in near if e["outcome"] == oc) / n for oc in ta.OUTCOMES}
            r["knn"] = {"n": n, "p": p, "distinct_days": days_used,
                        "pullback_hold": sum(1 for e in near if e["outcome"] == "hold" and e["pullback"]) / n,
                        "ci": {oc: ta.wilson(round(p[oc] * days_used), days_used) for oc in ta.OUTCOMES},
                        "examples": [(N.stamp(e["t"]), e["outcome"]) for e in near[:5]]}
        else:
            r["knn"] = None
            r["why_base_only"] = ("before the session (time-of-day features do not apply)" if d["pre_open"]
                                  else "outside 09:30-14:55, where the library has no episodes" if f
                                  else "not enough bars for the features")
        r["names"] = ta.NAMES[side]
        res[side] = r
    res["validation"] = VALIDATION
    return res


def nearest(lib, side, kind, f, zs, k=150):
    m, sd = zs
    q = [(f[i] - m[i]) / sd[i] for i in range(5)]
    sel = sorted(((sum(((e["f"][i] - m[i]) / sd[i] - q[i]) ** 2 for i in range(5)), n, e)
                  for n, e in enumerate(lib) if e["side"] == side and e["type"] == kind), key=lambda x: (x[0], x[1]))
    return [e for _, _, e in sel[:k]]


def leaning(out, spot):
    f = []
    fut = out["futures"]
    if fut:
        f.append(("price vs VWAP", 1 if fut["vs_vwap"] == "above" else -1))
        if fut.get("session"):
            r = fut["session"]["read"]
            f.append(("futures OI: " + r, 1 if r in ("long build-up", "short covering") else -1))
    for tf in ("5m", "15m"):
        x = out["tf"][tf]
        f.append(("%s EMA 9 vs 21" % tf, 1 if x["ema9"] > x["ema21"] else -1))
        if x["trend"]:
            f.append(("%s structure (%s)" % (tf, (x["last_event"] or {}).get("kind", "")), 1 if x["trend"] == "up" else -1))
    rsi15 = out["tf"]["15m"]["rsi"]
    if rsi15 is not None and (rsi15 > 55 or rsi15 < 45):
        f.append(("15m RSI %.0f" % rsi15, 1 if rsi15 > 55 else -1))
    if out["cpr"]["position"] != "inside":
        f.append(("price %s CPR" % out["cpr"]["position"], 1 if out["cpr"]["position"] == "above" else -1))
    bull = [k for k, v in f if v > 0]
    bear = [k for k, v in f if v < 0]
    lean = "bullish" if len(bull) - len(bear) >= 2 else "bearish" if len(bear) - len(bull) >= 2 else "mixed"
    return {"lean": lean, "bull": bull, "bear": bear}


# ------------------------------------------------------------------ report

def pct(x):
    return "%2.0f%%" % (100 * x)


def report(o):
    L = []
    num = N.num
    if o["pre_open"]:
        L.append("NIFTY 50 pre-open read for %s, from the %s session (closed %s IST)" % (o["for_day"], o["session"], o["as_of"][11:16]))
    else:
        L.append("NIFTY 50 analysis, %s IST" % o["as_of"][:16])
    fut = o["futures"]
    line = "  spot %s (%+.2f vs %s close %s)" % (num(o["spot"]), o["change"], o["change_vs"]["day"], num(o["change_vs"]["c"]))
    if fut:
        line += " | future %s (basis %+.1f) | VWAP %s fut = %s spot%s" % (
            num(fut["ltp"]), fut["basis"], num(fut["vwap"]), num(fut["vwap_spot"]),
            " [exchange ATP %s]" % num(fut["atp"]) if fut.get("atp") else "")
    L.append(line)
    dy = o["day"]
    L.append("  %s %s-%s (%s pts = %.2f of the %s daily ATR)%s%s" % (
        "last session" if o["pre_open"] else "day",
        num(dy["low"]), num(dy["high"]), num(dy["range"]), dy["range_atr"], num(o["datr"]),
        " | opening range %s-%s" % (num(o["opening_range"]["low"]), num(o["opening_range"]["high"]))
        if o["opening_range"] and not o["pre_open"] else "",
        " | forming bar %s: %s" % (o["forming"]["t"][11:16], num(o["forming"]["c"])) if o.get("forming") else ""))

    L.append("\nLEVELS (spot; one line per confluence zone)")
    above = [g for g in o["levels"] if g["dist"] > 0][:7]
    below = [g for g in o["levels"] if g["dist"] <= 0][::-1][:7]
    for g in above[::-1]:
        L.append("  above %10s  %-52s %+8.2f (%+.2f ATR)" % (num(g["level"]), ", ".join(g["labels"])[:52], g["dist"], g["dist_atr"]))
    L.append("  ----- %10s  price" % num(o["spot"]))
    for g in below:
        L.append("  below %10s  %-52s %+8.2f (%+.2f ATR)" % (num(g["level"]), ", ".join(g["labels"])[:52], g["dist"], g["dist_atr"]))

    L.append("\nTREND AND MOMENTUM")
    for tf in ("15m", "5m"):
        x = o["tf"][tf]
        ev = x["last_event"]
        L.append("  %-3s %s; last %s; EMA9 %s %s EMA21 %s; RSI %s; ATR %s" % (
            tf, x["swings"], "%s %s at %s (%s)" % (ev["kind"], ev["dir"], num(ev["level"]), ev["t"][5:16]) if ev else "break: none",
            num(x["ema9"]), ">" if x["ema9"] > x["ema21"] else "<", num(x["ema21"]),
            "%.0f" % x["rsi"] if x["rsi"] else "-", num(x["atr"])))
    if fut:
        L.append("  VWAP: future %s VWAP by %s (%s sd); bands (spot) +1sd %s, -1sd %s, +2sd %s, -2sd %s" % (
            fut["vs_vwap"], num(abs(fut["ltp"] - fut["vwap"])), fut["vs_vwap_sd"], num(fut["bands_spot"]["+1sd"]),
            num(fut["bands_spot"]["-1sd"]), num(fut["bands_spot"]["+2sd"]), num(fut["bands_spot"]["-2sd"])))
        if fut.get("session"):
            s = fut["session"]
            L.append("  futures OI: session %s (price %+.1f, OI %s, now %s)%s%s" % (
                s["read"], s["price"], lakh(s["oi"]), lakh(s["oi_now"]),
                "; last 30 min %s (price %+.1f, OI %s)" % (fut["last_30m"]["read"], fut["last_30m"]["price"],
                                                           lakh(fut["last_30m"]["oi"])) if fut.get("last_30m") else "",
                "; last bar volume %.1fx average" % fut["last_bar_volume_x"] if fut.get("last_bar_volume_x") else ""))
    c = o["cpr"]
    L.append("  CPR %s-%s (width %.2f%%: %s), price %s it; pivots R1 %s S1 %s" % (
        num(c["BC"]), num(c["TC"]), c["width_pct"], "narrow; traders read that as a trending day (untested here)"
        if c["width_pct"] < 0.1 else "wide; traders read that as a range day (untested here)" if c["width_pct"] > 0.3
        else "normal", c["position"], num(c["R1"]), num(c["S1"])))
    dr = o["smc"]["dealing_range"]
    if dr:
        L.append("  dealing range (15m swings) %s-%s: price in %s (%.0f%%), equilibrium %s" % (
            num(dr["low"]), num(dr["high"]), dr["zone"], 100 * dr["position"], num(dr["equilibrium"])))

    L.append("\nSMART MONEY CONCEPTS")
    sm = o["smc"]
    if sm["zones"]:
        for z in sm["zones"]:
            L.append("  %-3s %s %s %s-%s (%s, %s%s)" % (z["tf"], z["dir"], z["kind"], num(z["bottom"]), num(z["top"]),
                                                     z["state"], z["t"][5:16], ", from a " + z["from"] if z.get("from") else ""))
    else:
        L.append("  no unfilled FVG or unbroken order block within 1.5 daily ATR")
    for p in sm["liquidity"]:
        L.append("  liquidity: %s at %s (%s, untaken)" % (p["kind"], num(p["level"]), p["tf"]))
    for s in sm["sweeps"]:
        L.append("  sweep: %s of the %s %s at %s (%s)" % (s["kind"], s["of"], num(s["level"]), s["t"][11:16], s["tf"]))

    L.append("\nPATTERNS")
    found = False
    for tf in ("15m", "5m"):
        for p in o["tf"][tf]["patterns"]:
            found = True
            L.append("  %-3s %s: %s" % (tf, p["name"], p["detail"]))
    if not found:
        L.append("  none of the mechanical patterns on the latest bars")

    op = o["options"]
    if op:
        L.append("\nOPTIONS (%s expiry)" % op["expiry"])
        L.append("  PCR %s, max pain %s, ATM %g: CE %s (IV %.1f) / PE %s (IV %.1f), straddle %s = +/-%.1f%%" % (
            op["pcr"], op["max_pain"], op["atm"], num(op["atm_ce"]["ltp"] or 0), op["atm_ce"]["iv"] or 0,
            num(op["atm_pe"]["ltp"] or 0), op["atm_pe"]["iv"] or 0, num(op["straddle"]), 100 * op["straddle"] / o["spot"]))
        L.append("  call walls %s | put walls %s" % (
            ", ".join("%g (%s)" % (k, lakh(v)) for k, v in op["call_walls"]),
            ", ".join("%g (%s)" % (k, lakh(v)) for k, v in op["put_walls"])))
        L.append("  OI change near ATM: %s" % ", ".join("%g CE %s / PE %s" % (x["strike"], lakh(x["ce_oi_chg"]), lakh(x["pe_oi_chg"]))
                                                    for x in op["near_atm_oi_change"]))

    od = o["odds"]
    L.append("\nODDS AT THE NEAREST LEVELS (what happened in the next 60 min after past tests)")
    for side, word in (("R", "resistance"), ("S", "support")):
        r = od.get(side)
        if not r:
            continue
        L.append("  %s %s (%s), %+.2f pts (%+.2f ATR): %s" % (
            word, num(r["level"]), r["type"], r["dist"], r["dist_atr"],
            "being tested now" if r["testing_now"] else "odds apply if price gets there" + (
                "" if o["pre_open"] else " with today's conditions")))
        b, k = r["base"], r.get("knn")
        if k:
            L.append("    %d most similar past tests (from %d sessions)  vs  all %d past tests of a %s" % (
                k["n"], k["distinct_days"], b["n"], r["type"]))
        else:
            L.append("    all %d past tests of a %s (base rate only: %s)" % (b["n"], r["type"], r.get("why_base_only")))
        for oc in ta.OUTCOMES:
            if k:
                lo, hi = k["ci"][oc]
                L.append("      %-26s %s  (95%% CI %2.0f-%2.0f%%)   base %s" % (r["names"][oc], pct(k["p"][oc]), 100 * lo, 100 * hi, pct(b["p"][oc])))
            else:
                L.append("      %-26s %s" % (r["names"][oc], pct(b["p"][oc])))
        L.append("      %-26s %s%s" % ("of which pullback first", pct((k or b)["pullback_hold"]),
                                       "   base %s" % pct(b["pullback_hold"]) if k else ""))
    v = od.get("validation") or VALIDATION
    L.append("  model check: walk-forward Brier skill %+.1f%% over base rates (95%% CI %+.1f to %+.1f%%, %d tests on %d sessions, %s):"
             " real but small, so treat the odds as context" % (100 * v["skill"], 100 * v["ci"][0], 100 * v["ci"][1],
                                                                v["test_n"], v["sessions"], v["test"]))
    if od.get("R", {}).get("testing_now") and od.get("S", {}).get("testing_now"):
        L.append("  both sides are within 0.10 ATR of the last bar: price is sitting between two close levels")

    rd = o["read"]
    L.append("\nREAD (a tally of the signals above, not a forecast): %s" % rd["lean"].upper())
    L.append("  for the bulls: %s" % (", ".join(rd["bull"]) or "-"))
    L.append("  for the bears: %s" % (", ".join(rd["bear"]) or "-"))
    for line in scenarios(o):
        L.append("  " + line)
    L.append("\nHistorical frequencies, not predictions. The 23 Oct backtests found no tradeable edge in ORB / PDH-PDL setups.")
    return "\n".join(L)


def scenarios(o):
    num = N.num
    od = o["odds"]
    out = []
    datr = o["datr"]
    ups = [g for g in o["levels"] if g["dist"] > 0]
    dns = [g for g in o["levels"] if g["dist"] < 0][::-1]
    if od.get("R"):
        R = od["R"]["level"]
        nxt = [g for g in ups if g["level"] > R + 0.05 * datr][:2]
        out.append("breakout: a 5m close above %s (the %s + 0.05 ATR) -> %s; it fails on a close back below %s" % (
            num(R + 0.05 * datr), od["R"]["type"], ", ".join("%s (%s)" % (num(g["level"]), g["labels"][0]) for g in nxt) or "-",
            num(R)))
    if od.get("S"):
        S = od["S"]["level"]
        nxt = [g for g in dns if g["level"] < S - 0.05 * datr][:2]
        out.append("breakdown: a 5m close below %s (the %s - 0.05 ATR) -> %s; it fails on a close back above %s" % (
            num(S - 0.05 * datr), od["S"]["type"], ", ".join("%s (%s)" % (num(g["level"]), g["labels"][0]) for g in nxt) or "-",
            num(S)))
    if od.get("R") and od.get("S"):
        out.append("between them: %s to %s is %s pts (%.2f ATR) of room; a rejection at one side points to the other" % (
            num(od["S"]["level"]), num(od["R"]["level"]), num(od["R"]["level"] - od["S"]["level"]),
            (od["R"]["level"] - od["S"]["level"]) / datr))
    return out


# ------------------------------------------------------------------ chart

def chart(o, frames, path):
    """A plain SVG candlestick chart (today, plus the prior session's last hour) with levels and zones."""
    bars = [b for b in frames["b5"] if b["t"].date().isoformat() == o["session"]]
    prevb = [b for b in frames["b5"] if b["t"].date().isoformat() != o["session"]][-12:]
    bars = prevb + bars
    if not bars:
        return None
    W, H, padl, padr, padt, padb = 1180, 620, 70, 260, 30, 40
    lo = min(b["l"] for b in bars)
    hi = max(b["h"] for b in bars)
    for g in o["levels"]:
        if abs(g["dist_atr"]) <= 0.6:
            lo, hi = min(lo, g["level"]), max(hi, g["level"])
    span = (hi - lo) or 1
    lo -= span * 0.04
    hi += span * 0.04
    n = len(bars)
    cw = (W - padl - padr) / max(n, 1)
    y = lambda p: padt + (hi - p) / (hi - lo) * (H - padt - padb)
    x = lambda i: padl + (i + 0.5) * cw
    s = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" font-family="-apple-system,Segoe UI,sans-serif" font-size="11">' % (W, H),
         '<rect width="100%" height="100%" fill="var(--bg)"/>']
    labels = []
    for z in o["smc"]["zones"]:
        if z["bottom"] > hi or z["top"] < lo:
            continue
        col = "var(--bull)" if z["dir"] == "bull" else "var(--bear)"
        s.append('<rect x="%d" y="%.1f" width="%d" height="%.1f" fill="%s" opacity="0.13"/>' % (
            padl, y(z["top"]), W - padl - padr, max(1, y(z["bottom"]) - y(z["top"])), col))
        labels.append((y(z["top"]) + 10, col, "%s %s %s %s-%s" % (z["tf"], z["dir"], z["kind"], N.num(z["bottom"]), N.num(z["top"]))))
    for g in o["levels"]:
        if not lo <= g["level"] <= hi:
            continue
        s.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke="var(--lvl)" stroke-dasharray="4 3" stroke-width="%s"/>' % (
            padl, W - padr, y(g["level"]), y(g["level"]), "1.6" if g["confluence"] > 1 else "0.8"))
        labels.append((y(g["level"]) + 4, "var(--fg)", "%s  %s" % (N.num(g["level"]), ", ".join(g["labels"])[:34])))
    labels.sort(key=lambda t: t[0])
    last_y = -1e9
    for yy, col, text in labels:                  # keep the right-hand labels from overlapping
        yy = max(yy, last_y + 12)
        last_y = yy
        s.append('<text x="%d" y="%.1f" fill="%s">%s</text>' % (W - padr + 6, yy, col, text))
    vs = dict(o["futures"].get("vwap_series_spot") or [])
    pts = ["%.1f,%.1f" % (x(i), y(vs[N.stamp(b["t"])])) for i, b in enumerate(bars) if N.stamp(b["t"]) in vs]
    if pts:
        s.append('<polyline points="%s" fill="none" stroke="var(--vwap)" stroke-width="1.6"/>' % " ".join(pts))
    for i, b in enumerate(bars):
        up = b["c"] >= b["o"]
        col = "var(--bull)" if up else "var(--bear)"
        s.append('<line x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" stroke="%s"/>' % (x(i), x(i), y(b["h"]), y(b["l"]), col))
        top, bot = max(b["o"], b["c"]), min(b["o"], b["c"])
        s.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s"/>' % (
            x(i) - cw * 0.35, y(top), cw * 0.7, max(1, y(bot) - y(top)), col))
        if i % 12 == 0:
            s.append('<text x="%.1f" y="%d" fill="var(--muted)" text-anchor="middle">%s</text>' % (x(i), H - 14, b["t"].strftime("%H:%M")))
    times = {b["t"]: i for i, b in enumerate(bars)}
    for e in frames["f5"]["events"]:
        if e["t"] in times:
            i = times[e["t"]]
            s.append('<text x="%.1f" y="%.1f" fill="var(--fg)" text-anchor="middle" font-weight="600">%s</text>' % (
                x(i), y(e["level"]) - 4, e["kind"]))
    for k in range(5):
        p = lo + (hi - lo) * k / 4
        s.append('<text x="%d" y="%.1f" fill="var(--muted)" text-anchor="end">%s</text>' % (padl - 6, y(p) + 4, N.num(p)))
    s.append("</svg>")
    css = (":root{--bg:#ffffff;--fg:#1d2433;--muted:#6b7280;--bull:#0f9d58;--bear:#d93025;--lvl:#7c8597;--vwap:#7b4dff}"
           "@media (prefers-color-scheme:dark){:root{--bg:#121417;--fg:#e6e8eb;--muted:#9aa1ab;--bull:#34c27a;"
           "--bear:#ff6b5e;--lvl:#8b93a3;--vwap:#a58bff}}"
           "body{margin:0;padding:16px;background:var(--bg);color:var(--fg);font-family:-apple-system,Segoe UI,sans-serif}"
           "pre{white-space:pre-wrap;font-size:12px;line-height:1.45}svg{width:100%;height:auto}")
    page = ('<!doctype html><html><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"><title>NIFTY Analysis</title>'
            "<style>" + css + "</style></head><body><h3>NIFTY 50, 5-minute, " + o["as_of"] + " IST</h3>"
            '<p style="color:var(--muted)">candles, VWAP (purple, spot terms), levels (dashed, thicker = confluence), '
            "FVG / order-block zones (shaded)</p>" + "\n".join(s) +
            "<pre>" + report(o).replace("&", "&amp;").replace("<", "&lt;") + "</pre></body></html>")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(page)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description="Full NIFTY technical read (levels, trend, SMC, patterns, options, odds)")
    ap.add_argument("--now", help="replay a recent session at this IST time (no option chain)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--chart", action="store_true", help="also write an HTML chart")
    a = ap.parse_args(argv)
    try:
        cfg = N.config()
        now = N.now_ist(a.now)
        dh = N.Dhan()
        d = load(dh, now, live=not a.now)
        o, frames = analyse(d, cfg)
    except N.NiftyError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    N.write_json("analysis.json", o)
    if a.json:
        print(json.dumps(o, indent=2, default=str))
    else:
        print(report(o))
    if a.chart:
        p = chart(o, frames, N.path("charts/analysis-%s.html" % now.strftime("%Y%m%d-%H%M")))
        print("\nchart: %s" % p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
