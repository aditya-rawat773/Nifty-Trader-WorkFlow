#!/usr/bin/env python3
"""Budget Manager for NIFTY options buying. Standard library only, no network.

Reads plan.json (from trader-exit), your rules (config.json) and the paper
account (ledger.json), and finds the whole LOTS that fit inside every limit:

  max loss      (entry - stop) x qty + round-trip charges <= max_loss_per_trade
  daily room    daily_loss_limit - today's realized losses - open risk
  outlay        premium paid <= max_premium_outlay
  cash          premium + charges <= paper cash
  lots cap      <= max_lots
  sweep adds    a sweep entry or add while sweep_pyramid is on: sweep_pyramid_lots (1), as tested

It says which limit decided it, and writes ONE paper BUY order to order.json.
If one lot already breaks a limit, that is a refusal, not a smaller order.
Nothing is placed.

    python3 size.py                  # size the plan
    python3 size.py --lots 2         # ask for fewer (never more than the limits allow)
    python3 size.py rules            # show your rules
    python3 size.py rules max_loss_per_trade=1500 max_lots=4
"""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "lib")]
import niftyopt as N  # noqa: E402


class SizeError(N.NiftyError):
    pass


def size(plan_rec, cfg, led, day, want_lots=None):
    """(order, limits) or raises SizeError. No I/O."""
    pl = plan_rec["plan"]
    c = plan_rec["contract"]
    lot = int(c["lot_size"])
    e, s, t = pl["entry"], pl["stop"], pl["target"]
    unit_risk = e - s
    if unit_risk <= 0:
        raise SizeError("the plan's stop is not below its entry")
    st = N.day_stats(led, day)
    loss_today = -min(0.0, st["realized"])

    def loss_at_stop(n):
        q = n * lot
        return unit_risk * q + N.charges(e * q, s * q, cfg)

    def cost(n):
        q = n * lot
        return e * q + N.charges(e * q, 0, cfg)

    room = cfg["daily_loss_limit"] - loss_today - st["open_risk"]
    limits = []

    def most(name, ok, cap_text):
        n = 0
        while n < 1000 and ok(n + 1):
            n += 1
        limits.append((n, name, cap_text))

    most("max loss per trade", lambda n: loss_at_stop(n) <= cfg["max_loss_per_trade"],
         N.money(cfg["max_loss_per_trade"]))
    most("daily loss room", lambda n: loss_at_stop(n) <= room, N.money(max(0, room)))
    most("premium outlay", lambda n: e * n * lot <= cfg["max_premium_outlay"], N.money(cfg["max_premium_outlay"]))
    most("paper cash", lambda n: cost(n) <= led["cash"], N.money(led["cash"]))
    limits.append((int(cfg["max_lots"]), "max lots", str(cfg["max_lots"])))
    playbook = plan_rec.get("setup") in N.PLAYBOOK
    if playbook:
        limits.append((int(cfg["pdh_lots"]), "playbook lots", str(cfg["pdh_lots"])))
    if plan_rec.get("setup") == "sweep" and cfg.get("sweep_pyramid", "level") == "level":
        n = int(cfg.get("sweep_pyramid_lots", 1))             # 1 lot + 1-lot adds, the tested size
        limits.append((n, "sweep lots with adds", "%d (sweep_pyramid_lots)" % n))
    if want_lots:
        limits.append((int(want_lots), "your --lots", str(want_lots)))
    lots, decided, cap = min(limits, key=lambda x: x[0])
    if lots < 1:
        one = loss_at_stop(1)
        hint = {
            "max loss per trade": "one lot loses %s at the stop (charges in), over your %s. Tighten the stop, "
                                  "pick a cheaper strike, or raise max_loss_per_trade" % (N.money(one), cap),
            "daily loss room": "one lot risks %s but only %s is left of today's loss limit" % (N.money(one), cap),
            "premium outlay": "one lot costs %s, over max_premium_outlay %s" % (N.money(e * lot), cap),
            "paper cash": "one lot costs %s with charges; paper cash is %s" % (N.money(cost(1)), cap),
            "max lots": "max_lots is 0",
            "playbook lots": "pdh_lots is 0",
            "sweep lots with adds": "sweep_pyramid_lots is 0",
            "your --lots": "--lots must be at least 1",
        }[decided]
        raise SizeError("no trade: " + hint)
    qty = lots * lot
    order = {
        "id": "N%s-%s%g" % (plan_rec["time"][:16].replace("-", "").replace(" ", "-").replace(":", ""),
                            plan_rec["side"], c["strike"]),
        "created": N.stamp(N.now_ist()), "mode": plan_rec["mode"], "paper": True,
        "action": "BUY", "underlying": N.UNDERLYING, "segment": N.FNO_SEG, "instrument": "OPTIDX",
        "contract": c, "side": plan_rec["side"], "lots": lots, "lot_size": lot, "qty": qty,
        "limit_price": e, "stop": s, "target": t, "spot_stop": pl["spot_stop"], "flat_by": pl["flat_by"],
        "rr": pl["rr"], "max_loss": round(loss_at_stop(lots), 2), "outlay": round(e * qty, 2),
        "charges_est": round(N.charges(e * qty, t * qty, cfg), 2),
        "reward": round((t - e) * qty - N.charges(e * qty, t * qty, cfg), 2),
        "decided_by": decided, "signal_time": plan_rec["time"], "signal_spot": plan_rec["spot"],
        "premium_source": plan_rec["premium"]["source"],
        "bid": plan_rec["premium"].get("bid"), "ask": plan_rec["premium"].get("ask"),
        "setup": plan_rec.get("setup"), "stop_on": pl.get("stop_on", "premium"), "spot_entry": pl.get("spot_entry"),
        "spot_target": pl.get("spot_target"), "breakeven": pl.get("breakeven"), "be_level": pl.get("be_level"), "trail": pl.get("trail"),
        "trail_buffer": pl.get("trail_buffer"), "trail_atr": pl.get("trail_atr"),
        "add_to": plan_rec.get("add_to"), "add": plan_rec.get("add"),     # an add to an open sweep position
    }
    return order, limits, {"loss_today": loss_today, "open_risk": st["open_risk"], "room": room}


