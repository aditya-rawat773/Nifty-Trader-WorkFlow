#!/usr/bin/env python3
"""The trailing exit for sweep setups (rule "sweep_exit": "trail"; "target" is the frozen 2R exit).

On NIFTY, candle by candle after the entry candle:
  stop       the setup's stop until price reaches +1R (BE_R x the risk) in the trade's favour
  breakeven  then the stop moves to the entry
  trail      and from then on, after each closed candle (rule "sweep_trail_style"):
               "atr" (default): to the best price since the entry minus 1.5 x ATR(14) of the 5m candles
                        (rule "sweep_trail_atr") for a long, plus it for a short
               "candle": to the previous candle's low minus `buffer` points (high plus it, a short)
             whichever is further in the trade's favour; the stop never moves back
  no target  out when a candle touches the stop, or at the close of the last candle before 15:15
Compared on May 2024 - Oct 2026 (spot, the live rules): the ATR trail was best of nine exits in the early
period no rule was tuned on (-0.015R a trade vs -0.073R for the candle trail) and +0.008R over all.
A candle is checked against the stop it started with, then the stop moves on its close. Fills at
the stop, or at the open when a candle gaps past it. Same input, same result; no look-ahead.
"""

import sweep as S
import ta

BE_R = 1.0
BUFFER = 5.0        # points of space between the previous candle's low / high and the trailed stop


def text(st):
    """'trail 1.5 ATR(5m) behind the best price' / 'trail 5 pts behind the previous candle'."""
    if st.get("trail_style") == "atr":
        return "trail %g ATR(5m) behind the best price" % st["trail_atr"]
    return "trail %g pts behind the previous candle" % st["trail_buffer"]


def args(st):
    """The /trader-exit options for the same trail."""
    if st.get("trail_style") == "atr":
        return ["--breakeven", "0.5", "--trail", "atr", "--trail-atr", "%g" % st["trail_atr"]]
    return ["--breakeven", "0.5", "--trail", "candle", "--trail-buffer", "%g" % st["trail_buffer"]]


def outcome(bars, k, s, flat_by=S.FLAT_BY, buffer=BUFFER, style="candle", lookback=1, start_r=BE_R, atr_mult=1.5):
    """Follow a setup entered at the close of bar k. -> {'why': stop|breakeven|trail|time|open,
    'exit', 'R', 'i', 'stop_now', 'armed'} ('open' means the bars ran out first).
    The trail starts once the trade has been start_r in profit (breakeven always at +BE_R) and, after each
    closed candle, moves the stop (only ever in the trade's favour) to:
      style "candle"  the lowest low (long) / highest high (short) of the last `lookback` candles -+ buffer
      style "swing"   the last confirmed 5m swing low / high (fractal n = 2) made after the entry -+ buffer
      style "atr"     the best price since the entry -+ atr_mult x ATR(14) of the 5m candles"""
    d = 1 if s["dir"] == "long" else -1
    entry, risk, stop = s["entry"], s["risk"], s["stop"]
    be_level, armed = entry + d * BE_R * risk, False
    best = entry
    atrs = ta.atr(bars) if style == "atr" else None

    def out(why, px, i):
        return {"why": why, "exit": px, "R": d * (px - entry) / risk, "i": i, "stop_now": stop, "armed": armed}

    for i in range(k + 1, len(bars)):
        y = bars[i]
        if (y["t"] + S.STEP).time() > flat_by:
            return out("time", bars[i - 1]["c"], i - 1)
        if (y["l"] <= stop) if d > 0 else (y["h"] >= stop):
            px = min(stop, y["o"]) if d > 0 else max(stop, y["o"])
            return out("stop" if not armed else "breakeven" if stop == entry else "trail", px, i)
        best = max(best, y["h"]) if d > 0 else min(best, y["l"])
        if not armed and ((y["h"] >= be_level) if d > 0 else (y["l"] <= be_level)):
            armed, stop = True, entry
        if armed and d * (best - entry) >= start_r * risk:
            lv = None
            if style == "candle":
                seen = bars[max(0, i - lookback + 1):i + 1]
                lv = min(b["l"] for b in seen) - buffer if d > 0 else max(b["h"] for b in seen) + buffer
            elif style == "swing" and i - 4 >= 0 and i - 2 > k:     # candle i-2 is a swing, confirmed by i-1, i
                p = bars[i - 2]
                if d > 0 and all(p["l"] < bars[j]["l"] for j in (i - 4, i - 3)) and \
                        all(p["l"] <= bars[j]["l"] for j in (i - 1, i)):
                    lv = p["l"] - buffer
                elif d < 0 and all(p["h"] > bars[j]["h"] for j in (i - 4, i - 3)) and \
                        all(p["h"] >= bars[j]["h"] for j in (i - 1, i)):
                    lv = p["h"] + buffer
            elif style == "atr":
                lv = best - d * atr_mult * atrs[i]
            if lv is not None:
                stop = max(stop, lv) if d > 0 else min(stop, lv)
    last = bars[-1]
    return out("time" if (last["t"] + S.STEP).time() >= flat_by else "open", last["c"], len(bars) - 1)
