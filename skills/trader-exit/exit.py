#!/usr/bin/env python3
"""Exit Planner for NIFTY options buying. Standard library only, no network.

Reads entry.json (from trader-entry) and sets, before you buy (playbook Setups A / B
default to --stop spot: the stop on NIFTY, 1.5R resting target, breakeven at 50%, flat 14:00):
  - the premium stop: 30% below the entry premium by default (--stop pct --pct N),
    or from the spot stop through the option's delta (--stop delta), or a price
  - the spot stop: the NIFTY level that kills the idea, the opening-range
    midpoint by default (--spot-stop orb-mid | orb-far | none | a level)
  - the target: 2R on the premium by default (--target-r R, or --target PRICE)
  - the time exit: flat by 3:15 PM IST (your flat_by rule)
Whichever of premium stop, spot stop, target or time comes first ends the trade.
Prices snap to the 0.05 tick: stops down, targets up. Writes plan.json.

    python3 exit.py                      # defaults from your rules
    python3 exit.py --stop pct --pct 25 --target-r 2.5
    python3 exit.py --stop delta         # premium stop = entry - |delta| x (spot - spot stop)
    python3 exit.py --stop price --price 120 --target 230
    python3 exit.py --entry 158.5        # you got a different price than the signal's
    python3 exit.py --stop spot --spot-stop 22888.62 --target-r 2 --breakeven 0.5 --trail atr --trail-atr 1.5
                                         # liquidity sweeps: breakeven at +1R, then the NIFTY stop
                                         # follows the previous 5-min candle; the 2R target is only
                                         # a reference (no resting sell)
"""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "lib")]
import niftyopt as N  # noqa: E402


class ExitError(N.NiftyError):
    pass


def spot_stop_level(entry, rule):
    side = entry["side"]
    o = entry.get("or") or {}
    r = str(rule).lower()
    if r == "none":
        return None
    if r == "orb-mid":
        if o.get("mid") is None:
            raise ExitError("no opening range in entry.json (a level setup): use --spot-stop LEVEL or none")
        return o["mid"]
    if r == "orb-far":
        if not o:
            raise ExitError("no opening range in entry.json: use --spot-stop LEVEL or none")
        return o["low"] if side == "CE" else o["high"]
    try:
        return float(rule)
    except ValueError:
        raise ExitError("--spot-stop wants orb-mid, orb-far, none or a NIFTY level, got %r" % rule)


