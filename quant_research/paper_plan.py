"""Paper trade plan for Quant confirmations: 1:1.5 target under the paper rules (NIFTY spot; no option orders).

Rules (PLAN3, tested 6 Nov 2023 - 4 Nov 2026 in ~/dayT/quant-v2-3yr):
- entry at the open of the candle after the confirmation;
- structure stop, widened to at least max(floor_pts, floor_range x daily range);
- no trade if that stop is more than max_stop points away;
- target = entry + target_r x risk; stop first when one candle touches both; time exit at flat_by;
- one position at a time, at most max_trades a day, no new trade once realized day R < -day_loss_r;
- simultaneous signals: LS-SWEEP, then LP-BREAKOUT, LP-PULLBACK, LP-SWEPT-PULLBACK, LP-REVERSAL.

`plan` is pure and recomputed from scratch on every closed candle, so a live session and a replay give the same answer.
Until the entry candle closes, entry, stop and target are provisional (from the confirmation close).
"""
from dataclasses import asdict, dataclass
from datetime import datetime, time

FAMILY_ORDER = ("LS-SWEEP", "LP-BREAKOUT", "LP-PULLBACK", "LP-SWEPT-PULLBACK", "LP-REVERSAL")


@dataclass(frozen=True)
class PlanRules:
    target_r: float = 1.5
    floor_pts: float = 15.0
    floor_range: float = 0.07
    max_stop: float = 40.0          # 0 = no cap
    max_trades: int = 3
    day_loss_r: float = 1.0         # 2 x max loss per trade = daily limit, so stop once more than 1R down
    flat_by: time = time(15, 15)

    @classmethod
    def from_config(cls, cfg, target_r=None):
        """Read the paper rules from niftyopt's config; unknown or missing keys keep the defaults."""
        base = cls()
        per_trade, daily = cfg.get("max_loss_per_trade"), cfg.get("daily_loss_limit")
        day_loss = base.day_loss_r
        if per_trade and daily and per_trade > 0:
            day_loss = max(0.0, daily / per_trade - 1)
        flat = cfg.get("flat_by")
        return cls(target_r=float(target_r or cfg.get("quant_target_r") or base.target_r),
                   floor_pts=float(cfg.get("sweep_stop_floor_pts", base.floor_pts)),
                   floor_range=float(cfg.get("sweep_stop_floor", base.floor_range)),
                   max_stop=float(cfg.get("sweep_max_stop", base.max_stop)),
                   max_trades=int(cfg.get("max_trades_per_day", base.max_trades)),
                   day_loss_r=float(day_loss),
                   flat_by=time.fromisoformat(flat) if isinstance(flat, str) else base.flat_by)


def daily_range(prior_sessions_bars, n=14):
    """Mean high-low of the last n complete sessions (approximation of the live daily ATR)."""
    rows = [bars for bars in prior_sessions_bars if bars][-n:]
    if not rows:
        return None
    return sum(max(b.h for b in bars) - min(b.l for b in bars) for bars in rows) / len(rows)


def signal_groups(screen):
    """Execution-equivalent confirmations: same close, side and stop are one entry (as the session retest groups them)."""
    groups = {}
    rows = [("LS-SWEEP", s, f"LS/{s['trade_number']}") for s in screen.get("confirmations", ())]
    rows += [(s["family"], s, s["pattern_id"]) for s in (screen.get("patterns") or {}).get("confirmations", ())
             if screen.get("interval") != 1 or s["family"] != "LP-BREAKOUT"]
    for family, s, ident in rows:
        key = (s["confirmed_at"], s["side"], s["stop"])
        g = groups.setdefault(key, {"confirmed_at": key[0], "side": key[1], "stop": key[2], "price": s["price"],
                                    "families": [], "signal_ids": [], "pools": []})
        if family not in g["families"]:
            g["families"].append(family)
        g["signal_ids"].append(ident)
        g["pools"].append(s["pool"])
    return sorted(groups.values(), key=lambda g: (g["confirmed_at"], min(FAMILY_ORDER.index(f) for f in g["families"]),
                                                  min(g["signal_ids"])))


def follow(bars, i0, d, entry, stop, risk, target_r, flat_by):
    """Same rules as the sweep outcome: stop first, gaps fill at the open, flat at the last close ending by flat_by.
    Returns (why, exit price, R, index of the exit candle); why = 'open' while the trade is still running."""
    target = entry + d * target_r * risk
    for i in range(i0, len(bars)):
        y = bars[i]
        if y.end.time() > flat_by:
            px = bars[i - 1].c
            return "time", px, d * (px - entry) / risk, i - 1
        if (y.l <= stop) if d > 0 else (y.h >= stop):
            px = min(stop, y.o) if d > 0 else max(stop, y.o)
            return "stop", px, d * (px - entry) / risk, i
        if (y.h >= target) if d > 0 else (y.l <= target):
            px = max(target, y.o) if d > 0 else min(target, y.o)
            return "target", px, d * (px - entry) / risk, i
    last = bars[-1]
    why = "time" if last.end.time() >= flat_by else "open"
    return why, last.c, d * (last.c - entry) / risk, len(bars) - 1


