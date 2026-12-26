"""Grid of pyramiding rules on the live sweep setups (rules unchanged; spot; nothing changed or written).

Every rule: 1 lot at entry + at most 2 adds of 1 lot (3-lot cap), each add bought at the CLOSE of the 5m candle that
confirms its trigger, never on the exit candle, none after 15:00; all lots exit with the trade's own trailing stop.
Daily: max 3 trades, done after 2 stop-losses. R per lot = d x (exit - fill) / risk - 84 / (risk x 0.5 x 65), in units
of the 1-lot initial risk.

RANKING RULE (fixed before the first run): among rules whose extra R over "no adds" is > 0 in the early period
(May 2024 - Aug 2025, nothing fitted to it), the winner has the highest total net R in the later period
(Sep 2025 - Oct 2026). Robustness view: the minimum of the early and later extra R."""
import collections, datetime, math, os, sys
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(R, "lib"), os.path.join(R, "skills", "trader-liquidity"), os.path.join(R, "skills", "trader-analysis")]
import niftyopt as N
import liquidity as L
import sweep as S
import trail as T
import ta

LOT, DELTA, CH = 65, 0.5, 84.0
STEP = datetime.timedelta(minutes=5)
EARLY_END, LAST3 = datetime.date(2025, 8, 31), datetime.date(2026, 7, 30)
LAST_ADD = datetime.time(15, 0)
cfg = N.config()
hist = L.cached_history()
ds = sorted(hist)


def triggers(bars, k, st, oc, ctx):
    """Candle indices where each trigger fires while the trade is open (after the entry candle k, before the exit
    candle, by 15:00), each decided on that candle's close. 'reach' maps an R level to the candle that first got there."""
    d = 1 if st["dir"] == "long" else -1
    sw = [x for x in ta.swings(bars, 2) if x["kind"] == ("H" if d > 0 else "L")]
    c = [b["c"] for b in bars]
    keys = [v for v in (ctx["pdh"], ctx["pdl"], ctx["pdc"], ctx["pwh"], ctx["pwl"]) if v is not None]
    bos, level, reach, be_at, last_break = [], [], {}, None, -1
    for t in range(k + 1, oc["i"]):
        b = bars[t]
        if (b["t"] + STEP).time() > LAST_ADD:
            break
        far = d * ((b["h"] if d > 0 else b["l"]) - st["entry"]) / st["risk"]
        for lvl in (0.5, 1.0, 1.5, 2.0, 3.0, 4.0):
            if lvl not in reach and far >= lvl:
                reach[lvl] = t
        if be_at is None and far >= 1.0:
            be_at = t                                      # +1R reached: the stop is at breakeven from here
        cand = [x for x in sw if last_break < x["known"] <= t - 1
                and all(d * (c[j] - x["price"]) <= 0 for j in range(x["i"] + 1, t))]
        if cand and d * (b["c"] - cand[-1]["price"]) > 0:
            bos.append(t)
            last_break = t
        lo, hi = sorted((c[t - 1], b["c"]))
        crossed = any(lo < v < hi for v in keys) or math.floor(hi / 100) * 100 > lo
        if crossed and d * (b["c"] - c[t - 1]) > 0:
            level.append(t)
    return {"bos": bos, "level": level, "reach": reach, "be": be_at}


def collect(cfg=cfg):
    """The live sweep setups of every cached session (from the 46th on), with their trailing exit and add triggers."""
    setups = []
    for n, d in enumerate(ds):
        if n < 45:
            continue
        bars = hist[d]
        prior = {x: hist[x] for x in ds[:n]}
        o, _ = L.read({"day": d, "now": datetime.datetime.combine(d, datetime.time(15, 30)), "prior": prior,
                       "today": bars, "dh": None, "offline": "grid", "live": False}, cfg)
        ctx = None
        for e in o["events"]:
            st = e.get("setup") or {}
            if e["kind"] != "sweep" or "result" not in st or "none" in st:
                continue
            t = (datetime.datetime.fromisoformat(e["bar"]) + STEP).strftime("%H:%M")
            if not cfg["no_entries_before"] <= t <= cfg["no_entries_after"]:
                continue
            ctx = ctx or S.context(prior, d, bars, S.atr_for(prior, d))
            oc = T.outcome(bars, e["i"], st, buffer=float(cfg["sweep_trail_buffer"]), style=cfg["sweep_trail_style"],
                           atr_mult=float(cfg["sweep_trail_atr"]))
            setups.append({"day": d, "why": oc["why"], "risk": st["risk"], "exit": oc["exit"], "entry": st["entry"],
                           "d": 1 if st["dir"] == "long" else -1, "closes": [b["c"] for b in bars],
                           "tr": triggers(bars, e["i"], st, oc, ctx)})
    return setups


def rule_ladder(step):
    return lambda tr: [tr["reach"][lvl] for lvl in (step, 2 * step) if lvl in tr["reach"]]


def rule_struct(kind, gated):
    def f(tr):
        idx = {"E": tr["level"], "B": tr["bos"], "E|B": sorted(set(tr["level"]) | set(tr["bos"]))}[kind]
        return [t for t in idx if not gated or (tr["be"] is not None and t >= tr["be"])]
    return f


