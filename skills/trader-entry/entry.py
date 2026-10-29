#!/usr/bin/env python3
"""Entry Timer for NIFTY options buying. Standard library only, read-only data.

Watches NIFTY 50 index bars (Dhan, 5-minute by default), builds the opening range
(the first 15 minutes) and calls the entry on the first COMPLETED bar that
closes above the range high (buy a CE) or below the range low (buy a PE), or
beyond a level you give. Then it picks the contract: the expiry (nearest, the
next one on expiry day) and the strike (ATM / ITMn / OTMn from your rules) and
prices it from the option chain at the ask. Writes entry.json for trader-exit.
It never places an order.

    python3 entry.py check                         # now, both sides
    python3 entry.py check --write                 # also save entry.json when triggered
    python3 entry.py check --side ce               # calls only
    python3 entry.py check --setup level --above 22800 --below 22550
    python3 entry.py watch --until 14:30           # one line per closed bar, stops on the trigger
    python3 entry.py check --now "2026-10-22 11:00" --write   # replay a recent day

Your playbook (Setups A and B at the prior day's levels, PDH / PDL):

    python3 entry.py check --setup pdh             # A or B, whichever the candles decide
    python3 entry.py check --setup pdh-a           # breakouts only
    python3 entry.py check --setup pdh-b --write   # traps only
    python3 entry.py watch --setup pdh             # until a signal or the 13:00 cutoff

Other flags: --interval 1|5|15, --or-minutes N, --strike ATM|ITM1|OTM1..., --json.
Replays price the contract from its own 5-minute bars (bar close, no spread),
so they only work while that day's expiry is still active.
"""

import argparse
import datetime
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "lib")]
import niftyopt as N  # noqa: E402

SETTLE = 8  # seconds after a bar ends before its data is trusted


class EntryError(N.NiftyError):
    pass


evaluate = N.signal


def price_contract(dh, cfg, sig, now, replay, strike_choice):
    """Pick expiry and strike for a trigger and price it. Returns the contract and premium dicts."""
    day = sig["time"].date()
    exps = N.expiries(dh)
    expiry = N.pick_expiry(exps, day, cfg["roll_on_expiry_day"])
    if replay and (expiry - day).days > 8:
        raise EntryError("%s is older than the active expiries (nearest is %s): the contract it would "
                         "have bought has expired. Use /trader-timemachine for older history." % (day, expiry))
    strike = N.pick_strike(sig["spot"], sig["side"], strike_choice)
    lot = N.lot_size(cfg, dh)
    ch = N.chain(dh, expiry)
    row = (ch["rows"].get(float(strike)) or {}).get(sig["side"])
    if not row:
        raise EntryError("The chain for %s has no %s %g" % (expiry, sig["side"], strike))
    contract = {"expiry": expiry.isoformat(), "strike": strike, "side": sig["side"],
                "security_id": row["security_id"], "name": N.contract_name(expiry, strike, sig["side"]),
                "lot_size": lot, "strike_choice": strike_choice}
    if replay:
        bars = N.option_bars(dh, row["security_id"], day, sig.get("interval", 5))
        at = [b for b in bars if b["t"] == sig["bar"]]
        if not at:
            raise EntryError("No %s bar at %s for %s" % (contract["name"], N.clock(sig["bar"]), day))
        prem = {"entry": at[0]["c"], "ltp": at[0]["c"], "bid": None, "ask": None, "iv": None,
                "delta": 0.5 if strike_choice == "ATM" else None, "source": "replay: option bar close, no spread"}
    else:
        ask = row["ask"] or row["ltp"]
        prem = {"entry": ask, "ltp": row["ltp"], "bid": row["bid"], "ask": row["ask"], "iv": row["iv"],
                "delta": row["delta"], "theta": row["theta"], "source": "live chain: best ask at %s" % N.clock(now)}
    return contract, prem


def describe_pdh(sig, now):
    st = sig["status"]
    head = "%s IST  %s" % (N.clock(now), st)
    if st == "not-open":
        return "%s: %s" % (head, sig["why"])
    lv = "PDH %s / PDL %s (%s of %s)" % (N.num(sig["hi"]), N.num(sig["lo"]), sig["levels"], sig["prev_day"])
    if st == "no-trade":
        return "%s: no-trade day, %s; %s" % (head, sig["why"], lv)
    if st == "triggered":
        word = {"A": "breakout", "B": "trap"}[sig["setup"]]
        return ("%s IST  TRIGGERED Setup %s (%s) %s: the %s bar closed at %s, %s %s %s; spot stop %s (%s pts), "
                "target %s" % (N.clock(now), sig["setup"], word, sig["side"], N.clock(sig["bar"]), N.num(sig["spot"]),
                               "attempt %d at" % sig["attempt"], sig["level_key"].replace("hi", "PDH").replace("lo", "PDL"),
                               N.num(sig["level"]), N.num(sig["stop"]), N.num(sig["dist"]), N.num(sig["target"])))
    if st in ("in-trade", "done", "expired"):
        return "%s: %s; %s" % (head, sig["why"], lv)
    last = sig.get("last")
    bits = [lv]
    if last is not None:
        bits.append("NIFTY %s (%+.2f to PDH, %+.2f to PDL)" % (N.num(last), sig["hi"] - last, sig["lo"] - last))
    att = sig.get("attempts") or {}
    if att:
        cap = sig.get("max_attempts", 2)
        n = lambda k: "%d/%d" % (att.get(k, 0), cap) if cap else "%d" % att.get(k, 0)
        bits.append("attempts: PDH %s, PDL %s" % (n("hi"), n("lo")))
    if sig.get("skipped"):
        bits.append("passed over (stale): " + ", ".join("%s %s %s" % (x["setup"], x["side"], x["time"][11:16])
                                                         for x in sig["skipped"]))
    return "%s: %s" % (head, "; ".join(bits))


