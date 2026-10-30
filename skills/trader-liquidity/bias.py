#!/usr/bin/env python3
"""The 15-minute trend a sweep setup must agree with (/trader-liquidity, rule "sweep_bias": "15m").

Trend = the direction of the last 15m break of structure, as trader-analysis reads it (ta.structure):
a 15m candle CLOSES beyond the last confirmed, unbroken fractal swing (n = 2). With the trend it is
a BOS; against it, a CHoCH, and only a CHoCH flips the trend (the ICT notes' definitions; the close,
not a wick, as their CISD asks). An uptrend allows only longs (sell-side sweeps), a downtrend only
shorts (buy-side sweeps); no break yet allows both.

Built from the 6 prior sessions and today's bars up to the bar being judged, complete 15m candles
only, so a setup's bias is fixed when it confirms and never changes as later bars arrive.
"""

import ta

LOOKBACK = 6          # prior sessions, as /trader-analysis reads structure
WANT = {"up": "long", "down": "short"}


def at(prior, today, upto):
    """The 15m trend known at the close of today[upto] (upto = -1: before the open).
    prior: {date: 5m bars} of sessions before today. -> {'trend': 'up'|'down'|None, 'kind', 't', 'level'}"""
    bars = [b for d in sorted(prior)[-LOOKBACK:] for b in prior[d]] + today[:upto + 1]
    m15 = ta.resample(bars, 15)
    ev, trend = ta.structure(m15, ta.swings(m15))
    last = ev[-1] if ev else None
    return {"trend": trend, "kind": last and last["kind"], "t": last and last["t"], "level": last and last["level"]}


def allows(b, direction):
    """Does bias `b` allow a 'long' / 'short' setup?"""
    want = WANT.get(b["trend"])
    return want is None or want == direction


def text(b):
    """'15m uptrend (BOS, Thu 13:45 candle)'."""
    if not b["trend"]:
        return "no 15m trend yet"
    return "15m %strend (%s, %s candle)" % (b["trend"], b["kind"], b["t"].strftime("%a %H:%M"))
