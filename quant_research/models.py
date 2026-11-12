"""Immutable research inputs. Internal naive datetimes are exchange-local IST."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from math import isfinite
from zoneinfo import ZoneInfo

STEP = timedelta(minutes=5)
MINUTE = timedelta(minutes=1)
IST = ZoneInfo("Asia/Kolkata")


def timestamp(value: str) -> datetime:
    at = datetime.fromisoformat(value)
    return at.astimezone(IST).replace(tzinfo=None) if at.tzinfo else at


@dataclass(frozen=True)
class Bar:
    start: datetime
    o: float
    h: float
    l: float
    c: float
    duration: timedelta = STEP

    def __post_init__(self):
        if (not all(isfinite(v) and v > 0 for v in (self.o, self.h, self.l, self.c))
                or self.l > min(self.o, self.c) or self.h < max(self.o, self.c)):
            raise ValueError(f"Invalid OHLC at {self.start}")

    @property
    def end(self):
        return self.start + self.duration

    def as_ta(self):
        return {"t": self.start, "o": self.o, "h": self.h, "l": self.l, "c": self.c}


@dataclass(frozen=True)
class Session:
    day: date
    opens: datetime
    closes: datetime
    step: timedelta = STEP

    def __post_init__(self):
        if (self.opens.date() != self.day or self.closes.date() != self.day
                or self.step not in (MINUTE, STEP) or self.closes <= self.opens
                or (self.closes - self.opens) % self.step):
            raise ValueError(f"Invalid spot session for {self.day}")

    @property
    def interval(self):
        return self.step // MINUTE

    @property
    def flat(self):
        return min(self.closes - self.step, datetime.combine(self.day, time(15, 15)))

    def starts(self):
        return tuple(self.opens + i * self.step for i in range((self.closes - self.opens) // self.step))


@dataclass(frozen=True)
class Contract:
    security_id: str
    side: str
    strike: float
    expiry: date
    lot: int
    known_at: datetime
    valid_until: datetime
    underlying: str = "NIFTY"
    segment: str = "NSE_FNO"
    instrument: str = "OPTIDX"
    tick: float = 0.05

    def __post_init__(self):
        if (not self.security_id or self.side not in ("CE", "PE")
                or (self.underlying, self.segment, self.instrument) != ("NIFTY", "NSE_FNO", "OPTIDX")
                or type(self.lot) is not int or self.lot < 1 or not isfinite(self.strike) or self.strike <= 0
                or not isfinite(self.tick) or self.tick <= 0
                or self.valid_until <= self.known_at or self.known_at.date() > self.expiry):
            raise ValueError(f"Invalid historical NIFTY contract {self.security_id}")


@dataclass(frozen=True)
class Quote:
    security_id: str
    event_at: datetime
    available_at: datetime
    bid: float
    ask: float
    bid_qty: int
    ask_qty: int

    def __post_init__(self):
        if (self.event_at > self.available_at or not isfinite(self.bid) or not isfinite(self.ask)
                or not 0 < self.bid <= self.ask or type(self.bid_qty) is not int or type(self.ask_qty) is not int
                or min(self.bid_qty, self.ask_qty) < 0):
            raise ValueError(f"Invalid quote for {self.security_id} at {self.event_at}")
