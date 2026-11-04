#!/usr/bin/env python3
"""NIFTY liquidity map and liquidity-sweep finder. Standard library only, read-only data.

Where the stops rest (buy-side liquidity above, sell-side below), which pools today has
swept or taken, any sweep in progress, and the trade a confirmed sweep offers (short / PE
after a buy-side sweep, long / CE after a sell-side one). Rules in sweep.py.

    python3 liquidity.py                            # now (completed 5m bars only)
    python3 liquidity.py --now "2026-10-19 09:30"   # replay a session (cached history, no option chain)
    python3 liquidity.py --chart                    # also an HTML chart
    python3 liquidity.py --json
    python3 liquidity.py scan --days 10             # every sweep of the last 10 cached sessions, with results
    python3 liquidity.py watch [--draw] [--every 60]          # ring on tradeable sweeps (and draw each bar)
    python3 liquidity.py draw [--remove]                      # draw the read on the TradingView Claude layout
    python3 liquidity.py entry                                # hand a live setup to /trader-exit (writes entry.json)

It describes; it does not trade. The rule's frozen backtest found no edge (research/sweep-backtest.md).
"""

import argparse
import datetime
import functools
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "trader-analysis"), os.path.join(HERE, "..", "..", "lib")]
import niftyopt as N  # noqa: E402
import sweep as S  # noqa: E402
import tvdraw as TV  # noqa: E402
import bias as B  # noqa: E402
import strength as Q  # noqa: E402
import trail as T  # noqa: E402
import mtf as M  # noqa: E402
import pyramid as P  # noqa: E402

STEP = S.STEP
ACTIVE_BARS = 3          # a setup is "now" if its sweep confirmed within the last 3 bars and it is still open
# research/sweep_backtest.py, run 2026-10-30 (pre-registered in research/SWEEP-PLAN.md)
BACKTEST = {"run": "2026-10-30", "test": "Mar 2024 - Aug 2025", "test_r": -0.097, "test_t": -2.2, "test_n": 873,
            "pdf": "Sep 2025 - Oct 2026", "pdf_r": -0.159, "pdf_t": -3.0, "pdf_n": 719, "daily_r": -0.117,
            "verdict": "fails",
            # research/sweep-bias.md: with the 15m trend filter (chosen after one live day, not pre-registered)
            "bias_test_r": -0.055, "bias_test_t": -0.8, "bias_test_n": 374, "bias_pdf_r": -0.141, "bias_pdf_t": -1.7}


class LiquidityError(N.NiftyError):
    pass


# ------------------------------------------------------------------ data

def cached_history():
    """The trader-analysis 5m history cache as {date: [bars]}, without asking Dhan."""
    c = N.read_json("cache/history-5m.json")
    if not c:
        raise LiquidityError("no cached history yet: run /trader-analysis once with a valid Dhan token")
    by = {}
    for t, o, h, l, c_ in c["bars"]:
        t = datetime.datetime.fromisoformat(t)
        if N.OPEN <= t.time() < N.CLOSE:
            by.setdefault(t.date(), []).append({"t": t, "o": o, "h": h, "l": l, "c": c_})
    return {d: v for d, v in sorted(by.items()) if len(v) >= 60}


def load(now, live, hist=None):
    """Prior sessions, today's completed bars, and a Dhan client (None when offline).
    hist: the history already in hand (a replay passes it to skip re-reading the cache every bar)."""
    day = now.date()
    dh, offline = None, None
    try:
        dh = N.Dhan()
        hist = hist if hist is not None else N.history_5m(dh)
    except N.NiftyError as e:
        if live:
            raise
        offline = str(e)
        hist = hist if hist is not None else cached_history()
    allb = []
    if day in hist:                                   # a cached session: replay it without Dhan
        allb = hist[day]
    elif N.trading_day(day)[0] and now.time() >= N.OPEN:
        if dh is None:
            raise LiquidityError("%s is not in the cached history (last %s) and Dhan is unavailable: %s" % (
                day, max(hist), offline))
        allb = [b for b in N.index_bars(dh, day, day, 5) if N.OPEN <= b["t"].time() < N.CLOSE]
    manual = live and N.config().get("sweep_manual_levels", False)
    if manual and now.time() >= N.OPEN and N.trading_day(day)[0]:
        allb = N.index_bars(dh, day, day, 5)
    today = [b for b in allb if N.OPEN <= b["t"].time() < N.CLOSE
             and (b["t"] <= now if manual else b["t"] + STEP <= now)]
    if not today and not N.trading_day(day)[0]:      # a weekend or holiday: map the next session
        day = N.next_trading_day(day)
    prior = {d: v for d, v in hist.items() if d < day}
    if len(prior) < 15:
        raise LiquidityError("not enough history before %s" % day)
    return {"day": day, "now": now, "prior": prior, "today": today, "dh": dh, "offline": offline, "live": live}


# ------------------------------------------------------------------ the read

def zone_out(z, close, datr):
    near = z["lo"] if z["side"] == "BSL" else z["hi"]
    return {"side": z["side"], "lo": round(z["lo"], 2), "hi": round(z["hi"], 2), "labels": z["labels"],
            "kinds": z["kinds"], "strength": z["strength"], "tier": z["tier"], "daily": z["daily"],
            "dist": round(near - close, 2), "dist_atr": round((near - close) / datr, 2),
            **({"htf": z["htf"]} if z.get("htf") else {})}


def event_out(e, bars, datr, follow=S.outcome):
    up = e["side"] == "BSL"
    z = e["zone"]
    o = {"kind": e["kind"], "side": e["side"], "bar": N.stamp(e["t"]), "at": e["t"].strftime("%H:%M"),
         "pierced_at": e["pierce_t"].strftime("%H:%M"), "zone": zone_out(z, bars[-1]["c"], datr),
         "extreme": round(e["ext"], 2), "depth": round(e["depth"], 2), "close": round(e["close"], 2),
         "edge": round(z["lo"] if up else z["hi"], 2)}
    if e["kind"] == "sweep":
        o["bars"], o["closes_beyond"] = e["bars"], e["closes_beyond"]
        st = dict(e["setup"])
        if "none" not in st:
            oc = follow(bars, e["i"], st)
            st["result"] = {"why": oc["why"], "exit": round(oc["exit"], 2), "R": round(oc["R"], 2),
                            "at": bars[oc["i"]]["t"].strftime("%H:%M")}
            if getattr(follow, "func", follow) is T.outcome:  # the trailing exit: no target, a moving stop
                kw = getattr(follow, "keywords", {})
                st.update(exit_model="trail", trail_style=kw.get("style", "candle"), trail_buffer=kw.get("buffer", T.BUFFER),
                          trail_atr=kw.get("atr_mult", 1.5))
                st["trail_text"] = T.text(st)
                st["be_level"] = round(st["entry"] + (T.BE_R if st["dir"] == "long" else -T.BE_R) * st["risk"], 2)
                st["result"].update(stop_now=round(oc["stop_now"], 2), armed=oc["armed"])
        o["setup"] = st
        o["i"] = e["i"]
        if e.get("against"):
            o["against"] = True                               # against the 15m trend: not drawn, not rung
        if e.get("weak"):
            o["weak"] = True                                  # not a strong setup: not drawn, not rung
    return o


