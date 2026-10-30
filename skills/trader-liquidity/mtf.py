#!/usr/bin/env python3
"""Higher-timeframe levels inside liquidity pools (/trader-liquidity, rule "sweep_htf_labels": true).

sweep.py builds the pools (zones) and grades them. annotate() names the higher-timeframe levels
that sit inside a pool (its low / high +- tol) as extra labels, and changes nothing else: not the
pool, not its grade, not which sweeps or setups happen. regrade() would also add their weights to
the grade; it is kept for research only: tested on May 2024 - Oct 2026, it did not make the grade
predict reversals any better (strong pools are swept back least often either way).

  15m swing high / low     2   fractal (n = 2) on 15-minute candles, the last 5 sessions
  45m swing high / low     3   fractal on 45-minute candles, the last 10 sessions
  daily swing high / low   3   fractal on daily candles, the last 40 sessions
  this week's high / low   2   from this week's sessions before today
  prior month high / low   3

Only prior sessions, and only levels no later candle traded beyond up to yesterday's close: all
known at today's open, so a pool's grade never changes during the day. A swing counts once, at
its highest timeframe: a 45m swing high is also a 15m and a 5m one at the same price, so it adds
3 in all, not 1 + 2 + 3. A level at the same price as one of the pool's own levels adds only what
its weight exceeds that level's.
"""

import datetime

import sweep as S
import ta

WEIGHT = {"S15": 2, "S45": 3, "D1": 3, "CW": 2, "PM": 3}
LOOKBACK = {"S15": 5, "S45": 10, "D1": 40}
RANK = {"S15": 1, "CW": 2, "S45": 3, "D1": 4, "PM": 5}    # on equal weight, the longer timeframe names it
NAME = {"S15": "15m swing", "S45": "45m swing", "D1": "daily swing", "CW": "this week's", "PM": "prior month"}


def _untaken(price, high, later):
    """No candle in `later` traded beyond the level (above a high / below a low)."""
    return all((b["h"] <= price) if high else (b["l"] >= price) for b in later)


def _swings(kind, candles, note):
    out = []
    for s in ta.swings(candles, 2):
        hi = s["kind"] == "H"
        if _untaken(s["price"], hi, candles[s["i"] + 1:]):
            out.append({"kind": kind, "high": hi, "price": s["price"], "w": WEIGHT[kind], "note": note(s)})
    return out


def levels(days, day):
    """The higher-timeframe levels known at `day`'s open. days: {date: 5m bars} (prior sessions used)."""
    ds = [x for x in sorted(days) if x < day]
    if not ds:
        return []
    out = []
    for kind, minutes in (("S15", 15), ("S45", 45)):
        bars = [b for x in ds[-LOOKBACK[kind]:] for b in days[x]]
        candles = ta.resample(bars, minutes, complete_only=False)   # keeps each session's last, shorter 45m candle
        out += _swings(kind, candles, lambda s: s["t"].strftime("%a %H:%M"))
    daily = [{"t": datetime.datetime.combine(x, datetime.time(9, 15)), "o": days[x][0]["o"],
              "h": max(b["h"] for b in days[x]), "l": min(b["l"] for b in days[x]), "c": days[x][-1]["c"]}
             for x in ds[-LOOKBACK["D1"]:]]
    out += _swings("D1", daily, lambda s: s["t"].strftime("%d %b"))
    wk = [x for x in ds[-5:] if x.isocalendar()[:2] == day.isocalendar()[:2]]
    if wk:
        bars = [b for x in wk for b in days[x]]
        for hi in (True, False):
            v = max(b["h"] for b in bars) if hi else min(b["l"] for b in bars)
            out.append({"kind": "CW", "high": hi, "price": v, "w": WEIGHT["CW"], "note": ""})
    first = day.replace(day=1)
    pm = [x for x in ds if (first - datetime.timedelta(days=1)).replace(day=1) <= x < first]
    if pm:
        bars = [b for x in pm for b in days[x]]
        since = [b for x in ds if x >= first for b in days[x]]
        for hi in (True, False):
            v = max(b["h"] for b in bars) if hi else min(b["l"] for b in bars)
            if _untaken(v, hi, since):
                out.append({"kind": "PM", "high": hi, "price": v, "w": WEIGHT["PM"], "note": ""})
    return out


def label(lv):
    if lv["kind"] in ("CW", "PM"):
        return "%s %s" % (NAME[lv["kind"]], "high" if lv["high"] else "low")
    return "%s %s %s" % (NAME[lv["kind"]], "high" if lv["high"] else "low", lv["note"])


def inside(z, extra, tol, hi=None, lo=None):
    """{price: the highest-timeframe level there} for the levels inside zone z, on its side. hi / lo: today's
    extremes so far; a level they already traded beyond is no longer resting liquidity and is left out."""
    high = z["side"] == "BSL"
    best = {}
    for lv in extra:
        if lv["high"] != high or not z["lo"] - tol <= lv["price"] <= z["hi"] + tol:
            continue
        if (hi is not None and high and lv["price"] < hi) or (lo is not None and not high and lv["price"] > lo):
            continue
        k = round(lv["price"], 2)
        if k not in best or (lv["w"], RANK[lv["kind"]]) > (best[k]["w"], RANK[best[k]["kind"]]):
            best[k] = lv
    return best


def annotate(z, extra, tol, hi=None, lo=None):
    """A copy of zone z with 'htf': the higher-timeframe levels inside it, heaviest first. Grade unchanged."""
    best = inside(z, extra, tol, hi, lo)
    return dict(z, htf=[label(lv) for lv in sorted(best.values(), key=lambda x: (-x["w"], -RANK[x["kind"]]))]) \
        if best else z


def regrade(z, extra, tol):
    """Research only: a copy of zone z with the higher-timeframe levels inside it added to its strength,
    each counted once at its highest timeframe; tier and labels recomputed."""
    best = inside(z, extra, tol)
    high = z["side"] == "BSL"
    if not best:
        return z
    own = {}
    for kind, v, _ in z["members"]:
        own[round(v, 2)] = max(own.get(round(v, 2), 0), S.WEIGHT[kind])
    add = sum(max(0, lv["w"] - own.get(k, 0)) for k, lv in best.items())
    if not add:
        return z
    out = dict(z, strength=z["strength"] + add, mtf=[label(lv) for lv in sorted(best.values(), key=lambda x: -x["w"])],
               kinds=sorted(set(z["kinds"]) | {lv["kind"] + ("H" if high else "L") for lv in best.values()}))
    out["labels"] = out["mtf"] + [x for x in z["labels"] if x not in out["mtf"]]
    out["tier"] = "strong" if out["strength"] >= 4 else "medium" if out["strength"] >= 2 else "weak"
    return out
