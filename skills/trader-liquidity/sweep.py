#!/usr/bin/env python3
"""Liquidity pools and liquidity sweeps on NIFTY 5-minute bars. Pure functions, no I/O.

Learned from the "LIQUIDITY SWEEP" notes (Booming Bulls Academy): liquidity -> sweep ->
confirmation -> execution. Every rule is mechanical so it can be replayed and tested.
ATR is the daily ATR(14) from prior sessions (ta.daily_atr).

  pool      a level where stops are likely to rest, known before the bar being judged and
            still untaken (no bar has traded beyond it since it formed; once taken it is gone
            for the session):
              PDH / PDL / PDC, prior week high / low (PWH / PWL),
              the day's high / low once it is 6 bars old (DH / DL),
              5m swing highs / lows (fractal, n = 2) from today and the 2 prior sessions,
              round 100s within 2 ATR.
            Levels within 2 x tol of the nearest one form one zone, tol = max(5, 0.04 ATR).
            Two or more swings in a zone = equal highs / lows. Above the last close the zone
            is buy-side liquidity (BSL: shorts' stops, breakout buy-stops), below it sell-side
            (SSL). Strength = the sum of its members' weights (WEIGHT); 4+ strong, 2-3 medium.
  pierce    a bar trades beyond the zone's near edge (high above its bottom for BSL); a gap
            open counts
  sweep     within 6 bars of the pierce (the pierce bar included) a bar closes back beyond
            that edge (below the zone's bottom for BSL): the sweep is confirmed there
  accepted  6 bars pass without that close: the liquidity was taken and the break held
  setup     BSL sweep -> short (buy a PE), SSL sweep -> long (buy a CE). Entry at the
            confirming close; stop beyond the sweep's extreme + 0.05 ATR, at least
            max(20, 0.10 ATR) from the entry; no setup if the stop is over 0.60 ATR away or
            the confirming bar closes after 14:30; target 2R.
"""

import datetime
import math

import ta
import levelzones

STEP = datetime.timedelta(minutes=5)
TOL_ATR, TOL_MIN = 0.04, 5.0
CONFIRM_BARS = 6
DH_AGE = 6
SWING_SESSIONS = 2
ROUND_ATR = 2.0
BUF_ATR = 0.05
MIN_RISK_ATR, MIN_RISK_PTS = 0.10, 20.0
MAX_RISK_ATR = 0.60
TARGET_R = 2.0
LAST_ENTRY = datetime.time(14, 30)
FLAT_BY = datetime.time(15, 15)
WEIGHT = {"PDH": 2, "PDL": 2, "PWH": 2, "PWL": 2, "PDC": 1, "DH": 1, "DL": 1, "SWH": 1, "SWL": 1,
          "R100": 1, "R500": 2}
DAILY = ("PDH", "PDL", "PDC", "PWH", "PWL")


def tolerance(datr):
    return max(TOL_MIN, TOL_ATR * datr)


def atr_for(days, day):
    """Daily ATR(14) for `day` from the sessions before it (same value as ta.daily_atr)."""
    ds = [x for x in sorted(days) if x < day][-15:]
    if len(ds) < 6:
        return None
    sub = {x: days[x] for x in ds}
    sub[day] = days[ds[-1]]                 # its own bars do not enter its ATR
    return ta.daily_atr(sub)[day]


