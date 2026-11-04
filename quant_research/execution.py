"""Single-lot, long-only historical execution and independent risk checks."""
from bisect import bisect_left
from dataclasses import dataclass
from datetime import date, datetime
import math

from .legacy import N, RISK
from .models import STEP

FEE_VERSION = "NSE-NIFTY-2024-10-to-2026-11-v1"
EXECUTION_VERSION = "nifty-lot-replay-v1"


def fee_config(day):
    if not date(2024, 10, 1) <= day <= date(2026, 11, 3):
        raise ValueError("Fee schedule outside verified study dates")
    return dict(brokerage_per_order=20, exchange_pct=0.03553, sebi_pct=0.0001, stamp_buy_pct=0.003,
                gst_pct=18, stt_sell_pct=0.15 if day >= date(2026, 4, 1) else 0.10)


def fees(buy, sell, qty, day):
    return N.charges(buy * qty, sell * qty, fee_config(day))


@dataclass(frozen=True)
class Scenario:
    name: str
    slippage_bps: float
    impact_bps: float
    candle_half_spread_bps: float


SCENARIOS = (Scenario("optimistic", 0, 0, 25), Scenario("realistic", 5, 5, 50),
             Scenario("stressed", 15, 10, 100), Scenario("adverse", 30, 20, 150))


@dataclass(frozen=True)
class ExecutionRules:
    mode: str = "quotes"
    stop_model: str = "SPOT_STRUCTURE_STOP"
    premium_stop_pct: float = 0.30
    sensitivity: float = 0.50
    quote_age_seconds: int = 2
    max_spread_pct: float = 2
    entry_bars: int = 1


@dataclass(frozen=True)
class RiskPolicy:
    capital: float = 150_000
    per_trade: float = 0.005
    daily: float = 0.02
    concurrent: float = 0.01
    daily_entries: int = 3
    consecutive_losses: int = 2
    emergency_at: datetime | None = None


@dataclass(frozen=True)
class Fill:
    event_at: datetime
    available_at: datetime
    price: float
    reference: float
    spread_cost: float
    slippage: float
    impact: float


@dataclass(frozen=True)
class Trade:
    signal_id: str
    security_id: str
    side: str
    strike: float
    expiry: date
    quantity: int
    signal_at: datetime
    order_at: datetime
    entry: Fill
    exit: Fill
    trigger_at: datetime
    reason: str
    spot_stop: float
    estimated_stop_premium: float
    target: float
    planned_risk: float
    fees: float
    gross: float
    net: float
    realized_loss: float
    r: float
    pool_type: str
    zone_types: tuple[str, ...]
    regime: str


@dataclass(frozen=True)
class Outcome:
    trade: Trade | None = None
    reason: str | None = None
    unresolved: dict | None = None
    decision_at: datetime | None = None


def choose_contract(contracts, sessions, signal):
    day = signal.at.date()
    following = next((session.day for session in sessions
                      if session.day > day and session.closes - session.opens >= 75 * STEP), None)
    if following is None:
        return None
    eligible = (c for c in contracts if c.side == signal.candidate.side and c.known_at <= signal.at < c.valid_until
                and c.expiry >= following)
    return min(eligible, key=lambda c: (c.expiry, abs(c.strike - signal.confirmation.c), c.strike, c.security_id),
               default=None)


def eligible_quote(quote, contract, rules, buy):
    age = (quote.available_at - quote.event_at).total_seconds()
    if age > rules.quote_age_seconds:
        return "stale_quote"
    if (quote.ask_qty if buy else quote.bid_qty) < contract.lot:
        return "insufficient_depth_no_partial_fill"
    spread = (quote.ask - quote.bid) / ((quote.ask + quote.bid) / 2) * 100
    if buy and spread > rules.max_spread_pct:
        return "spread_above_limit"
    return None


def price_fill(event, at, reference, side_price, tick, scenario, buy):
    direction = 1 if buy else -1
    slip = side_price * scenario.slippage_bps / 10_000
    impact = side_price * scenario.impact_bps / 10_000
    raw = (side_price + direction * (slip + impact)) / tick
    ticks = math.ceil(raw - 1e-9) if buy else math.floor(raw + 1e-9)
    price = round(ticks * tick, 8)
    if price < tick:
        return None
    return Fill(event, at, price, reference, abs(side_price - reference), slip, impact)


def quote_fill(q, contract, scenario, buy):
    return price_fill(q.event_at, q.available_at, (q.bid + q.ask) / 2, q.ask if buy else q.bid,
                      contract.tick, scenario, buy)


def candle_fill(at, price, contract, scenario, buy):
    spread = price * scenario.candle_half_spread_bps / 10_000
    return price_fill(at, at, price, price + spread if buy else price - spread, contract.tick, scenario, buy)


def net_at(entry, exit_price, qty, day):
    return round((exit_price - entry) * qty - fees(entry, exit_price, qty, day), 2)


