#!/usr/bin/env python3
"""NIFTY level desk: a full technical read at ONE level the user names. Standard library only,
read-only data. It never picks levels itself.

    python3 level.py 22800                          # analyse now (completed bars only)
    python3 level.py 22780-22820 --label resistance # a zone
    python3 level.py 22753 --label PDH              # checks the label against the real PDH
    python3 level.py 22800 --now "2026-10-27 12:20" # replay a recent session (no option chain)
    python3 level.py 22800 --json
    python3 level.py watch 22800 [--near 50] [--every 60] [--until 15:30]

Sections: is it a level (confluence, past reactions), price action, smart money, flow,
options, momentum, the analog odds at that level, the plan (breakout / reversal / sideways
with the option contract) and a lean (a tally, not a probability).
Builds on trader-analysis (same data, same definitions). It describes; it does not trade.
"""

import argparse
import datetime
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "trader-analysis"), os.path.join(HERE, "..", "..", "lib")]
import niftyopt as N  # noqa: E402
import ta  # noqa: E402
import analyze as A  # noqa: E402

STEP = datetime.timedelta(minutes=5)
TOL_ATR, NEAR_ATR, ZONE_ATR = 0.05, 0.10, 0.30     # match tolerance, "testing" distance, SMC search band


class LevelError(N.NiftyError):
    pass


def parse_level(text):
    """'22800' or '22,780-22,820' -> (lo, hi)."""
    t = text.replace(",", "").replace(" ", "")
    parts = [p for p in t.split("-") if p]
    try:
        vals = [float(p) for p in parts]
    except ValueError:
        raise LevelError("give a price like 22800 or a range like 22780-22820, got %r" % text)
    if len(vals) == 1:
        return vals[0], vals[0]
    if len(vals) == 2 and vals[0] != vals[1]:
        return min(vals), max(vals)
    raise LevelError("give a price like 22800 or a range like 22780-22820, got %r" % text)


# ------------------------------------------------------------------ is it a level?

def daily_bars(hist):
    out = []
    for d in sorted(hist):
        b = hist[d]
        out.append({"t": datetime.datetime.combine(d, N.OPEN), "o": b[0]["o"], "h": max(x["h"] for x in b),
                    "l": min(x["l"] for x in b), "c": b[-1]["c"]})
    return out


def known_levels(d, o, frames):
    """Every level the desk knows, as (label, value, family). Not filtered by distance."""
    hist, today = d["hist"], d["today"]
    prev = hist[d["prev_day"]] if not d["pre_open"] else today
    lv = [("PDH (wick)", o["prev"]["h"], "daily"), ("PDL (wick)", o["prev"]["l"], "daily"),
          ("PDH (body)", max(prev[0]["o"], prev[-1]["c"]), "daily"), ("PDL (body)", min(prev[0]["o"], prev[-1]["c"]), "daily"),
          ("PDC", o["prev"]["c"], "daily")]
    db = daily_bars(hist)
    last20 = db[-20:]
    lv += [("20-day high", max(b["h"] for b in last20), "daily"), ("20-day low", min(b["l"] for b in last20), "daily")]
    for s in ta.swings(db[-60:], 2):
        lv.append(("daily swing %s (%s)" % ("high" if s["kind"] == "H" else "low", s["t"].date().strftime("%d %b")),
                   s["price"], "daily"))
    wk = (d["session"] - datetime.timedelta(days=7)).isocalendar()[:2]
    pw = [b for x in sorted(hist) if x.isocalendar()[:2] == wk for b in hist[x]]
    if pw:
        lv += [("prev week high", max(b["h"] for b in pw), "daily"), ("prev week low", min(b["l"] for b in pw), "daily")]
    if not d["pre_open"]:
        lv += [("day high", o["day"]["high"], "intraday"), ("day low", o["day"]["low"], "intraday")]
        if o["opening_range"]:
            lv += [("OR high", o["opening_range"]["high"], "intraday"), ("OR low", o["opening_range"]["low"], "intraday")]
    fut = o["futures"]
    if fut:
        lv.append(("VWAP", fut["vwap_spot"], "intraday"))
        lv += [("VWAP %s" % k, v, "intraday") for k, v in fut["bands_spot"].items()]
    for k in ("TC", "BC", "P", "R1", "S1", "R2", "S2"):
        lv.append(({"TC": "CPR top", "BC": "CPR bottom", "P": "pivot P"}.get(k, k), o["cpr"][k], "intraday"))
    f15 = frames["f15"]
    recent = {d["session"], d["prev_day"]}
    for s in f15["swings"]:
        if s["known"] <= len(f15["bars"]) - 1 and s["t"].date() in recent:
            lv.append(("15m swing %s (%s)" % ("high" if s["kind"] == "H" else "low", s["t"].strftime("%d %b %H:%M")),
                       s["price"], "structure"))
    for tf, f in (("5m", frames["f5"]), ("15m", f15)):
        pools, _ = ta.liquidity(f["bars"], f["swings"], [])
        lv += [("%s (%s)" % (p["kind"], tf), p["level"], "structure") for p in pools]
    opt = o["options"]
    if opt:
        lv += [("CE OI wall %s" % A.lakh(oi), float(k), "options") for k, oi in opt["call_walls"][:3]]
        lv += [("PE OI wall %s" % A.lakh(oi), float(k), "options") for k, oi in opt["put_walls"][:3]]
        if opt["max_pain"]:
            lv.append(("max pain", float(opt["max_pain"]), "options"))
    return lv


def swing_book(hist, n=20):
    """The last n sessions' 15m swings, their price span and n, computed once per read."""
    ds = sorted(hist)[-n:]
    bars = ta.resample([b for x in ds for b in hist[x]], 15)
    return ta.swings(bars, 2), max(b["h"] for b in bars) - min(b["l"] for b in bars), len(ds)


def reactions(hist, lo, hi, tol, n=20, book=None):
    """15m swing highs / lows inside the zone over the last n sessions: places price turned, against
    how many a zone this wide catches at a typical price of that range (swings are dense)."""
    sw, span, of = book or swing_book(hist, n)
    pts = [s for s in sw if lo - tol <= s["price"] <= hi + tol]
    typical = len(sw) * (hi - lo + 2 * tol) / span if span > 0 else 0.0
    return {"turns": len(pts), "sessions": len({s["t"].date() for s in pts}), "of": of, "typical": round(typical, 1),
            "highs": sum(1 for s in pts if s["kind"] == "H"), "lows": sum(1 for s in pts if s["kind"] == "L")}


