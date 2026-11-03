"""Liquidity zones from completed Dhan candles.

Candidates become available after two confirming bars. Nearby independent turns
form a shelf. Round hundreds add confluence only within an established zone.
Width and departure thresholds use the prior daily ATR, frozen for the session.
"""
import datetime
import ta


def candidates(days, day, today, datr):
    prior_days = sorted(d for d in days if d < day)[-5:]
    prior = [b for d in prior_days for b in days[d]]
    series = prior + list(today)
    offset = len(prior)
    tolerance = max(1.0, min(5.0, 0.01 * datr))
    departure = max(3 * tolerance, 0.05 * datr)
    out = []

    def add(label, price, side, origin, known, weight):
        out.append({"label": label, "price": price, "side": side, "origin": origin,
                    "known": known, "weight": weight})

    previous = days[prior_days[-1]]
    add("PDH", max(b["h"] for b in previous), "BSL", offset - 1, offset - 1, 2)
    add("PDL", min(b["l"] for b in previous), "SSL", offset - 1, offset - 1, 2)
    add("PDC", previous[-1]["c"], None, offset - 1, offset - 1, 1)

    # Body turns recover flat shelves even when one candle has a long wick.
    bodies = [dict(b, h=max(b["o"], b["c"]), l=min(b["o"], b["c"])) for b in series]
    for source, name in ((series, "swing"), (bodies, "body shelf")):
        for turn in ta.swings(source, 2):
            i, high = turn["i"], turn["kind"] == "H"
            later = series[i + 1:i + 3]
            if any(b["h"] > turn["price"] + tolerance if high else b["l"] < turn["price"] - tolerance
                   for b in later):
                continue  # a body shelf already breached before confirmation is unavailable
            moved = turn["price"] - min(b["l"] for b in later) if high else max(b["h"] for b in later) - turn["price"]
            if moved >= departure:
                add(name + (" high" if high else " low"), turn["price"],
                    "BSL" if high else "SSL", i, turn["known"], 1)
    # The opening bar can establish a session boundary before a two-sided pivot exists.
    for high in (True, False):
        if len(today) >= 3:
            price = today[0]["h" if high else "l"]
            confirms = all(b["h"] < price if high else b["l"] > price for b in today[1:3])
            moved = price - min(b["l"] for b in today[1:3]) if high else max(b["h"] for b in today[1:3]) - price
            if confirms and moved >= departure:
                add("opening high" if high else "opening low", price,
                    "BSL" if high else "SSL", offset, offset + 2, 2)

    hours = ta.resample(prior, 60)
    for turn in ta.swings(hours, 2):
        high = turn["kind"] == "H"
        begin = hours[turn["i"]]["t"]
        end = begin + datetime.timedelta(minutes=60)
        # An hourly extreme and its underlying 5m turn are one touch, not equal highs/lows.
        origin = next(i for i, b in enumerate(prior) if begin <= b["t"] < end and b["h" if high else "l"] == turn["price"])
        known_time = hours[turn["known"]]["t"] + datetime.timedelta(minutes=60)
        known = max(i for i, b in enumerate(prior) if b["t"] < known_time)
        add("1H high" if high else "1H low", turn["price"], "BSL" if high else "SSL", origin, known, 2)

    # Compute the first later breach once. Filtering by time below avoids future leakage.
    for item in out:
        side, price = item["side"], item["price"]
        item["taken"] = next((i for i in range(item["known"] + 1, len(series))
                              if (series[i]["h"] > price + tolerance if side == "BSL" else
                                  series[i]["l"] < price - tolerance if side == "SSL" else
                                  series[i]["h"] > price + tolerance or series[i]["l"] < price - tolerance)), None)
    return {"candidates": out, "series": series, "offset": offset, "tolerance": tolerance, "day": day}


def pools(state, bars, t, pdc):
    """Pools available before bar t. Width is capped at four times tolerance."""
    index = state["offset"] + t
    price = bars[t - 1]["c"] if t else pdc
    tol = state["tolerance"]
    groups = []
    eligible = [c for c in state["candidates"] if c["known"] < index
                and (c["taken"] is None or c["taken"] >= index)]
    for item in sorted(eligible, key=lambda c: c["price"]):
        side = item["side"] or ("BSL" if item["price"] > price else "SSL")
        if (side == "BSL" and item["price"] + tol < price) or (side == "SSL" and item["price"] - tol > price):
            continue
        group = next((g for g in groups if g["side"] == side and item["price"] - g["anchor"] <= 2 * tol), None)
        if group is None:
            group = {"side": side, "anchor": item["price"], "items": []}
            groups.append(group)
        group["items"].append(item)
    result = {"BSL": [], "SSL": []}
    for group in groups:
        items, side = group["items"], group["side"]
        prices = [c["price"] for c in items]
        lo, hi = min(prices) - tol, max(prices) + tol
        labels = list(dict.fromkeys(c["label"] for c in sorted(items, key=lambda c: -c["weight"])))
        turns = sorted({c["origin"] for c in items if c["label"] not in ("PDH", "PDL", "PDC")})
        independent = []
        for origin in turns:
            if not independent or origin - independent[-1] >= 3:
                independent.append(origin)
        if len(independent) >= 2:
            labels.insert(0, ("EQH" if side == "BSL" else "EQL") + " shelf")
        nearest_round = round(sum(prices) / len(prices) / 100) * 100
        if lo <= nearest_round <= hi:
            labels.append("round %g" % nearest_round)
        short_labels = labels[:1] + ([labels[-1]] if labels[-1].startswith("round ") else labels[1:2])
        weight = max(c["weight"] for c in items) + min(2, max(0, len(independent) - 1))
        known = max(items, key=lambda c: c["known"])["known"]
        formed = state["series"][known]["t"] + datetime.timedelta(minutes=5)
        start = max(formed, datetime.datetime.combine(state["day"], datetime.time(9, 15)))
        zone = {"side": side, "lo": round(lo, 2), "hi": round(hi, 2), "labels": labels,
                "label": " / ".join(short_labels), "kinds": labels, "strength": weight,
                "tier": "strong" if weight >= 4 else "medium" if weight >= 2 else "weak",
                "daily": any(c["label"] in ("PDH", "PDL", "PDC") for c in items),
                "start": start.isoformat()}
        result[side].append(zone)
    return sorted(result["BSL"], key=lambda z: z["lo"]), sorted(result["SSL"], key=lambda z: -z["hi"])