def net_target(entry, risk, qty, day, tick, target_r):
    """Binary search over the exchange price grid after estimated round-trip fees."""
    lo = math.ceil(entry / tick)
    hi = lo + 1
    while net_at(entry, hi * tick, qty, day) < target_r * risk:
        hi = lo + 2 * (hi - lo)
    while lo < hi:
        mid = (lo + hi) // 2
        if net_at(entry, mid * tick, qty, day) >= target_r * risk:
            hi = mid
        else:
            lo = mid + 1
    return round(lo * tick, 8)


class Portfolio:
    def __init__(self, policy):
        self.policy = policy
        self.trades = []
        self.ids = set()
        self.unresolved = None

    def assess(self, signal, contract, session, entry, stop, target, risk):
        policy = self.policy
        if policy.emergency_at and entry.available_at >= policy.emergency_at:
            return "trading_suspended"
        if self.unresolved:
            return "portfolio_position_open" if entry.available_at < self.unresolved else "trading_suspended"
        if signal.candidate.signal_id in self.ids:
            return "duplicate_signal_or_order"
        finished = [t for t in self.trades if t.exit.available_at <= entry.available_at]
        opened = [t for t in self.trades if t.entry.available_at <= entry.available_at < t.exit.available_at]
        if opened:
            return "portfolio_position_open"
        today = [t for t in finished if t.entry.available_at.date() == session.day]
        recent = today[-policy.consecutive_losses:]
        if len(recent) == policy.consecutive_losses and all(t.net < 0 for t in recent):
            return "consecutive_loss_limit"
        if risk > policy.capital * policy.per_trade:
            return "trade_risk_limit"
        if risk > policy.capital * policy.concurrent:
            return "concurrent_risk_limit"
        if sum(t.realized_loss for t in today) + risk > policy.capital * policy.daily:
            return "daily_loss_limit"
        cfg = N.DEFAULTS.copy()
        cfg.update(fee_config(session.day))
        cfg.update(max_loss_per_trade=policy.capital * policy.per_trade, daily_loss_limit=policy.capital * policy.daily,
                   max_trades_per_day=policy.daily_entries, max_lots=1, max_premium_outlay=policy.capital,
                   min_rr=0, min_premium=0, max_spread_pct=2, no_entries_before="00:00", no_entries_after="23:59",
                   flat_by=session.flat.strftime("%H:%M"))
        ledger = {"cash": policy.capital + sum(t.net for t in finished), "positions": [],
                  "trades": [{"entry_time": t.entry.available_at.isoformat(), "exit_time": t.exit.available_at.isoformat(),
                              "pnl": t.net, "order_id": t.signal_id} for t in today]}
        order = {"paper": True, "mode": "replay", "underlying": contract.underlying, "segment": contract.segment,
                 "instrument": contract.instrument, "action": "BUY", "side": contract.side, "id": signal.candidate.signal_id,
                 "contract": {"side": contract.side, "security_id": contract.security_id,
                              "expiry": contract.expiry.isoformat()},
                 "lot_size": contract.lot, "lots": 1, "qty": contract.lot, "limit_price": entry.price,
                 "stop": stop, "target": target}
        _, blocks, _, _ = RISK.check(order, cfg, ledger, entry.available_at,
                                     replay_session=(session.opens, session.closes))
        return "; ".join(blocks) if blocks else None


def find_entry(signal, session, contract, quotes, candles, rules, scenario):
    until = signal.at + rules.entry_bars * STEP
    reason = "no_entry_price_in_window"
    if rules.mode == "quotes":
        for quote in quotes:
            if quote.available_at > until or quote.available_at >= min(session.flat, contract.valid_until):
                break
            if quote.event_at <= signal.at:
                continue
            reason = eligible_quote(quote, contract, rules, buy=True)
            if reason is None:
                return quote_fill(quote, contract, scenario, buy=True), None
    else:
        for prev, current in zip(candles, candles[1:]):
            at = current.bar.start
            if at > until or at >= min(session.flat, contract.valid_until):
                break
            if at > signal.at and prev.bar.end == at and prev.volume >= contract.lot:
                return candle_fill(at, current.bar.o, contract, scenario, buy=True), None
    return None, reason


def spot_trigger(spot, entry_at, signal, flat):
    """Use closed bars; an entry-bar extreme has unknown order and is treated adversely."""
    bullish = signal.candidate.side == "CE"
    for b in spot:
        if entry_at < b.end <= flat and (b.l <= signal.stop if bullish else b.h >= signal.stop):
            return b.end
    return None