def plan(entry, cfg, stop=None, pct=None, price=None, spot_stop=None, target_r=None, target=None, entry_px=None,
         breakeven=None, flat_by=None, min_stop=None, trail=None, trail_buffer=0.0, trail_atr=1.5):
    """The plan, no I/O. Raises ExitError with the reason when it does not hold up.

    stop='spot' (the playbook's default) puts the stop on NIFTY itself: a 5-minute bar
    touching it sells the option at the bid. The premium 'stop' is then only the
    expected price there (entry - option_delta x the spot distance), for sizing."""
    side = entry["side"]
    prem = entry["premium"]
    playbook = entry.get("setup") in N.PLAYBOOK
    stop = stop or ("spot" if playbook else "pct")
    e = float(entry_px if entry_px is not None else prem["entry"])
    lot = entry["contract"]["lot_size"]
    if e <= 0:
        raise ExitError("entry premium must be above zero")
    spot = entry["spot"]
    if playbook and spot_stop is None:
        srule, sstop = "playbook", entry["spot_stop"]
    else:
        srule = str(spot_stop if spot_stop is not None else cfg["spot_stop"]).lower()
        sstop = spot_stop_level(entry, srule)
    if sstop is not None:
        if side == "CE" and sstop >= spot:
            raise ExitError("a CE's spot stop (%s) must be below the entry spot %s" % (N.num(sstop), N.num(spot)))
        if side == "PE" and sstop <= spot:
            raise ExitError("a PE's spot stop (%s) must be above the entry spot %s" % (N.num(sstop), N.num(spot)))

    sign = 1 if side == "CE" else -1
    dist = delta = None
    if stop == "spot":
        if sstop is None:
            raise ExitError("--stop spot needs a spot stop (--spot-stop orb-mid, orb-far or a level)")
        floor_pts = float(min_stop if min_stop is not None else (cfg["pdh_min_stop"] if playbook else 0))
        dist = max(abs(spot - sstop), floor_pts)
        sstop = round(spot - sign * dist, 2)
        delta = float(cfg["option_delta"])
        s = N.tick_down(e - delta * dist)
        stop_rule = "NIFTY touches %s (%s pts), sold at the bid; premium ~%s at delta %.2f" % (
            N.num(sstop), N.num(dist), N.num(s), delta)
    elif stop == "pct":
        p = float(pct if pct is not None else cfg["stop_pct"])
        if not 0 < p < 100:
            raise ExitError("--pct must be between 0 and 100")
        s = N.tick_down(e * (1 - p / 100))
        stop_rule = "%g%% below the entry premium" % p
    elif stop == "delta":
        if sstop is None:
            raise ExitError("--stop delta needs a spot stop")
        d = prem.get("delta")
        if d is None:
            raise ExitError("no delta for this contract (replays only assume 0.5 for ATM): use --stop pct")
        s = N.tick_down(e - abs(d) * abs(spot - sstop))
        stop_rule = "spot stop %s through delta %.2f" % (N.num(sstop), abs(d))
    elif stop == "price":
        if price is None:
            raise ExitError("--stop price needs --price")
        s = N.tick_down(float(price))
        stop_rule = "your price"
    else:
        raise ExitError("--stop wants spot, pct, delta or price")
    if s <= 0:
        raise ExitError("the stop works out at %s, at or below zero: the spot stop is too far for this "
                        "premium. Use --stop pct, or a nearer --spot-stop" % N.num(s))
    if s >= e:
        raise ExitError("the stop %s is at or above the entry %s" % (N.num(s), N.num(e)))
    risk = round(e - s, 2)
    spread = (prem.get("ask") or 0) - (prem.get("bid") or 0) if prem.get("bid") and prem.get("ask") else 0
    floor = max(2 * N.TICK, 2 * spread)
    if risk < floor:
        raise ExitError("the stop is %s below the entry, inside the noise (spread %s): give it at least %s"
                        % (N.num(risk), N.num(spread), N.num(floor)))

    if target is not None:
        t = N.tick_up(float(target))
        target_rule = "your price"
    else:
        r = float(target_r if target_r is not None else (cfg["pdh_rr"] if playbook else cfg["target_r"]))
        if r <= 0:
            raise ExitError("--target-r must be above zero")
        t = N.tick_up(e + r * (delta * dist if stop == "spot" else risk))
        target_rule = "%gR" % r
    if t <= e:
        raise ExitError("the target %s is at or below the entry %s" % (N.num(t), N.num(e)))
    rr = round((t - e) / risk, 2)
    out = {"entry": round(e, 2), "stop": s, "target": t, "risk_per_unit": risk, "rr": rr,
           "stop_pct": round(100 * risk / e, 1), "target_pct": round(100 * (t - e) / e, 1),
           "spot_stop": sstop, "spot_rule": srule if srule in ("orb-mid", "orb-far", "none", "playbook") else "level",
           "stop_on": "spot" if stop == "spot" else "premium", "spot_entry": spot,
           "flat_by": flat_by or (cfg["pdh_flat_by"] if playbook else cfg["flat_by"]),
           "stop_rule": stop_rule, "target_rule": target_rule,
           "risk_per_lot": round(risk * lot, 2), "reward_per_lot": round((t - e) * lot, 2),
           "breakeven": None, "be_level": None}
    N.parse_hhmm(out["flat_by"], "--flat-by")
    if stop == "spot":
        out["spot_dist"] = dist
        out["spot_target"] = round(spot + sign * (t - e) / delta, 2)
        be = breakeven if breakeven is not None else (cfg["pdh_breakeven"] if playbook else None)
        if be:
            if not 0 < float(be) < 1:
                raise ExitError("--breakeven wants a share of the target distance between 0 and 1, or off")
            out["breakeven"] = float(be)
            out["be_level"] = round(spot + sign * float(be) * abs(out["spot_target"] - spot), 2)
    elif breakeven:
        raise ExitError("--breakeven works with --stop spot (the breakeven stop sits on NIFTY)")
    if trail:
        if trail not in ("candle", "atr"):
            raise ExitError("--trail wants atr or candle")
        if stop != "spot" or not out.get("be_level"):
            raise ExitError("--trail needs --stop spot and --breakeven (the trail starts at breakeven)")
        if trail_buffer < 0:
            raise ExitError("--trail-buffer wants points, 0 or more")
        if trail_atr <= 0:
            raise ExitError("--trail-atr wants a number above 0")
        out["trail"], out["trail_buffer"], out["trail_atr"] = trail, float(trail_buffer), float(trail_atr)
        out["target_rule"] = "no resting target: the %s level is a reference" % out["target_rule"]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Stop, target and time exit for the NIFTY option in entry.json")
    ap.add_argument("cmd", nargs="?", default="plan", choices=("plan", "show"))
    ap.add_argument("--stop", choices=("spot", "pct", "delta", "price"),
                    help="spot (the playbook's default) or pct (the ORB default), delta, price")
    ap.add_argument("--pct", type=float)
    ap.add_argument("--price", type=float)
    ap.add_argument("--spot-stop")
    ap.add_argument("--target-r", type=float)
    ap.add_argument("--target", type=float)
    ap.add_argument("--entry", type=float, help="your entry premium, if not the signal's")
    ap.add_argument("--breakeven", help="with --stop spot: move the stop to the entry once NIFTY covers this "
                                        "share of the target distance (0.5), or off")
    ap.add_argument("--trail-atr", type=float, default=1.5, help="with --trail atr: the stop sits this many 5-min "
                                                                 "ATRs behind the best price since the entry")
    ap.add_argument("--trail", choices=("atr", "candle"), help="with --stop spot and --breakeven: after breakeven the NIFTY "
                                                          "stop follows the previous 5-min candle; no resting target")
    ap.add_argument("--trail-buffer", type=float, default=0.0, help="with --trail candle: points of space below the "
                                                                    "previous candle's low (CE) / above its high (PE)")
    ap.add_argument("--flat-by", help="time exit, IST (playbook 14:00, otherwise flat_by)")
    ap.add_argument("--min-stop", type=float, help="with --stop spot: widen the spot stop to at least this many points")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "show":
            p = N.read_json("plan.json")
            if not p:
                raise ExitError("no plan.json yet")
            print(json.dumps(p, indent=2))
            return 0
        entry = N.read_json("entry.json")
        if not entry:
            raise ExitError("no entry.json: run /trader-entry first (check --write)")
        cfg = N.config()
        be = None if a.breakeven is None else (0 if a.breakeven.lower() in ("off", "none", "0") else float(a.breakeven))
        pl = plan(entry, cfg, a.stop, a.pct, a.price, a.spot_stop, a.target_r, a.target, a.entry, be, a.flat_by,
                  a.min_stop, a.trail, a.trail_buffer, a.trail_atr)
        rec = dict(entry)
        rec.update({"plan": pl, "planned_at": N.stamp(N.now_ist())})
        if rec["plan"]["rr"] < cfg["min_rr"]:
            rec["warning"] = "reward:risk %.2f is under your minimum %.2f; trader-risk will block it" % (
                pl["rr"], cfg["min_rr"])
        N.write_json("plan.json", rec)
    except N.NiftyError as e:
        print("refused: %s" % e, file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps(rec, indent=2, default=str))
        return 0
    c = entry["contract"]
    print("%s  (%s, %s mode)" % (c["name"], "buy " + entry["side"], entry["mode"]))
    print("  entry     %s" % N.num(pl["entry"]))
    if pl["stop_on"] == "spot":
        print("  stop      NIFTY touches %s (%s pts from %s): sell at the bid. Expected premium ~%s (-%s)" % (
            N.num(pl["spot_stop"]), N.num(pl["spot_dist"]), N.num(pl["spot_entry"]), N.num(pl["stop"]),
            N.num(pl["risk_per_unit"])))
        if pl.get("trail"):
            print("  target    none resting: the stop trails (2R would be %s, about NIFTY %s, a reference only)" % (
                N.num(pl["target"]), N.num(pl["spot_target"])))
        else:
            print("  target    resting sell at %s (+%s, %s), about NIFTY %s; reward:risk %.2f" % (
                N.num(pl["target"]), N.num(pl["target"] - pl["entry"]), pl["target_rule"], N.num(pl["spot_target"]),
                pl["rr"]))
        if pl.get("trail"):
            how = ("the best NIFTY price since the entry %s %g x ATR(5m)" % (
                "minus" if entry["side"] == "CE" else "plus", pl["trail_atr"]) if pl["trail"] == "atr" else
                "its %s %s %g pts" % ("low" if entry["side"] == "CE" else "high", "minus" if entry["side"] == "CE"
                                      else "plus", pl["trail_buffer"]))
            print("  trail     once NIFTY touches %s (+1R) the stop moves to the entry %s, then after each 5-min candle "
                  "to %s, if that is further in your favour" % (N.num(pl["be_level"]), N.num(pl["spot_entry"]), how))
        elif pl["breakeven"]:
            print("  breakeven once NIFTY touches %s (%.0f%% of the way), the stop moves to the entry %s" % (
                N.num(pl["be_level"]), 100 * pl["breakeven"], N.num(pl["spot_entry"])))
    else:
        print("  stop      %s  (-%s, %s%%: %s)" % (N.num(pl["stop"]), N.num(pl["risk_per_unit"]), pl["stop_pct"], pl["stop_rule"]))
        print("  target    %s  (+%s, %s%%: %s)  reward:risk %.2f" % (
            N.num(pl["target"]), N.num(pl["target"] - pl["entry"]), pl["target_pct"], pl["target_rule"], pl["rr"]))
        if pl["spot_stop"] is not None:
            print("  spot stop NIFTY 5-min close %s %s" % ("below" if entry["side"] == "CE" else "above", N.num(pl["spot_stop"])))
    print("  time      flat by %s IST" % pl["flat_by"])
    print("  per lot (%d): risk %s, reward %s" % (c["lot_size"], N.money(pl["risk_per_lot"]), N.money(pl["reward_per_lot"])))
    if rec.get("warning"):
        print("  warning: " + rec["warning"])
    if entry.get("setup") in N.PLAYBOOK:
        print("saved %s. Next: /trader-budget (the playbook trades %d lot)." % (N.path("plan.json"), cfg["pdh_lots"]))
    else:
        print("saved %s. Next: /trader-timemachine for the odds, then /trader-budget to size it." % N.path("plan.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