def contract(dh, cfg, day, opt_side, at_spot):
    """The CE / PE an entry would buy at that spot (expiry and strike as /trader-entry picks them)."""
    exp = N.pick_expiry(N.expiries(dh), day, cfg["roll_on_expiry_day"])
    ch = N.chain(dh, exp)
    k = N.pick_strike(at_spot, opt_side, cfg["strike"])
    row = (ch["rows"].get(float(k)) or {}).get(opt_side)
    if not row:
        return None
    return {"name": N.contract_name(exp, k, opt_side), "strike": k, "expiry": exp.isoformat(),
            "ask": row.get("ask") or row.get("ltp"), "ltp": row.get("ltp"), "iv": row.get("iv"), "delta": row.get("delta")}


def window_setups(events, cfg):
    """The frozen rule gives no setup to a sweep confirming after 14:30; live, your entry window decides:
    a sweep confirming by `no_entries_after` (e.g. 15:00) keeps the setup sweep.py computed."""
    last = N.parse_hhmm(cfg["no_entries_after"])
    return [dict(e, setup={k: v for k, v in e["setup"].items() if k != "none"})
            if e["kind"] == "sweep" and e["setup"].get("none", "").startswith("confirmed after")
            and (e["t"] + STEP).time() <= last else e for e in events]


def restop(events, datr, floor_atr, floor_pts):
    """Rules sweep_stop_floor / sweep_stop_floor_pts: the frozen setup's stop (the sweep's extreme -+ 0.05 daily
    ATR) with another minimum distance from the entry than its max(20 pts, 0.10 ATR). Live: max(15, 0.07 ATR);
    on May 2024 - Oct 2026 with the 40-pt cap that was +6.1R against +4.5R, a small difference (avg stop 29 pts)."""
    out = []
    for e in events:
        st = e.get("setup") or {}
        if e["kind"] != "sweep" or ("none" in st and not st["none"].startswith("stop")):
            out.append(e)
            continue
        up = e["side"] == "BSL"
        d = -1 if up else 1
        entry = st["entry"]
        stop = e["ext"] + S.BUF_ATR * datr if up else e["ext"] - S.BUF_ATR * datr
        risk, lo = abs(entry - stop), max(floor_pts, floor_atr * datr)
        widened = risk < lo
        if widened:
            risk, stop = lo, entry - d * lo
        new = {k: v for k, v in st.items() if k != "none"}
        new.update(stop=round(stop, 2), risk=round(risk, 2), target=round(entry + d * S.TARGET_R * risk, 2), widened=widened)
        if risk > S.MAX_RISK_ATR * datr:
            new["none"] = "stop %.0f pts away, over %.2f ATR" % (risk, S.MAX_RISK_ATR)
        elif st.get("none", "").startswith("confirmed after"):
            new["none"] = st["none"]
        out.append(dict(e, setup=new))
    return out


def add_text(st):
    """'add 1 at the 11:05 close 23,112 (round 23,100); next: a 5m close above 23,200 (round 23,200), add 2 of 2'."""
    parts = ["add %d at the %s close %s (%s)" % (a["n"], a["at"], N.num(a["price"]), ", ".join(a["levels"]))
             for a in st.get("adds") or []]
    nx = st.get("add_next")
    if nx:
        parts.append("next: +1 lot on a 5m close %s %s (%s), add %d of %d, by %s%s" % (
            nx["close"], n0(nx["price"]), nx["level"], nx["n"], nx["max"], nx["by"],
            ", once the trade is +%gR" % nx["after_r"] if nx.get("after_r") else ""))
    return "; ".join(parts)


def attach_adds(o, today, ctx, cfg, follow):
    """Each open-or-done setup's add candles (pyramid.py) into its setup: 'adds', 'add_next' (the level a
    later close must cross, while the trade is open and has room) and 'add_rule'. Returns the add that
    fired within the last ACTIVE_BARS bars of a setup still open (what to ring and take), or None."""
    levels = P.keys(ctx)
    cut = N.parse_hhmm(cfg["no_entries_after"])
    mx, after = int(cfg.get("sweep_pyramid_max", 2)), float(cfg.get("sweep_pyramid_after_r", 0) or 0)
    live = None
    for e in o["events"]:
        st = e.get("setup") or {}
        if e["kind"] != "sweep" or "none" in st:
            continue
        oc = follow(today, e["i"], st)
        got = P.adds(today, e["i"], st, oc["i"], oc["why"], levels, cut, mx, after)
        st["adds"] = [dict(a, at=today[a["i"]]["t"].strftime("%H:%M"), bar=N.stamp(today[a["i"]]["t"]), max=mx)
                      for a in got]
        st["add_rule"] = P.text(cfg)
        st["add_next"] = None
        d_ = 1 if st["dir"] == "long" else -1
        if oc["why"] == "open" and len(got) < mx and (today[-1]["t"] + 2 * STEP).time() <= cut:
            px, name = P.next_level(today[-1]["c"], levels, d_)
            st["add_next"] = {"price": px, "level": name, "n": len(got) + 1, "max": mx,
                              "close": "above" if d_ > 0 else "below", "by": cfg["no_entries_after"], "after_r": after}
        if oc["why"] == "open" and got and got[-1]["i"] >= len(today) - ACTIVE_BARS and not e.get("against"):
            a = st["adds"][-1]
            live = {"sweep_at": e["at"], "bar": e["bar"], "side": e["side"], "dir": st["dir"], "option": st["option"],
                    "n": a["n"], "max": mx, "at": a["at"], "add_bar": a["bar"], "price": a["price"], "levels": a["levels"],
                    "stop_now": st["result"].get("stop_now", st["stop"]), "entry": st["entry"]}
    return live


def manual_levels(events, d, cfg, datr):
    """Pool boundaries after a pierce. Each threshold belongs to a manual decision, with no inferred fill."""
    marks = []
    first = datetime.datetime.combine(d["day"], N.parse_hhmm(cfg["no_entries_before"]))
    last = datetime.datetime.combine(d["day"], N.parse_hhmm(cfg["no_entries_after"]))
    floor = max(float(cfg["sweep_stop_floor_pts"]), float(cfg["sweep_stop_floor"]) * datr)
    cap = float(cfg["sweep_max_stop"] or 0)
    for e in events:
        z = e["zone"]
        if z["tier"] == "weak" and not cfg.get("sweep_weak_pools", True):
            continue
        short = e["side"] == "BSL"
        if cfg.get("sweep_bias") == "15m" and not B.allows(B.at(d["prior"], d["today"], e["i"]),
                                                         "short" if short else "long"):
            continue
        available = e["t"] if d["live"] else e["t"] + STEP
        deadline = min(e["t"] + STEP * S.CONFIRM_BARS, last)
        if available > last or deadline <= first:
            continue
        level = z["lo"] if short else z["hi"]
        observed = [b for b in d["today"][e["j"]:] if b["t"] < deadline]
        extreme = max(b["h"] for b in observed) if short else min(b["l"] for b in observed)
        risk = max(floor, abs(extreme - level) + S.BUF_ATR * datr)
        stop = level + risk if short else level - risk
        status = "active" if max(first, available) <= d["now"] < deadline else "expired"
        if d["now"] < first:
            status = "waiting for entry window"
        if cap and risk > cap:
            status = "stop exceeds cap"
        marks.append({"id": "%s-%s-%g" % (N.stamp(e["t"]), e["side"], level),
                      "at": N.stamp(e["t"]), "option": "PE" if short else "CE",
                      "direction": "below" if short else "above", "level": round(level, 2),
                      "stop": round(stop, 2), "risk": round(risk, 2), "status": status,
                      "valid_from": N.stamp(max(first, available)), "until": N.stamp(deadline),
                      "labels": z["labels"]})
    return marks