def context(days, day, today, datr=None, reference_zones=False, level_model=None):
    """What is known about the session before its first bar, plus the swings of the prior
    sessions and `today` (bars so far). `days` holds prior sessions; today's bars are separate."""
    if level_model not in (None, "legacy", "reference", "structure"):
        raise ValueError("unknown liquidity level model: %s" % level_model)
    reference_zones = reference_zones or level_model == "reference"
    ds = [x for x in sorted(days) if x < day]
    if not ds:
        raise ValueError("no prior session before %s" % day)
    prev = days[ds[-1]]
    wk = (day - datetime.timedelta(days=7)).isocalendar()[:2]
    pw = [b for x in ds[-10:] if x.isocalendar()[:2] == wk for b in days[x]]
    this_wk = [b for x in ds[-5:] if x.isocalendar()[:2] == day.isocalendar()[:2] for b in days[x]]
    pwh, pwl = max((b["h"] for b in pw), default=None), min((b["l"] for b in pw), default=None)
    if pwh is not None and any(b["h"] > pwh for b in this_wk):     # taken earlier this week
        pwh = None
    if pwl is not None and any(b["l"] < pwl for b in this_wk):
        pwl = None
    prior = [b for x in ds[-SWING_SESSIONS:] for b in days[x]]
    series = prior + list(today)
    sw = ta.swings(series, 2)
    for s in sw:                             # the first later bar that trades beyond it
        up = s["kind"] == "H"
        s["taken"] = next((j for j in range(s["i"] + 1, len(series))
                           if (series[j]["h"] > s["price"] if up else series[j]["l"] < s["price"])), None)
    datr = datr if datr is not None else atr_for(days, day)
    return {"day": day, "prev_day": ds[-1], "pdh": max(b["h"] for b in prev), "pdl": min(b["l"] for b in prev),
            "pdc": prev[-1]["c"], "pwh": pwh, "pwl": pwl, "off": len(prior), "series": series, "swings": sw,
            "datr": datr, "tol": tolerance(datr),
            "reference_zones": reference_levels(days, ds) if reference_zones else None,
            "structure_zones": levelzones.candidates(days, day, today, datr) if level_model == "structure" else None}


def reference_levels(days, prior_days):
    """The chart's pre-open zones from up to five completed sessions before today."""
    prev = days[prior_days[-1]]
    recent = [bar for day in prior_days[-5:] for bar in days[day]]
    closing = [b for b in prev if datetime.time(15, 15) <= b["t"].time() < datetime.time(15, 30)]
    result = []

    def add(label, lo, hi, side, weight):
        if hi - lo < 0.025:
            lo, hi = lo - 0.05, hi + 0.05
        result.append({"label": label, "lo": round(lo, 2), "hi": round(hi, 2),
                       "side": side, "strength": weight})

    def wick(label, candles, high, weight):
        if high:
            add(label, min(max(b["o"], b["c"]) for b in candles), max(b["h"] for b in candles), "BSL", weight)
        else:
            add(label, min(b["l"] for b in candles), max(min(b["o"], b["c"]) for b in candles), "SSL", weight)

    wick("PDH", [max(prev, key=lambda b: b["h"])], True, 2)
    wick("PDL", [min(prev, key=lambda b: b["l"])], False, 2)
    if len(closing) == 3:
        add("PDC", min(b["l"] for b in closing), max(b["h"] for b in closing), None, 1)

    pivots, hours = ta.swings(recent), ta.resample(recent, 60)
    hour_swings = ta.swings(hours)
    for kind, eq_label, hour_label in (("H", "EQH", "1H swing high"), ("L", "EQL", "1H swing low")):
        touches = {}
        for pivot in pivots:
            if pivot["kind"] == kind:
                touches.setdefault(round(pivot["price"] / 0.05), []).append(pivot["i"])
        equal = sorted((indices for indices in touches.values() if len(indices) >= 2), key=lambda indices: indices[-1])
        for indices in equal[-2:]:
            wick(eq_label, [recent[i] for i in indices], kind == "H", len(indices))
        for pivot in [p for p in hour_swings if p["kind"] == kind][-2:]:
            wick(hour_label, [hours[pivot["i"]]], kind == "H", 2)
    return result


def _running(bars):
    """hi[t] / lo[t]: the extremes of bars[:t] (and their bar index)."""
    hi, lo, hi_i, lo_i = [-math.inf], [math.inf], [None], [None]
    for n, b in enumerate(bars):
        up, dn = b["h"] > hi[-1], b["l"] < lo[-1]
        hi.append(b["h"] if up else hi[-1])
        hi_i.append(n if up else hi_i[-1])
        lo.append(b["l"] if dn else lo[-1])
        lo_i.append(n if dn else lo_i[-1])
    return hi, lo, hi_i, lo_i


