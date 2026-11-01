"""Grid of every sweep rule at once, on the live setups (spot; nothing changed or written).

Each session's sweeps are found once, exactly as liquidity.read finds them (scan, labels, minimum stop, entry
window); then every combination of the rules below is applied in memory, in read()'s order: stop cap, strength,
trend gate (with or without the strong-setup exception against the trend), one setup at a time (the stronger pool
stays), entries 09:30 - 15:00, max 3 trades a day / done after 2 stops. R as research/pyramid_grid.py: 1 lot + adds of
1 lot, each filled at its trigger close, all out with the trade's own stop; R per lot after Rs 84, on the 1-lot risk.
An add is dropped when /trader-risk would block it: the whole position's loss if NIFTY touches the stop now
(0.5 delta x 65 per point per lot, plus the add's charges) over max_loss_per_trade.

  trend     off | 15m structure (live) | EMA 9/21 5m | EMA 9/21 15m | close vs EMA 21 5m |
            with the session average | toward the session average  (session average = the mean of the
            day's typical prices so far; the index has no volume, so this stands in for VWAP)
  against   the strong-setup exception against the trend: on (live) | off
  strength  every pool | medium / strong pool + pin bar or engulfing | weak pools too, with the trend only (live)
  cap       30 | 40 (live) | 50 | none
  exit      trail 1.0 / 1.5 (live) / 2.0 ATR(5m) | trail 5 pts behind the previous candle | fixed 2R target
  adds      the 20 rules of pyramid_grid.py | none          (live: level cross, max 2)

PICK RULE (fixed before the first run): the highest 2.5-yr net R among configs with net R > 0 in both May 2024 -
Aug 2025 and Sep 2025 - Oct 2026 and at least 150 trades; ties -> the smaller worst drawdown.
WALK-FORWARD CHECK (also fixed): the config with the highest May 2024 - Aug 2025 R (at least 80 trades there), and
what it then made in Sep 2025 - Oct 2026, against the live config's Sep 2025 - Oct 2026 R."""
import collections, datetime, functools, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pyramid_grid as G
from pyramid_grid import N, L, S, T, ta, cfg, hist, ds, STEP, CH, DELTA, LOT, EARLY_END

B, Q, M = L.B, L.Q, L.M
TRENDS = ["off", "15m structure", "EMA 9/21 5m", "EMA 9/21 15m", "close vs EMA 21 5m", "with session avg",
          "toward session avg"]
STRENGTHS = ["every pool", "medium/strong", "weak too, with trend"]
CAPS = [30, 40, 50, 0]
EXITS = ["trail 1.0 ATR", "trail 1.5 ATR", "trail 2.0 ATR", "trail candle 5 pts", "fixed 2R"]
LIVE = ("15m structure", True, "weak too, with trend", 40, "trail 1.5 ATR", "level cross, max 2")
FIRST, LAST = N.parse_hhmm(cfg["no_entries_before"]), N.parse_hhmm(cfg["no_entries_after"])
MAX_LOSS = float(cfg["max_loss_per_trade"])


def follower(ex):
    if ex == "fixed 2R":
        return S.outcome
    kw = dict(buffer=float(cfg.get("sweep_trail_buffer", T.BUFFER)), lookback=int(cfg.get("sweep_trail_bars", 1)),
              start_r=float(cfg.get("sweep_trail_start", T.BE_R)))
    if ex == "trail candle 5 pts":
        return functools.partial(T.outcome, style="candle", **dict(kw, buffer=5.0))
    return functools.partial(T.outcome, style="atr", atr_mult=float(ex.split()[1]), **kw)


FOLLOW = {ex: follower(ex) for ex in EXITS}


def sign(a, b):
    return (a > b) - (a < b)


def trend_signs(prior, today, i):
    """+1 = longs only, -1 = shorts only, 0 = both, per trend rule, from what was known at the close of today[i]."""
    back = [b for x in sorted(prior)[-3:] for b in prior[x]] + today[:i + 1]
    c5 = [b["c"] for b in back]
    e9, e21 = ta.ema(c5, 9)[-1], ta.ema(c5, 21)[-1]
    c15 = [b["c"] for b in ta.resample(back, 15)]
    f9, f21 = ta.ema(c15, 9)[-1], ta.ema(c15, 21)[-1]
    avg = sum((b["h"] + b["l"] + b["c"]) / 3 for b in today[:i + 1]) / (i + 1)
    close = today[i]["c"]
    st = B.at(prior, today, i)
    return {"off": 0, "15m structure": {"up": 1, "down": -1}.get(st["trend"], 0), "EMA 9/21 5m": sign(e9, e21),
            "EMA 9/21 15m": sign(f9, f21), "close vs EMA 21 5m": sign(close, e21), "with session avg": sign(close, avg),
            "toward session avg": -sign(close, avg)}