def level_message(mark):
    return ("Buy %s %s NIFTY %s. Stop NIFTY %s. Valid %s–%s IST. You decide the entry." % (
        mark["option"], mark["direction"], N.num(mark["level"]), N.num(mark["stop"]),
        mark["valid_from"][11:16], mark["until"][11:16]))


def read(d, cfg):
    day, today, prior = d["day"], d["today"], d["prior"]
    datr = S.atr_for(prior, day)
    if not datr:
        raise LiquidityError("no daily ATR for %s" % day)
    ctx = S.context(prior, day, today, datr)
    events, pending = S.scan(ctx, today) if today else ([], [])
    pierced = [e for e in events if e["kind"] == "pierce"]
    close = today[-1]["c"] if today else ctx["pdc"]
    bsl, ssl = S.pools_at(ctx, today, len(today))
    if cfg.get("sweep_htf_labels", True):                    # name the higher-timeframe levels inside each pool
        extra = M.levels(prior, day)

        def tag(z, k):                                        # as of before today's bar k
            seen = today[:k]
            return M.annotate(z, extra, ctx["tol"], max((b["h"] for b in seen), default=None),
                              min((b["l"] for b in seen), default=None))
        bsl, ssl = [tag(z, len(today)) for z in bsl], [tag(z, len(today)) for z in ssl]
        events = [dict(e, zone=tag(e["zone"], e["j"])) for e in events]
        pending = [dict(x, zone=tag(x["zone"], x["j"])) for x in pending]
    bias_on = cfg.get("sweep_bias", "15m") == "15m"
    floor = (float(cfg.get("sweep_stop_floor", 0.07)), float(cfg.get("sweep_stop_floor_pts", 15)))
    if floor != (S.MIN_RISK_ATR, S.MIN_RISK_PTS):            # another minimum stop than the frozen rule's
        events = restop(events, datr, *floor)
    events = window_setups(events, cfg)
    strong_on = bool(cfg.get("sweep_strong", True))
    weak_ok = bool(cfg.get("sweep_weak_pools", True))       # a weak pool with a rejection candle is a setup too
    max_stop = float(cfg.get("sweep_max_stop", 40) or 0)     # points; 0 = no limit
    follow = functools.partial(T.outcome, buffer=float(cfg.get("sweep_trail_buffer", T.BUFFER)),
                               style=cfg.get("sweep_trail_style", "atr"), lookback=int(cfg.get("sweep_trail_bars", 1)),
                               start_r=float(cfg.get("sweep_trail_start", T.BE_R)),
                               atr_mult=float(cfg.get("sweep_trail_atr", 1.5))) \
        if cfg.get("sweep_exit", "trail") == "trail" else S.outcome
    for k, e in enumerate(events):                            # each setup judged at its own confirming close
        if e["kind"] != "sweep" or "none" in e["setup"]:
            continue
        if max_stop and e["setup"]["risk"] > max_stop:        # first: a stop over the limit is no setup
            why = "stop %.0f pts away, over the %g-pt limit" % (e["setup"]["risk"], max_stop)
            if strong_on:                                     # and say if the candle would have failed it too (label only)
                ok, no = Q.check(e, prior, today, weak_ok)
                why += "" if ok else "; " + no
            events[k] = dict(e, setup={"none": why}, weak=True)
            continue
        ok, why = Q.check(e, prior, today, weak_ok) if strong_on else (True, None)
        if bias_on:                                           # with the 15m trend
            b = B.at(prior, today, e["i"])
            if not B.allows(b, e["setup"]["dir"]):
                if strong_on and ok and e["zone"]["tier"] == "weak":
                    ok, why = False, "the swept pool is weak"  # against it a weak pool is never enough
                if strong_on and ok:                          # against it: only a strong setup (same bar as with it)
                    events[k] = dict(e, setup=dict(e["setup"], strength="%s, against the %s" % (why, B.text(b))),
                                     counter=True)
                    continue
                events[k] = dict(e, setup={"none": "against the " + B.text(b) + (": " + why if strong_on else "")},
                                 against=True)
                continue
        if strong_on:                                         # a medium / strong pool and a rejection candle
            events[k] = dict(e, setup=dict(e["setup"], strength=why)) if ok else \
                dict(e, setup={"none": "not strong: " + why}, weak=True)
    if cfg.get("sweep_overlap", "stronger") == "stronger":   # one setup at a time: the stronger pool stays
        rank = lambda e: (e["zone"]["strength"], not e.get("counter"))
        held = None
        for k, e in enumerate(events):
            if e["kind"] != "sweep" or "none" in e["setup"]:
                continue
            if held is not None and e["i"] <= held[1]:          # it confirms while the held one is still open
                h = events[held[0]]
                if rank(e) <= rank(h):
                    events[k] = dict(e, setup={"none": "the %s setup (pool %d) was still open" % (
                        h["t"].strftime("%H:%M"), h["zone"]["strength"])}, weak=True)
                    continue
                events[held[0]] = dict(h, setup={"none": "replaced by the stronger %s setup (pool %d)" % (
                    e["t"].strftime("%H:%M"), e["zone"]["strength"])}, weak=True)
            held = (k, follow(today, e["i"], e["setup"])["i"])
    cur = B.at(prior, today, len(today) - 1)
    o = {"as_of": N.stamp(d["now"]), "session": day.isoformat(), "mode": "live" if d["live"] else "replay",
         "offline": d["offline"], "pre_open": not today, "last_bar": N.stamp(today[-1]["t"]) if today else None,
         "close": round(close, 2), "datr": round(datr, 2), "tol": round(ctx["tol"], 2),
         "day_hl": [min(b["l"] for b in today), max(b["h"] for b in today)] if today else None,
         "prev": {"day": ctx["prev_day"].isoformat(), "h": ctx["pdh"], "l": ctx["pdl"], "c": ctx["pdc"]},
         "bsl": [zone_out(z, close, datr) for z in bsl[:6]], "ssl": [zone_out(z, close, datr) for z in ssl[:6]],
         "events": [event_out(e, today, datr, follow) for e in events], "pending": [], "now": None,
         "window": [cfg["no_entries_before"], cfg["no_entries_after"]], "backtest": BACKTEST, "strong_only": strong_on,
         "bias": {"on": bias_on, "trend": cur["trend"], "kind": cur["kind"], "t": N.stamp(cur["t"]) if cur["t"] else None,
                  "level": cur["level"], "text": B.text(cur)}}
    if cfg.get("sweep_manual_levels", False):
        o.update(manual_levels=manual_levels(pierced, d, cfg, datr), events=[], pending=[], now=None, add_now=None)
        return o, {"ctx": ctx, "today": today, "events": []}
    for x in pending:
        z = x["zone"]
        up = z["side"] == "BSL"
        against = bias_on and not B.allows(cur, "short" if up else "long")
        if against and not strong_on:
            continue                                          # its sweep would be against the trend: no WATCH
        if strong_on and z["tier"] == "weak" and (against or not weak_ok):
            continue                                          # a weak pool never gives a strong setup (against the trend)
        if max_stop and abs(x["ext"] - x["confirm_level"]) + S.BUF_ATR * datr > max_stop:
            continue                                          # the stop would already be over the limit
        o["pending"].append({"side": z["side"], "zone": zone_out(z, close, datr), "since": x["since"].strftime("%H:%M"),
                             "extreme": round(x["ext"], 2), "confirm_close": "below" if up else "above",
                             "confirm_level": round(x["confirm_level"], 2), "bars_left": x["bars_left"],
                             "deadline": (today[x["deadline_i"]]["t"] if x["deadline_i"] < len(today) else
                                          today[-1]["t"] + STEP * (x["deadline_i"] - len(today) + 1)).strftime("%H:%M")})
    o["add_now"] = attach_adds(o, today, ctx, cfg, follow) if cfg.get("sweep_pyramid", "level") == "level" else None
    live_setups = [e for e in o["events"] if e["kind"] == "sweep" and "none" not in e["setup"]
                   and e["setup"]["result"]["why"] == "open" and e["i"] >= len(today) - ACTIVE_BARS]
    if live_setups:
        e = live_setups[-1]
        st = e["setup"]
        now = {"sweep_at": e["at"], "bar": e["bar"], "side": e["side"], "setup": st, "price": round(close, 2)}
        if d["live"] and d["dh"]:
            try:
                c = contract(d["dh"], cfg, day, st["option"], close)
            except N.NiftyError as ex:
                c = {"error": str(ex)}
            now["contract"] = c
            if c and c.get("delta"):
                lot = N.lot_size(cfg, d["dh"])
                now["rupees_risk_per_lot"] = round(abs(c["delta"]) * st["risk"] * lot, 2)
                now["lot"] = lot
        o["now"] = now
    return o, {"ctx": ctx, "today": today, "events": events}