def nearest_major(lv, hist, lo, hi, tol, spot, datr, step=5.0, reach=1.5):
    """The nearest MAJOR level above and below the user's zone: single prices every `step` points out
    to `reach` daily ATR, judged like the user's level; consecutive major prices form one zone."""
    book = swing_book(hist)
    out = {}
    for key, start, sign in (("above", hi + step, 1), ("below", lo - step, -1)):
        run, p = [], start
        while abs(p - (hi if sign > 0 else lo)) <= reach * datr:
            s = significance(lv, p, p, tol, reactions(hist, p, p, tol, book=book), spot)
            if s["verdict"] == "major":
                run.append((p, s))
            elif run:
                break
            p += sign * step
        if run:
            best = max(run, key=lambda x: len(x[1]["families"]))[1]
            ends = sorted(x[0] for x in run)
            near = ends[0] if sign > 0 else ends[-1]
            out[key] = {"lo": ends[0], "hi": ends[-1], "dist": round(abs(near - (hi if sign > 0 else lo)), 2),
                        "families": best["families"], "labels": sorted({m["label"] for _, s in run for m in s["matched"]})}
        else:
            out[key] = None
    return out


def significance(lv, lo, hi, tol, react, spot, label=None):
    def rounds(lo_, hi_):
        out = []
        x = int((lo_ - tol) // 100 + 1) * 100
        while x <= hi_ + tol:
            out.append(("round %d%s" % (x, " (500s)" if x % 500 == 0 else ""), float(x), "round"))
            x += 100
        return out
    matched = [(k, v, f) for k, v, f in lv if lo - tol <= v <= hi + tol] + rounds(lo, hi)
    fams = {f for _, _, f in matched}
    if react["turns"] >= max(3, 2 * react.get("typical", 0)) and react["sessions"] >= 2:
        fams.add("history")
    n = len(fams)
    anchored = bool(fams & {"daily", "options", "history"})
    verdict = "major" if n >= 3 and anchored else "minor" if n else "not a known level"
    above = sorted((x for x in lv if x[1] > hi + tol), key=lambda x: x[1])[:2]
    below = sorted((x for x in lv if x[1] < lo - tol), key=lambda x: -x[1])[:2]
    out = {"verdict": verdict, "families": sorted(fams), "matched": [{"label": k, "value": round(v, 2), "family": f}
                                                                     for k, v, f in sorted(matched, key=lambda x: x[1])],
           "reactions": react, "nearest_above": [{"label": k, "value": round(v, 2)} for k, v, _ in above],
           "nearest_below": [{"label": k, "value": round(v, 2)} for k, v, _ in below]}
    if label:
        out["label_check"] = label_check(label, lv, lo, hi, tol)
    return out


LABELS = {"pdh": ("PDH (wick)", "PDH (body)"), "pdl": ("PDL (wick)", "PDL (body)"), "pdc": ("PDC",),
          "pwh": ("prev week high",), "pwl": ("prev week low",), "vwap": ("VWAP",),
          "day high": ("day high",), "dh": ("day high",), "day low": ("day low",), "dl": ("day low",),
          "orh": ("OR high",), "orl": ("OR low",), "max pain": ("max pain",)}


def label_check(label, lv, lo, hi, tol):
    names = LABELS.get(label.strip().lower())
    if not names:
        return None
    real = [(k, v) for k, v, _ in lv if k in names]
    if not real:
        return {"label": label, "real": [], "ok": None}
    dist = lambda v: 0.0 if lo <= v <= hi else min(abs(v - lo), abs(v - hi))
    return {"label": label, "real": [{"label": k, "value": round(v, 2), "off_by": round(dist(v), 2)} for k, v in real],
            "ok": any(dist(v) <= tol for _, v in real)}


# ------------------------------------------------------------------ the desks

def side_of(today, spot, lo, hi, tol=0.0, label=None):
    """R = the level is resistance (price below it), S = support. At the level (inside the zone
    +/- tol): the user's label if it says resistance / support, else where the last 6 bars came from."""
    if spot < lo - tol:
        return "R", "below"
    if spot > hi + tol:
        return "S", "above"
    where = "at the level" if lo - tol <= spot < lo or hi < spot <= hi + tol else "inside the zone"
    lab = (label or "").strip().lower()
    if lab in ("resistance", "pdh", "pwh", "day high", "dh", "orh"):
        return "R", where + ", as resistance (your label)"
    if lab in ("support", "pdl", "pwl", "day low", "dl", "orl"):
        return "S", where + ", as support (your label)"
    ref = sum(b["c"] for b in today[-7:-1]) / max(1, len(today[-7:-1])) if len(today) > 1 else spot
    return ("R", where + ", came from below") if ref <= (lo + hi) / 2 else ("S", where + ", came from above")


def approach(bars, side, datr):
    """How price is arriving: the last 6 completed 5m bars."""
    if len(bars) < 7:
        return None
    s = 1 if side == "R" else -1
    last = bars[-6:]
    net = s * (bars[-1]["c"] - bars[-7]["c"])
    toward = sum(1 for b in last if s * (b["c"] - b["o"]) > 0)
    body = sum(ta.candle(b)[2] for b in last) / 6
    ov = []
    for a, b in zip(last, last[1:]):
        r = min(a["h"] - a["l"], b["h"] - b["l"])
        ov.append(max(0.0, min(a["h"], b["h"]) - max(a["l"], b["l"])) / r if r > 0 else 1.0)
    overlap = sum(ov) / len(ov)
    if net >= 0.15 * datr and toward >= 4 and body >= 0.5:
        kind = "impulsive (momentum into the level)"
    elif net < -0.05 * datr:
        kind = "moving away from the level"
    elif overlap >= 0.6 and body < 0.5:
        kind = "grinding (overlapping candles)"
    else:
        kind = "mixed"
    return {"kind": kind, "net_pts": round(net, 2), "net_atr": round(net / datr, 2), "bars_toward": toward,
            "avg_body": round(body, 2), "overlap": round(overlap, 2)}


def visits(today, lo, hi, tol):
    n, was = 0, False
    for b in today:
        touch = b["h"] >= lo - tol and b["l"] <= hi + tol
        if touch and not was:
            n += 1
        was = touch
    return n


def divergence(f5, side):
    """Price makes a new swing extreme toward the level but RSI(14) does not."""
    rs = ta.rsi([b["c"] for b in f5["bars"]])
    kind = "H" if side == "R" else "L"
    sw = [s for s in f5["swings"] if s["kind"] == kind and s["known"] <= len(f5["bars"]) - 1][-2:]
    if len(sw) < 2 or rs[sw[0]["i"]] is None or rs[sw[1]["i"]] is None:
        return None
    a, b = sw
    ra, rb = rs[a["i"]], rs[b["i"]]
    if side == "R" and b["price"] > a["price"] and rb < ra:
        return {"kind": "bearish", "price": (a["price"], b["price"]), "rsi": (round(ra, 1), round(rb, 1)), "t": N.stamp(b["t"])}
    if side == "S" and b["price"] < a["price"] and rb > ra:
        return {"kind": "bullish", "price": (a["price"], b["price"]), "rsi": (round(ra, 1), round(rb, 1)), "t": N.stamp(b["t"])}
    return {"kind": "none", "price": (a["price"], b["price"]), "rsi": (round(ra, 1), round(rb, 1)), "t": N.stamp(b["t"])}


def smc_at(frames, lo, hi, datr, side):
    """Open FVGs, live order blocks and resting liquidity within ZONE_ATR of the level.
    'beyond it' is the far side for the level's role (above a resistance, below a support)."""
    band = (lo - ZONE_ATR * datr, hi + ZONE_ATR * datr)
    where = lambda top, bot: ("at the level" if bot <= hi and top >= lo else
                              "beyond it" if (bot > hi if side == "R" else top < lo) else "before it")
    zones = []
    for tf, f in (("5m", frames["f5"]), ("15m", frames["f15"])):
        for z in f["fvgs"]:
            if z["state"] != "filled" and z["top"] >= band[0] and z["bottom"] <= band[1]:
                zones.append({"tf": tf, "kind": "FVG", "dir": z["dir"], "top": z["top"], "bottom": z["bottom"],
                              "state": z["state"], "t": N.stamp(z["t"]), "where": where(z["top"], z["bottom"])})
        for z in f["obs"]:
            if z["state"] != "broken" and z["top"] >= band[0] and z["bottom"] <= band[1]:
                zones.append({"tf": tf, "kind": "OB", "dir": z["dir"], "top": z["top"], "bottom": z["bottom"],
                              "state": z["state"], "t": N.stamp(z["t"]), "where": where(z["top"], z["bottom"])})
    pools, sweeps = [], []
    for tf, f in (("5m", frames["f5"]), ("15m", frames["f15"])):
        p, s = ta.liquidity(f["bars"], f["swings"], [(hi if side == "R" else lo, "your level", "H" if side == "R" else "L")])
        pools += [dict(x, tf=tf, t1=N.stamp(x["t1"]), t2=N.stamp(x["t2"])) for x in p if band[0] <= x["level"] <= band[1]]
        sweeps += [dict(x, tf=tf, t=N.stamp(x["t"])) for x in s if band[0] <= x["level"] <= band[1]]
    return {"zones": sorted(zones, key=lambda z: -z["top"]), "liquidity": pools, "sweeps": sweeps}


def options_at(d, o, lo, hi, spot):
    opt = o["options"]
    if not opt or not d["chain"]:
        return None
    rows = d["chain"]["rows"]
    ks = [k for k in sorted(rows) if lo - N.STRIKE_STEP / 2 <= k <= hi + N.STRIKE_STEP / 2] or \
         [min(rows, key=lambda k: abs(k - (lo + hi) / 2))]
    strikes = []
    for k in ks:
        ce, pe = rows[k].get("CE") or {}, rows[k].get("PE") or {}
        strikes.append({"strike": k, "ce_oi": ce.get("oi", 0), "ce_chg": ce.get("oi", 0) - ce.get("prev_oi", 0),
                        "pe_oi": pe.get("oi", 0), "pe_chg": pe.get("oi", 0) - pe.get("prev_oi", 0)})
    dte = (datetime.date.fromisoformat(opt["expiry"]) - d["session"]).days
    dist = min(abs(lo - spot), abs(hi - spot)) if not lo <= spot <= hi else 0.0
    return {"expiry": opt["expiry"], "dte": dte, "strikes": strikes, "pcr": opt["pcr"], "straddle": opt["straddle"],
            "atm_ce_iv": opt["atm_ce"]["iv"], "atm_pe_iv": opt["atm_pe"]["iv"],
            "dist_vs_straddle": round(dist / opt["straddle"], 2) if opt["straddle"] else None,
            "call_walls": opt["call_walls"][:3], "put_walls": opt["put_walls"][:3]}


def odds_at(d, o, side, lo, hi, datr):
    """The analog odds (research/ANALOGS.md) for this level: its library type if it is one of the
    five (PDH/PDL, day high/low, OR high/low, last 5m swing, round 100), else all types pooled."""
    hist, today = d["hist"], d["today"]
    lib = A.analog_library(hist)
    if not lib or len(today) < 2:
        return None
    t = len(today) - 1
    C = today[t]["c"]
    prev = hist[d["prev_day"]]
    prev_hl = (max(x["h"] for x in prev), min(x["l"] for x in prev))
    both = prev + today
    kind_sw = "H" if side == "R" else "L"
    recent = [s["price"] for s in ta.swings(both, 2) if s["known"] <= len(prev) + t and s["kind"] == kind_sw][-3:]
    tol = TOL_ATR * datr
    level = hi if side == "R" else lo
    probe = lo - tol - 1 if side == "R" else hi + tol + 1     # every candidate on the level's side of it
    match = [k for k, v in ta.candidates(side, probe, today, t, prev_hl, recent) if lo - tol <= v <= hi + tol]
    kind = next((k for k in ta.PRIORITY[side] if k in match), None)
    days_all = dict(hist)
    days_all[d["session"]] = today
    series = ta.build_series(days_all)
    flat, owner, e5, e15, last15 = series
    f = ta.features(side, C, len(flat) - 1, flat, e5, e15, last15, today, t, datr)
    pool = [e for e in lib if e["side"] == side and (kind is None or e["type"] == kind)]
    n = len(pool)
    base = {"n": n, "p": {oc: sum(1 for e in pool if e["outcome"] == oc) / n for oc in ta.OUTCOMES},
            "pullback_hold": sum(1 for e in pool if e["outcome"] == "hold" and e["pullback"]) / n} if n else None
    r = {"type": kind or "pooled", "level": level, "base": base, "names": ta.NAMES[side],
         "testing_now": (today[t]["h"] >= lo - NEAR_ATR * datr) if side == "R" else (today[t]["l"] <= hi + NEAR_ATR * datr),
         "knn": None, "validation": A.VALIDATION}
    tm = today[t]["t"].time()
    if f and not d["pre_open"] and datetime.time(9, 30) <= tm <= datetime.time(14, 55) and pool:
        zs = ta.zstats(lib)
        m, sd = zs
        q = [(f[i] - m[i]) / sd[i] for i in range(5)]
        near = [e for _, _, e in sorted(((sum(((e["f"][i] - m[i]) / sd[i] - q[i]) ** 2 for i in range(5)), j, e)
                                          for j, e in enumerate(pool)), key=lambda x: (x[0], x[1]))[:150]]
        k = len(near)
        days_used = len({e["day"] for e in near})
        p = {oc: sum(1 for e in near if e["outcome"] == oc) / k for oc in ta.OUTCOMES}
        r["knn"] = {"n": k, "p": p, "distinct_days": days_used,
                    "pullback_hold": sum(1 for e in near if e["outcome"] == "hold" and e["pullback"]) / k,
                    "ci": {oc: ta.wilson(round(p[oc] * days_used), days_used) for oc in ta.OUTCOMES}}
    else:
        r["why_base_only"] = ("before the session" if d["pre_open"] else
                              "outside 09:30-14:55, where the library has no episodes" if f else "not enough bars for the features")
    return r


def contract(d, cfg, side, at_spot):
    """The CE / PE an entry would buy at that spot: expiry as /trader-entry picks it, live chain prices."""
    if not d["chain"]:
        return None
    k = N.pick_strike(at_spot, side, cfg["strike"])
    row = (d["chain"]["rows"].get(float(k)) or {}).get(side)
    if not row:
        return None
    return {"name": N.contract_name(d["chain_expiry"], k, side), "strike": k, "ask": row.get("ask") or row.get("ltp"),
            "ltp": row.get("ltp"), "iv": row.get("iv"), "delta": row.get("delta")}


def plan(d, cfg, side, lo, hi, datr, lv, vwap, lot):
    """Breakout, reversal and sideways for this level, with the option each would buy."""
    b, tol = 0.05 * datr, TOL_ATR * datr
    s = 1 if side == "R" else -1
    edge, near = (hi, lo) if side == "R" else (lo, hi)        # far edge (break), near edge (reject)
    ups = sorted({round(v, 2): k for k, v, _ in lv if v > hi + b + tol}.items())
    dns = sorted({round(v, 2): k for k, v, _ in lv if v < lo - b - tol}.items(), reverse=True)
    beyond, back = (ups, dns) if side == "R" else (dns, ups)
    if vwap is not None and s * (near - vwap) > b:
        back = sorted(back + [(round(vwap, 2), "VWAP")], key=lambda x: -s * x[0])

    def leg(name, opt_side, trigger, stop, targets, cancel_text, confirm_text):
        c = contract(d, cfg, opt_side, trigger)
        risk = abs(trigger - stop)
        tg = [{"level": v, "label": k, "rr": round(abs(v - trigger) / risk, 2)} for v, k in targets]
        pick = tg[:1] + [next((t for t in tg if t["rr"] >= m), None) for m in (1, 2)]   # in the way, first 1R, first 2R
        out = {"name": name, "option": opt_side, "trigger": round(trigger, 2), "stop": round(stop, 2),
               "risk_pts": round(risk, 2), "targets": [t for n, t in enumerate(pick) if t and t not in pick[:n]],
               "cancel": cancel_text, "confirm": confirm_text, "contract": c}
        first = next((t for t in out["targets"] if t["rr"] >= 1), None)
        if c and c.get("delta") and c.get("ask"):
            dl = abs(c["delta"])
            out["premium_risk"] = round(dl * risk, 2)
            out["rupees_risk"] = round(dl * risk * lot, 2)
            if first:
                out["rupees_reward"] = round(dl * abs(first["level"] - trigger) * lot, 2)
        return out

    brk = leg("breakout" if side == "R" else "breakdown", "CE" if side == "R" else "PE", edge + s * b,
              near - s * b if hi > lo else edge - s * 2 * b, beyond,
              "a 5m close back %s %s (the break failed: a trap)" % ("below" if side == "R" else "above", N.num(edge)),
              "the next bar holds %s %s, or a retest of it holds" % ("above" if side == "R" else "below", N.num(edge)))
    rev = leg("rejection / trap" if side == "R" else "bounce / trap", "PE" if side == "R" else "CE", near - s * b,
              edge + s * 2 * b, back,
              "a 5m close %s %s (the %s trigger)" % ("above" if side == "R" else "below", N.num(edge + s * b),
                                                       "breakout" if side == "R" else "breakdown"),
              "after price has traded into the level; a poke %s %s that closes back %s is the trap version" % (
                  "above" if side == "R" else "below", N.num(edge), "below" if side == "R" else "above"))
    sideways = {"from": round(min(near - s * 0.25 * datr, edge + s * b), 2), "to": round(max(near - s * 0.25 * datr, edge + s * b), 2),
                "rule": "if neither trigger closes within 12 bars (60 min) of the first touch, stand aside"}
    return {"breakout": brk, "reversal": rev, "sideways": sideways}


def lean(r, side):
    """A tally of the desks for the break (+1) or the turn (-1). Not a probability."""
    s = 1 if side == "R" else -1
    f = []
    ap = r["price_action"]["approach"]
    if ap and ap["kind"].startswith("impulsive"):
        f.append(("momentum into the level", 1))
    elif ap and ap["kind"].startswith("grinding"):
        f.append(("grinding approach", -1))
    for tf in ("15m", "5m"):
        tr = r["price_action"]["trend"][tf]["trend"]
        if tr:
            f.append(("%s trend %s" % (tf, tr), s if tr == "up" else -s))
    fl = r["flow"]
    if fl.get("vs_vwap"):
        f.append(("price %s VWAP" % fl["vs_vwap"], s if fl["vs_vwap"] == "above" else -s))
    if fl.get("oi_session"):
        rd = fl["oi_session"]
        f.append(("futures " + rd, s if rd in ("long build-up", "short covering") else -s))
    if fl.get("level_vs_vwap_sd") is not None and abs(fl["level_vs_vwap_sd"]) >= 2:
        f.append(("level %+.1f sd from VWAP (stretched)" % fl["level_vs_vwap_sd"], -1))
    dv = r["momentum"]["divergence"]
    if dv and dv["kind"] in ("bearish", "bullish"):
        f.append(("%s RSI divergence" % dv["kind"], -1))
    opp = "bear" if side == "R" else "bull"
    if any(z["kind"] == "OB" and z["dir"] == opp and z["state"] == "fresh" and z["where"] != "before it"
           for z in r["smc"]["zones"]):
        f.append(("fresh %s order block at / beyond the level" % opp, -1))
    op = r["options"]
    if op:
        wall = "ce" if side == "R" else "pe"
        chg = sum(x[wall + "_chg"] for x in op["strikes"])
        if chg:
            f.append(("%s writers %s at the level (%s)" % (wall.upper(), "adding" if chg > 0 else "leaving", A.lakh(chg)),
                      -1 if chg > 0 else 1))
    for_ = [k for k, v in f if v > 0]
    against = [k for k, v in f if v < 0]
    net = len(for_) - len(against)
    turn = "rejection (reversal down)" if side == "R" else "bounce (reversal up)"
    word = ("breakout" if side == "R" else "breakdown") if net >= 2 else (turn if net <= -2 else "mixed")
    return {"lean": word, "for_break": for_, "for_turn": against}


def read(d, o, frames, cfg, lo, hi, label=None, lot=None):
    datr, spot, today = o["datr"], o["spot"], d["today"]
    tol = max(10.0, TOL_ATR * datr)
    side, rel = side_of(today, spot, lo, hi, tol, label)
    lv = known_levels(d, o, frames)
    react = reactions(d["hist"], lo, hi, tol)
    dist = 0.0 if lo <= spot <= hi else (lo - spot if spot < lo else spot - hi)
    fut = o["futures"]
    r = {"as_of": o["as_of"], "session": o["session"], "spot": spot, "datr": datr, "zone": {"lo": lo, "hi": hi},
         "label": label, "side": side, "relation": rel, "dist": round(dist, 2), "dist_atr": round(dist / datr, 2),
         "pre_open": d["pre_open"]}
    r["significance"] = significance(lv, lo, hi, tol, react, spot, label)
    r["significance"]["major_near"] = nearest_major(lv, d["hist"], lo, hi, tol, spot, datr)
    tf = {k: {"trend": v["trend"], "last_event": v["last_event"], "rsi": v["rsi"], "atr": v["atr"]} for k, v in o["tf"].items()}
    db = daily_bars(d["hist"])[-20:]
    hi20, lo20 = max(b["h"] for b in db), min(b["l"] for b in db)
    r["price_action"] = {"approach": approach(today, side, datr), "tests_today": visits(today, lo, hi, tol), "trend": tf,
                         "daily": {"vs_20d_mean": "above" if spot > sum(b["c"] for b in db) / len(db) else "below",
                                   "pos_20d": round((spot - lo20) / (hi20 - lo20), 2) if hi20 > lo20 else None,
                                   "hi20": hi20, "lo20": lo20},
                         "day": o["day"]}
    sm = smc_at(frames, lo, hi, datr, side)
    dr = o["smc"]["dealing_range"]
    if dr:
        pos = ((lo + hi) / 2 - dr["low"]) / (dr["high"] - dr["low"])
        sm["level_in_range"] = {"pos": round(pos, 2), "zone": "premium" if pos > 0.5 else "discount", **dr}
    r["smc"] = sm
    fl = {}
    if fut:
        mid = (lo + hi) / 2
        fl = {"vwap": fut["vwap_spot"], "vs_vwap": fut["vs_vwap"], "vs_vwap_sd": fut["vs_vwap_sd"],
              "level_vs_vwap_sd": round((mid - fut["vwap_spot"]) / fut["sd"], 2) if fut["sd"] else None,
              "oi_session": (fut.get("session") or {}).get("read"), "oi_session_chg": (fut.get("session") or {}).get("oi"),
              "oi_30m": (fut.get("last_30m") or {}).get("read"), "last_bar_volume_x": fut.get("last_bar_volume_x")}
        q = d.get("fut_q") or {}
        if q.get("depth_buy") or q.get("depth_sell"):
            fl["depth"] = {"buy": q["depth_buy"], "sell": q["depth_sell"], "total_buy": q.get("total_buy"),
                           "total_sell": q.get("total_sell")}
    r["flow"] = fl
    r["options"] = options_at(d, o, lo, hi, spot)
    f5 = frames["f5"]
    a5, a20 = ta.atr(f5["bars"], 5)[-1], ta.atr(f5["bars"], 20)[-1]
    r["momentum"] = {"rsi5": o["tf"]["5m"]["rsi"], "rsi15": o["tf"]["15m"]["rsi"], "divergence": divergence(f5, side),
                     "compression": round(a5 / a20, 2) if a20 else None,
                     "patterns": [p["name"] for p in o["tf"]["5m"]["patterns"]],
                     "stretch_ema21_atr": round((spot - o["tf"]["5m"]["ema21"]) / o["tf"]["5m"]["atr"], 2)
                     if o["tf"]["5m"]["atr"] else None}
    r["odds"] = odds_at(d, o, side, lo, hi, datr)
    r["plan"] = plan(d, cfg, side, lo, hi, datr, lv, fl.get("vwap"), lot or 65)
    r["lean"] = lean(r, side)
    return r


# ------------------------------------------------------------------ report

def rnd(x, n):
    return round(x, n) if isinstance(x, (int, float)) else x


def report(r):
    num, pct = N.num, A.pct
    lo, hi = r["zone"]["lo"], r["zone"]["hi"]
    zone = num(lo) if lo == hi else "%s-%s" % (num(lo), num(hi))
    role = "RESISTANCE" if r["side"] == "R" else "SUPPORT"
    L = ["NIFTY level desk, %s IST%s" % (r["as_of"], " (pre-open: the last session as of its close)" if r["pre_open"] else ""),
         "  your level %s%s | NIFTY %s, %s (%s pts, %.2f daily ATR) -> read as %s" % (
             zone, " (you said: %s)" % r["label"] if r["label"] else "", num(r["spot"]), r["relation"],
             num(r["dist"]), r["dist_atr"], role), ""]
    sg = r["significance"]
    L.append("1. IS IT A LEVEL?  %s%s" % (sg["verdict"].upper(), " (%s)" % ", ".join(sg["families"]) if sg["families"] else ""))
    same = {}
    for m in sg["matched"]:
        same.setdefault(m["value"], []).append(m["label"])
    for v, labs in sorted(same.items()):
        L.append("     %-11s %s" % (num(v), ", ".join(labs)))
    rc = sg["reactions"]
    L.append("     price turned here %d times in the last %d sessions (15m swing %s on %d sessions; a typical price of"
             " that range: %s)" % (rc["turns"], rc["of"], "highs %d / lows %d" % (rc["highs"], rc["lows"]), rc["sessions"],
                                    rc.get("typical")))
    if sg["verdict"] == "not a known level":
        L.append("     nothing known here. Nearest above: %s. Nearest below: %s." % (
            ", ".join("%s %s" % (num(x["value"]), x["label"]) for x in sg["nearest_above"]) or "-",
            ", ".join("%s %s" % (num(x["value"]), x["label"]) for x in sg["nearest_below"]) or "-"))
    lc = sg.get("label_check")
    if lc:
        if lc["real"]:
            L.append("     you said %s: %s -> %s" % (lc["label"], "; ".join("%s is %s (%s pts off)" % (
                x["label"], num(x["value"]), num(x["off_by"])) for x in lc["real"]),
                "matches" if lc["ok"] else "your level is NOT that level"))
    mj = sg.get("major_near") or {}
    for key in ("above", "below"):
        z = mj.get(key)
        if z:
            L.append("     nearest MAJOR %s: %s, %s pts %s (%s: %s)" % (
                key, num(z["lo"]) if z["lo"] == z["hi"] else "%s-%s" % (num(z["lo"]), num(z["hi"])), num(z["dist"]), key,
                ", ".join(z["families"]), "; ".join(z["labels"][:5]) + ("; ..." if len(z["labels"]) > 5 else "")))
        else:
            L.append("     nearest MAJOR %s: none within 1.5 daily ATR" % key)
    L.append("     (a confluence count: it describes the level, it does not say it will hold)")
    L.append("")

    pa = r["price_action"]
    L.append("2. PRICE ACTION")
    ap = pa["approach"]
    if ap:
        L.append("   approach (last 6 bars): %s; %+.2f pts (%.2f ATR) toward it, %d of 6 bars toward, body %.0f%%, overlap %.0f%%" % (
            ap["kind"], ap["net_pts"], ap["net_atr"], ap["bars_toward"], 100 * ap["avg_body"], 100 * ap["overlap"]))
    else:
        L.append("   approach: n/a (needs 7 completed bars today)")
    L.append("   tests of this level today: %d" % pa["tests_today"])
    for tf in ("15m", "5m"):
        x = pa["trend"][tf]
        ev = x["last_event"]
        L.append("   %-3s trend %s%s; RSI %s; ATR %s" % (tf, x["trend"] or "none yet", "; last %s %s at %s (%s)" % (
            ev["kind"], ev["dir"], num(ev["level"]), ev["t"][5:16]) if ev else "", x["rsi"], num(x["atr"])))
    dy = pa["daily"]
    L.append("   daily: %s the 20-day mean, at %s%% of the 20-day range (%s-%s)" % (
        dy["vs_20d_mean"], int(100 * dy["pos_20d"]) if dy["pos_20d"] is not None else "-", num(dy["lo20"]), num(dy["hi20"])))
    L.append("")

    sm = r["smc"]
    L.append("3. SMART MONEY (within %.2f ATR of the level)" % ZONE_ATR)
    if not sm["zones"]:
        L.append("   no open FVG or live order block near the level")
    for z in sm["zones"]:
        L.append("   %-3s %s %s %s-%s (%s, %s, %s)" % (z["tf"], z["dir"], z["kind"], num(z["bottom"]), num(z["top"]),
                                                  z["state"], z["where"], z["t"][5:16]))
    for p in sm["liquidity"]:
        L.append("   liquidity: %s at %s (%s, untaken): stops rest there, a classic sweep target" % (p["kind"], num(p["level"]), p["tf"]))
    for s in sm["sweeps"]:
        L.append("   sweep: %s of %s %s at %s (%s)" % (s["kind"], s["of"], num(s["level"]), s["t"][11:16], s["tf"]))
    if sm.get("level_in_range"):
        x = sm["level_in_range"]
        where = ("above" if x["pos"] > 1 else "below") if not 0 <= x["pos"] <= 1 else "in the %s (%.0f%%) of" % (
            x["zone"], 100 * x["pos"])
        L.append("   the level sits %s the 15m dealing range %s-%s (equilibrium %s)" % (
            where, num(x["low"]), num(x["high"]), num(x["equilibrium"])))
    L.append("")

    fl = r["flow"]
    L.append("4. FLOW (near-month future)")
    if fl:
        L.append("   VWAP %s (spot); price %s VWAP (%+.2f sd); the level is %+.2f sd from VWAP" % (
            num(fl["vwap"]), fl["vs_vwap"], fl["vs_vwap_sd"] or 0, fl["level_vs_vwap_sd"] or 0))
        L.append("   futures OI: session %s (%s), last 30 min %s; last bar volume %sx average" % (
            fl["oi_session"], A.lakh(fl["oi_session_chg"] or 0), fl["oi_30m"] or "n/a (under 30 min of bars)",
            fl["last_bar_volume_x"]))
        if fl.get("depth"):
            dp = fl["depth"]
            L.append("   order book now: 5-level buy %s vs sell %s%s (a snapshot; it changes every second)" % (
                dp["buy"], dp["sell"], "; total pending buy %s vs sell %s" % (dp["total_buy"], dp["total_sell"])
                if dp.get("total_buy") else ""))
    else:
        L.append("   no futures data")
    L.append("")

    op = r["options"]
    L.append("5. OPTIONS")
    if op:
        L.append("   %s expiry (%d days): PCR %s, ATM IV CE %s / PE %s, straddle %s" % (
            op["expiry"], op["dte"], op["pcr"], rnd(op["atm_ce_iv"], 1), rnd(op["atm_pe_iv"], 1), num(op["straddle"])))
        for x in op["strikes"]:
            L.append("   %g: CE OI %s (%s today), PE OI %s (%s today)" % (
                x["strike"], A.lakh(x["ce_oi"]), ("+" if x["ce_chg"] >= 0 else "") + A.lakh(x["ce_chg"]),
                A.lakh(x["pe_oi"]), ("+" if x["pe_chg"] >= 0 else "") + A.lakh(x["pe_chg"])))
        if op["dist_vs_straddle"] is not None:
            L.append("   the level is %.0f%% of the straddle's priced move away" % (100 * op["dist_vs_straddle"]))
        L.append("   walls: calls %s | puts %s" % (", ".join("%g (%s)" % (k, A.lakh(v)) for k, v in op["call_walls"]),
                                                  ", ".join("%g (%s)" % (k, A.lakh(v)) for k, v in op["put_walls"])))
    else:
        L.append("   no live chain (replay or market data unavailable)")
    L.append("")

    mo = r["momentum"]
    L.append("6. MOMENTUM")
    dv = mo["divergence"]
    L.append("   RSI 5m %s, 15m %s; %s" % (mo["rsi5"], mo["rsi15"], (
        "%s divergence: swings %s -> %s, RSI %s -> %s" % (dv["kind"], num(dv["price"][0]), num(dv["price"][1]), dv["rsi"][0], dv["rsi"][1])
        if dv and dv["kind"] != "none" else "no RSI divergence on the last two 5m swings")))
    L.append("   compression ATR5/ATR20 %s%s; stretch from 5m EMA21 %s ATR%s" % (
        mo["compression"], " (coiled)" if mo["compression"] and mo["compression"] < 0.7 else "", mo["stretch_ema21_atr"],
        "; patterns: " + ", ".join(mo["patterns"]) if mo["patterns"] else ""))
    L.append("")

    od = r["odds"]
    L.append("7. ODDS (what happened in the next 60 min after past tests)")
    if od and od["base"]:
        nm = od["names"]
        kind = "all %s tests pooled (your level is none of the five library types)" % ("resistance" if r["side"] == "R" else "support") \
            if od["type"] == "pooled" else "tests of a %s" % od["type"]
        kn = od["knn"]
        if kn:
            L.append("   the %d most similar past %s (from %d sessions); base rate in brackets" % (kn["n"], kind, kn["distinct_days"]))
            for oc in ta.OUTCOMES:
                lo_, hi_ = kn["ci"][oc]
                L.append("     %-26s %s  (95%% CI %s-%s)  [%s]" % (nm[oc], pct(kn["p"][oc]), pct(lo_).strip(), pct(hi_).strip(),
                                                                 pct(od["base"]["p"][oc]).strip()))
            L.append("     %-26s %s" % ("of which pullback first", pct(kn["pullback_hold"])))
        else:
            L.append("   base rate only (%s): all %d past %s" % (od.get("why_base_only"), od["base"]["n"], kind))
            for oc in ta.OUTCOMES:
                L.append("     %-26s %s" % (nm[oc], pct(od["base"]["p"][oc])))
        if not od["testing_now"]:
            L.append("   price is not at the level yet: the odds apply if it gets there in today's conditions")
        v = od["validation"]
        L.append("   model check: walk-forward Brier skill %+.1f%% over base rates (95%% CI %+.1f to %+.1f%%): real but small" % (
            100 * v["skill"], 100 * v["ci"][0], 100 * v["ci"][1]))
    else:
        L.append("   not available")
    L.append("")

    pl = r["plan"]
    L.append("8. THE PLAN (conditional triggers, not a call)")
    for key in ("breakout", "reversal"):
        x = pl[key]
        L.append("   %s -> buy %s: trigger a 5m close %s %s; stop %s (%s pts)" % (
            x["name"].upper(), x["option"], "above" if (x["option"] == "CE") else "below", num(x["trigger"]), num(x["stop"]),
            num(x["risk_pts"])))
        L.append("     confirm: %s" % x["confirm"])
        L.append("     cancel:  %s" % x["cancel"])
        L.append("     levels:  %s" % (", ".join("%s (%s, %.1fR)" % (num(t["level"]), t["label"], t["rr"]) for t in x["targets"])
                                     or "- (no known level beyond)"))
        if x["targets"] and x["targets"][0]["rr"] < 1:
            L.append("     note:    the first level in the way is closer than the stop (under 1R): expect a fight there")
        c = x["contract"]
        if c:
            L.append("     option:  %s, ask %s now (IV %s, delta %s)%s" % (
                c["name"], num(c["ask"]) if c["ask"] else "-", rnd(c["iv"], 1), rnd(c["delta"], 2),
                "; at 1 lot about %s risk / %s to the first level at 1R or more" % (
                    N.money(x["rupees_risk"]), N.money(x["rupees_reward"])) if x.get("rupees_reward") else
                "; at 1 lot about %s risk" % N.money(x["rupees_risk"]) if x.get("rupees_risk") else ""))
        else:
            L.append("     option:  %s at the ATM strike of the trigger (no live chain to price it)" % x["option"])
    sw = pl["sideways"]
    L.append("   SIDEWAYS: between %s and %s; %s" % (num(sw["from"]), num(sw["to"]), sw["rule"]))
    L.append("   the option prices are today's; at the trigger they will differ. /trader-exit, /trader-budget and")
    L.append("   /trader-risk set the real stop, size and checks before any paper order.")
    L.append("")
    ln = r["lean"]
    L.append("9. LEAN (a tally of the desks, not a forecast): %s" % ln["lean"].upper())
    L.append("   for the break: %s" % (", ".join(ln["for_break"]) or "-"))
    L.append("   for the turn:  %s" % (", ".join(ln["for_turn"]) or "-"))
    L.append("")
    L.append("Only the odds (section 7) are validated, and their edge is small. Confluence, order blocks, OI,")
    L.append("divergence and the approach are context, not tested signals. Backtest (27 Oct, research/level-backtest.md):")
    L.append("taking these triggers mechanically on 20,572 past level tests lost -0.06R a trade after costs (t -4.8),")
    L.append("in both halves, with or without the lean. Paper trading only; not advice.")
    return "\n".join(L)


# ------------------------------------------------------------------ run and watch

def run(dh, cfg, now, live, lo, hi, label):
    d = A.load(dh, now, live)
    o, frames = A.analyse(d, cfg)
    return read(d, o, frames, cfg, lo, hi, label, N.lot_size(cfg, dh))


def state(today, side, lo, hi, datr, t0):
    """Where a test that began at bar t0 stands: breakout / trap / rejection / testing / unresolved."""
    level = hi if side == "R" else lo
    oc, _ = ta.outcome(side, today, t0, level, datr)
    left = len(today) - 1 - t0
    if oc == "unresolved" and left < 12:
        return "testing (%d of 12 bars)" % left
    return {"hold": "breakout holds" if side == "R" else "breakdown holds", "fail": "trap (the break failed)",
            "reject": "rejection" if side == "R" else "bounce", "unresolved": "no resolution in 60 min: sideways"}[oc]


def plan_events(bars, r, since, fired):
    """The plan's own moments on closed bars after `since`: the breakout trigger, its failure (a close
    back inside: the trap) and the reversal trigger once price has traded into the level. `fired`
    (a set) is updated so each rings once per test."""
    lo, hi = r["zone"]["lo"], r["zone"]["hi"]
    up = r["side"] == "R"
    bk, rv = r["plan"]["breakout"], r["plan"]["reversal"]
    edge = hi if up else lo
    out = []
    for b in [x for x in bars if x["t"] >= since]:
        c, at = b["c"], N.clock(b["t"])
        if (b["h"] >= lo) if up else (b["l"] <= hi):
            fired.add("touched")
        if "break" not in fired and (c > bk["trigger"] if up else c < bk["trigger"]):
            fired.add("break")
            out.append("%s trigger: the %s bar closed %s, %s %s -> the %s plan" % (
                bk["name"].upper(), at, N.num(c), "above" if up else "below", N.num(bk["trigger"]), bk["option"]))
        elif "break" in fired and "trap" not in fired and (c < edge if up else c > edge):
            fired.add("trap")
            out.append("the %s failed: the %s bar closed back %s %s (a trap)" % (
                bk["name"], at, "below" if up else "above", N.num(edge)))
        if "touched" in fired and "turn" not in fired and (c < rv["trigger"] if up else c > rv["trigger"]):
            fired.add("turn")
            out.append("%s trigger: the %s bar closed %s, %s %s -> the %s plan" % (
                rv["name"].split(" /")[0].upper(), at, N.num(c), "below" if up else "above", N.num(rv["trigger"]), rv["option"]))
    return out


def first_touch(bars, lo, hi, datr, since):
    return next((i for i, b in enumerate(bars) if b["t"] >= since
                 and b["h"] >= lo - NEAR_ATR * datr and b["l"] <= hi + NEAR_ATR * datr), None)


def watch(a, cfg, lo, hi):
    """Quiet until NIFTY is within --near points; then the full read and a ring, then one line per
    closed 5m bar with the test's state, ringing when it resolves. Re-arms once price moves 2x --near away."""
    dh = N.Dhan()
    until = min(N.parse_hhmm(a.until), N.CLOSE)
    near = a.near
    armed, r, armed_at, t0, last_bar, last_state, fired = True, None, None, None, None, None, set()
    print("watching NIFTY for %s (rings within %s pts) until %s IST" % (
        N.num(lo) if lo == hi else "%s-%s" % (N.num(lo), N.num(hi)), N.num(near), until.strftime("%H:%M")), flush=True)
    while True:
        now = N.now_ist()
        if now.time() >= until or not N.trading_day(now.date())[0]:
            print("%s IST  stopped (%s)" % (N.clock(now), "time" if N.trading_day(now.date())[0] else "market closed"), flush=True)
            return 0
        if now.time() < N.OPEN:
            time.sleep(a.every)
            continue
        spot = N.ltp(dh)["spot"]
        dist = 0.0 if lo <= spot <= hi else min(abs(spot - lo), abs(spot - hi))
        if not armed and dist > 2 * near:
            armed, r, t0, last_state, fired = True, None, None, None, set()
            print("%s IST  NIFTY %s moved %s pts away: re-armed" % (N.clock(now), N.num(spot), N.num(dist)), flush=True)
        if armed and dist <= near:
            r = run(dh, cfg, now, True, lo, hi, a.label)
            armed, armed_at = False, now - datetime.timedelta(minutes=10)
            plan_from = armed_at
            N.write_json("level.json", r)
            N.notify("NIFTY near your level", "NIFTY %s is %s pts from %s: %s level, lean %s" % (
                N.num(spot), N.num(dist), N.num((lo + hi) / 2), r["significance"]["verdict"], r["lean"]["lean"]), cfg)
            print(report(r), flush=True)
        if r is not None:
            bars = [b for b in N.index_bars(dh, now.date(), now.date(), 5)
                    if N.OPEN <= b["t"].time() < N.CLOSE and b["t"] + STEP <= now]
            if bars and bars[-1]["t"] != last_bar:
                last_bar = bars[-1]["t"]
                for msg in plan_events([bars[-1]], r, plan_from, fired):
                    print("%s IST  >>> %s" % (N.clock(now), msg), flush=True)
                    N.notify("NIFTY plan: " + msg.split(":")[0], msg, cfg)
                if t0 is None:
                    t0 = first_touch(bars, lo, hi, r["datr"], armed_at)
                st = state(bars, r["side"], lo, hi, r["datr"], t0) if t0 is not None else "approaching, no touch yet"
                print("%s IST  the %s bar closed %s: %s" % (N.clock(now), N.clock(last_bar), N.num(bars[-1]["c"]), st), flush=True)
                if t0 is not None and not st.startswith("testing"):            # resolved: ring, then a new touch is a new test
                    N.notify("NIFTY at your level: " + st, "the %s bar closed %s" % (N.clock(last_bar), N.num(bars[-1]["c"])), cfg)
                    t0, armed_at = None, last_bar + STEP
                last_state = st
        time.sleep(a.every)


def main(argv=None):
    ap = argparse.ArgumentParser(description="NIFTY technical read at one level you name")
    ap.add_argument("args", nargs="+", help="[watch] LEVEL, e.g. 22800 or 22780-22820")
    ap.add_argument("--label", help="what you think it is: PDH, PDL, resistance, support, ...")
    ap.add_argument("--now", help="replay a recent session at this IST time (no option chain)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--near", type=float, default=50.0, help="watch: ring within this many points (default 50)")
    ap.add_argument("--every", type=int, default=60, help="watch: seconds between checks")
    ap.add_argument("--until", default="15:30")
    a = ap.parse_args(argv)
    try:
        cfg = N.config()
        is_watch = a.args[0].lower() == "watch"
        spec = " ".join(a.args[1:] if is_watch else a.args)
        lo, hi = parse_level(spec)
        if is_watch:
            if a.now:
                raise LevelError("watch is live only; use --now without watch for a replay")
            return watch(a, cfg, lo, hi)
        dh = N.Dhan()
        r = run(dh, cfg, N.now_ist(a.now), not a.now, lo, hi, a.label)
    except N.NiftyError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    N.write_json("level.json", r)
    print(json.dumps(r, indent=2, default=str) if a.json else report(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