def describe(sig, now):
    if sig.get("setup") in ("pdh",) + N.PLAYBOOK:
        return describe_pdh(sig, now)
    st = sig["status"]
    if st in ("closed", "not-open", "building"):
        return "%s IST  %s: %s" % (N.clock(now), st, sig.get("why", ""))
    o = sig.get("or")
    rng = ("range %s - %s" % (N.num(o["low"]), N.num(o["high"]))) if o else ""
    if st == "triggered":
        word = "above" if sig["side"] == "CE" else "below"
        return ("%s IST  TRIGGERED %s: the %s bar closed at %s, %s %s (%s)"
                % (N.clock(now), sig["side"], N.clock(sig["bar"]), N.num(sig["spot"]), word,
                   N.num(sig["level"]), rng or sig["setup"]))
    last = sig.get("last")
    bits = []
    if last is not None and sig.get("up") is not None:
        bits.append("%s pts below the CE trigger %s" % (N.num(sig["up"] - last), N.num(sig["up"])))
    if last is not None and sig.get("down") is not None:
        bits.append("%s pts above the PE trigger %s" % (N.num(last - sig["down"]), N.num(sig["down"])))
    head = "%s IST  %s: NIFTY %s" % (N.clock(now), st, N.num(last) if last is not None else "-")
    tail = sig.get("why", "")
    return head + ("; " + ", ".join(bits) if bits else "") + ("; " + tail if tail else "")


def run_check(dh, cfg, a, now, bars_cache=None, ctx=None):
    replay = bool(a.now)
    day = now.date()
    bars = bars_cache if bars_cache is not None else N.index_bars(dh, day, day, a.interval)
    if not a.setup.startswith("pdh"):
        sig = evaluate(bars, now, cfg, a.interval, a.or_minutes, a.side, a.above, a.below)
        return sig, bars, replay
    ok, why = N.trading_day(day)
    if not ok:
        return {"status": "closed", "why": why}, bars, replay
    ctx = ctx if ctx is not None else {}
    if "prior" not in ctx:
        ctx["prior"] = N.prior_session(dh, day)
        ctx["expiry_day"] = N.is_expiry_day(day, dh)
    setups = {"pdh": N.PLAYBOOK, "pdh-a": ("A",), "pdh-b": ("B",)}[a.setup]
    led = N.load_ledger(cfg, replay)
    sig = N.pdh_scan(bars, now, ctx["prior"], cfg, setups, N.playbook_taken(led, day), ctx["expiry_day"], a.interval)
    if a.side != "both" and sig["status"] == "triggered" and sig["side"].lower() != a.side:
        sig.update({"status": "waiting", "why": "the %s signal is not the side you asked for" % sig["side"]})
    gate = N.win_gate(led, day, cfg)
    if gate and sig["status"] in ("waiting", "triggered"):
        sig.update({"status": "done", "why": gate})
    sig["expiry_day"] = ctx["expiry_day"]
    return sig, bars, replay


def write_entry(dh, cfg, a, sig, now, replay):
    contract, prem = price_contract(dh, cfg, sig, now, replay, a.strike)
    rec = {"day": sig["time"].date().isoformat(), "time": N.stamp(sig["time"]), "bar": N.stamp(sig["bar"]),
           "setup": sig["setup"], "side": sig["side"], "spot": sig["spot"], "level": sig["level"],
           "or": sig.get("or"), "interval": sig["interval"], "contract": contract, "premium": prem,
           "mode": "replay" if replay else "live", "written_at": N.stamp(N.now_ist())}
    if sig["setup"] in N.PLAYBOOK:
        rec.update({"spot_stop": sig["stop"], "spot_target": sig["target"], "dist": sig["dist"],
                    "level_key": sig["level_key"], "attempt": sig["attempt"], "expiry_day": sig.get("expiry_day"),
                    "pdh": {"hi": sig["hi"], "lo": sig["lo"], "levels": sig["levels"], "prev_day": sig["prev_day"],
                            "avg_range": sig["avg_range"]}})
    N.write_json("entry.json", rec)
    return rec


