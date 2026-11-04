"""Chronological windows and session-cluster inference."""
from calendar import monthrange
from collections import Counter, defaultdict
from datetime import timedelta
from random import Random
from statistics import mean


def add_months(day, months):
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return day.replace(year=year, month=month + 1, day=min(day.day, monthrange(year, month + 1)[1]))


def folds(start, end):
    day = timedelta(days=1)
    holdout = add_months(end + day, -6)
    result = []
    cursor = start
    while add_months(cursor, 12) <= holdout:
        validation = add_months(cursor, 9)
        result.append({"train_start": cursor, "train_end": validation - day,
                       "start": validation, "end": add_months(cursor, 12) - day})
        cursor = add_months(cursor, 3)
    return result, {"start": holdout, "end": end} if holdout >= start else None


def path_stats(values):
    equity = peak = drawdown = 0
    points = []
    for value in values:
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
        points.append(round(equity, 2))
    return points, drawdown


def metrics(trades):
    if not trades:
        return {"trades": 0, "net": 0, "expectancy_inr": None, "expectancy_r": None}
    net = [t.net for t in trades]
    wins, losses = [x for x in net if x > 0], [x for x in net if x < 0]
    equity, drawdown = path_stats(net)
    streak = longest = 0
    for pnl in net:
        streak = streak + 1 if pnl < 0 else 0
        longest = max(streak, longest)
    return {"trades": len(trades), "gross": round(sum(t.gross for t in trades), 2), "net": equity[-1],
            "expectancy_inr": mean(net), "expectancy_r": mean(t.r for t in trades), "equity": equity,
            "win_rate": len(wins) / len(trades), "average_win": mean(wins) if wins else None,
            "average_loss": mean(losses) if losses else None,
            "profit_factor": sum(wins) / -sum(losses) if losses else None, "max_drawdown": drawdown,
            "max_consecutive_losses": longest, "recovery_factor": equity[-1] / drawdown if drawdown else None,
            "fees": round(sum(t.fees for t in trades), 2),
            "spread_cost": sum((t.entry.spread_cost + t.exit.spread_cost) * t.quantity for t in trades),
            "slippage": sum((t.entry.slippage + t.exit.slippage) * t.quantity for t in trades),
            "market_impact": sum((t.entry.impact + t.exit.impact) * t.quantity for t in trades),
            "holding_minutes": mean((t.exit.available_at - t.entry.available_at).total_seconds() / 60 for t in trades),
            "r_multiples": [t.r for t in trades]}


def cluster_draws(count, seed, samples=1000, block=5):
    rng = Random(seed)
    for _ in range(samples):
        ids = []
        while len(ids) < count:
            first = rng.randrange(count)
            ids.extend((first + offset) % count for offset in range(block))
        yield ids[:count]


def quantile(values, p):
    if not values:
        return None
    values = sorted(values)
    return values[round((len(values) - 1) * p)]


def by_day(trades):
    daily = defaultdict(list)
    for t in trades:
        daily[t.entry.available_at.date()].append(t)
    return daily


def intervals(trades, days, seed):
    daily = by_day(trades)
    if len(daily) < 2:
        return {"trade_count_adequate": False, "active_sessions": len(daily)}
    pnl = [[t.net for t in daily[day]] for day in days]
    multiples = [[t.r for t in daily[day]] for day in days]
    expectancy, drawdown = [], []
    for indexes in cluster_draws(len(days), seed):
        result = [r for i in indexes for r in multiples[i]]
        if result:
            expectancy.append(mean(result))
        drawdown.append(path_stats(value for i in indexes for value in pnl[i])[1])
    return {"expectancy_r_ci_95": [quantile(expectancy, 0.025), quantile(expectancy, 0.975)],
            "drawdown_inr_p95": quantile(drawdown, 0.95), "active_sessions": len(daily),
            "trade_count_adequate": len(trades) >= 100 and len(daily) >= 30}


def paired(base, variant, days, seed):
    if not days or not (base or variant):
        return None
    left, right = by_day(base), by_day(variant)
    delta = [sum(t.net for t in right[day]) - sum(t.net for t in left[day]) for day in days]
    bootstrap = [mean(delta[i] for i in indexes) for indexes in cluster_draws(len(days), seed)]
    base_r = mean(t.r for t in base) if base else None
    other_r = mean(t.r for t in variant) if variant else None
    return {"delta_net_inr_per_session": mean(delta), "delta_trades": len(variant) - len(base),
            "delta_expectancy_r": other_r - base_r if base_r is not None and other_r is not None else None,
            "paired_bonferroni_ci": [quantile(bootstrap, 0.05 / 8), quantile(bootstrap, 1 - 0.05 / 8)]}


def summarize(result, seed, *, detailed=True):
    trades, days = result["trades"], result["sessions"]
    summary = {**result["counts"], **metrics(trades), "eligible_sessions": len(days),
               "rejected_signals": len(result["rejected"]), "unresolved_fills": len(result["unresolved"]),
               "rejection_reasons": dict(Counter(r.reason for r in result["rejected"])),
               "trades_per_session": len(trades) / len(days) if days else None}
    if not detailed:
        return summary
    summary.update(intervals(trades, days, seed))
    daily = by_day(trades)
    equity, _ = path_stats(sum(t.net for t in daily[day]) for day in days)
    summary["session_equity"] = list(zip(days, equity))
    groups = defaultdict(list)
    for trade in trades:
        pairs = [("monthly", trade.entry.available_at.strftime("%Y-%m")), ("side", trade.side),
                 ("pool_type", trade.pool_type), ("regime", trade.regime)]
        pairs.extend(("zone_timeframe", frame) for frame in trade.zone_types or ("none",))
        for kind, name in pairs:
            groups[kind, name].append(trade)
    for (kind, name), rows in groups.items():
        summary.setdefault(kind, {})[name] = {k: v for k, v in metrics(rows).items() if k not in ("equity", "r_multiples")}
    return summary