# ------------------------------------------------------------------ report

def n0(x):
    return "{:,.0f}".format(x)


def zone_text(z):
    rng = n0(z["lo"]) if abs(z["hi"] - z["lo"]) < 0.5 else "%s-%s" % (n0(z["lo"]), n0(z["hi"]))
    return rng, ", ".join(z["labels"][:4]) + (" +%d more" % (len(z["labels"]) - 4) if len(z["labels"]) > 4 else "")


def report(o):
    if "manual_levels" in o:
        return "\n".join(["NIFTY manual entry levels as of %s IST" % o["as_of"],
                          "Levels use NIFTY spot. Entry is your decision."] +
                         [level_message(m) + " [%s]" % m["status"] for m in o["manual_levels"]])
    L = []
    head = "NIFTY liquidity, %s" % datetime.date.fromisoformat(o["session"]).strftime("%a %d %b %Y")
    if o["pre_open"]:
        L.append(head + ": before the session (pools from %s's close %s)" % (o["prev"]["day"], N.num(o["close"])))
    else:
        L.append(head + ", as of %s IST: the %s bar closed %s" % (
            o["as_of"][11:16], o["last_bar"][11:16], N.num(o["close"])))
    L.append("daily ATR %s pts, zone tolerance %s pts%s" % (n0(o["datr"]), N.num(o["tol"], 1),
             "  [replay from cached bars: %s]" % o["offline"].split(".")[0] if o["offline"] else ""))
    b = o.get("bias") or {}
    if b.get("on"):
        L.append("trend: %s -> %s" % (b["text"], {"up": "longs only (sell-side sweeps)", "down": "shorts only (buy-side "
                                                  "sweeps)"}.get(b["trend"], "both sides")))
    for side, name, key in (("BSL", "BUY-SIDE LIQUIDITY above (shorts' stops, breakout buy orders)", "bsl"),
                            ("SSL", "SELL-SIDE LIQUIDITY below (longs' stops, breakdown sell orders)", "ssl")):
        L += ["", name]
        if not o[key]:
            L.append("  none untaken within 2 ATR")
        for z in o[key][:5]:
            rng, lab = zone_text(z)
            L.append("  %-13s %-6s %+5s pts (%+.2f ATR)  %s%s" % (rng, z["tier"], n0(z["dist"]), z["dist_atr"], lab,
                                                                  "  + " + ", ".join(z["htf"]) if z.get("htf") else ""))
    L += ["", "TODAY'S SWEEPS AND BREAKS"]
    shown = [e for e in o["events"] if e["kind"] != "pierce"]
    if not shown:
        L.append("  none yet" if not o["pre_open"] else "  the session has not started")
    for e in shown:
        rng, lab = zone_text(e["zone"])
        what = "buy-side" if e["side"] == "BSL" else "sell-side"
        if e["kind"] == "accepted":
            L.append("  %s  %s pool %s (%s) taken by the %s bar, and the break held: no close back %s %s in 6 bars" % (
                e["at"], what, rng, lab, e["pierced_at"], "below" if e["side"] == "BSL" else "above", n0(e["edge"])))
            continue
        back = "closed back %s %s" % ("below" if e["side"] == "BSL" else "above", n0(e["edge"]))
        how = ("the %s bar traded %s pts beyond it and %s" % (e["at"], N.num(e["depth"], 1), back) if e["bars"] == 1 else
               "the %s bar traded beyond it (%s pts at most), the %s bar %s, %d bar%s later" % (
                   e["pierced_at"], N.num(e["depth"], 1), e["at"], back, e["bars"] - 1, "" if e["bars"] == 2 else "s"))
        L.append("  %s  %s SWEEP of %s (%s): %s" % (e["at"], what.upper(), rng, lab, how))
        st = e["setup"]
        if "none" in st:
            L.append("         no setup: %s" % st["none"])
            continue
        r = st["result"]
        trail = st.get("exit_model") == "trail"
        res = {"target": "target hit on the %s bar (%+.1fR)" % (r["at"], r["R"]),
               "stop": "stopped on the %s bar (%+.1fR)" % (r["at"], r["R"]),
               "breakeven": "out at breakeven on the %s bar (%+.1fR)" % (r["at"], r["R"]),
               "trail": "trailing stop hit on the %s bar (%+.1fR)" % (r["at"], r["R"]),
               "time": "flat at the %s close (%+.1fR)" % (r["at"], r["R"]),
               "open": "open, %+.1fR now%s" % (r["R"], ", stop trailed to %s" % N.num(r["stop_now"])
                                                if trail and r.get("armed") else "")}[r["why"]]
        L.append("         %s / %s%s: entry %s, stop %s (%s pts%s), %s -> %s" % (
            st["dir"], st["option"], " [%s]" % st["strength"] if st.get("strength") else "", N.num(st["entry"]),
            N.num(st["stop"]), n0(st["risk"]), ", widened to the floor" if st["widened"] else "",
            "breakeven at %s (+1R), then %s" % (N.num(st["be_level"]), st["trail_text"])
            if trail else
            "target %s (2R)" % N.num(st["target"]), res))
        if st.get("adds") or st.get("add_next"):
            L.append("         adds: %s" % add_text(st))
    if o.get("add_now"):
        a = o["add_now"]
        L += ["", "ADD NOW (the %s %s setup, still open)" % (a["sweep_at"], a["dir"]),
              "  +1 lot %s, add %d of %d: the %s candle closed %s at %s, across %s. All lots ride the trade's stop, now %s." % (
                  a["option"], a["n"], a["max"], a["at"], "above" if a["dir"] == "long" else "below", N.num(a["price"]),
                  ", ".join(a["levels"]), N.num(a["stop_now"]))]
    if o["pending"]:
        L += ["", "IN PROGRESS (pierced, not yet resolved)"]
        for p in o["pending"]:
            rng, lab = zone_text(p["zone"])
            L.append("  %s %s (%s) pierced by the %s bar, %s %s so far. A 5m close %s %s by the %s bar confirms the sweep; "
                     "otherwise the break holds." % ("buy-side" if p["side"] == "BSL" else "sell-side", rng, lab, p["since"],
                                                     "high" if p["side"] == "BSL" else "low", N.num(p["extreme"]),
                                                     p["confirm_close"], N.num(p["confirm_level"]), p["deadline"]))
    if o["now"]:
        n = o["now"]
        st = n["setup"]
        L += ["", "SETUP NOW (the %s sweep, still open)" % n["sweep_at"],
              "  %s NIFTY: entry %s, stop %s (%s pts), %s. Price %s." % (
                  st["dir"], N.num(st["entry"]), N.num(st["stop"]), n0(st["risk"]),
                  "breakeven at %s (+1R), then %s; no target" % (
                    N.num(st["be_level"]), st["trail_text"])
                  if st.get("exit_model") == "trail" else "target %s" % N.num(st["target"]), N.num(n["price"]))]
        c = n.get("contract")
        if c and not c.get("error"):
            L.append("  the %s an entry would buy: %s, ask %s, delta %s%s" % (
                st["option"], c["name"], N.num(c["ask"]) if c.get("ask") else "-",
                "%.2f" % c["delta"] if c.get("delta") is not None else "-",
                ", about ₹%s risk per lot at the stop" % n0(n["rupees_risk_per_lot"]) if n.get("rupees_risk_per_lot") else ""))
        elif c:
            L.append("  option chain unavailable: %s" % c["error"])
        a, b = o["window"]
        if not a <= o["as_of"][11:16] < b:
            L.append("  outside your entry window %s-%s: /trader-risk would block it" % (a, b))
    bt = o["backtest"]
    L += ["", "Honesty: the sweep rule was frozen and backtested on spot (%s): out of sample (%s) %+.3fR a trade after "
          "costs, t %.1f, %d trades; in the PDF's own period %+.3fR." % (bt["run"], bt["test"], bt["test_r"], bt["test_t"],
                                                                        bt["test_n"], bt["pdf_r"])]
    if (o.get("bias") or {}).get("on") and "bias_test_r" in bt:
        L[-1] += (" With the 15m trend filter: %+.3fR out of sample (t %.1f, %d trades), %+.3fR in the PDF period; "
                  "less bad, still no edge." % (bt["bias_test_r"], bt["bias_test_t"], bt["bias_test_n"], bt["bias_pdf_r"]))
    if o.get("strong_only"):
        L[-1] += " Strong setups only (medium / strong pool and a pin bar or engulfing candle): not tested for P&L."
    L[-1] += " No edge: this is a map of where stops rest and what price did there, not a signal. Paper only; not advice."
    return "\n".join(L)