def show_entry(rec):
    c, p = rec["contract"], rec["premium"]
    lot = c["lot_size"]
    print("  contract  %s  (security id %s, lot %d)" % (c["name"], c["security_id"], lot))
    print("  premium   %s  [%s]%s" % (N.num(p["entry"]), p["source"],
                                      "  bid %s / ask %s" % (p["bid"], p["ask"]) if p.get("bid") else ""))
    if p.get("iv"):
        print("  IV %.1f%%  delta %.2f  theta %.1f/day" % (p["iv"], p["delta"] or 0, p.get("theta") or 0))
    if rec["setup"] in N.PLAYBOOK:
        print("  playbook  NIFTY stop %s (%s pts), target %s (1.5R)%s" % (
            N.num(rec["spot_stop"]), N.num(rec["dist"]), N.num(rec["spot_target"]),
            "; expiry day: no entries after 12:00" if rec.get("expiry_day") else ""))
    print("  one lot costs %s; saved %s" % (N.money(p["entry"] * lot), N.path("entry.json")))
    print("  next: /trader-exit to set the stop and target before anything else.")


def cmd_check(a):
    cfg = N.config()
    now = N.now_ist(a.now)
    dh = N.Dhan()
    sig, _, replay = run_check(dh, cfg, a, now)
    rec = None
    if sig["status"] == "triggered" and a.write:
        rec = write_entry(dh, cfg, a, sig, now, replay)
    if a.json:
        print(json.dumps({"signal": sig, "entry": rec}, default=str, indent=2))
        return 0
    print(describe(sig, now))
    if rec:
        show_entry(rec)
    elif sig["status"] == "triggered":
        print("  (add --write to pick the contract and save entry.json)")
    return 0


def cmd_watch(a):
    cfg = N.config()
    pdh = a.setup.startswith("pdh")
    until = N.parse_hhmm(a.until or (cfg["pdh_last_entry"] if pdh else cfg["no_entries_after"]), "--until")
    dh = N.Dhan()
    replay = bool(a.now)
    now = N.now_ist(a.now)
    step = datetime.timedelta(minutes=a.interval)
    bars = N.index_bars(dh, now.date(), now.date(), a.interval) if replay else None
    seen = None
    ctx = {}
    while True:
        if not replay:
            bars = N.index_bars(dh, now.date(), now.date(), a.interval)
        sig, _, _ = run_check(dh, cfg, a, now, bars, ctx)
        line = describe(sig, now)
        if line != seen:
            print(line, flush=True)
            seen = line
        if sig["status"] == "triggered":
            rec = write_entry(dh, cfg, a, sig, now, replay)
            show_entry(rec)
            if not replay:
                N.notify("NIFTY %s entry%s" % (sig["side"], " (Setup %s)" % sig["setup"] if pdh else ""),
                         "%s closed at %s" % (N.clock(sig["bar"]), N.num(sig["spot"])), cfg)
            return 0
        final = ("closed", "expired", "no-trade", "done", "in-trade")
        if sig["status"] in final or now.time() >= until:
            if sig["status"] not in final:
                print("stopped at %s IST without a trigger" % N.clock(until))
            return 0
        # sleep (or jump, in a replay) to the end of the next bar
        start = datetime.datetime.combine(now.date(), N.OPEN)
        k = int((now - start).total_seconds() // step.total_seconds()) + 1 if now >= start else 1
        nxt = start + k * step
        if replay:
            now = nxt
        else:
            wait = (nxt - N.now_ist()).total_seconds() + SETTLE
            time.sleep(max(5, min(wait, a.every or wait)))
            now = N.now_ist()


def main(argv=None):
    ap = argparse.ArgumentParser(description="NIFTY opening-range entry timer (CE above, PE below)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "watch"):
        p = sub.add_parser(name)
        p.add_argument("--setup", choices=("orb", "level", "pdh", "pdh-a", "pdh-b"), default="orb",
                       help="orb, level, or your playbook: pdh (A or B), pdh-a, pdh-b")
        p.add_argument("--above", type=float, help="level setup: buy a CE on a close above this")
        p.add_argument("--below", type=float, help="level setup: buy a PE on a close below this")
        p.add_argument("--side", choices=("both", "ce", "pe"), default="both")
        p.add_argument("--interval", type=int, choices=(1, 5, 15))
        p.add_argument("--or-minutes", type=int)
        p.add_argument("--strike")
        p.add_argument("--now")
        p.add_argument("--json", action="store_true")
        if name == "check":
            p.add_argument("--write", action="store_true")
        else:
            p.add_argument("--until")
            p.add_argument("--every", type=int, help="poll at most this many seconds apart")
    a = ap.parse_args(argv)
    cfg = N.config()
    a.interval = a.interval or int(cfg["interval"])
    a.or_minutes = a.or_minutes or int(cfg["or_minutes"])
    a.strike = (a.strike or cfg["strike"]).upper()
    N.strike_offset(a.strike, "CE")
    if a.setup == "level" and a.above is None and a.below is None:
        ap.error("--setup level needs --above and/or --below")
    if a.setup == "orb" and (a.above is not None or a.below is not None):
        a.setup = "level"
    try:
        return cmd_check(a) if a.cmd == "check" else cmd_watch(a)
    except N.NiftyError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