def candidates():
    """Every sweep with a setup, per session, with what each rule needs to judge it."""
    out = collections.OrderedDict()
    for n, d in enumerate(ds):
        if n < 45:
            continue
        today, prior = hist[d], {x: hist[x] for x in ds[:n]}
        datr = S.atr_for(prior, d)
        ctx = S.context(prior, d, today, datr)
        events, _ = S.scan(ctx, today)
        if cfg.get("sweep_htf_labels", True):                  # as read() does (labels only)
            extra = M.levels(prior, d)
            events = [dict(e, zone=M.annotate(e["zone"], extra, ctx["tol"],
                                              max((b["h"] for b in today[:e["j"]]), default=None),
                                              min((b["l"] for b in today[:e["j"]]), default=None))) for e in events]
        floor = (float(cfg.get("sweep_stop_floor", 0.07)), float(cfg.get("sweep_stop_floor_pts", 15)))
        if floor != (S.MIN_RISK_ATR, S.MIN_RISK_PTS):
            events = L.restop(events, datr, *floor)
        events = L.window_setups(events, cfg)
        day = []
        for e in events:
            if e["kind"] != "sweep" or "none" in e["setup"]:
                continue
            st = e["setup"]
            f = {"day": d, "i": e["i"], "t": e["t"], "tier": e["zone"]["tier"], "pool": e["zone"]["strength"],
                 "risk": st["risk"], "entry": st["entry"], "d": 1 if st["dir"] == "long" else -1,
                 "ok_strong": Q.check(e, prior, today, False)[0], "ok_weak": Q.check(e, prior, today, True)[0],
                 "closes": [b["c"] for b in today], "ex": {}, "tr": {}, "stops": {}, "st": st, "today": today}
            sg = trend_signs(prior, today, e["i"])
            f["allow"] = {k: v == 0 or v == f["d"] for k, v in sg.items()}
            for ex in EXITS:
                oc = FOLLOW[ex](today, e["i"], st)
                f["ex"][ex] = {"i": oc["i"], "why": oc["why"], "exit": oc["exit"]}
                f["tr"][ex] = G.triggers(today, e["i"], st, oc, ctx)
            day.append(f)
        out[d] = day
    return out


def stop_at(f, ex, t):
    """The trade's NIFTY stop at the close of today[t] (what /trader-risk checks an add against)."""
    key = (ex, t)
    if key not in f["stops"]:
        f["stops"][key] = f["st"]["stop"] if ex == "fixed 2R" else \
            FOLLOW[ex](f["today"][:t + 1], f["i"], f["st"])["stop_now"]
    return f["stops"][key]


def select(days, trend, against, strength, cap, ex):
    """The trades one base config takes: read()'s filters, one at a time, the entry window, the daily limits."""
    strong_on = strength != "every pool"
    rows = []
    for d, evs in days.items():
        kept, held = [], None
        for f in evs:
            if cap and f["risk"] > cap:
                continue
            ok = True if not strong_on else f["ok_weak"] if strength == "weak too, with trend" else f["ok_strong"]
            counter = False
            if not f["allow"][trend]:
                if not (strong_on and against and ok and f["tier"] != "weak"):
                    continue
                counter = True
            elif not ok:
                continue
            rank = (f["pool"], not counter)
            if held is not None and f["i"] <= held[1]:
                if rank <= kept[held[0]][1]:
                    continue
                kept[held[0]] = None
            kept.append((f, rank))
            held = (len(kept) - 1, f["ex"][ex]["i"])
        for k in kept:
            if k is None:
                continue
            f = k[0]
            if FIRST <= (f["t"] + STEP).time() <= LAST:
                o = f["ex"][ex]
                rows.append({"day": d, "why": o["why"], "exit": o["exit"], "f": f})
    return G.taken(rows)


def legs(r, rule, mx, ex, block=True):
    """Net R of each lot of one trade; an add /trader-risk would block is not bought."""
    f = r["f"]
    ch = CH / (f["risk"] * DELTA * LOT)
    fills, blocked = [f["entry"]], 0
    for t in rule(f["tr"][ex])[:mx]:
        p = f["closes"][t]
        if block:
            s = stop_at(f, ex, t)
            loss = sum(f["d"] * (x - s) for x in fills + [p]) * DELTA * LOT + CH
            if loss > MAX_LOSS:
                blocked += 1
                continue
        fills.append(p)
    return [f["d"] * (r["exit"] - p) / f["risk"] - ch for p in fills], blocked


def score(rows, rule, mx, ex, block=True):
    s = {"early": 0.0, "later": 0.0, "R": 0.0, "n_early": 0, "n_later": 0, "lots": 0, "blocked": 0}
    cum = peak = dd = 0.0
    for r in rows:
        lr, b = legs(r, rule, mx, ex, block)
        x = sum(lr)
        half = "early" if r["day"] <= EARLY_END else "later"
        s[half] += x
        s["n_" + half] += 1
        s["R"] += x
        s["lots"] += len(lr)
        s["blocked"] += b
        cum += x
        peak = max(peak, cum)
        dd = min(dd, cum - peak)
    s["n"], s["dd"] = len(rows), dd
    s["avg_lots"] = s["lots"] / len(rows) if rows else 0.0
    return s