# ------------------------------------------------------------------ chart

def chart(o, frames, prev_tail, path):
    """SVG candles (the prior session's last hour + today) with pools as bands and each sweep's plan as boxes."""
    today = frames["today"]
    bars = prev_tail + today
    if not bars:
        return None
    W, H, padl, padr, padt, padb = 1180, 640, 70, 300, 30, 40
    lo, hi = min(b["l"] for b in bars), max(b["h"] for b in bars)
    zs = [z for z in o["bsl"][:3] + o["ssl"][:3] if abs(z["dist_atr"]) <= 0.8]
    for z in zs:
        lo, hi = min(lo, z["lo"]), max(hi, z["hi"])
    for e in o["events"]:
        if e["kind"] == "sweep" and "none" not in e["setup"]:
            lo, hi = min(lo, e["setup"]["stop"], e["setup"]["target"]), max(hi, e["setup"]["stop"], e["setup"]["target"])
    span = (hi - lo) or 1
    lo, hi = lo - span * 0.04, hi + span * 0.04
    n = len(bars)
    cw = (W - padl - padr) / max(n, 1)
    y = lambda p: padt + (hi - p) / (hi - lo) * (H - padt - padb)
    x = lambda i: padl + (i + 0.5) * cw
    idx = {b["t"]: i for i, b in enumerate(bars)}
    s = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" font-family="-apple-system,Segoe UI,sans-serif" '
         'font-size="11" role="img" aria-label="NIFTY 5-minute chart with liquidity pools and sweeps">' % (W, H),
         '<rect width="100%" height="100%" fill="var(--bg)"/>']
    labels = []
    for z in zs:
        col = "var(--bsl)" if z["side"] == "BSL" else "var(--ssl)"
        top, bot = y(z["hi"]) - 2, y(z["lo"]) + 2
        s.append('<rect x="%d" y="%.1f" width="%d" height="%.1f" fill="%s" opacity="0.22"/>' % (
            padl, top, W - padl - padr, max(4, bot - top), col))
        rng, lab = zone_text(z)
        labels.append((y((z["lo"] + z["hi"]) / 2) + 4, col, "%s %s  %s" % (z["side"], rng, lab)[:52]))
    at = {b["t"].strftime("%H:%M"): idx[b["t"]] for b in today}
    sweeps = [e for e in o["events"] if e["kind"] == "sweep" and e["at"] in at]
    boxed = [e for e in sweeps if "none" not in e["setup"]][-3:]       # plan boxes for the last 3 only
    for n, e in enumerate(sweeps):
        i, ip = at[e["at"]], at.get(e["pierced_at"], at[e["at"]])
        if e in boxed:
            st = e["setup"]
            x0, x1 = x(i) + cw / 2, max(x(at.get(st["result"]["at"], len(bars) - 1)) + cw / 2, x(i) + cw * 3)
            for a, b_, col in ((st["entry"], st["target"], "var(--ssl)"), (st["entry"], st["stop"], "var(--bsl)")):
                s.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s" opacity="0.18"/>' % (
                    x0, y(max(a, b_)), x1 - x0, abs(y(a) - y(b_)), col))
        s.append('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="none" stroke="var(--mark)" stroke-width="2"/>' % (
            x(ip), y(e["extreme"]), max(7, cw * 1.2)))
        off = (-12 - 12 * (n % 2)) if e["side"] == "BSL" else (20 + 12 * (n % 2))
        s.append('<text x="%.1f" y="%.1f" fill="var(--fg)" text-anchor="middle" font-weight="600">%s %s</text>' % (
            x(ip), y(e["extreme"]) + off, e["side"], e["at"]))
    labels.sort(key=lambda t: t[0])
    last_y = -1e9
    for yy, col, text in labels:
        yy = max(yy, last_y + 13)
        last_y = yy
        s.append('<text x="%d" y="%.1f" fill="%s">%s</text>' % (W - padr + 8, yy, col, text.replace("&", "&amp;")))
    for i, b in enumerate(bars):
        col = "var(--up)" if b["c"] >= b["o"] else "var(--down)"
        s.append('<line x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" stroke="%s"/>' % (x(i), x(i), y(b["h"]), y(b["l"]), col))
        top, bot = max(b["o"], b["c"]), min(b["o"], b["c"])
        s.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s"/>' % (
            x(i) - cw * 0.35, y(top), cw * 0.7, max(1, y(bot) - y(top)), col))
        if i % 12 == 0:
            s.append('<text x="%.1f" y="%d" fill="var(--muted)" text-anchor="middle">%s</text>' % (
                x(i), H - 14, b["t"].strftime("%d %b %H:%M" if i == 0 else "%H:%M")))
    if prev_tail and today:
        xs = x(len(prev_tail)) - cw / 2
        s.append('<line x1="%.1f" x2="%.1f" y1="%d" y2="%d" stroke="var(--muted)" stroke-dasharray="3 3"/>' % (xs, xs, padt, H - padb))
    for k in range(5):
        p = lo + (hi - lo) * k / 4
        s.append('<text x="%d" y="%.1f" fill="var(--muted)" text-anchor="end">%s</text>' % (padl - 6, y(p) + 4, n0(p)))
    s.append("</svg>")
    css = (":root{--bg:#ffffff;--fg:#1d2433;--muted:#6b7280;--up:#0f9d58;--down:#d93025;--bsl:#d93025;--ssl:#0f9d58;--mark:#e8a317}"
           "@media (prefers-color-scheme:dark){:root{--bg:#121417;--fg:#e6e8eb;--muted:#9aa1ab;--up:#34c27a;--down:#ff6b5e;"
           "--bsl:#ff6b5e;--ssl:#34c27a;--mark:#f5b942}}"
           "body{margin:0;padding:16px;background:var(--bg);color:var(--fg);font-family:-apple-system,Segoe UI,sans-serif}"
           "pre{white-space:pre-wrap;font-size:12px;line-height:1.45}svg{width:100%;height:auto}")
    page = ('<!doctype html><html><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"><title>NIFTY Liquidity</title>'
            "<style>" + css + "</style></head><body><h3>NIFTY 50, 5-minute, liquidity as of " + o["as_of"] + " IST</h3>"
            '<p style="color:var(--muted)">red bands: buy-side liquidity above; green bands: sell-side below; '
            "circles: confirmed sweeps, with the plan's target (green) and stop (red) boxes</p>" + "\n".join(s) +
            "<pre>" + report(o).replace("&", "&amp;").replace("<", "&lt;") + "</pre></body></html>")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(page)
    return path


