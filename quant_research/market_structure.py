"""Closed-candle structure context for Quant alerts."""
from dataclasses import dataclass
from datetime import datetime

from .legacy import N, TA


@dataclass(frozen=True)
class Swing:
    index: int
    price: float


class MarketStructure:
    """Track continuation pivots and the pullback extreme protected by the last break."""

    def __init__(self):
        self.bars = []
        self.pivots = {}
        self.direction = 0
        self.protected = None
        self.continuation = None
        self.last_break_index = None
        self.last_break = None
        self.sweeps = []

    def observe(self, bar):
        self.bars.append(bar)
        self.sweeps = []
        direction, continuation = self.direction, self.continuation
        if direction:
            self.check_boundary(bar, self.protected, -direction, "market_shift", "protected")
            if continuation is not None:
                self.check_boundary(bar, continuation, direction, "bos", "continuation")
        else:
            high, low = self.pivots.get("H"), self.pivots.get("L")
            if high is not None and low is not None and high.price > low.price:
                self.check_boundary(bar, high, 1, "initial_break", "range")
                self.check_boundary(bar, low, -1, "initial_break", "range")
        self.confirm_pivots()

    def confirm_pivots(self):
        window = self.bars[-5:]
        for pivot in TA.swings([bar.as_ta() for bar in window]):
            swing = Swing(len(self.bars) - len(window) + pivot["i"], pivot["price"])
            if not self.direction:
                self.pivots[pivot["kind"]] = swing
            elif (self.continuation is None and pivot["kind"] == ("H" if self.direction > 0 else "L")
                  and swing.index >= self.last_break_index
                  and self.direction * (swing.price - self.last_break["level"]) > 0):
                self.continuation = swing

    def check_boundary(self, bar, swing, direction, kind, boundary):
        if direction * (bar.c - swing.price) > 0:
            self.record_break(bar, swing, direction, kind)
        elif direction * ((bar.h if direction > 0 else bar.l) - swing.price) > 0:
            self.sweeps.append({"boundary": boundary, "side": "high" if direction > 0 else "low",
                                "level": swing.price})

    def record_break(self, bar, swing, direction, kind):
        # A shift starts the new leg at the broken protected swing. A continuation
        # uses the pullback after the preceding impulse's pivot.
        start = swing.index if kind == "market_shift" else swing.index + 1
        if direction > 0:
            offset, extreme = min(enumerate(self.bars[start:]), key=lambda row: row[1].l)
            price = extreme.l
        else:
            offset, extreme = max(enumerate(self.bars[start:]), key=lambda row: row[1].h)
            price = extreme.h
        self.direction = direction
        self.protected = Swing(start + offset, price)
        self.continuation = None
        self.last_break_index = len(self.bars) - 1
        self.last_break = {"kind": kind, "level": swing.price, "at": bar.end.isoformat()}

    def snapshot(self):
        return {
            "bias": {1: "bullish", -1: "bearish", 0: "unconfirmed"}[self.direction],
            "closed_at": self.bars[-1].end.isoformat() if self.bars else None,
            "protected": self.protected.price if self.protected else None,
            "continuation": self.continuation.price if self.continuation else None,
            "last_break": self.last_break,
            "sweeps": self.sweeps,
        }


def structure_lines(structure):
    if not structure:
        return ()
    hourly, local = structure["60"], structure["15"]
    lines = [f"Structure · 1H {hourly['bias']} · 15m {local['bias']}"]
    event = local["last_break"]
    if event:
        label = {"initial_break": "Initial break", "bos": "BOS", "market_shift": "Market shift"}[event["kind"]]
        bullish = local["bias"] == "bullish"
        at = datetime.fromisoformat(event["at"])
        lines.append(f"15m · {label} {'above' if bullish else 'below'} {N.num(event['level'])}"
                     f" · {at:%d %b %H:%M} IST"
                     f" · Protected {'low' if bullish else 'high'} {N.num(local['protected'])}")
        if local["continuation"] is not None:
            lines[-1] += f" · Continuation {'high' if bullish else 'low'} {N.num(local['continuation'])}"
    if local["sweeps"]:
        at = datetime.fromisoformat(local["closed_at"])
        levels = " / ".join(f"{s['side']} {N.num(s['level'])}" for s in local["sweeps"])
        lines.append(f"15m wick sweep · {levels} · {at:%d %b %H:%M} IST")
    return tuple(lines)