def levels_at(ctx, bars, t, run=None):
    """Untaken levels known before today's bar t, as (kind, price, note), split into
    BSL (above the prior close) and SSL (below it)."""
    run = run or _running(bars)
    hi, lo, hi_i, lo_i = run
    p = bars[t - 1]["c"] if t else ctx["pdc"]
    datr = ctx["datr"]
    above, below = [], []

    def add(kind, v, note=""):
        if v is None:
            return
        if v > p and v >= hi[t] and v - p <= ROUND_ATR * datr:
            above.append((kind, v, note))
        elif v < p and v <= lo[t] and p - v <= ROUND_ATR * datr:
            below.append((kind, v, note))

    add("PDH", ctx["pdh"])
    add("PDL", ctx["pdl"])
    add("PDC", ctx["pdc"])
    add("PWH", ctx["pwh"])
    add("PWL", ctx["pwl"])
    dh_g = dl_g = None
    if t and t - hi_i[t] >= DH_AGE:
        add("DH", hi[t], bars[hi_i[t]]["t"].strftime("%H:%M"))
        dh_g = ctx["off"] + hi_i[t]
    if t and t - lo_i[t] >= DH_AGE:
        add("DL", lo[t], bars[lo_i[t]]["t"].strftime("%H:%M"))
        dl_g = ctx["off"] + lo_i[t]
    g = ctx["off"] + t
    for s in ctx["swings"]:
        if s["known"] > g - 1 or (s["taken"] is not None and s["taken"] < g) or s["i"] in (dh_g, dl_g):
            continue
        when = s["t"].strftime("%H:%M") if s["i"] >= ctx["off"] else s["t"].strftime("%a %H:%M")
        add("SWH" if s["kind"] == "H" else "SWL", s["price"], when)
    r = math.floor(p / 100.0) * 100
    for k in range(-int(ROUND_ATR * datr // 100) - 1, int(ROUND_ATR * datr // 100) + 2):
        v = r + 100 * k
        add("R500" if v % 500 == 0 else "R100", float(v))
    return above, below


LABEL = {"PDH": "PDH", "PDL": "PDL", "PDC": "PDC", "PWH": "prior week high", "PWL": "prior week low",
         "DH": "day high", "DL": "day low", "SWH": "swing high", "SWL": "swing low", "R100": "round", "R500": "round"}


def zones(levels, side, tol):
    """Cluster levels into zones, nearest first. side 'BSL' (levels above) or 'SSL'."""
    lv = sorted(levels, key=lambda x: x[1], reverse=(side == "SSL"))
    out = []
    for kind, v, note in lv:
        if out and abs(v - out[-1]["anchor"]) <= 2 * tol:
            z = out[-1]
        else:
            z = {"side": side, "anchor": v, "members": []}
            out.append(z)
        z["members"].append((kind, v, note))
    for z in out:
        vals = [v for _, v, _ in z["members"]]
        z["lo"], z["hi"] = min(vals), max(vals)
        z["strength"] = sum(WEIGHT[k] for k, _, _ in z["members"])
        z["kinds"] = sorted({k for k, _, _ in z["members"]})
        n_sw = sum(1 for k, _, _ in z["members"] if k in ("SWH", "SWL"))
        labels = []
        for k, v, note in sorted(z["members"], key=lambda m: -WEIGHT[m[0]]):
            name = LABEL[k] + (" %s" % note if note else "")
            labels.append("%s %s" % (name, "{:,.0f}".format(v)) if k in ("R100", "R500") else name)
        if n_sw >= 2:
            labels.insert(0, "equal %s x%d" % ("highs" if side == "BSL" else "lows", n_sw))
        z["labels"] = labels
        z["daily"] = any(k in DAILY for k in z["kinds"])
        z["tier"] = "strong" if z["strength"] >= 4 else "medium" if z["strength"] >= 2 else "weak"
    return out


def pools_at(ctx, bars, t, run=None):
    if ctx.get("structure_zones") is not None:
        return levelzones.pools(ctx["structure_zones"], bars, t, ctx["pdc"])
    if ctx.get("reference_zones") is not None:
        hi, lo, _, _ = run or _running(bars)
        price = bars[t - 1]["c"] if t else ctx["pdc"]
        above, below = [], []
        for z in ctx["reference_zones"]:
            side = z["side"] or ("BSL" if price <= (z["lo"] + z["hi"]) / 2 else "SSL")
            if side == "BSL" and price <= z["hi"] and hi[t] <= z["hi"]:
                out = above
            elif side == "SSL" and price >= z["lo"] and lo[t] >= z["lo"]:
                out = below
            else:
                continue
            label, weight = z["label"], z["strength"]
            out.append(dict(z, side=side, labels=[label], kinds=[label], daily=label in DAILY,
                            tier="strong" if weight >= 4 else "medium" if weight >= 2 else "weak"))
        return sorted(above, key=lambda z: z["lo"]), sorted(below, key=lambda z: -z["hi"])
    above, below = levels_at(ctx, bars, t, run)
    return zones(above, "BSL", ctx["tol"]), zones(below, "SSL", ctx["tol"])


def _zone_key(z):
    return (z["side"], round(z["lo"], 2), round(z["hi"], 2))


def scan(ctx, bars):
    """Walk today's completed bars. Returns (events, pending): pierce / sweep / accepted
    events in time order (one per bar and side: the strongest zone, then the outermost),
    and excursions still waiting for a close back at the last bar."""
    run = _running(bars)
    pending, events = [], []
    reference = ctx.get("reference_zones") is not None or ctx.get("structure_zones") is not None
    upper_edge, lower_edge = ("hi", "lo") if reference else ("lo", "hi")
    for t, b in enumerate(bars):
        bsl, ssl = pools_at(ctx, bars, t, run)
        busy = {_zone_key(x["zone"]) for x in pending}
        def available(z):
            if _zone_key(z) in busy:
                return False
            # A shelf may acquire another confirmed turn while its first breach is pending.
            return ctx.get("structure_zones") is None or not any(
                x["zone"]["side"] == z["side"] and x["zone"]["lo"] <= z["hi"] and z["lo"] <= x["zone"]["hi"]
                for x in pending)
        new = []
        for z in bsl:
            if b["h"] > z[upper_edge] and available(z):
                new.append({"zone": z, "j": t, "ext": b["h"]})
        for z in ssl:
            if b["l"] < z[lower_edge] and available(z):
                new.append({"zone": z, "j": t, "ext": b["l"]})
        for x in new:
            events.append(_event("pierce", x, bars, t, ctx))
        pending += new
        keep = []
        for x in pending:
            z, up = x["zone"], x["zone"]["side"] == "BSL"
            x["ext"] = max(x["ext"], b["h"]) if up else min(x["ext"], b["l"])
            if (b["c"] < z["lo"]) if up else (b["c"] > z["hi"]):
                events.append(_event("sweep", x, bars, t, ctx))
            elif t - x["j"] + 1 >= CONFIRM_BARS:
                events.append(_event("accepted", x, bars, t, ctx))
            else:
                keep.append(x)
        pending = keep
    best = {}
    for e in events:
        k = (e["i"], e["side"], e["kind"])
        if k not in best or _rank(e) > _rank(best[k]):
            best[k] = e
    out = sorted(best.values(), key=lambda e: (e["i"], ["pierce", "sweep", "accepted"].index(e["kind"])))
    for x in pending:
        z = x["zone"]
        up = z["side"] == "BSL"
        x["confirm_level"] = z["lo"] if up else z["hi"]
        x["deadline_i"] = x["j"] + CONFIRM_BARS - 1
        x["since"] = bars[x["j"]]["t"]
        x["bars_left"] = x["deadline_i"] - (len(bars) - 1)
    return out, pending


def _rank(e):
    return (e["zone"]["strength"], e["zone"]["hi"] if e["side"] == "BSL" else -e["zone"]["lo"])


def _event(kind, x, bars, t, ctx):
    z = x["zone"]
    up = z["side"] == "BSL"
    near, far = (z["lo"], z["hi"]) if up else (z["hi"], z["lo"])
    breach = far if ctx.get("reference_zones") is not None or ctx.get("structure_zones") is not None else near
    e = {"kind": kind, "side": z["side"], "i": t, "t": bars[t]["t"], "j": x["j"], "pierce_t": bars[x["j"]]["t"],
         "zone": z, "ext": x["ext"], "close": bars[t]["c"],
         "depth": abs(x["ext"] - breach)}
    if kind == "sweep":
        beyond = sum(1 for b in bars[x["j"]:t] if (b["c"] >= z["lo"] if up else b["c"] <= z["hi"]))
        e["closes_beyond"] = beyond
        e["bars"] = t - x["j"] + 1
        e["setup"] = setup(e, bars[t], ctx["datr"])
    return e


def setup(e, bar, datr, target_r=TARGET_R):
    """The trade a confirmed sweep offers, or {'none': reason}."""
    up = e["side"] == "BSL"                  # swept buy-side liquidity: the trade is short
    d = -1 if up else 1
    entry = bar["c"]
    stop = e["ext"] + BUF_ATR * datr if up else e["ext"] - BUF_ATR * datr
    risk = abs(entry - stop)
    floor = max(MIN_RISK_PTS, MIN_RISK_ATR * datr)
    widened = risk < floor
    if widened:
        risk = floor
        stop = entry - d * risk
    out = {"dir": "short" if up else "long", "option": "PE" if up else "CE", "entry": round(entry, 2),
           "stop": round(stop, 2), "risk": round(risk, 2), "target": round(entry + d * target_r * risk, 2),
           "target_r": target_r, "widened": widened}
    if risk > MAX_RISK_ATR * datr:
        out["none"] = "stop %.0f pts away, over %.2f ATR" % (risk, MAX_RISK_ATR)
    elif (bar["t"] + STEP).time() > LAST_ENTRY:
        out["none"] = "confirmed after %s" % LAST_ENTRY.strftime("%H:%M")
    return out


def outcome(bars, k, s, flat_by=FLAT_BY, target_r=None):
    """Follow a setup entered at the close of bar k: stop first when a bar touches both, fills
    at the open when a bar gaps past, flat at the close of the last bar ending by `flat_by`.
    {'why': stop|target|time|open, 'exit', 'R', 'i'}; 'open' means the bars ran out first."""
    d = 1 if s["dir"] == "long" else -1
    entry, stop, risk = s["entry"], s["stop"], s["risk"]
    target = entry + d * (target_r or s["target_r"]) * risk
    for i in range(k + 1, len(bars)):
        y = bars[i]
        if (y["t"] + STEP).time() > flat_by:
            px = bars[i - 1]["c"]
            return {"why": "time", "exit": px, "R": d * (px - entry) / risk, "i": i - 1}
        if (y["l"] <= stop) if d > 0 else (y["h"] >= stop):
            px = min(stop, y["o"]) if d > 0 else max(stop, y["o"])
            return {"why": "stop", "exit": px, "R": d * (px - entry) / risk, "i": i}
        if (y["h"] >= target) if d > 0 else (y["l"] <= target):
            px = max(target, y["o"]) if d > 0 else min(target, y["o"])
            return {"why": "target", "exit": px, "R": d * (px - entry) / risk, "i": i}
    last = bars[-1]
    if (last["t"] + STEP).time() >= flat_by:
        return {"why": "time", "exit": last["c"], "R": d * (last["c"] - entry) / risk, "i": len(bars) - 1}
    return {"why": "open", "exit": last["c"], "R": d * (last["c"] - entry) / risk, "i": len(bars) - 1}