# ------------------------------------------------------------------ scan and watch

def scan_days(n_days, end=None):
    """Every confirmed sweep in the last `n_days` cached sessions (up to `end`), with the rule's result."""
    hist = cached_history()
    ds = [d for d in sorted(hist) if end is None or d <= end][-n_days:]
    rows = []
    for d in ds:
        prior = {x: v for x, v in hist.items() if x < d}
        datr = S.atr_for(prior, d)
        if not datr or len(prior) < 15:
            continue
        ctx = S.context(prior, d, hist[d], datr)
        ev, _ = S.scan(ctx, hist[d])
        for e in ev:
            if e["kind"] == "sweep":
                eo = event_out(e, hist[d], datr)
                if "none" not in e["setup"] and not B.allows(B.at(prior, hist[d], e["i"]), e["setup"]["dir"]):
                    eo["against"] = True                     # the 15m trend filter would have hidden it
                rows.append((d, eo))
    return rows, ds[-1] if ds else max(hist)


def scan_report(rows, last, n_days):
    L = ["Confirmed liquidity sweeps, last %d cached sessions (through %s), as the frozen rule trades them:" % (n_days, last), ""]
    tally = {}
    for d, e in rows:
        rng, lab = zone_text(e["zone"])
        st = e["setup"]
        if "none" in st:
            res = "no setup (%s)" % st["none"]
        else:
            r = st["result"]
            res = "%s %+.1fR" % (r["why"], r["R"])
            tally[r["why"]] = tally.get(r["why"], 0) + 1
        labs = e["zone"]["labels"]
        lab = ", ".join(labs[:3]) + (" +%d more" % (len(labs) - 3) if len(labs) > 3 else "")
        L.append("%s %s  %s %-11s %s -> %s%s" % (d.strftime("%a %d %b"), e["at"], e["side"], rng, lab, res,
                                                 "  [against the 15m trend: hidden]" if e.get("against") else ""))
    if not rows:
        L.append("none")
    L += ["", "results (each sweep on its own, overlapping): %s" % (", ".join("%s %d" % kv for kv in sorted(tally.items())) or "-")]
    return "\n".join(L)


def without_add(e, a):
    """The event without the live add `a` (o['add_now']), so a late start logs earlier adds and rings only that one."""
    st = e.get("setup") or {}
    if not a or not st.get("adds") or e["bar"] != a["bar"] or e["side"] != a["side"]:
        return e
    return dict(e, setup=dict(st, adds=[x for x in st["adds"] if x["n"] != a["n"]]))


def new_events(o, seen):
    """(title, message, ring) for events not yet in `seen` (updated in place). Rings only for a
    confirmed sweep with a setup, a held break of a strong pool and an add to a setup; the rest is for the log."""
    out = []
    if "manual_levels" in o:
        for mark in o["manual_levels"]:
            key = (mark["id"], mark["status"], mark["stop"])
            published = any(k[0] == mark["id"] and k[1] == "active" for k in seen)
            if key not in seen:
                if mark["status"] == "active":
                    out.append(("NIFTY manual level", level_message(mark), True))
                elif published and mark["status"] in ("expired", "stop exceeds cap"):
                    out.append(("NIFTY level withdrawn", "Buy %s %s NIFTY %s — %s." % (
                        mark["option"], mark["direction"], N.num(mark["level"]), mark["status"]), True))
            seen.add(key)
        return out
    for e in o["events"]:
        key = (e["kind"], e["side"], e["bar"], e["zone"]["lo"], e["zone"]["hi"])
        if key in seen:
            continue
        seen.add(key)
        rng, lab = zone_text(e["zone"])
        what = "buy-side" if e["side"] == "BSL" else "sell-side"
        if e["kind"] == "pierce":
            out.append(("NIFTY took %s liquidity" % what, "%s %s (%s): watch for a 5m close %s %s within 6 bars (sweep) "
                        "or not (break)" % (e["at"], rng, lab, "below" if e["side"] == "BSL" else "above", n0(e["edge"])),
                        False))
        elif e["kind"] == "sweep":
            st = e["setup"]
            plan = ("no setup: " + st["none"]) if "none" in st else "%s / %s%s: entry %s, stop %s, %s" % (
                st["dir"], st["option"], " [%s]" % st["strength"] if st.get("strength") else "",
                N.num(st["entry"]), N.num(st["stop"]),
                "breakeven at %s, then trail" % N.num(st["be_level"]) if st.get("exit_model") == "trail" else
                "target %s" % N.num(st["target"]))
            out.append(("NIFTY %s SWEEP confirmed" % what, "%s %s (%s) swept and closed back. %s" % (e["at"], rng, lab, plan),
                        "none" not in st))
        else:
            out.append(("NIFTY %s break held" % what, "%s %s (%s): no close back in 6 bars, the liquidity was taken" % (
                e["at"], rng, lab), e["zone"]["tier"] == "strong"))
    for e in o["events"]:                                     # adds to a working setup (pyramid.py)
        st = e.get("setup") or {}
        for a in st.get("adds") or []:
            key = ("add", e["side"], e["bar"], a["n"])
            if key in seen:
                continue
            seen.add(key)
            out.append(("NIFTY sweep trade: ADD 1 lot", "the %s %s setup: the %s candle closed %s %s, across %s. "
                        "Add %d of %d, riding the trade's stop (now %s)." % (
                            e["at"], st["dir"], a["at"], "above" if st["dir"] == "long" else "below", N.num(a["price"]),
                            ", ".join(a["levels"]), a["n"], a["max"], N.num(st["result"].get("stop_now", st["stop"]))),
                        True))
    return out


