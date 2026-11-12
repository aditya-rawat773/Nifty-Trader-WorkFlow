"""Untaken daily swing highs and lows built from verified Dhan spot sessions."""
from datetime import timedelta

from .legacy import TA
from .levels import ZoneRules, aggregate_bars
from .models import MINUTE


def taken(price, side, high, low, penetration):
    return high - price >= penetration if side == "resistance" else price - low >= penetration


def still_untaken(data, day, price, side, known_at, penetration):
    """Verify that a historical reference has not already been taken before this session."""
    for session in data.sessions:
        if session.day >= day:
            break
        if session.closes <= known_at:
            continue
        if not data.complete(session) or any(
                taken(price, side, b.h, b.l, penetration)
                for b in data.session_bars(session) if b.start >= known_at):
            return False
    return True


def daily_pool_candidates(data, day, penetration):
    """Require a full daily candle on either side and evidence through the prior close."""
    start = day - timedelta(days=60)
    candles = []
    for session in data.sessions:
        if not start <= session.day < day:
            continue
        if not data.complete(session):
            # An unobserved session could have taken any earlier pool.
            candles.clear()
            continue
        minutes = (session.closes - session.opens) // MINUTE
        candles.append(aggregate_bars(data.session_bars(session), minutes))
    pools = []
    for swing in TA.swings([bar.as_ta() for bar in candles], n=1):
        price = swing["price"]
        high = swing["kind"] == "H"
        side = "resistance" if high else "support"
        if any(taken(price, side, b.h, b.l, penetration) for b in candles[swing["known"] + 1:]):
            continue
        pools.append({"type": "daily_swing", "side": side, "price": price,
                      "label": "Daily BSL" if high else "Daily SSL",
                      "created_at": swing["t"].isoformat(),
                      "known_at": candles[swing["known"]].end.isoformat(),
                      "status": "reference", "consumed_at": None})
    return pools, candles[-1].c if candles else None


def add_daily_liquidity(screen, historical, candidates, prior_close, bars, penetration):
    """Check all prior pools against the observed session and draw the nearest untaken levels."""
    high = max((bar.h for bar in bars), default=float("-inf"))
    low = min((bar.l for bar in bars), default=float("inf"))
    active = [p for p in candidates if not taken(p["price"], p["side"], high, low, penetration)]
    screen["daily_liquidity_pools"] = active
    references = screen.get("reference_levels", [])
    prices = [p["price"] for p in references]
    prices.extend(p["price"] for p in screen.get("pools", ()) if p["type"] in ("PDH", "PDL"))
    close = bars[-1].c if bars else prior_close
    gap = 2 * ZoneRules().width
    selected = []
    if close is not None:
        for side, direction in (("support", -1), ("resistance", 1)):
            ahead = [p for p in active if p["side"] == side and direction * (p["price"] - close) >= 0]
            count = 0
            for pool in sorted(ahead, key=lambda p: abs(p["price"] - close)):
                if any(abs(pool["price"] - price) <= gap for price in prices):
                    continue
                prices.append(pool["price"])
                selected.append(pool)
                count += 1
                if count == 2:
                    break
    historical = [p for p in historical if all(abs(p["price"] - pool["price"]) > gap for pool in selected)]
    if references or selected or historical:
        screen["reference_levels"] = [*references, *selected, *historical]
