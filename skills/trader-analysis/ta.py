#!/usr/bin/env python3
"""Technical engine for trader-analysis. Pure functions on lists of bars, no I/O.

A bar is {"t": datetime, "o", "h", "l", "c"} (+ "v", "oi" for futures). Every derived
feature carries the index of the bar at which it becomes KNOWN, so nothing looks ahead:
a fractal swing at bar i is known when bar i+n closes, an FVG at its third bar's close,
an order block when the break of structure it led to closes.

Definitions (also in SKILL.md):
  swing        fractal: a high above the n bars before it and not below the n after it (n=2)
  BOS / CHoCH  a close beyond the last confirmed, unbroken swing; with the trend = BOS,
               against it = CHoCH (the trend flips)
  displacement a candle whose range >= 1.2 x ATR(14) and body >= 60% of its range
  order block  the last opposite-colour candle within 12 bars before a BOS/CHoCH whose leg
               contains a displacement candle; zone = that candle's range; mitigated when
               price trades back into it, broken when a close goes through its far side
  FVG          3-candle gap: low[i] > high[i-2] (bullish) or high[i] < low[i-2] (bearish),
               at least 0.1 x ATR(14); touched when price trades into it, filled when
               price trades through its far edge
  liquidity    equal highs / lows: confirmed swings within 0.08% of each other, not yet
               traded through; a sweep is a bar that trades beyond a swing (or PDH / PDL /
               the day's extreme) and closes back inside
"""

import datetime
import math

STEP = datetime.timedelta(minutes=5)
OPEN = datetime.time(9, 15)


# ------------------------------------------------------------------ basics

def ema(values, n):
    out, k, e = [], 2.0 / (n + 1), None
    for v in values:
        e = v if e is None else e + k * (v - e)
        out.append(e)
    return out


def rsi(closes, n=14):
    out = [None] * len(closes)
    gain = loss = 0.0
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        g, l_ = max(d, 0.0), max(-d, 0.0)
        if i <= n:
            gain += g / n
            loss += l_ / n
            if i < n:
                continue
        else:
            gain = (gain * (n - 1) + g) / n
            loss = (loss * (n - 1) + l_) / n
        out[i] = 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)
    return out


def atr(bars, n=14):
    out, a = [], None
    for i, b in enumerate(bars):
        tr = b["h"] - b["l"] if i == 0 else max(b["h"] - b["l"], abs(b["h"] - bars[i - 1]["c"]),
                                                 abs(b["l"] - bars[i - 1]["c"]))
        a = tr if a is None else (a * (n - 1) + tr) / n
        out.append(a)
    return out