def watch(a, cfg):
    until = min(N.parse_hhmm(a.until), N.CLOSE)
    seen, last_bar, first = set(), None, True
    print("watching NIFTY liquidity until %s IST (rings on tradeable sweeps and held breaks of strong pools%s)" % (
        until.strftime("%H:%M"), "; drawing on TradingView" if a.draw else ""), flush=True)
    while True:
        now = N.now_ist()
        if now.time() >= until or not N.trading_day(now.date())[0]:
            print("%s IST  stopped (%s)" % (N.clock(now), "time" if N.trading_day(now.date())[0] else "market closed"), flush=True)
            return 0
        if now < datetime.datetime.combine(now.date(), N.OPEN) + (datetime.timedelta() if cfg.get("sweep_manual_levels") else STEP):
            time.sleep(a.every)
            continue
        d = load(now, True)
        if d["today"] and (cfg.get("sweep_manual_levels") or d["today"][-1]["t"] != last_bar):
            last_bar = d["today"][-1]["t"]
            o, _ = read(d, cfg)
            N.write_json("liquidity.json", o)
            msgs = new_events(o, seen)
            if a.draw:
                draw_quietly(o, cfg)
            if first:
                print(report(o), flush=True)
                first = False
            else:
                for title, msg, ring in msgs:
                    print("%s IST  %s %s: %s" % (N.clock(now), ">>>" if ring else "   ", title, msg), flush=True)
                    if ring:
                        N.notify(title, msg, cfg)
                nb = o["bsl"][0] if o["bsl"] else None
                ns = o["ssl"][0] if o["ssl"] else None
                print("%s IST  the %s bar closed %s; nearest BSL %s, SSL %s" % (
                    N.clock(now), N.clock(last_bar), N.num(o["close"]), zone_text(nb)[0] if nb else "-",
                    zone_text(ns)[0] if ns else "-"), flush=True)
        time.sleep(a.every)


# ------------------------------------------------------------------ TradingView and the order chain

def trades_today(cfg, day, replay=False):
    """Today's paper positions and trades that came from a sweep setup (for the chart)."""
    led = N.load_ledger(cfg, replay)
    return [x for x in led["positions"] + led["trades"]
            if x.get("setup") == "sweep" and (x.get("entry_time") or "")[:10] == day]


def draw_quietly(o, cfg, replay=False):
    """Draw the read; a TradingView problem is printed, never raised (the watch carries on)."""
    try:
        r = TV.sync(o, trades_today(cfg, o["session"], replay))
        if not r.get("drawn"):
            print("   TradingView: not drawn, %s" % r["why"], flush=True)
        return r
    except N.NiftyError as e:
        print("   TradingView: %s" % e, flush=True)
        return None


def cmd_entry(cfg):
    """A live setup -> entry.json in /trader-entry's format (setup 'sweep'), priced at the live ask,
    and the exact commands for exit, budget, risk and the paper ticket."""
    now = N.now_ist()
    d = load(now, True)
    o, _ = read(d, cfg)
    return make_entry(d, o, cfg, now, False)


def replay_contract(dh, cfg, sig, E):
    """The contract a past entry would have bought, priced at its 5-min close at the sweep bar: from the
    live chain while that expiry is still listed, else from Dhan's expired-options data."""
    day = sig["bar"].date()
    exp, code = N.replay_expiry(day, cfg["roll_on_expiry_day"])
    if exp in N.expiries(dh):
        return E.price_contract(dh, cfg, sig, sig["time"], True, cfg["strike"])
    side = sig["side"]
    strike = N.pick_strike(sig["spot"], side, cfg["strike"])
    at = [b for b in N.rolling_strike_bars(dh, side, strike, day, code) if b["t"] == sig["bar"]]
    if not at:
        raise LiquidityError("no expired-option bar for %s at %s" % (N.contract_name(exp, strike, side), N.clock(sig["bar"])))
    contract = {"expiry": exp.isoformat(), "strike": strike, "side": side,
                "security_id": "ROLLING-%s-%g%s" % (exp.isoformat(), strike, side),
                "name": N.contract_name(exp, strike, side), "lot_size": N.lot_size(cfg, dh),
                "strike_choice": cfg["strike"], "rolling": {"code": code}}
    prem = {"entry": at[0]["c"], "ltp": at[0]["c"], "bid": None, "ask": None, "iv": at[0]["iv"],
            "delta": 0.5 if cfg["strike"] == "ATM" else None,
            "source": "replay: expired-option 5-min close (Dhan rolling data), no spread"}
    return contract, prem


def make_entry(d, o, cfg, now, replay):
    """entry.json for the read's live setup. replay: priced at the option's 5-min close at the sweep
    bar (sweepday.py replay), else at the live ask."""
    if not o["now"]:
        raise LiquidityError("no sweep setup right now: a setup is live for %d bars after its sweep confirms, "
                             "while neither its stop nor target has been hit" % ACTIVE_BARS)
    led = N.load_ledger(cfg, replay)
    if led["positions"]:
        raise LiquidityError("a paper position is already open (%s): the rule was tested one trade at a time"
                             % ", ".join(p["name"] for p in led["positions"]))
    sys.path.insert(0, os.path.join(HERE, "..", "trader-entry"))
    import entry as E
    n = o["now"]
    st = n["setup"]
    ev = next(e for e in o["events"] if e["kind"] == "sweep" and e["at"] == n["sweep_at"] and e["side"] == n["side"])
    bar = datetime.datetime.fromisoformat(ev["bar"])
    sig = {"time": bar + STEP, "bar": bar, "spot": st["entry"], "side": st["option"], "interval": 5}
    if replay:
        contract, prem = replay_contract(d["dh"], cfg, sig, E)
    else:
        contract, prem = E.price_contract(d["dh"], cfg, sig, now, False, cfg["strike"])
    rec = {"day": o["session"], "time": N.stamp(bar + STEP), "bar": N.stamp(bar), "setup": "sweep",
           "side": st["option"], "spot": st["entry"], "level": ev["edge"], "or": None, "interval": 5,
           "contract": contract, "premium": prem, "mode": "replay" if replay else "live", "written_at": N.stamp(now),
           "spot_stop": st["stop"], "spot_target": st["target"],
           "sweep": {"side": ev["side"], "at": ev["at"], "zone": ev["zone"]["labels"], "extreme": ev["extreme"]}}
    N.write_json("entry.json", rec)
    sk = os.path.normpath(os.path.join(HERE, ".."))
    lines = ["saved %s: %s at %s %s%s" % (N.path("entry.json"), contract["name"],
                                         ("its expired-option 5-min close (replay, no spread)" if contract.get("rolling") else
                                          "its 5-min close (replay, no spread)") if replay else "the ask", N.num(prem["entry"]),
                                               ", delta %.2f" % prem["delta"] if prem.get("delta") is not None else ""),
             "the %s sweep: %s NIFTY from %s, stop %s, target %s (2R)" % (
                 ev["at"], st["dir"], N.num(st["entry"]), N.num(st["stop"]), N.num(st["target"])),
             "next, in order (each one checks the last):",
             "  python3 %s/trader-exit/exit.py --stop spot --spot-stop %.2f --target-r 2%s" % (
                 sk, st["stop"], " " + " ".join(T.args(st)) if st.get("exit_model") == "trail" else ""),
             "  python3 %s/trader-budget/size.py" % sk,
             "  python3 %s/trader-risk/check.py" % sk,
             "  python3 %s/trader-broker/paper.py ticket" % sk,
             "then, only after the user's yes: paper.py buy --yes \"<their words>\", and paper.py manage --watch"]
    a_, b_ = cfg["no_entries_before"], cfg["no_entries_after"]
    if not a_ <= now.strftime("%H:%M") <= b_:
        lines.append("note: it is outside your entry window %s-%s, so /trader-risk will block it" % (a_, b_))
    return "\n".join(lines)


def cmd_add(cfg):
    """The live add (o['add_now']) -> entry.json for 1 more lot of the open sweep position, priced at the live ask."""
    now = N.now_ist()
    d = load(now, True)
    o, _ = read(d, cfg)
    return make_add(d, o, cfg, now, False)


def held_for(led, a):
    """The open paper sweep position that is this setup's trade: its signal is the setup's confirming close."""
    sig = N.stamp(datetime.datetime.fromisoformat(a["bar"]) + STEP)
    for p in led["positions"]:
        if p.get("setup") == "sweep" and (p["side"] == "PE") == (a["dir"] == "short") and p.get("signal_time") == sig:
            return p
    return None


