#!/usr/bin/env python3
"""Is a sweep setup strong? (/trader-liquidity, rule "sweep_strong": true; false = every setup)

From the sweep notes: the level must be one many traders can see, and price must visibly reject it.
  pool       the swept pool is graded medium or strong (PDH / PDL / PDC, prior week, equal highs or
             lows, several levels together); a weak pool (one swing, one round number) is not enough
  rejection  a candle pattern at the sweep, from the candle that pierced the pool to the one that
             closed back inside:
               pin bar    the wick on the swept side is at least half the candle's range
               engulfing  the confirming candle closes in the trade direction and its body covers the
                          body of the candle before it, which went the other way
Judged only on candles up to the confirming close, so a setup's verdict never changes later.
"""

PIN_WICK = 0.5


def check(e, prior, today):
    """e: a confirmed sweep from sweep.scan (side, zone, j = pierce candle, i = confirming candle).
    -> (strong, why): the pool and pattern that make it strong, or the reason it is not."""
    short = e["side"] == "BSL"
    tier = e["zone"]["tier"]
    if tier == "weak":
        return False, "the swept pool is weak"

    def pin(b):
        rng = b["h"] - b["l"]
        wick = b["h"] - max(b["o"], b["c"]) if short else min(b["o"], b["c"]) - b["l"]
        return rng > 0 and wick >= PIN_WICK * rng

    for x in range(e["j"], e["i"] + 1):
        if pin(today[x]):
            return True, "%s pool, pin bar (%s candle)" % (tier, today[x]["t"].strftime("%H:%M"))
    c = today[e["i"]]
    p = today[e["i"] - 1] if e["i"] else (prior[max(prior)][-1] if prior else None)
    if p:
        down = lambda b: b["c"] < b["o"]
        up = lambda b: b["c"] > b["o"]
        if (down(c) and up(p)) if short else (up(c) and down(p)):
            if min(c["o"], c["c"]) <= min(p["o"], p["c"]) and max(c["o"], c["c"]) >= max(p["o"], p["c"]):
                return True, "%s pool, engulfing (%s candle)" % (tier, c["t"].strftime("%H:%M"))
    return False, "no rejection candle (pin bar or engulfing)"