def find_exit(spot, session, signal, contract, quotes, candles, entry, target, premium_stop, rules, scenario, policy):
    flat = session.flat
    stop = spot_trigger(spot, entry.available_at, signal, flat) if rules.stop_model == "SPOT_STRUCTURE_STOP" else None
    mandatory = [(flat, "force_exit")]
    if stop is not None:
        mandatory.append((stop, "spot_stop"))
    if policy.emergency_at is not None and policy.emergency_at.date() == session.day:
        mandatory.append((policy.emergency_at, "emergency_exit"))
    trigger, reason = min(mandatory, key=lambda item: (item[0], item[1] == "force_exit"))
    if rules.mode == "quotes":
        for quote in quotes:
            at = quote.available_at
            if (quote.event_at <= entry.available_at or at >= min(session.closes, contract.valid_until)
                    or eligible_quote(quote, contract, rules, buy=False)):
                continue
            fill = quote_fill(quote, contract, scenario, buy=False)
            if fill is None:
                continue
            if at >= trigger:
                if quote.event_at > trigger or (reason == "force_exit" and quote.event_at == trigger):
                    return fill, trigger, reason
            elif fill.price <= premium_stop and rules.stop_model == "FIXED_PREMIUM_STOP":
                return fill, at, "premium_stop"
            elif fill.price >= target:
                return fill, at, "net_target"
    else:
        for prev, option in zip(candles, candles[1:]):
            b = option.bar
            if b.start >= min(session.closes, contract.valid_until):
                break
            if b.start >= trigger and b.start > entry.available_at and prev.bar.end == b.start and prev.volume >= contract.lot:
                fill = candle_fill(b.start, b.o, contract, scenario, buy=False)
                if fill:
                    return fill, trigger, reason
            if not entry.available_at <= b.start or b.end >= min(trigger, contract.valid_until):
                continue
            if option.volume < contract.lot:
                continue
            # A completed bar can establish a stop trigger. Target requires the whole bar through the limit.
            low = candle_fill(b.end, b.l, contract, scenario, buy=False)
            if rules.stop_model == "FIXED_PREMIUM_STOP" and (low is None or low.price <= premium_stop):
                trigger, reason = b.end, "premium_stop"
            elif low and low.price >= target:
                return Fill(b.end, b.end, target, b.l, low.spread_cost, low.slippage, low.impact), b.end, "net_target"
    return None, trigger, reason


def simulate(signal, dataset, session, portfolio, rules, scenario, target_r):
    if signal.at >= session.flat:
        return Outcome(reason="past_session_cutoff")
    contract = choose_contract(dataset.contracts, dataset.sessions, signal)
    if contract is None:
        return Outcome(reason="no_point_in_time_contract")
    if contract.expiry not in {s.day for s in dataset.sessions}:
        return Outcome(reason="expiry_session_unverified")
    quotes = dataset.quotes.get(contract.security_id, ())
    candles = dataset.option_bars.get(contract.security_id, ())
    q_start = bisect_left(quotes, signal.at, key=lambda q: q.available_at)
    q_stop = bisect_left(quotes, session.closes, key=lambda q: q.available_at)
    quotes = quotes[q_start:q_stop]
    c_start = bisect_left(candles, session.opens, key=lambda b: b.bar.start)
    c_stop = bisect_left(candles, session.closes, key=lambda b: b.bar.start)
    candles = candles[c_start:c_stop]
    entry, reason = find_entry(signal, session, contract, quotes, candles, rules, scenario)
    if entry is None:
        return Outcome(reason=reason or "non_executable_entry",
                       decision_at=min(signal.at + rules.entry_bars * STEP, session.flat, contract.valid_until))
    spot = dataset.session_bars(session)
    trigger = spot_trigger(spot, signal.at, signal, entry.available_at)
    if trigger is not None:
        return Outcome(reason="spot_stop_before_entry", decision_at=trigger)
    qty = contract.lot
    loss_points = (entry.price * rules.premium_stop_pct if rules.stop_model == "FIXED_PREMIUM_STOP"
                   else abs(signal.confirmation.c - signal.stop) * rules.sensitivity)
    stop = max(contract.tick, entry.price - loss_points)
    risk = round(-net_at(entry.price, stop, qty, session.day), 2)
    target = net_target(entry.price, risk, qty, session.day, contract.tick, target_r)
    reason = portfolio.assess(signal, contract, session, entry, stop, target, risk)
    if reason:
        return Outcome(reason=reason, decision_at=entry.available_at)
    portfolio.ids.add(signal.candidate.signal_id)
    exit_fill, trigger, reason = find_exit(spot, session, signal, contract, quotes, candles, entry, target, stop,
                                           rules, scenario, portfolio.policy)
    if exit_fill is None:
        portfolio.unresolved = session.closes
        return Outcome(reason="missing_exit_evidence", decision_at=session.closes,
                       unresolved={"entry": entry, "contract": contract, "signal_id": signal.candidate.signal_id,
                                   "signal_at": signal.at, "order_at": signal.at, "exit_trigger_at": trigger,
                                   "spot_stop": signal.stop, "target": target, "reason": reason})
    gross = round((exit_fill.price - entry.price) * qty, 2)
    cost = fees(entry.price, exit_fill.price, qty, session.day)
    net = round(gross - cost, 2)
    zones = tuple(sorted({z.timeframe for z in signal.candidate.zones
                          if z.distance(signal.candidate.pool.price) == 0 and z.zone_type == signal.candidate.pool.side}))
    trade = Trade(signal.candidate.signal_id, contract.security_id, contract.side, contract.strike, contract.expiry, qty,
                  signal.at, signal.at, entry, exit_fill, trigger, reason, signal.stop, stop, target, risk, cost, gross,
                  net, max(0, -net), net / risk, signal.candidate.pool.pool_type, zones, signal.regime)
    portfolio.trades.append(trade)
    return Outcome(trade=trade)