RULES = [("no adds", lambda tr: [], 0)]
for step in (0.5, 1.0, 1.5, 2.0):
    for mx in (1, 2):
        lv = ", ".join("+%gR" % (step * j) for j in range(1, mx + 1))
        RULES.append(("reach %s" % lv, rule_ladder(step), mx))
NAMES = {"E": "level cross", "B": "5m BOS", "E|B": "level cross or BOS"}
for kind in ("E", "B", "E|B"):
    for gated in (False, True):
        for mx in (1, 2):
            RULES.append(("%s%s, max %d" % (NAMES[kind], " after +1R" if gated else "", mx), rule_struct(kind, gated), mx))


def legs_r(s, rule, mx):
    """Net R of each lot: the entry lot, then the adds."""
    ch = CH / (s["risk"] * DELTA * LOT)
    fills = [s["entry"]] + [s["closes"][t] for t in rule(s["tr"])[:mx]]
    return [s["d"] * (s["exit"] - p) / s["risk"] - ch for p in fills]


def taken(rows):
    """The trades the daily limits allow (the same for every rule: they depend on the base trade only)."""
    out, count, stops = [], collections.Counter(), collections.Counter()
    for s in rows:
        if count[s["day"]] >= 3 or stops[s["day"]] >= 2:
            continue
        count[s["day"]] += 1
        stops[s["day"]] += s["why"] == "stop"
        out.append(s)
    return out


def score(rows, rule, mx):
    cum = peak = dd = 0.0
    extra_day = collections.defaultdict(float)
    lots = 0
    for s in rows:
        lr = legs_r(s, rule, mx)
        cum += sum(lr); peak = max(peak, cum); dd = min(dd, cum - peak)
        extra_day[s["day"]] += sum(lr[1:])
        lots += len(lr)
    xs = list(extra_day.values())
    n = len(xs); m = sum(xs) / n
    sd = (sum((x - m) ** 2 for x in xs) / (n - 1)) ** 0.5
    return {"R": cum, "extra": sum(xs), "t": m / (sd / n ** 0.5) if sd else 0.0, "dd": dd, "lots": lots / len(rows),
            "daily": extra_day}


PERIODS = {"later": lambda s: s["day"] > EARLY_END, "early": lambda s: s["day"] <= EARLY_END,
           "last 3 mo": lambda s: s["day"] >= LAST3, "2.5 yrs": lambda s: True}
def main():
    setups = collect()
    rows = {p: taken([s for s in setups if f(s)]) for p, f in PERIODS.items()}
    res = {name: {p: score(rows[p], rule, mx) for p in PERIODS} for name, rule, mx in RULES}

    print("%d setups, %d trades after the daily limits, %s to %s" % (len(setups), len(rows["2.5 yrs"]), setups[0]["day"],
                                                                     setups[-1]["day"]))
    base = res["no adds"]
    print("no adds: later %+.1fR, early %+.1fR, last 3 mo %+.1fR, 2.5 yrs %+.1fR (DD %.1fR)" % (
        base["later"]["R"], base["early"]["R"], base["last 3 mo"]["R"], base["2.5 yrs"]["R"], base["2.5 yrs"]["dd"]))
    ranked = sorted((n for n in res if n != "no adds"), key=lambda n: -res[n]["later"]["R"])
    print("\n| # | rule | later R (pick on) | t | early R (check) | t | last 3 mo R | 2.5 yrs R | extra vs no adds | worst DD R | R / DD | avg lots |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for i, n in enumerate(ranked, 1):
        r = res[n]
        print("| %d | %s | %+.1f | %.1f | %+.1f%s | %.1f | %+.1f | %+.1f | %+.1f | %.1f | %.1f | %.2f |" % (
            i, n, r["later"]["R"], r["later"]["t"], r["early"]["R"], "" if r["early"]["extra"] > 0 else " (adds lose)",
            r["early"]["t"], r["last 3 mo"]["R"], r["2.5 yrs"]["R"], r["2.5 yrs"]["extra"], r["2.5 yrs"]["dd"],
            r["2.5 yrs"]["R"] / -r["2.5 yrs"]["dd"], r["2.5 yrs"]["lots"]))

    ok = [n for n in ranked if res[n]["early"]["extra"] > 0]
    win = ok[0]
    print("\nWINNER by the fixed rule: %s" % win)
    print("best over 2.5 yrs: %s" % max(ranked, key=lambda n: res[n]["2.5 yrs"]["R"]))
    print("best on min(early extra, later extra): %s" % max(ranked, key=lambda n: min(res[n]["early"]["extra"], res[n]["later"]["extra"])))
    w = res[win]["later"]["daily"]
    print("\nwinner vs the next rules, later period, paired t on daily R difference:")
    for n in ok[1:6]:
        o = res[n]["later"]["daily"]
        diff = [w[k] - o[k] for k in w]
        m = sum(diff) / len(diff)
        sd = (sum((x - m) ** 2 for x in diff) / (len(diff) - 1)) ** 0.5
        print("  vs %s: %+.1fR, t %.1f" % (n, sum(diff), m / (sd / len(diff) ** 0.5) if sd else 0.0))


if __name__ == "__main__":
    main()