def _levels(entry, structure_stop, d, floor):
    risk0 = d * (entry - structure_stop)
    stop = structure_stop if risk0 >= floor else entry - d * floor
    return risk0, stop, d * (entry - stop)


def plan(screen, bars, day_range, rules=PlanRules()):
    """The day's paper trades and skipped signals from the confirmations in `screen` and the closed candles `bars`."""
    bars = list(bars)
    starts = {b.start: i for i, b in enumerate(bars)}
    floor = max(rules.floor_pts, rules.floor_range * day_range) if day_range else rules.floor_pts
    trades, skipped = [], []
    busy_until, live, day_r = None, None, 0.0
    for g in signal_groups(screen):
        at = datetime.fromisoformat(g["confirmed_at"])
        d = 1 if g["side"] == "CE" else -1
        base = {"confirmed_at": g["confirmed_at"], "side": g["side"], "families": g["families"], "pools": g["pools"],
                "signal_ids": g["signal_ids"], "structure_stop": g["stop"], "reference": g["price"]}
        i0 = starts.get(at)
        final = i0 is not None
        entry = bars[i0].o if final else g["price"]
        risk0, stop, risk = _levels(entry, g["stop"], d, floor)
        reason = None
        if at.time() >= rules.flat_by:
            reason = "after_flat_time"
        elif risk0 <= 0:
            reason = "entry_beyond_stop"
        elif rules.max_stop and risk > rules.max_stop:
            reason = "stop_over_cap"
        elif len(trades) >= rules.max_trades:
            reason = "max_trades"
        elif day_r < -rules.day_loss_r:
            reason = "daily_loss_limit"
        elif live is not None or (busy_until is not None and at < busy_until):
            reason = "position_open"
        if reason:
            row = {**base, "reason": reason, "risk": round(risk, 2), "entry_final": final}
            if final and reason in ("entry_beyond_stop", "stop_over_cap"):
                # Was it announced as a trade when confirmed? Replay the plan as it stood at that close.
                earlier = plan(screen, bars[:i0], day_range, rules)
                row["planned_at_confirmation"] = any(
                    (t["confirmed_at"], t["side"], t["structure_stop"]) == (g["confirmed_at"], g["side"], g["stop"])
                    for t in earlier["trades"])
            skipped.append(row)
            continue
        t = {**base, "number": len(trades) + 1, "entry_at": at.isoformat(), "entry_final": final,
             "entry": round(entry, 2), "stop": round(stop, 2), "risk": round(risk, 2),
             "target": round(entry + d * rules.target_r * risk, 2), "status": "awaiting_entry",
             "exit": None, "exit_at": None, "R": None}
        if not final:
            live = t
        else:
            why, px, r, i = follow(bars, i0, d, entry, stop, risk, rules.target_r, rules.flat_by)
            t["R"] = round(r, 4)
            if why == "open":
                t.update(status="open", exit=round(px, 2))
                live = t
            else:
                t.update(status=why, exit=round(px, 2), exit_at=bars[i].end.isoformat())
                busy_until = bars[i].end
                day_r += r
        trades.append(t)
    done = [t for t in trades if t["status"] in ("target", "stop", "time")]
    rules_out = {**asdict(rules), "flat_by": rules.flat_by.strftime("%H:%M")}
    return {"rules": rules_out, "daily_range": round(day_range, 2) if day_range else None, "floor": round(floor, 2),
            "trades": trades, "skipped": skipped, "day_r": round(day_r, 4),
            "closed": len(done), "wins": sum(t["status"] == "target" for t in done), "open": live is not None}


def caption(paper):
    """One summary line for chart, recap and Telegram."""
    r = paper["rules"]
    done = [t for t in paper["trades"] if t["status"] in ("target", "stop", "time")]
    outcomes = " / ".join(f"{sum(t['status'] == k for t in done)} {k}" for k in ("target", "stop", "time"))
    live = " · 1 open" if paper["open"] else ""
    return (f"Paper plan 1:{r['target_r']:g} · {len(paper['trades'])} trades ({outcomes}){live} · "
            f"day {paper['day_r']:+.2f}R · {len(paper['skipped'])} skipped")