def cmd_size(a):
    plan_rec = N.read_json("plan.json")
    if not plan_rec or "plan" not in plan_rec:
        raise SizeError("no plan.json: run /trader-exit first")
    cfg = N.config()
    replay = plan_rec["mode"] == "replay"
    led = N.load_ledger(cfg, replay)
    day = N.now_ist(plan_rec["time"] if replay else None).date()
    order, limits, ctx = size(plan_rec, cfg, led, day, a.lots)
    if not a.no_write:
        N.write_json("order.json", order)
    if a.json:
        print(json.dumps({"order": order, "limits": limits, "context": ctx}, indent=2, default=str))
        return 0
    print("PAPER BUY %d lot%s of %s = %d qty @ %s" % (order["lots"], "s" if order["lots"] > 1 else "",
                                                       order["contract"]["name"], order["qty"], N.num(order["limit_price"])))
    print("  premium   %s   charges ~%s round trip" % (N.money(order["outlay"]), N.money(order["charges_est"])))
    if order["stop_on"] == "spot":
        print("  stop on NIFTY %s (premium ~%s) / %s%s / flat by %s IST" % (
            N.num(order["spot_stop"]), N.num(order["stop"]),
            "no resting target (2R reference %s)" % N.num(order["target"]) if order.get("trail") else
            "target %s" % N.num(order["target"]),
            " / breakeven at NIFTY %s%s" % (N.num(order["be_level"]), (", then trail %g ATR(5m) behind the best price" % (
                order.get("trail_atr") or 1.5) if order.get("trail") == "atr" else ", then trail the previous 5-min candle")
                if order.get("trail") else "") if order["be_level"] else "", order["flat_by"]))
    else:
        print("  stop %s / target %s%s / flat by %s IST" % (
            N.num(order["stop"]), N.num(order["target"]),
            " / spot stop %s" % N.num(order["spot_stop"]) if order["spot_stop"] is not None else "", order["flat_by"]))
    print("  max loss at the stop %s; reward at the target %s" % (N.money(order["max_loss"]), N.money(order["reward"])))
    print("  limits:")
    for n, name, cap in limits:
        mark = "  <- decided it" if name == order["decided_by"] else ""
        print("    %-20s %s  allows %d lot%s%s" % (name, cap, n, "" if n == 1 else "s", mark))
    if ctx["loss_today"] or ctx["open_risk"]:
        print("  today: realized loss %s, open risk %s" % (N.money(ctx["loss_today"]), N.money(ctx["open_risk"])))
    if not a.no_write:
        print("saved %s. Next: /trader-risk (always) before the paper broker." % N.path("order.json"))
    return 0


def cmd_rules(a):
    return N.main(["config"] + list(a.set or []))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Size the NIFTY option plan in lots")
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("rules")
    r.add_argument("set", nargs="*")
    ap.add_argument("--lots", type=int)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "rules":
            return cmd_rules(a)
        return cmd_size(a)
    except N.NiftyError as e:
        print("refused: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
