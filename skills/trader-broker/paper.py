#!/usr/bin/env python3
"""Paper broker for NIFTY options buying. Standard library only.

PAPER ONLY. This file has no code that can send an order anywhere: it reads
prices from Dhan's market-data API and writes fills to a local ledger
(ledger.json; replays go to ledger-replay.json). Buys fill at the best ask,
sells at the best bid, never at the last price, with brokerage and statutory
charges taken off.

    python3 paper.py ticket                      # the order in order.json, as a plain ticket
    python3 paper.py buy --yes "yes buy it"      # paper-fill it (needs a fresh PASS from trader-risk)
    python3 paper.py positions                   # open paper positions marked at the bid
    python3 paper.py manage [--watch]            # exit on stop / target / spot stop / flat-by,
                                                 # first from the bars since entry, then the live price
    python3 paper.py close [POS_ID|--all] --yes "close it"
    python3 paper.py journal [--day 2026-10-22 | --all]
    python3 paper.py account                     # cash, equity, realized P&L
    python3 paper.py account --reset --capital 100000 --yes "reset"

Replays: --now "2026-10-22 15:20" with a replay order fills at the signal bar's
close and walks the option's 5-minute bars to that time.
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

PASS_FRESH_MIN = 15   # a live PASS older than this must be re-checked


class BrokerError(N.NiftyError):
    pass


def latest_verdict(order):
    risk = N.read_json("risk.json", {}) or {}
    fp = N.fingerprint(order)
    for v in reversed(risk.get("verdicts") or []):
        if v.get("fp") == fp:
            return v
    return None


def ticket_lines(order, v):
    c = order["contract"]
    lines = [
        "PAPER ORDER (no real money, nothing sent to Dhan)",
        "  BUY %d lot%s %s  = %d qty" % (order["lots"], "s" if order["lots"] > 1 else "", c["name"], order["qty"]),
        "  price      best ask at fill time (plan %s)%s" % (
            N.num(order["limit_price"]), "" if order["mode"] == "live" else "; replay fills at the plan price"),
    ]
    add = order.get("add") or {}
    if order.get("add_to"):                                   # an add (pyramid): it has no exit of its own
        lines[0] = "PAPER ADD (no real money, nothing sent to Dhan)"
        lines.append("  joins      %s, add %d of %d (the %s candle closed across %s)" % (
            order["add_to"], add.get("n", 1), add.get("max", 2), add.get("at", "?"), ", ".join(add.get("levels") or [])))
        lines.append("  stop       none of its own: all lots ride that position's NIFTY stop, now %s (premium ~%s), "
                     "and go out together" % (N.num(order["spot_stop"]), N.num(order["stop"])))
    elif order.get("stop_on") == "spot" and order.get("trail"):
        lines.append("  stop       NIFTY touches %s (sold at the bid; premium ~%s)   no resting target (2R reference %s)"
                     % (N.num(order["spot_stop"]), N.num(order["stop"]), N.num(order["target"])))
        how = ("the best NIFTY price since the entry %s %g x ATR(5m)" % (
            "minus" if order["side"] == "CE" else "plus", order.get("trail_atr") or 1.5) if order.get("trail") == "atr"
            else "its %s %s %g pts" % ("low" if order["side"] == "CE" else "high",
                                       "minus" if order["side"] == "CE" else "plus", order.get("trail_buffer") or 0))
        lines.append("  trail      once NIFTY touches %s (+1R) the stop moves to %s, then after each 5-min candle to %s"
                     % (N.num(order["be_level"]), N.num(order["spot_entry"]), how))
    elif order.get("stop_on") == "spot":
        lines.append("  stop       NIFTY touches %s (sold at the bid; premium ~%s)   target %s (resting)   reward:risk %.2f"
                     % (N.num(order["spot_stop"]), N.num(order["stop"]), N.num(order["target"]), order["rr"]))
        if order.get("be_level"):
            lines.append("  breakeven  once NIFTY touches %s the stop moves to %s" % (
                N.num(order["be_level"]), N.num(order["spot_entry"])))
    else:
        lines.append("  stop       %s   target %s   reward:risk %.2f" % (N.num(order["stop"]), N.num(order["target"]), order["rr"]))
    if order.get("setup") in N.PLAYBOOK:
        lines.insert(1, "  playbook   Setup %s (%s), win-gate applies" % (order["setup"], {"A": "breakout", "B": "trap"}[order["setup"]]))
    if order.get("spot_stop") is not None and order.get("stop_on") != "spot":
        lines.append("  spot stop  NIFTY 5-min close %s %s" % ("below" if order["side"] == "CE" else "above",
                                                             N.num(order["spot_stop"])))
    lines += [
        "  flat by    %s IST" % order["flat_by"],
        "  premium    %s; max loss at the stop %s (charges in)" % (N.money(order["outlay"]), N.money(order["max_loss"])),
        "  risk check %s" % ("%s at %s" % (v["verdict"], v["at"]) if v else "NOT CHECKED: run /trader-risk"),
    ]
    return lines


def require_pass(order, now):
    v = latest_verdict(order)
    if not v:
        raise BrokerError("this order has no risk verdict: run /trader-risk first")
    if v["verdict"] != "PASS":
        raise BrokerError("trader-risk BLOCKED this order: %s" % "; ".join(v["blocks"]))
    if order["mode"] == "live":
        age = (now - N.now_ist(v["checked_at"])).total_seconds() / 60
        if age > PASS_FRESH_MIN:
            raise BrokerError("the PASS is %d minutes old: run /trader-risk again" % age)
    return v


def _fill_record(order, price, when, words, cfg, v):
    qty = order["qty"]
    fees = N.charges(price * qty, 0, cfg)
    return {"pos_id": "P%s" % when.strftime("%Y%m%d-%H%M%S"), "order_id": order["id"], "mode": order["mode"],
            "name": order["contract"]["name"], "contract": order["contract"], "side": order["side"],
            "security_id": order["contract"]["security_id"], "lots": order["lots"], "lot_size": order["lot_size"],
            "qty": qty, "entry": price, "entry_time": N.stamp(when), "stop": order["stop"], "target": order["target"],
            "spot_stop": order.get("spot_stop"), "flat_by": order["flat_by"], "entry_charges": fees,
            "approved": {"words": words, "at": N.stamp(N.now_ist()), "risk_at": v["at"]},
            "signal_time": order.get("signal_time"), "setup": order.get("setup"),
            "stop_on": order.get("stop_on", "premium"), "spot_entry": order.get("spot_entry"),
            "spot_target": order.get("spot_target"), "breakeven": order.get("breakeven"), "be_level": order.get("be_level"),
            "trail": order.get("trail"), "trail_buffer": order.get("trail_buffer") or 0.0,
            "trail_atr": order.get("trail_atr") or 1.5}


def anchor_spot_order(order, fill, spot_now, cfg):
    """A spot-stop order filled at a different premium than planned: the resting target
    keeps its distance in option points above the fill; the expected premium at the
    NIFTY stop is re-estimated from where NIFTY is now. The NIFTY stop, target and
    breakeven levels do not move. No I/O."""
    out = {"target": N.tick_up(fill + (order["target"] - order["limit_price"]))}
    if spot_now is not None:
        up = order["side"] == "CE"
        if (spot_now <= order["spot_stop"]) if up else (spot_now >= order["spot_stop"]):
            raise BrokerError("NIFTY %s is already through the spot stop %s" % (N.num(spot_now), N.num(order["spot_stop"])))
        out["stop"] = N.tick_down(fill - cfg["option_delta"] * abs(spot_now - order["spot_stop"]))
    else:
        out["stop"] = N.tick_down(fill - (order["limit_price"] - order["stop"]))
    return out


def close_position(led, pos, price, when, reason, cfg):
    qty = pos["qty"]
    fees = N.charges(0, price * qty, cfg)
    gross = (price - pos["entry"]) * qty
    pnl = round(gross - pos["entry_charges"] - fees, 2)
    b = pos.get("base") or pos                     # with adds, R is on the first fill's risk
    risk = (b["entry"] - b["stop"]) * b["qty"]
    trade = dict(pos)
    trade.update({"exit": round(price, 2), "exit_time": N.stamp(when), "reason": reason,
                  "exit_charges": fees, "gross": round(gross, 2), "pnl": pnl,
                  "r": round(gross / risk, 2) if risk > 0 else None})
    led["positions"] = [p for p in led["positions"] if p["pos_id"] != pos["pos_id"]]
    led["trades"].append(trade)
    led["cash"] = round(led["cash"] + price * qty - fees, 2)
    return trade


def trade_line(t):
    return "%s %s %s x%d  %s -> %s  %s  %s (%sR)" % (
        t["exit_time"][11:16], t["reason"].upper(), t["name"], t["qty"], N.num(t["entry"]), N.num(t["exit"]),
        N.money(t["pnl"]), "charges %s" % N.money(t["entry_charges"] + t["exit_charges"]),
        "%+.2f" % t["r"] if t["r"] is not None else "-")


# ------------------------------------------------------------------ commands

def cmd_ticket(a, cfg):
    order = N.read_json("order.json")
    if not order:
        raise BrokerError("no order.json: run /trader-budget first")
    v = latest_verdict(order)
    print("\n".join(ticket_lines(order, v)))
    if not v or v["verdict"] != "PASS":
        print("\nThis order cannot be paper-filled until trader-risk passes it.")
    else:
        print('\nTo paper-fill it, the user says yes; then run: paper.py buy --yes "<their words>"')


def cmd_buy(a, cfg):
    if not a.yes or not a.yes.strip():
        raise BrokerError('a paper fill needs the user\'s yes: paper.py buy --yes "<their words>"')
    order = N.read_json("order.json")
    if not order:
        raise BrokerError("no order.json: run /trader-budget first")
    replay = order["mode"] == "replay"
    now = N.now_ist(a.now or (order["signal_time"] if replay else None))
    v = require_pass(order, now)
    spot_on = order.get("stop_on") == "spot"
    levels = {}
    if replay:
        price = order["limit_price"]
        when = N.now_ist(order["signal_time"])
    else:
        if not N.market_status(now)["open"]:
            raise BrokerError("NSE is closed: nothing to fill against")
        dh = N.Dhan()
        q = N.quotes(dh, [order["contract"]["security_id"]]).get(int(order["contract"]["security_id"]))
        if not q or not q["ask"]:
            raise BrokerError("no ask in the order book for %s right now" % order["contract"]["name"])
        price = q["ask"]
        when = now
        if spot_on:
            levels = anchor_spot_order(order, price, N.ltp(dh)["spot"], cfg)
        stop = levels.get("stop", order["stop"])
        loss = (price - stop) * order["qty"] + N.charges(price * order["qty"], stop * order["qty"], cfg)
        if price <= stop:
            raise BrokerError("the ask %s is already at or below the stop %s" % (price, stop))
        if loss > cfg["max_loss_per_trade"]:
            raise BrokerError("at the ask %s the loss at the stop is %s, over max_loss_per_trade %s: "
                              "the price ran away. Re-run /trader-budget and /trader-risk"
                              % (N.num(price), N.money(loss), N.money(cfg["max_loss_per_trade"])))
        if not spot_on and (order["target"] - price) / (price - order["stop"]) < cfg["min_rr"]:
            raise BrokerError("at the ask %s reward:risk is under min_rr %s: re-plan" % (N.num(price), cfg["min_rr"]))
    if order.get("add_to"):
        return _fill_add(order, price, when, a.yes.strip(), cfg, v, levels, replay)
    pos = _fill_record(order, price, when, a.yes.strip(), cfg, v)
    pos.update(levels)
    cost = price * pos["qty"] + pos["entry_charges"]
    with N.ledger_lock(replay):
        led = N.load_ledger(cfg, replay)
        if any(x.get("order_id") == order["id"] for x in led["positions"] + led["trades"]):
            raise BrokerError("order %s is already filled" % order["id"])
        if cost > led["cash"]:
            raise BrokerError("paper cash %s is short of %s" % (N.money(led["cash"]), N.money(cost)))
        led["cash"] = round(led["cash"] - cost, 2)
        led["positions"].append(pos)
        N.save_ledger(led, replay)
    print("PAPER FILLED %s: BUY %d x %s @ %s at %s IST (charges %s)" % (
        pos["pos_id"], pos["qty"], pos["name"], N.num(price), when.strftime("%H:%M:%S"), N.money(pos["entry_charges"])))
    print("  stop %s / %s%s / flat by %s. Paper cash now %s." % (
        N.num(pos["stop"]), "trailing after breakeven at NIFTY %s, no target" % N.num(pos["be_level"])
        if pos.get("trail") else "target %s" % N.num(pos["target"]),
        " / spot stop %s" % N.num(pos["spot_stop"]) if pos["spot_stop"] is not None else "", pos["flat_by"],
        N.money(led["cash"])))
    if pos["mode"] == "live":
        print("  Now: start paper.py manage --watch in the background, so the bar the fill landed in is watched too.")
    else:
        print("  Next: paper.py manage --now ... walks the day's bars to the exit.")


def merge_add(pos, order, price, when, words, cfg, v, levels):
    """Join an add (pyramid) order's fill to its open position: one position, one stop, out together.
    The entry becomes the average premium; the premium 'stop' becomes the expected price at the trade's
    stop now (so the open risk is the whole position's); the first fill is kept in 'base' for the R, and
    each add in 'adds'. The position's NIFTY stop, breakeven and trail are left as they were. No I/O."""
    fees = N.charges(price * order["qty"], 0, cfg)
    out = dict(pos)
    out["base"] = pos.get("base") or {"entry": pos["entry"], "stop": pos["stop"], "qty": pos["qty"], "lots": pos["lots"]}
    qty = pos["qty"] + order["qty"]
    out.update({"entry": round((pos["entry"] * pos["qty"] + price * order["qty"]) / qty, 2), "qty": qty,
                "lots": pos["lots"] + order["lots"], "entry_charges": round(pos["entry_charges"] + fees, 2),
                "stop": levels.get("stop", order["stop"])})
    add = order.get("add") or {}
    out["adds"] = list(pos.get("adds") or []) + [{
        "n": len(pos.get("adds") or []) + 1, "order_id": order["id"], "time": N.stamp(when), "premium": price,
        "lots": order["lots"], "qty": order["qty"], "charges": fees, "spot": order.get("spot_entry"),
        "spot_stop": order.get("spot_stop"), "trigger_bar": add.get("trigger_bar"), "levels": add.get("levels"),
        "approved": {"words": words, "at": N.stamp(N.now_ist()), "risk_at": v["at"]}}]
    return out, price * order["qty"] + fees


def _fill_add(order, price, when, words, cfg, v, levels, replay):
    with N.ledger_lock(replay):
        led = N.load_ledger(cfg, replay)
        pos = next((p for p in led["positions"] if p["pos_id"] == order["add_to"]), None)
        if not pos:
            raise BrokerError("position %s is not open any more: nothing to add to" % order["add_to"])
        if pos["security_id"] != order["contract"]["security_id"]:
            raise BrokerError("the add is %s, the position holds %s" % (order["contract"]["name"], pos["name"]))
        if any(x.get("order_id") == order["id"] for x in pos.get("adds") or []):
            raise BrokerError("order %s is already filled" % order["id"])
        new, cost = merge_add(pos, order, price, when, words, cfg, v, levels)
        if cost > led["cash"]:
            raise BrokerError("paper cash %s is short of %s" % (N.money(led["cash"]), N.money(cost)))
        led["cash"] = round(led["cash"] - cost, 2)
        led["positions"] = [new if p["pos_id"] == pos["pos_id"] else p for p in led["positions"]]
        N.save_ledger(led, replay)
    a = new["adds"][-1]
    print("PAPER ADDED to %s: BUY %d x %s @ %s at %s IST (charges %s), add %d" % (
        new["pos_id"], a["qty"], new["name"], N.num(price), when.strftime("%H:%M:%S"), N.money(a["charges"]), a["n"]))
    print("  now %d lots = %d qty at an average %s; all on the trade's NIFTY stop (now %s), out together. "
          "Paper cash now %s." % (new["lots"], new["qty"], N.num(new["entry"]), N.num(order["spot_stop"]), N.money(led["cash"])))
    return 0


def _bar_walk(dh, pos, until, cfg):
    """Walk a position's completed 5-minute option bars from its entry to `until`
    (capped at its entry day's flat-by): the stop, target, spot stop, breakeven or flat-by
    that already happened, even while nothing was watching.

    stop_on 'premium': option low through the stop, high through the target, a NIFTY
    5-minute CLOSE through the spot stop. stop_on 'spot' (the playbook): a NIFTY bar
    TOUCHING the spot stop sells at the option's estimated price at that touch
    (interpolated within the bar, or the open on a gap); once NIFTY touches the
    breakeven level the stop moves to the entry spot from the next bar. With a trail there is no
    target: after breakeven, each closed NIFTY bar moves the stop, only in the trade's favour, to
    the best NIFTY price since the entry -+ trail_atr x ATR(14) of the day's 5-min bars (trail
    'atr'), or to the bar's low (CE) / high (PE) -+ trail_buffer (trail 'candle'): trail.py.
    Returns ((reason, price, time) or None, last close, {'stop_spot', 'armed'})."""
    day = N.now_ist(pos["entry_time"]).date()
    step = datetime.timedelta(minutes=5)
    obars = N.contract_bars(dh, pos["contract"], day, 5)
    ibars = {b["t"]: b for b in N.index_bars(dh, day, day, 5)}
    flat = datetime.datetime.combine(day, N.parse_hhmm(pos["flat_by"]))
    start = N.now_ist(pos["entry_time"])
    last = pos["entry"]
    spot_on = pos.get("stop_on") == "spot"
    up = pos["side"] == "CE"
    state = {"stop_spot": pos.get("spot_stop"), "armed": False, "best": pos.get("spot_entry")}
    atr_at = {}
    if pos.get("trail") == "atr":                     # ATR(14) of the day's 5-min NIFTY bars, as ta.atr computes it
        seq, a = sorted(ibars.values(), key=lambda x: x["t"]), None
        for n, x in enumerate(seq):
            tr = x["h"] - x["l"] if not n else max(x["h"] - x["l"], abs(x["h"] - seq[n - 1]["c"]),
                                                   abs(x["l"] - seq[n - 1]["c"]))
            a = tr if a is None else (a * 13 + tr) / 14
            atr_at[x["t"]] = a
    for b in obars:
        if b["t"] < start or b["t"] + step > until:   # the entry's own bar and unfinished bars are skipped
            continue
        ib = ibars.get(b["t"])
        if spot_on:
            cur = state["stop_spot"]
            if ib and ((ib["l"] <= cur) if up else (ib["h"] >= cur)):
                px = N.option_at_spot(b, ib, cur, pos["side"])
                return (stop_reason(pos, state), px, b["t"] + step), b["c"], state
            if not pos.get("trail") and b["h"] >= pos["target"]:
                return ("target", max(pos["target"], b["o"]), b["t"] + step), b["c"], state
            if ib and state.get("best") is not None:
                state["best"] = max(state["best"], ib["h"]) if up else min(state["best"], ib["l"])
            be = pos.get("be_level")
            if be and not state["armed"] and ib and ((ib["h"] >= be) if up else (ib["l"] <= be)):
                state = dict(state, stop_spot=pos["spot_entry"], armed=True)
            if pos.get("trail") == "atr" and state["armed"] and ib:   # the best price, 1.5 ATR(5m) behind
                lv = state["best"] - (1 if up else -1) * (pos.get("trail_atr") or 1.5) * atr_at[ib["t"]]
                state = dict(state, stop_spot=max(state["stop_spot"], lv) if up else min(state["stop_spot"], lv))
            elif pos.get("trail") and state["armed"] and ib:   # the stop follows the bar just closed, a little behind
                buf = pos.get("trail_buffer") or 0.0
                state = dict(state, stop_spot=max(state["stop_spot"], ib["l"] - buf) if up else
                             min(state["stop_spot"], ib["h"] + buf))
        else:
            hit = N.bar_exit(b, pos["stop"], pos["target"])
            if hit:
                return (hit[0], hit[1], b["t"] + step), b["c"], state
            if ib and N.spot_broken(pos["side"], ib["c"], pos.get("spot_stop")):
                return ("spot stop", b["c"], b["t"] + step), b["c"], state
        if b["t"] + step >= flat:
            return ("time", b["c"], b["t"] + step), b["c"], state
        last = b["c"]
    return None, last, state


def _live_marks(dh, positions):
    q = N.quotes(dh, [p["security_id"] for p in positions])
    return {p["pos_id"]: q.get(int(p["security_id"])) or {} for p in positions}


def plan_exits(dh, cfg, positions, now, live):
    """[(pos_id, reason, price, time)] for positions that should be out by `now`, plus live marks.
    First the completed bars (what happened between checks); then, live, the bar still
    forming: the option's last price through the stop or target (or NIFTY's last price
    touching a spot stop), sold at the bid; flat-by at the bid."""
    exits, rest, states = [], [], {}
    for pos in positions:
        hit, _, state = _bar_walk(dh, pos, now, cfg)
        if hit:
            exits.append((pos["pos_id"], hit[0], hit[1], hit[2]))
        else:
            rest.append(pos)
            states[pos["pos_id"]] = state
    marks = {}
    if live and rest and N.market_status(now)["open"]:
        marks = _live_marks(dh, rest)
        spot = N.ltp(dh)["spot"] if any(p.get("stop_on") == "spot" for p in rest) else None
        for pos in rest:
            q = marks.get(pos["pos_id"]) or {}
            q["spot"] = spot
            q["state"] = states[pos["pos_id"]]
            ltp, bid = q.get("ltp"), q.get("bid")
            cur = q["state"]["stop_spot"]
            reason, price = None, None
            if now.time() >= N.parse_hhmm(pos["flat_by"]):
                reason, price = "time", bid or ltp
            elif pos.get("stop_on") == "spot":
                if spot is not None and ((spot <= cur) if pos["side"] == "CE" else (spot >= cur)):
                    reason, price = stop_reason(pos, q["state"]), bid or ltp
            elif ltp is not None and ltp <= pos["stop"]:
                reason, price = "stop", bid or ltp
            if not reason and not pos.get("trail") and ltp is not None and ltp >= pos["target"]:
                reason, price = "target", max(pos["target"], bid or 0)
            if reason and price:
                exits.append((pos["pos_id"], reason, price, now))
    return exits, marks


def manage_once(dh, cfg, now, replay, verbose=True):
    """One pass. Returns (closed trades, positions still open)."""
    snap = N.load_ledger(cfg, replay)
    if not snap["positions"]:
        return [], []
    exits, marks = plan_exits(dh, cfg, snap["positions"], now, live=not replay)
    closed = []
    if exits:
        with N.ledger_lock(replay):
            led = N.load_ledger(cfg, replay)            # re-read: a buy may have landed meanwhile
            held = {p["pos_id"]: p for p in led["positions"]}
            for pid, reason, price, when in exits:
                if pid in held:
                    closed.append(close_position(led, held[pid], price, when, reason, cfg))
            N.save_ledger(led, replay)
            still = led["positions"]
    else:
        still = snap["positions"]
    for t in closed:
        print("PAPER CLOSED " + trade_line(t), flush=True)
        if not replay:
            N.notify("%s: %s" % (exit_title(t), t["name"]), "paper: sold @ %s, P&L %s" % (N.num(t["exit"]), N.money(t["pnl"])),
                     cfg)
    if verbose and not replay:
        for pos in still:
            q = marks.get(pos["pos_id"]) or {}
            if q.get("ltp") is not None:
                print("%s  %s ltp %s bid %s%s  (%s, %s)  open P&L %s" % (
                    now.strftime("%H:%M:%S"), pos["name"], N.num(q["ltp"]), q.get("bid"),
                    "  NIFTY %s" % N.num(q["spot"]) if q.get("spot") else "", stop_text(pos, q.get("state")),
                    "no target" if pos.get("trail") else "target %s" % N.num(pos["target"]),
                    N.money(((q.get("bid") or q["ltp"]) - pos["entry"]) * pos["qty"])), flush=True)
    return closed, still


def exit_title(t):
    """The exit alert in the sweep day's words (stages.py): BOOK PROFIT or CLOSE TRADE, and why."""
    if t["reason"] == "stop":
        return "CLOSE TRADE · SL hit"
    if t["reason"] == "breakeven":
        return "CLOSE TRADE · breakeven"
    why = {"trail": "trailing stop", "target": "target", "time": "15:15"}.get(t["reason"], t["reason"])
    return ("BOOK PROFIT · " if t["pnl"] > 0 else "CLOSE TRADE · ") + why


def stop_reason(pos, state):
    """What a NIFTY stop touch is called: stop, breakeven, or trail (the stop moved past the entry)."""
    if not state["armed"]:
        return "stop"
    return "breakeven" if state["stop_spot"] == pos["spot_entry"] else "trail"


def stop_text(pos, state=None):
    if pos.get("stop_on") != "spot":
        return "stop %s" % N.num(pos["stop"])
    state = state or {"stop_spot": pos["spot_stop"], "armed": False}
    return "stop NIFTY %s%s" % (N.num(state["stop_spot"]), {"stop": "", "breakeven": " (breakeven)",
                                                            "trail": " (trailing)"}[stop_reason(pos, state)])


def cmd_manage(a, cfg):
    replay = bool(a.now) or a.replay
    if not N.load_ledger(cfg, replay)["positions"]:
        print("no open paper positions")
        return
    dh = N.Dhan()
    while True:
        now = N.now_ist(a.now)
        _, still = manage_once(dh, cfg, now, replay)
        if not still:
            print("no open paper positions left")
            break
        ms = N.market_status(now)
        if replay or not a.watch or not ms["open"]:
            if replay:
                print("still open at %s: %s" % (now.strftime("%H:%M"), ", ".join(p["name"] for p in still)))
            elif not ms["open"]:
                print("NSE is closed (%s): open positions were checked against the day's bars up to now."
                      % ms["reason"])
            break
        time.sleep(max(5, a.every))


def cmd_positions(a, cfg):
    replay = bool(a.now) or a.replay
    led = N.load_ledger(cfg, replay)
    if not led["positions"]:
        print("no open paper positions; cash %s" % N.money(led["cash"]))
        return
    dh = N.Dhan()
    now = N.now_ist(a.now)
    marks = {}
    states = {}
    for p in led["positions"]:
        hit, last, states[p["pos_id"]] = _bar_walk(dh, p, now, cfg)
        if replay:
            marks[p["pos_id"]] = {"bid": last, "ltp": last}
        if hit:
            marks.setdefault(p["pos_id"], {})["note"] = "-> %s at %s: run paper.py manage" % (hit[0], hit[2].strftime("%H:%M"))
    if not replay:
        live = _live_marks(dh, led["positions"])
        for k, v in live.items():
            marks.setdefault(k, {}).update(v)
    total = 0.0
    for p in led["positions"]:
        m = marks.get(p["pos_id"]) or {}
        px = m.get("bid") or m.get("ltp") or p["entry"]
        pnl = (px - p["entry"]) * p["qty"]
        total += pnl
        print("%s  %s x%d  entry %s  now %s (bid)  P&L %s  %s, %s  %s" % (
            p["pos_id"], p["name"], p["qty"], N.num(p["entry"]), N.num(px), N.money(pnl),
            stop_text(p, states.get(p["pos_id"])), "no target" if p.get("trail") else "target %s" % N.num(p["target"]),
            m.get("note", "")))
    print("open P&L %s (before exit charges); cash %s" % (N.money(total), N.money(led["cash"])))


def cmd_close(a, cfg):
    if not a.yes or not a.yes.strip():
        raise BrokerError('closing needs the user\'s yes: paper.py close POS_ID --yes "<their words>"')
    replay = bool(a.now) or a.replay
    snap = N.load_ledger(cfg, replay)
    picks = snap["positions"] if a.all else [p for p in snap["positions"] if p["pos_id"] == a.pos_id]
    if not picks:
        raise BrokerError("no open paper position %s" % (a.pos_id or ""))
    dh = N.Dhan()
    now = N.now_ist(a.now)
    if replay:
        prices = {}
        for p in picks:
            _, last, _ = _bar_walk(dh, p, now, cfg)
            prices[p["pos_id"]] = last
    else:
        if not N.market_status(now)["open"]:
            raise BrokerError("NSE is closed: no bid to sell into (paper.py manage settles positions past flat-by)")
        marks = _live_marks(dh, picks)
        prices = {k: (v.get("bid") or v.get("ltp")) for k, v in marks.items()}
    with N.ledger_lock(replay):
        led = N.load_ledger(cfg, replay)
        held = {p["pos_id"]: p for p in led["positions"]}
        for p in picks:
            if p["pos_id"] not in held:
                print("%s was already closed" % p["pos_id"])
                continue
            if not prices.get(p["pos_id"]):
                print("no bid for %s; left open" % p["name"])
                continue
            t = close_position(led, held[p["pos_id"]], prices[p["pos_id"]], now, "manual", cfg)
            t["closed_by"] = a.yes.strip()
            print("PAPER CLOSED " + trade_line(t))
        N.save_ledger(led, replay)


def cmd_journal(a, cfg):
    led = N.load_ledger(cfg, a.replay)
    trades = led["trades"]
    if not a.all:
        day = a.day or N.now_ist().date().isoformat()
        trades = [t for t in trades if t["exit_time"][:10] == day]
    if not trades:
        print("no closed paper trades%s" % ("" if a.all else " on " + (a.day or "today")))
        return
    for t in trades:
        print(t["exit_time"][:10] + " " + trade_line(t))
    wins = [t for t in trades if t["pnl"] > 0]
    pnl = sum(t["pnl"] for t in trades)
    fees = sum(t["entry_charges"] + t["exit_charges"] for t in trades)
    print("%d trades, %d won (%.0f%%), net %s after %s charges" % (
        len(trades), len(wins), 100 * len(wins) / len(trades), N.money(pnl), N.money(fees)))


def cmd_account(a, cfg):
    replay = a.replay
    if a.reset:
        if not a.yes:
            raise BrokerError('reset wipes the paper account: add --yes "<the user\'s words>"')
        cap = a.capital or cfg["capital"]
        with N.ledger_lock(replay):
            old = N.read_json(N.ledger_name(replay))
            if old:
                N.write_json("archive/%s-%s.json" % (N.ledger_name(replay)[:-5], N.now_ist().strftime("%Y%m%d-%H%M%S")), old)
            led = {"capital": cap, "cash": cap, "positions": [], "trades": [], "created": N.stamp(N.now_ist()),
                   "mode": "replay" if replay else "paper"}
            N.save_ledger(led, replay)
        print("paper account reset to %s (old ledger archived)" % N.money(cap))
        return
    led = N.load_ledger(cfg, replay)
    held = sum(p["entry"] * p["qty"] for p in led["positions"])
    realized = sum(t["pnl"] for t in led["trades"])
    print("paper account (%s): started %s with %s" % (led.get("mode"), led.get("created", "")[:10], N.money(led["capital"])))
    print("  cash %s, positions at cost %s, realized P&L %s over %d trades" % (
        N.money(led["cash"]), N.money(held), N.money(realized), len(led["trades"])))
    print("  file %s" % N.path(N.ledger_name(replay)))


def main(argv=None):
    ap = argparse.ArgumentParser(description="PAPER broker for NIFTY options (never sends real orders)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ticket")
    b = sub.add_parser("buy")
    b.add_argument("--yes")
    b.add_argument("--now")
    p = sub.add_parser("positions")
    m = sub.add_parser("manage")
    m.add_argument("--watch", action="store_true")
    m.add_argument("--every", type=int, default=30)
    c = sub.add_parser("close")
    c.add_argument("pos_id", nargs="?")
    c.add_argument("--all", action="store_true")
    c.add_argument("--yes")
    j = sub.add_parser("journal")
    j.add_argument("--day")
    j.add_argument("--all", action="store_true")
    ac = sub.add_parser("account")
    ac.add_argument("--reset", action="store_true")
    ac.add_argument("--capital", type=float)
    ac.add_argument("--yes")
    for x in (p, m, c, j, ac):
        x.add_argument("--replay", action="store_true", help="use the replay ledger")
    for x in (p, m, c):
        x.add_argument("--now")
    a = ap.parse_args(argv)
    cfg = N.config()
    try:
        {"ticket": cmd_ticket, "buy": cmd_buy, "positions": cmd_positions, "manage": cmd_manage,
         "close": cmd_close, "journal": cmd_journal, "account": cmd_account}[a.cmd](a, cfg)
    except N.NiftyError as e:
        print("refused: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
