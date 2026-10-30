#!/usr/bin/env python3
"""The trailing exit for sweep setups (rule "sweep_exit": "trail"; "target" is the frozen 2R exit).

On NIFTY, candle by candle after the entry candle:
  stop       the setup's stop until price reaches +1R (BE_R x the risk) in the trade's favour
  breakeven  then the stop moves to the entry
  trail      and from then on, after each closed candle, to that candle's low minus `buffer` points
             (a long) or high plus `buffer` (a short) whenever that is further in the trade's
             favour: the stop follows the previous candle, a little space behind, and never moves back
  no target  out when a candle touches the stop, or at the close of the last candle before 15:15
A candle is checked against the stop it started with, then the stop moves on its close. Fills at
the stop, or at the open when a candle gaps past it. Same input, same result; no look-ahead.
"""

import sweep as S

BE_R = 1.0
BUFFER = 5.0        # points of space between the previous candle's low / high and the trailed stop


def outcome(bars, k, s, flat_by=S.FLAT_BY, buffer=BUFFER):
    """Follow a setup entered at the close of bar k. -> {'why': stop|breakeven|trail|time|open,
    'exit', 'R', 'i', 'stop_now', 'armed'} ('open' means the bars ran out first)."""
    d = 1 if s["dir"] == "long" else -1
    entry, risk, stop = s["entry"], s["risk"], s["stop"]
    be_level, armed = entry + d * BE_R * risk, False

    def out(why, px, i):
        return {"why": why, "exit": px, "R": d * (px - entry) / risk, "i": i, "stop_now": stop, "armed": armed}

    for i in range(k + 1, len(bars)):
        y = bars[i]
        if (y["t"] + S.STEP).time() > flat_by:
            return out("time", bars[i - 1]["c"], i - 1)
        if (y["l"] <= stop) if d > 0 else (y["h"] >= stop):
            px = min(stop, y["o"]) if d > 0 else max(stop, y["o"])
            return out("stop" if not armed else "breakeven" if stop == entry else "trail", px, i)
        if not armed and ((y["h"] >= be_level) if d > 0 else (y["l"] <= be_level)):
            armed, stop = True, entry
        if armed:
            stop = max(stop, y["l"] - buffer) if d > 0 else min(stop, y["h"] + buffer)
    last = bars[-1]
    return out("time" if (last["t"] + S.STEP).time() >= flat_by else "open", last["c"], len(bars) - 1)
