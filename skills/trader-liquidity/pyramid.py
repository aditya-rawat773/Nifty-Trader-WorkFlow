#!/usr/bin/env python3
"""Adding lots to a working sweep trade (rule "sweep_pyramid": "level"; "off" = never add).

While a sweep setup is open, a 5-minute candle that CLOSES across a key level in the trade's direction
(the prior close on the other side) is an add: 1 more lot, bought at that close, riding the trade's own
stop (breakeven at +1R, then the trail) and out with it. The key levels:
  PDH / PDL / PDC   the prior session's high, low and close
  PWH / PWL         the prior week's high and low, while not yet taken this week
  round 100         any multiple of 100
Not on the entry candle, not on the candle that hits the stop, none after the last entry time
(no_entries_after), at most "sweep_pyramid_max" (2) adds; "sweep_pyramid_after_r" (0) > 0 waits until the
trade has gone that many R. Tested on May 2024 - Oct 2026 (spot, the live rules, 1 lot + at most 2 adds,
fills at the trigger close): +65.1R vs +6.8R without adds, worst drawdown -39.3R vs -24.6R; first of 20 add
rules in the later period and positive in the early one, but within noise of the next four (t 1.5).
Judged on closes only, so an add never appears or disappears later.
"""

import math

STEP_MIN = 5
KEYS = (("pdh", "PDH"), ("pdl", "PDL"), ("pdc", "PDC"), ("pwh", "PWH"), ("pwl", "PWL"))


def keys(ctx):
    """[(name, price)] of the day's key levels (round numbers are separate)."""
    return [(n, ctx[k]) for k, n in KEYS if ctx.get(k) is not None]


def _fmt(v):
    return "{:,.0f}".format(v)


def crossed(prev_c, c, levels, d):
    """Names of the levels a close crossed from the prior close, moving in direction d (+1 long, -1 short);
    [] if it moved the other way or crossed nothing. A round 100 counts when it lies in (low, high] of the
    two closes; a key level must lie strictly between them."""
    if d * (c - prev_c) <= 0:
        return []
    lo, hi = sorted((prev_c, c))
    hit = [(v, "%s %s" % (n, _fmt(v))) for n, v in levels if lo < v < hi]
    r = math.floor(lo / 100) * 100 + 100
    while r <= hi:
        hit.append((r, "round %s" % _fmt(r)))
        r += 100
    return [name for _, name in sorted(hit, key=lambda x: d * x[0])]


def adds(bars, k, st, exit_i, why, levels, cutoff, max_adds=2, after_r=0.0):
    """The add candles for a setup entered at the close of bar k that ends in bar exit_i (`why` from
    trail.outcome; an 'open' trade's latest candle counts, a stopped one's exit candle does not).
    -> [{'n', 'i', 'price', 'levels'}]"""
    d = 1 if st["dir"] == "long" else -1
    end = exit_i + 1 if why == "open" else exit_i
    out, ready = [], not after_r
    for t in range(k + 1, min(end, len(bars))):
        b = bars[t]
        close_t = b["t"].hour * 60 + b["t"].minute + STEP_MIN
        if close_t > cutoff.hour * 60 + cutoff.minute:
            break
        if not ready and d * ((b["h"] if d > 0 else b["l"]) - st["entry"]) >= after_r * st["risk"]:
            ready = True                                   # this candle reached it: it may add too
        if not ready:
            continue
        hit = crossed(bars[t - 1]["c"], b["c"], levels, d)
        if hit:
            out.append({"n": len(out) + 1, "i": t, "price": round(b["c"], 2), "levels": hit})
            if len(out) >= max_adds:
                break
    return out


def next_level(close, levels, d):
    """(price, name) of the nearest level a later close would have to cross for an add, from `close`."""
    if d > 0:
        r = math.floor(close / 100) * 100 + 100            # a close at or above it
        cand = [(v, "%s %s" % (n, _fmt(v))) for n, v in levels if v > close] + [(r, "round %s" % _fmt(r))]
        return min(cand)
    r = math.floor(close / 100) * 100                      # a close below it (sitting on it: any lower close)
    cand = [(v, "%s %s" % (n, _fmt(v))) for n, v in levels if v < close] + [(r, "round %s" % _fmt(r))]
    return max(cand)


def text(cfg):
    """'add 1 lot on a 5m close across PDH/PDL/PDC/PWH/PWL or a round 100, at most 2'."""
    after = float(cfg.get("sweep_pyramid_after_r", 0) or 0)
    return "add 1 lot on a 5m close across PDH / PDL / PDC / PWH / PWL or a round 100 in the trade's direction, " \
           "at most %d%s" % (int(cfg.get("sweep_pyramid_max", 2)), ", once the trade is +%gR" % after if after else "")