def make_add(d, o, cfg, now, replay):
    """entry.json for adding 1 lot (pyramid.py) to the open paper position of the setup in o['add_now']: the
    position's own contract, priced at the live ask (replay: its 5-min close at the add candle), with the
    trade's stop now as the spot stop, and 'add_to' so the broker merges it into that position."""
    a = o.get("add_now")
    if not a:
        raise LiquidityError("no add right now: an add is live for %d bars after the 5m close that crossed a key "
                             "level, while its setup is still open" % ACTIVE_BARS)
    led = N.load_ledger(cfg, replay)
    pos = held_for(led, a)
    if not pos:
        raise LiquidityError("no open paper position for the %s %s setup: an add goes on top of a trade you hold"
                             % (a["sweep_at"], a["dir"]))
    taken = pos.get("adds") or []
    if any(x.get("trigger_bar") == a["add_bar"] for x in taken):
        raise LiquidityError("the %s add is already in %s" % (a["at"], pos["pos_id"]))
    if len(taken) >= a["max"]:
        raise LiquidityError("%s already has %d adds, the most (sweep_pyramid_max %d)" % (pos["pos_id"], len(taken), a["max"]))
    c = pos["contract"]
    bar = datetime.datetime.fromisoformat(a["add_bar"])
    if replay:
        if c.get("rolling"):
            bars = N.rolling_strike_bars(d["dh"], c["side"], c["strike"], bar.date(), c["rolling"]["code"])
        else:
            bars = N.option_bars(d["dh"], c["security_id"], bar.date(), 5)
        at = [b for b in bars if b["t"] == bar]
        if not at:
            raise LiquidityError("no %s bar at %s" % (c["name"], N.clock(bar)))
        prem = {"entry": at[0]["c"], "ltp": at[0]["c"], "bid": None, "ask": None, "iv": None,
                "delta": 0.5 if cfg["strike"] == "ATM" else None, "source": "replay: option bar close at the add, no spread"}
    else:
        row = (N.chain(d["dh"], datetime.date.fromisoformat(c["expiry"]))["rows"].get(float(c["strike"])) or {}).get(c["side"])
        if not row:
            raise LiquidityError("the chain has no %s now" % c["name"])
        prem = {"entry": row["ask"] or row["ltp"], "ltp": row["ltp"], "bid": row["bid"], "ask": row["ask"], "iv": row["iv"],
                "delta": row["delta"], "theta": row["theta"], "source": "live chain: best ask at %s" % N.clock(now)}
    rec = {"day": o["session"], "time": N.stamp(bar + STEP), "bar": N.stamp(bar), "setup": "sweep", "side": c["side"],
           "spot": a["price"], "level": None, "or": None, "interval": 5, "contract": c, "premium": prem,
           "mode": "replay" if replay else "live", "written_at": N.stamp(now), "spot_stop": a["stop_now"],
           "spot_target": None, "add_to": pos["pos_id"],
           "add": {"n": len(taken) + 1, "max": a["max"], "trigger_bar": a["add_bar"], "at": a["at"], "levels": a["levels"],
                   "spot": a["price"], "setup_at": a["sweep_at"]}}
    N.write_json("entry.json", rec)
    sk = os.path.normpath(os.path.join(HERE, ".."))
    st = next(e["setup"] for e in o["events"] if e["kind"] == "sweep" and e["bar"] == a["bar"] and e["side"] == a["side"])
    return "\n".join([
        "saved %s: ADD 1 lot of %s to %s at %s %s" % (N.path("entry.json"), c["name"], pos["pos_id"],
                                                     "its 5-min close (replay)" if replay else "the ask", N.num(prem["entry"])),
        "add %d of %d: the %s candle closed %s %s, across %s; the trade's stop now NIFTY %s" % (
            len(taken) + 1, a["max"], a["at"], "above" if a["dir"] == "long" else "below", N.num(a["price"]),
            ", ".join(a["levels"]), N.num(a["stop_now"])),
        "next, in order (each one checks the last):",
        "  python3 %s/trader-exit/exit.py --stop spot --spot-stop %.2f --target-r 2%s" % (
            sk, a["stop_now"], " " + " ".join(T.args(st)) if st.get("exit_model") == "trail" else ""),
        "  python3 %s/trader-budget/size.py --lots 1" % sk,
        "  python3 %s/trader-risk/check.py" % sk,
        "  python3 %s/trader-broker/paper.py ticket" % sk,
        "then, only after the user's yes: paper.py buy --yes \"<their words>\" (it joins %s: one position, one stop)"
        % pos["pos_id"]])


# ------------------------------------------------------------------ main

def main(argv=None):
    ap = argparse.ArgumentParser(description="NIFTY liquidity map and sweep finder")
    ap.add_argument("cmd", nargs="?", default="read", choices=("read", "scan", "watch", "draw", "entry", "add"))
    ap.add_argument("--now", help="replay a session at this IST time (cached history; no option chain)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--chart", action="store_true", help="also write an HTML chart")
    ap.add_argument("--days", type=int, default=10, help="scan: how many cached sessions")
    ap.add_argument("--every", type=int, default=60, help="watch: seconds between checks")
    ap.add_argument("--until", default="15:30", help="watch: stop at this IST time")
    ap.add_argument("--draw", action="store_true", help="watch: also draw on TradingView after each bar")
    ap.add_argument("--remove", action="store_true", help="draw: remove this tool's drawings instead")
    a = ap.parse_args(argv)
    try:
        cfg = N.config()
        if a.cmd == "watch":
            if a.now:
                raise LiquidityError("watch is live only; use --now without watch for a replay")
            return watch(a, cfg)
        if a.cmd == "entry":
            if a.now:
                raise LiquidityError("entry is live only: it prices the option at the live ask")
            print(cmd_entry(cfg))
            return 0
        if a.cmd == "add":
            if a.now:
                raise LiquidityError("add is live only: it prices the option at the live ask")
            print(cmd_add(cfg))
            return 0
        if a.cmd == "draw" and a.remove:
            r = TV.remove()
            print("removed %d drawings from the TradingView Claude layout" % r.get("removed", 0) if r.get("drawn")
                  else "not removed: %s" % r["why"])
            return 0 if r.get("drawn") else 1
        if a.cmd == "scan":
            end = N.now_ist(a.now).date() if a.now else None
            rows, last = scan_days(a.days, end)
            print(json.dumps([dict(e, day=d.isoformat()) for d, e in rows], indent=2, default=str) if a.json
                  else scan_report(rows, last, a.days))
            return 0
        now = N.now_ist(a.now)
        d = load(now, not a.now)
        o, frames = read(d, cfg)
    except N.NiftyError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    N.write_json("liquidity.json", o)
    if a.cmd == "draw":
        try:
            r = TV.sync(o, trades_today(cfg, o["session"], bool(a.now)), force=True)
        except N.NiftyError as e:
            print("error: %s" % e, file=sys.stderr)
            return 1
        print("drew %d shapes on the TradingView Claude layout" % r["ids"] if r.get("drawn")
              else "not drawn: %s" % r["why"])
        return 0 if r.get("drawn") else 1
    print(json.dumps(o, indent=2, default=str) if a.json else report(o))
    if a.chart:
        prev = d["prior"][max(d["prior"])][-12:]
        p = chart(o, frames, prev, N.path("charts/liquidity-%s.html" % now.strftime("%Y%m%d-%H%M")))
        print("\nchart: %s" % p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