def label(c):
    trend, against, strength, cap, ex, add = c
    return "%s%s | %s | cap %s | %s | %s" % (trend, "" if trend == "off" else (", against: strong ok" if against else
                                                                             ", strict"),
                                            strength, cap or "none", ex, add)


def row(c, s):
    return "| %s | %+.1f | %d | %+.1f | %d | %+.1f | %.1f | %.2f | %d |" % (
        label(c), s["early"], s["n_early"], s["later"], s["n_later"], s["R"], s["dd"], s["avg_lots"], s["blocked"])


HEAD = ("| trend | strength | cap | exit | adds | May 24-Aug 25 R | trades | Sep 25-Oct 26 R | trades | 2.5 yrs R "
        "| worst DD R | avg lots | adds blocked |\n" + "| --- " * 13 + "|")


def main():
    days = candidates()
    print("%d sessions, %d sweeps with a setup before any rule" % (len(days), sum(len(v) for v in days.values())))

    # parity: the live config must be the live liquidity.read, setup for setup (blocking off, as pyramid_grid)
    live_rows = select(days, *LIVE[:5])
    ref = G.collect()
    mine = sorted((r["day"], r["f"]["entry"], round(r["exit"], 2)) for r in live_rows)
    theirs = sorted((s["day"], s["entry"], round(s["exit"], 2)) for s in G.taken(ref))
    rules = {n: (f, m) for n, f, m in G.RULES}
    lc = score(live_rows, *rules["level cross, max 2"], LIVE[4], block=False)
    na = score(live_rows, *rules["no adds"], LIVE[4], block=False)
    print("parity: %d setups in the live read, %d trades here vs %d there, identical: %s; no adds %+.1fR, level cross, "
          "max 2 %+.1fR (no blocking)" % (len(ref), len(mine), len(theirs), mine == theirs, na["R"], lc["R"]))
    if mine != theirs:
        raise SystemExit("parity failed: not the live rules")

    res = {}
    for trend in TRENDS:
        for against in ((True,) if trend == "off" else (True, False)):
            for strength in STRENGTHS:
                if strength == "every pool" and not against:
                    continue                                  # the exception needs a strength filter: same as on
                for cap in CAPS:
                    for ex in EXITS:
                        rows = select(days, trend, against, strength, cap, ex)
                        for name, rule, mx in G.RULES:
                            res[(trend, against, strength, cap, ex, name)] = score(rows, rule, mx, ex)
    print("%d configs" % len(res))
    xs = sorted(s["R"] for s in res.values())
    print("2.5-yr R across all configs: median %+.1f, best %+.1f, worst %+.1f, %d%% above 0" % (
        xs[len(xs) // 2], xs[-1], xs[0], 100 * sum(x > 0 for x in xs) // len(xs)))

    live = res[LIVE]
    print("\nLIVE config (adds blocked as /trader-risk would)\n" + HEAD + "\n" + row(LIVE, live))

    print("\nONE CHANGE AT A TIME from the live config\n" + HEAD)
    dims = [(0, TRENDS), (1, (True, False)), (2, STRENGTHS), (3, CAPS), (4, EXITS), (5, [n for n, _, _ in G.RULES])]
    for k, opts in dims:
        for v in opts:
            c = LIVE[:k] + (v,) + LIVE[k + 1:]
            if c in res and c != LIVE:
                print(row(c, res[c]))

    ok = [c for c, s in res.items() if s["early"] > 0 and s["later"] > 0 and s["n"] >= 150]
    ranked = sorted(ok, key=lambda c: (-res[c]["R"], -res[c]["dd"]))
    print("\nTOP 15 by 2.5-yr R (both halves > 0, >= 150 trades; %d of %d configs qualify)\n" % (len(ok), len(res)) + HEAD)
    for c in ranked[:15]:
        print(row(c, res[c]))
    win = ranked[0]
    print("\nPICK: %s\n  %+.1fR over 2.5 yrs vs the live %+.1fR" % (label(win), res[win]["R"], live["R"]))

    wf = max((c for c, s in res.items() if s["n_early"] >= 80), key=lambda c: res[c]["early"])
    rank_later = sorted(res, key=lambda c: -res[c]["later"]).index(wf) + 1
    print("\nWALK-FORWARD: picked on May 24-Aug 25 alone: %s\n  May 24-Aug 25 %+.1fR, then Sep 25-Oct 26 %+.1fR "
          "(rank %d of %d there) vs the live config's %+.1fR" % (label(wf), res[wf]["early"], res[wf]["later"],
                                                                 rank_later, len(res), live["later"]))
    print("  the pick's own Sep 25-Oct 26: %+.1fR (rank %d)" % (
        res[win]["later"], sorted(res, key=lambda c: -res[c]["later"]).index(win) + 1))


if __name__ == "__main__":
    main()