def resample(bars, minutes=15, complete_only=True):
    """5-minute bars -> `minutes` bars anchored at 09:15 each session."""
    groups = {}
    for b in bars:
        start = datetime.datetime.combine(b["t"].date(), OPEN)
        k = int((b["t"] - start).total_seconds() // (minutes * 60))
        groups.setdefault((b["t"].date(), k), []).append(b)
    out = []
    need = minutes // 5
    for (d, k), g in sorted(groups.items()):
        if complete_only and len(g) < need:
            continue
        x = {"t": datetime.datetime.combine(d, OPEN) + datetime.timedelta(minutes=minutes * k),
             "o": g[0]["o"], "h": max(b["h"] for b in g), "l": min(b["l"] for b in g), "c": g[-1]["c"]}
        if "v" in g[0]:
            x["v"] = sum(b.get("v", 0) for b in g)
            x["oi"] = g[-1].get("oi", 0)
        out.append(x)
    return out


def vwap(bars):
    """Session VWAP and its volume-weighted standard deviation, bar by bar (bars of one session)."""
    out, pv, vv, pv2 = [], 0.0, 0.0, 0.0
    for b in bars:
        tp = (b["h"] + b["l"] + b["c"]) / 3
        v = b.get("v") or 0
        pv += tp * v
        vv += v
        pv2 += tp * tp * v
        if vv <= 0:
            out.append((tp, 0.0))
            continue
        m = pv / vv
        out.append((m, math.sqrt(max(pv2 / vv - m * m, 0.0))))
    return out


def candle(b):
    rng = b["h"] - b["l"]
    body = abs(b["c"] - b["o"])
    return rng, body, (body / rng if rng > 0 else 0.0)


# ------------------------------------------------------------------ structure

def swings(bars, n=2):
    """Fractal swings: [{'i', 'kind': 'H'|'L', 'price', 't', 'known'}]; known = i + n."""
    out = []
    for i in range(n, len(bars) - n):
        h, l_ = bars[i]["h"], bars[i]["l"]
        if all(h > bars[j]["h"] for j in range(i - n, i)) and all(h >= bars[j]["h"] for j in range(i + 1, i + n + 1)):
            out.append({"i": i, "kind": "H", "price": h, "t": bars[i]["t"], "known": i + n})
        if all(l_ < bars[j]["l"] for j in range(i - n, i)) and all(l_ <= bars[j]["l"] for j in range(i + 1, i + n + 1)):
            out.append({"i": i, "kind": "L", "price": l_, "t": bars[i]["t"], "known": i + n})
    return out


def structure(bars, sw):
    """Walk the bars; a close beyond the last confirmed unbroken swing is a BOS (with the
    trend, or when no trend yet) or a CHoCH (against it). Returns (events, trend, recent swings)."""
    events, trend = [], None
    last = {"H": None, "L": None}
    order = sorted(sw, key=lambda s: s["known"])
    k = 0
    for i, b in enumerate(bars):
        while k < len(order) and order[k]["known"] < i:
            last[order[k]["kind"]] = order[k]
            k += 1
        if last["H"] and b["c"] > last["H"]["price"]:
            events.append({"i": i, "t": b["t"], "dir": "up", "kind": "CHoCH" if trend == "down" else "BOS",
                           "level": last["H"]["price"], "swing_i": last["H"]["i"]})
            trend, last["H"] = "up", None
        elif last["L"] and b["c"] < last["L"]["price"]:
            events.append({"i": i, "t": b["t"], "dir": "down", "kind": "CHoCH" if trend == "up" else "BOS",
                           "level": last["L"]["price"], "swing_i": last["L"]["i"]})
            trend, last["L"] = "down", None
    return events, trend


def swing_trend(sw, upto):
    """HH/HL, LH/LL or mixed from the last two confirmed swing highs and lows known by `upto`."""
    hs = [s for s in sw if s["kind"] == "H" and s["known"] <= upto][-2:]
    ls = [s for s in sw if s["kind"] == "L" and s["known"] <= upto][-2:]
    if len(hs) < 2 or len(ls) < 2:
        return "not enough swings", hs, ls
    hh, hl = hs[1]["price"] > hs[0]["price"], ls[1]["price"] > ls[0]["price"]
    if hh and hl:
        return "uptrend (higher highs, higher lows)", hs, ls
    if not hh and not hl:
        return "downtrend (lower highs, lower lows)", hs, ls
    if not hh and hl:
        return "contracting (lower highs, higher lows)", hs, ls
    return "expanding (higher highs, lower lows)", hs, ls


# ------------------------------------------------------------------ smart-money concepts

def fvgs(bars, atrs, min_frac=0.1):
    """Fair value gaps with their state at the last bar: open, touched or filled."""
    out = []
    for i in range(2, len(bars)):
        a, c = bars[i - 2], bars[i]
        if c["l"] > a["h"] and c["l"] - a["h"] >= min_frac * atrs[i]:
            z = {"i": i, "t": bars[i - 1]["t"], "dir": "bull", "top": c["l"], "bottom": a["h"]}
        elif c["h"] < a["l"] and a["l"] - c["h"] >= min_frac * atrs[i]:
            z = {"i": i, "t": bars[i - 1]["t"], "dir": "bear", "top": a["l"], "bottom": c["h"]}
        else:
            continue
        z["state"] = "open"
        for j in range(i + 1, len(bars)):
            x = bars[j]
            if z["dir"] == "bull":
                if x["l"] <= z["bottom"]:
                    z["state"], z["filled_t"] = "filled", x["t"]
                    break
                if x["l"] <= z["top"]:
                    z["state"] = "touched"
            else:
                if x["h"] >= z["top"]:
                    z["state"], z["filled_t"] = "filled", x["t"]
                    break
                if x["h"] >= z["bottom"]:
                    z["state"] = "touched"
        out.append(z)
    return out


def displacement(b, a, k=1.2):
    rng, body, frac = candle(b)
    return rng >= k * a and frac >= 0.6


def order_blocks(bars, events, atrs, lookback=12):
    """Order blocks from structure breaks, with their state at the last bar."""
    out = []
    for ev in events:
        k = ev["i"]
        up = ev["dir"] == "up"
        ob = None
        for j in range(k - 1, max(-1, k - lookback - 1), -1):
            x = bars[j]
            if (x["c"] < x["o"]) if up else (x["c"] > x["o"]):
                ob = j
                break
        if ob is None:
            continue
        leg = bars[ob + 1:k + 1]
        if not any(displacement(x, atrs[n], 1.2) and ((x["c"] > x["o"]) == up)
                   for n, x in zip(range(ob + 1, k + 1), leg)):
            continue
        z = {"i": ob, "known": k, "t": bars[ob]["t"], "dir": "bull" if up else "bear",
             "top": bars[ob]["h"], "bottom": bars[ob]["l"], "from": ev["kind"], "state": "fresh"}
        for j in range(k + 1, len(bars)):
            x = bars[j]
            if up:
                if x["c"] < z["bottom"]:
                    z["state"] = "broken"
                    break
                if x["l"] <= z["top"]:
                    z["state"] = "mitigated"
            else:
                if x["c"] > z["top"]:
                    z["state"] = "broken"
                    break
                if x["h"] >= z["bottom"]:
                    z["state"] = "mitigated"
        out.append(z)
    return out


def liquidity(bars, sw, extra_levels=(), tol_pct=0.0004, recent=6):
    """Equal highs / lows not yet traded through (one per price cluster), and sweeps in
    the last `recent` bars (the biggest one per bar and side)."""
    pools = []
    for kind in ("H", "L"):
        ss = [s for s in sw if s["kind"] == kind]
        for a in range(len(ss)):
            for b_ in range(a + 1, len(ss)):
                p1, p2 = ss[a]["price"], ss[b_]["price"]
                if abs(p1 - p2) <= tol_pct * p1 and ss[b_]["i"] - ss[a]["i"] >= 3:
                    lvl = max(p1, p2) if kind == "H" else min(p1, p2)
                    after = bars[ss[b_]["i"] + 1:]
                    taken = any(x["h"] > lvl for x in after) if kind == "H" else any(x["l"] < lvl for x in after)
                    if not taken:
                        pools.append({"kind": "equal highs" if kind == "H" else "equal lows", "level": lvl,
                                      "t1": ss[a]["t"], "t2": ss[b_]["t"]})
    pools.sort(key=lambda p: (p["kind"], p["level"]))
    uniq_p = []
    for p in pools:
        if uniq_p and uniq_p[-1]["kind"] == p["kind"] and abs(uniq_p[-1]["level"] - p["level"]) <= tol_pct * p["level"]:
            continue
        uniq_p.append(p)
    pools = uniq_p
    sweeps = []
    n = len(bars)
    for j in range(max(0, n - recent), n):
        x = bars[j]
        refs = [(s["price"], "swing high" if s["kind"] == "H" else "swing low", s["kind"])
                for s in sw if s["known"] < j] + list(extra_levels)
        for lvl, name, kind in refs:
            if kind == "H" and x["h"] > lvl and x["c"] < lvl and bars[j - 1]["c"] < lvl:
                sweeps.append({"t": x["t"], "kind": "buy-side sweep", "level": lvl, "of": name})
            if kind == "L" and x["l"] < lvl and x["c"] > lvl and bars[j - 1]["c"] > lvl:
                sweeps.append({"t": x["t"], "kind": "sell-side sweep", "level": lvl, "of": name})
    best = {}
    for s in sweeps:                       # one per bar and side: the most extreme level taken
        key = (s["t"], s["kind"])
        if key not in best or (s["level"] > best[key]["level"] if s["kind"] == "buy-side sweep" else s["level"] < best[key]["level"]):
            best[key] = s
    return pools, sorted(best.values(), key=lambda s: s["t"], reverse=True)[:3]


# ------------------------------------------------------------------ patterns

def patterns(bars, sw, atrs, price_tol_pct=0.0012, window=48):
    """Mechanically defined patterns on the latest bars."""
    out = []
    n = len(bars)
    if n < 8:
        return out
    last, prev = bars[-1], bars[-2]
    if last["h"] <= prev["h"] and last["l"] >= prev["l"]:
        out.append({"name": "inside bar", "detail": "last bar inside %s-%s" % (fmt(prev["l"]), fmt(prev["h"])),
                    "trigger_up": prev["h"], "trigger_down": prev["l"]})
    ranges = [b["h"] - b["l"] for b in bars[-7:]]
    if ranges[-1] == min(ranges):
        out.append({"name": "NR7", "detail": "narrowest bar of the last 7 (%s pts)" % fmt(ranges[-1]),
                    "trigger_up": last["h"], "trigger_down": last["l"]})
    a5 = atr(bars, 5)[-1]
    a20 = atr(bars, 20)[-1]
    if a20 and a5 / a20 < 0.7:
        out.append({"name": "compression", "detail": "ATR(5)/ATR(20) = %.2f: ranges contracting" % (a5 / a20)})
    known = [s for s in sw if s["known"] <= n - 1 and s["i"] >= n - window]
    hs = [s for s in known if s["kind"] == "H"]
    ls = [s for s in known if s["kind"] == "L"]
    for kind, ss, other in (("double top", hs, ls), ("double bottom", ls, hs)):
        if len(ss) >= 2:
            a, b = ss[-2], ss[-1]
            between = [s for s in other if a["i"] < s["i"] < b["i"]]
            if abs(a["price"] - b["price"]) <= price_tol_pct * a["price"] and b["i"] - a["i"] >= 4 and between:
                neck = min(s["price"] for s in between) if kind == "double top" else max(s["price"] for s in between)
                after = bars[b["i"] + 1:]
                done = any(x["c"] < neck for x in after) if kind == "double top" else any(x["c"] > neck for x in after)
                ext = max(a["price"], b["price"]) if kind == "double top" else min(a["price"], b["price"])
                failed = any(x["c"] > ext for x in after) if kind == "double top" else any(x["c"] < ext for x in after)
                state = ("failed (closed %s both %s)" % ("above" if kind == "double top" else "below",
                                                        "tops" if kind == "double top" else "lows") if failed
                         else "confirmed (closed through the neckline)" if done
                         else "forming (no close through the neckline yet)")
                out.append({"name": kind, "detail": "%s and %s, neckline %s, %s" % (
                    fmt(a["price"]), fmt(b["price"]), fmt(neck), state), "neckline": neck, "confirmed": done and not failed,
                    "failed": failed})
    if len(hs) >= 3 and len(ls) >= 3:
        h3, l3 = [s["price"] for s in hs[-3:]], [s["price"] for s in ls[-3:]]
        flat_h = max(h3) - min(h3) <= price_tol_pct * h3[0]
        flat_l = max(l3) - min(l3) <= price_tol_pct * l3[0]
        falling_h = h3[0] > h3[1] > h3[2]
        rising_l = l3[0] < l3[1] < l3[2]
        name = None
        if falling_h and rising_l:
            name = "symmetrical triangle"
        elif flat_h and rising_l:
            name = "ascending triangle"
        elif falling_h and flat_l:
            name = "descending triangle"
        if name:
            out.append({"name": name, "detail": "highs %s, lows %s" % (
                ", ".join(fmt(x) for x in h3), ", ".join(fmt(x) for x in l3)),
                "trigger_up": h3[-1], "trigger_down": l3[-1]})
    box = bars[-12:]
    hi, lo = max(b["h"] for b in box), min(b["l"] for b in box)
    if atrs[-1] and hi - lo <= 3.0 * atrs[-1]:
        out.append({"name": "tight range", "detail": "last 12 bars inside %s-%s (%s pts)" % (fmt(lo), fmt(hi), fmt(hi - lo)),
                    "trigger_up": hi, "trigger_down": lo})
    return out


def fmt(x):
    return "{:,.2f}".format(x)


# ------------------------------------------------------------------ historical analogs (research/ANALOGS.md)

OUTCOMES = ("hold", "fail", "reject", "unresolved")
NAMES = {"R": {"hold": "breakout holds", "fail": "breakout fails (trap)", "reject": "rejection",
               "unresolved": "no resolution in 60 min"},
         "S": {"hold": "breakdown holds", "fail": "breakdown fails (trap)", "reject": "bounce",
               "unresolved": "no resolution in 60 min"}}
PRIORITY = {"R": ("PDH", "DH", "ORH", "SWH", "R100"), "S": ("PDL", "DL", "ORL", "SWL", "S100")}


def daily_atr(days):
    """{day: ATR(14) from prior sessions only} for {day: bars}."""
    ds = sorted(days)
    out, trs = {}, []
    for n, d in enumerate(ds):
        out[d] = sum(trs[-14:]) / len(trs[-14:]) if len(trs) >= 5 else None
        b = days[d]
        h, l_ = max(x["h"] for x in b), min(x["l"] for x in b)
        pc = days[ds[n - 1]][-1]["c"] if n else b[0]["o"]
        trs.append(max(h - l_, abs(h - pc), abs(l_ - pc)))
    return out


def candidates(side, C, day_bars, t, prev_hl, sw_recent):
    """Level candidates above (side R) or below (side S) the close of bar t, known at t."""
    out = []
    before = day_bars[:t]
    if side == "R":
        if before:
            out.append(("DH", max(x["h"] for x in before)))
        if prev_hl:
            out.append(("PDH", prev_hl[0]))
        if t >= 3:
            out.append(("ORH", max(x["h"] for x in day_bars[:3])))
        out += [("SWH", s) for s in sw_recent]
        r = math.ceil(C / 100.0) * 100
        out.append(("R100", r if r > C else r + 100))
        return [(k, v) for k, v in out if v > C]
    if before:
        out.append(("DL", min(x["l"] for x in before)))
    if prev_hl:
        out.append(("PDL", prev_hl[1]))
    if t >= 3:
        out.append(("ORL", min(x["l"] for x in day_bars[:3])))
    out += [("SWL", s) for s in sw_recent]
    r = math.floor(C / 100.0) * 100
    out.append(("S100", r if r < C else r - 100))
    return [(k, v) for k, v in out if v < C]


def nearest_level(side, C, cands, datr):
    if not cands:
        return None
    dist = [(abs(v - C), k, v) for k, v in cands]
    dmin = min(d for d, _, _ in dist)
    near = [(k, v) for d, k, v in dist if d <= dmin + 0.05 * datr]
    near.sort(key=lambda kv: PRIORITY[side].index(kv[0]))
    return near[0]


def outcome(side, bars, t, R, datr, horizon=12):
    """(outcome, pullback_first) over bars t+1..t+horizon of the same day."""
    C = bars[t]["c"]
    u, b, p = 0.25 * datr, 0.05 * datr, 0.12 * datr
    s = 1 if side == "R" else -1
    hi = (lambda x: x["h"]) if side == "R" else (lambda x: -x["l"])
    lo = (lambda x: x["l"]) if side == "R" else (lambda x: -x["h"])
    cl = (lambda x: x["c"]) if side == "R" else (lambda x: -x["c"])
    R_, C_ = s * R, s * C
    broke, pulled = False, False
    for j in range(t + 1, min(t + 1 + horizon, len(bars))):
        x = bars[j]
        if not broke:
            if lo(x) <= C_ - u:
                return "reject", pulled
            if lo(x) <= C_ - p:
                pulled = True
            if cl(x) > R_ + b:
                broke = True
                if hi(x) >= R_ + u:
                    return "hold", pulled
            continue
        if hi(x) >= R_ + u:
            return "hold", pulled
        if cl(x) < R_:
            return "fail", pulled
    return "unresolved", pulled


def build_series(days):
    """Flatten history into aligned series: bars, day index, EMA21 5m, and per bar the last
    completed 15-minute EMA21 with its value 3 bars earlier."""
    flat, owner = [], []
    for d in sorted(days):
        for n, b in enumerate(days[d]):
            flat.append(b)
            owner.append((d, n))
    e5 = ema([b["c"] for b in flat], 21)
    m15 = resample(flat, 15)
    e15 = ema([b["c"] for b in m15], 21)
    idx15 = {b["t"]: n for n, b in enumerate(m15)}
    last15 = []
    for b in flat:
        start = datetime.datetime.combine(b["t"].date(), OPEN)
        k = int((b["t"] - start).total_seconds() // 900)
        done_k = k if ((b["t"] - start).total_seconds() // 300 + 1) % 3 == 0 else k - 1
        t15 = start + datetime.timedelta(minutes=15 * done_k)
        last15.append(idx15.get(t15))
    return flat, owner, e5, e15, last15


def features(side, C, g, flat, e5, e15, last15, day_bars, t, datr):
    s = 1 if side == "R" else -1
    k15 = last15[g]
    if k15 is None or k15 < 3 or g < 6:
        return None
    rng = max(x["h"] for x in day_bars[:t + 1]) - min(x["l"] for x in day_bars[:t + 1])
    tod = (day_bars[t]["t"] - datetime.datetime.combine(day_bars[t]["t"].date(), OPEN)).total_seconds() / 60 / 375
    return [s * (C - e5[g]) / datr, s * (e15[k15] - e15[k15 - 3]) / datr, tod,
            s * (C - flat[g - 6]["c"]) / datr, rng / datr]


def episodes(days, start=None, end=None):
    """All level-test episodes (research/ANALOGS.md) with features and outcomes."""
    datrs = daily_atr(days)
    flat, owner, e5, e15, last15 = build_series(days)
    ds = sorted(days)
    first_g = {}
    for g, (d, n) in enumerate(owner):
        first_g.setdefault(d, g)
    out = []
    for di, d in enumerate(ds):
        if (start and d < start) or (end and d > end) or di == 0 or not datrs.get(d):
            continue
        bars = days[d]
        datr = datrs[d]
        prev = days[ds[di - 1]]
        prev_hl = (max(x["h"] for x in prev), min(x["l"] for x in prev))
        both = prev + bars
        sw = swings(both, 2)
        off = len(prev)
        armed = {"R": None, "S": None}           # the last tested level while not re-armed
        for t in range(len(bars)):
            tm = bars[t]["t"].time()
            C = bars[t]["c"]
            for side in ("R", "S"):
                last_l = armed[side]
                if last_l is not None:
                    away = C <= last_l - 0.25 * datr or C > last_l if side == "R" else C >= last_l + 0.25 * datr or C < last_l
                    if away:
                        armed[side] = None
            if tm < datetime.time(9, 30) or tm > datetime.time(14, 55):
                continue
            g = first_g[d] + t
            for side in ("R", "S"):
                recent = [s["price"] for s in sw if s["known"] <= off + t and s["kind"] == ("H" if side == "R" else "L")][-3:]
                lvl = nearest_level(side, C, candidates(side, C, bars, t, prev_hl, recent), datr)
                if not lvl:
                    continue
                kind, L = lvl
                testing = bars[t]["h"] >= L - 0.10 * datr if side == "R" else bars[t]["l"] <= L + 0.10 * datr
                if not testing:
                    continue
                if armed[side] is not None and abs(armed[side] - L) <= 0.05 * datr:
                    continue
                f = features(side, C, g, flat, e5, e15, last15, bars, t, datr)
                if f is None:
                    continue
                oc, pulled = outcome(side, bars, t, L, datr)
                out.append({"day": d, "t": bars[t]["t"], "side": side, "type": kind, "level": L, "close": C,
                            "f": f, "outcome": oc, "pullback": pulled})
                armed[side] = L
    return out


def live_query(side, prev_bars, today, datr, series):
    """The analog query for the last completed bar of `today`, built exactly like a library
    episode: levels from the bars before it, swings from the prior session + today, the
    same five features. Returns {'type', 'level', 'testing', 'f'} or None."""
    t = len(today) - 1
    C = today[t]["c"]
    prev_hl = (max(x["h"] for x in prev_bars), min(x["l"] for x in prev_bars))
    both = prev_bars + today
    off = len(prev_bars)
    kind_sw = "H" if side == "R" else "L"
    recent = [s["price"] for s in swings(both, 2) if s["known"] <= off + t and s["kind"] == kind_sw][-3:]
    lvl = nearest_level(side, C, candidates(side, C, today, t, prev_hl, recent), datr)
    if not lvl:
        return None
    kind, L = lvl
    testing = today[t]["h"] >= L - 0.10 * datr if side == "R" else today[t]["l"] <= L + 0.10 * datr
    flat, owner, e5, e15, last15 = series
    f = features(side, C, len(flat) - 1, flat, e5, e15, last15, today, t, datr)
    return {"type": kind, "level": L, "testing": testing, "f": f}


def base_rates(lib, side, kind):
    sel = [e for e in lib if e["side"] == side and e["type"] == kind]
    n = len(sel)
    if not n:
        return None
    return {"n": n, "p": {o: sum(1 for e in sel if e["outcome"] == o) / n for o in OUTCOMES},
            "pullback_hold": sum(1 for e in sel if e["outcome"] == "hold" and e["pullback"]) / n}


def zstats(lib):
    m = [sum(e["f"][i] for e in lib) / len(lib) for i in range(5)]
    sd = [math.sqrt(sum((e["f"][i] - m[i]) ** 2 for e in lib) / len(lib)) or 1.0 for i in range(5)]
    return m, sd


def knn(lib, side, kind, f, zs, k=150):
    m, sd = zs
    q = [(f[i] - m[i]) / sd[i] for i in range(5)]
    sel = []
    for e in lib:
        if e["side"] != side or e["type"] != kind:
            continue
        d = sum(((e["f"][i] - m[i]) / sd[i] - q[i]) ** 2 for i in range(5))
        sel.append((d, e))
    if not sel:
        return None
    sel.sort(key=lambda x: x[0])
    near = [e for _, e in sel[:k]]
    n = len(near)
    return {"n": n, "p": {o: sum(1 for e in near if e["outcome"] == o) / n for o in OUTCOMES},
            "pullback_hold": sum(1 for e in near if e["outcome"] == "hold" and e["pullback"]) / n,
            "examples": [(e["t"], e["outcome"]) for e in near[:5]]}


def brier(p, actual):
    return sum((p[o] - (1.0 if o == actual else 0.0)) ** 2 for o in OUTCOMES)


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, mid - half), min(1.0, mid + half))
