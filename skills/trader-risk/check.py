#!/usr/bin/env python3
"""Risk Manager for NIFTY options buying. Standard library only.

Checks the paper order in order.json (from trader-budget) against your rules
(config.json) and the paper account (ledger.json), prints PASS or BLOCK with
every reason, and records the verdict in risk.json. The paper broker only fills
an order whose exact contents passed here, recently.

What blocks an order:
  scope        not a paper order; not a NIFTY index option (NSE_FNO OPTIDX) on
               the NIFTY 50; not a BUY of a CE or PE (no option writing, ever)
  format       qty is not whole lots, no stop, stop/target on the wrong side; a sweep entry or add
               over sweep_pyramid_lots (1) while sweep_pyramid is on
  max loss     loss at the stop with charges, from the higher of the plan's
               entry and a fresh ask, over max_loss_per_trade
  reward:risk  under min_rr at that price
  daily        today's realized losses + open risk + this trade over daily_loss_limit;
               max_trades_per_day entries already made
  time         NSE closed, before no_entries_before, after no_entries_after,
               or past flat_by (IST)
  premium      under min_premium; bid-ask spread over max_spread_pct
  money        premium over max_premium_outlay, or over the paper cash
  expiry       the contract has expired
  duplicate    already holding this contract, or this order already filled
  add          an add (pyramid) order: its position is not open, is another contract, already has
               sweep_pyramid_max adds, or sweep_pyramid is off; max loss is then the whole position's loss
               at the stop now; an add is not a new entry for max_trades_per_day
  win-gate     playbook orders (Setups A / B): a playbook trade still open, trade 1
               lost today, or pdh_max_trades (2) already taken; the playbook window
               (pdh_first_entry to pdh_last_entry 13:00, 12:00 on expiry day)
Warnings (no block): an old signal, the price drifting from the plan, buying on expiry day.

    python3 check.py                       # order.json, writes risk.json
    python3 check.py --no-fresh            # skip the live quote
    python3 check.py --now "2026-10-22 10:26"   # replay clock (replay orders use the signal time)
"""

import argparse
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "lib")]
import niftyopt as N  # noqa: E402


def check(order, cfg, led, now, fresh=None, *, replay_session=None):
    """(verdict, blocks, warnings, numbers). fresh: {'bid','ask','ltp'} or None. No I/O."""
    blocks, warns = [], []
    c = order.get("contract") or {}
    lot = int(order.get("lot_size") or 0)

    if order.get("paper") is not True or order.get("mode") not in ("live", "replay"):
        blocks.append("scope: not a paper order (these skills only paper trade)")
    if order.get("underlying") != N.UNDERLYING or order.get("segment") != N.FNO_SEG or order.get("instrument") != "OPTIDX":
        blocks.append("scope: only NIFTY 50 index options (NSE_FNO OPTIDX) are allowed")
    if order.get("action") != "BUY":
        blocks.append("scope: only BUY orders open trades; selling is only the paper broker's close")
    if order.get("side") not in ("CE", "PE") or c.get("side") != order.get("side"):
        blocks.append("scope: side must be CE or PE")
    if not c.get("security_id") or not c.get("expiry"):
        blocks.append("format: contract has no security id or expiry")

    lots = order.get("lots") or 0
    if lot <= 0 or lots < 1 or order.get("qty") != lots * lot:
        blocks.append("format: qty %s is not %s whole lots of %s" % (order.get("qty"), lots, lot))
    if lots > cfg["max_lots"]:
        blocks.append("format: %d lots is over max_lots %d" % (lots, cfg["max_lots"]))
    if order.get("setup") == "sweep" and cfg.get("sweep_pyramid", "level") == "level" \
            and lots > int(cfg.get("sweep_pyramid_lots", 1)):
        blocks.append("format: %d lots, but with adds on a sweep %s is %d lot%s (sweep_pyramid_lots)" % (
            lots, "add" if order.get("add_to") else "entry", int(cfg.get("sweep_pyramid_lots", 1)),
            "" if int(cfg.get("sweep_pyramid_lots", 1)) == 1 else "s"))

    e0 = float(order.get("limit_price") or 0)
    s = order.get("stop")
    t = order.get("target")
    e = e0
    if fresh and fresh.get("ask"):
        e = max(e0, fresh["ask"])
        drift = (fresh["ask"] - e0) / e0 * 100 if e0 else 0
        if abs(drift) >= 5:
            warns.append("price: the ask %s is %+.1f%% from the plan's %s" % (N.num(fresh["ask"]), drift, N.num(e0)))
    nums = {"entry_checked": e, "qty": order.get("qty")}
    if s is None:
        blocks.append("format: no stop")
    elif not (0 < s < e):
        blocks.append("format: stop %s is not between 0 and the entry %s" % (s, N.num(e)))
    if t is None or t <= e:
        blocks.append("format: target %s is not above the entry %s" % (t, N.num(e)))

    qty = order.get("qty") or 0
    if s is not None and 0 < s < e and qty:
        loss = (e - s) * qty + N.charges(e * qty, s * qty, cfg)
        nums["max_loss"] = round(loss, 2)
        if loss > cfg["max_loss_per_trade"]:
            blocks.append("max loss: %s at the stop (charges in) is over max_loss_per_trade %s"
                          % (N.money(loss), N.money(cfg["max_loss_per_trade"])))
        if t and t > e:
            rr = (t - e) / (e - s)
            if order.get("stop_on") == "spot" and order.get("spot_target") is not None:
                # the stop and target live on NIFTY: their ratio does not drift with the ask
                rr = abs(order["spot_target"] - order["spot_entry"]) / abs(order["spot_entry"] - order["spot_stop"])
            nums["rr"] = round(rr, 2)
            if rr < cfg["min_rr"]:
                blocks.append("reward:risk %.2f is under min_rr %.2f" % (rr, cfg["min_rr"]))
        st = N.day_stats(led, now.date())
        loss_today = -min(0.0, st["realized"])
        total = loss_today + st["open_risk"] + loss
        nums.update({"loss_today": loss_today, "open_risk": st["open_risk"], "entries_today": st["entries"]})
        if total > cfg["daily_loss_limit"]:
            blocks.append("daily: realized loss %s + open risk %s + this %s is over daily_loss_limit %s"
                          % (N.money(loss_today), N.money(st["open_risk"]), N.money(loss), N.money(cfg["daily_loss_limit"])))
        if st["entries"] >= cfg["max_trades_per_day"] and not order.get("add_to"):   # an add is not a new entry
            blocks.append("daily: %d entries today already (max_trades_per_day %d)" % (st["entries"], cfg["max_trades_per_day"]))
        held = next((p for p in led["positions"] if order.get("add_to") and p.get("pos_id") == order["add_to"]), None)
        if held and held["security_id"] == c.get("security_id"):
            # one trade, one stop: what the whole position loses if NIFTY touches the stop now
            at_stop = (held["entry"] - s) * held["qty"]
            combined = loss + at_stop
            nums.update({"held_at_stop": round(at_stop, 2), "combined_loss": round(combined, 2)})
            if combined > cfg["max_loss_per_trade"]:
                blocks.append("max loss: with this add the position (%d lots) loses %s at the stop (%s on the lots held, "
                              "%s on this one), over max_loss_per_trade %s" % (
                                  held["lots"] + lots, N.money(combined), N.money(at_stop), N.money(loss),
                                  N.money(cfg["max_loss_per_trade"])))

    playbook = order.get("setup") in N.PLAYBOOK
    if playbook:
        expiry_day = N.is_expiry_day(now.date())
        first = cfg["pdh_first_entry"]
        last = cfg["pdh_last_entry_expiry"] if expiry_day else cfg["pdh_last_entry"]
        gate = N.win_gate(led, now.date(), cfg)
        if gate:
            blocks.append("win-gate: " + gate)
    else:
        first, last = cfg["no_entries_before"], cfg["no_entries_after"]
    flat = order.get("flat_by") or cfg["flat_by"]
    if replay_session is not None and order.get("mode") == "replay":
        opens, closes = replay_session
        ms = {"open": opens <= now < closes, "reason": "outside the archived session"}
    else:
        ms = N.market_status(now)
    if not ms["open"]:
        blocks.append("time: NSE is not open at %s IST (%s)" % (now.strftime("%a %H:%M"), ms["reason"]))
    else:
        tt = now.time()
        if tt < N.parse_hhmm(first):
            blocks.append("time: no entries before %s IST" % first)
        if tt > N.parse_hhmm(last):
            blocks.append("time: no %sentries after %s IST%s" % (
                "playbook " if playbook else "", last, " (expiry day)" if playbook and expiry_day else ""))
        if tt >= N.parse_hhmm(flat):
            blocks.append("time: past flat_by %s IST" % flat)

    if e < cfg["min_premium"]:
        blocks.append("premium: %s is under min_premium %s" % (N.num(e), cfg["min_premium"]))
    bid = (fresh or {}).get("bid") or order.get("bid")
    ask = (fresh or {}).get("ask") or order.get("ask")
    if bid and ask:
        spread = (ask - bid) / ((ask + bid) / 2) * 100
        nums["spread_pct"] = round(spread, 2)
        if spread > cfg["max_spread_pct"]:
            blocks.append("premium: bid %s / ask %s is a %.1f%% spread, over max_spread_pct %s"
                          % (bid, ask, spread, cfg["max_spread_pct"]))
    elif order.get("mode") == "live":
        warns.append("premium: no bid/ask to check the spread")

    if qty:
        outlay = e * qty
        cost = outlay + N.charges(outlay, 0, cfg)
        if outlay > cfg["max_premium_outlay"]:
            blocks.append("money: premium %s is over max_premium_outlay %s" % (N.money(outlay), N.money(cfg["max_premium_outlay"])))
        if cost > led["cash"]:
            blocks.append("money: %s with charges is over the paper cash %s" % (N.money(cost), N.money(led["cash"])))

    if c.get("expiry"):
        exp = datetime.date.fromisoformat(c["expiry"])
        if exp < now.date():
            blocks.append("expiry: %s expired on %s" % (c.get("name"), exp))
        elif exp == now.date():
            warns.append("expiry: this contract expires today; premium decays fast into 3:30 PM")

    if order.get("add_to"):                                    # an add (pyramid) to the open sweep position
        held = next((p for p in led["positions"] if p.get("pos_id") == order["add_to"]), None)
        mx = int(cfg.get("sweep_pyramid_max", 2))
        if not held:
            blocks.append("add: position %s is not open" % order["add_to"])
        elif held["security_id"] != c.get("security_id"):
            blocks.append("add: %s is not the contract of %s (%s)" % (c.get("name"), held["pos_id"], held["name"]))
        elif len(held.get("adds") or []) >= mx:
            blocks.append("add: %s already has %d adds (sweep_pyramid_max %d)" % (held["pos_id"], len(held["adds"]), mx))
        elif cfg.get("sweep_pyramid", "level") == "off":
            blocks.append("add: adding to trades is off (sweep_pyramid off)")
    elif any(p["security_id"] == c.get("security_id") for p in led["positions"]):
        blocks.append("duplicate: already holding %s" % c.get("name"))
    filled = [x.get("order_id") for x in led["positions"] + led["trades"]]
    filled += [y.get("order_id") for x in led["positions"] + led["trades"] for y in x.get("adds") or []]
    if order.get("id") in filled:
        blocks.append("duplicate: order %s already filled" % order.get("id"))

    sig = order.get("signal_time")
    if sig:
        age = (now - N.now_ist(sig)).total_seconds() / 60
        if sig[:10] != now.date().isoformat():
            blocks.append("time: the signal is from %s, not today" % sig[:10])
        elif age > 15:
            warns.append("time: the signal is %d minutes old" % age)
    return ("PASS" if not blocks else "BLOCK"), blocks, warns, nums


def main(argv=None):
    ap = argparse.ArgumentParser(description="PASS or BLOCK the paper order in order.json")
    ap.add_argument("--now")
    ap.add_argument("--no-fresh", action="store_true")
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        order = N.read_json("order.json")
        if not order:
            raise N.NiftyError("no order.json: run /trader-budget first")
        cfg = N.config()
        replay = order.get("mode") == "replay"
        now = N.now_ist(a.now or (order.get("signal_time") if replay else None))
        led = N.load_ledger(cfg, replay)
        fresh = None
        if not replay and not a.no_fresh and N.market_status(now)["open"]:
            q = N.quotes(N.Dhan(), [order["contract"]["security_id"]]).get(int(order["contract"]["security_id"]))
            if q:
                fresh = {"bid": q["bid"], "ask": q["ask"], "ltp": q["ltp"]}
        verdict, blocks, warns, nums = check(order, cfg, led, now, fresh)
    except N.NiftyError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    rec = {"order_id": order.get("id"), "fp": N.fingerprint(order), "verdict": verdict, "blocks": blocks,
           "warnings": warns, "numbers": nums, "fresh": fresh, "at": N.stamp(now), "checked_at": N.stamp(N.now_ist())}
    if not a.no_write:
        risk = N.read_json("risk.json", {"verdicts": []}) or {"verdicts": []}
        risk["verdicts"] = (risk.get("verdicts") or [])[-199:] + [rec]
        N.write_json("risk.json", risk)
    if a.json:
        print(json.dumps(rec, indent=2, default=str))
        return 0 if verdict == "PASS" else 2
    c = order["contract"]
    print("%s  paper BUY %d x %s @ %s  (checked %s IST)" % (
        verdict, order["qty"], c["name"], N.num(nums["entry_checked"]), now.strftime("%H:%M")))
    for b in blocks:
        print("  BLOCK  " + b)
    for w in warns:
        print("  warn   " + w)
    if verdict == "PASS":
        extra = ", spread %.1f%%" % nums["spread_pct"] if "spread_pct" in nums else ""
        print("  max loss %s, reward:risk %.2f%s" % (N.money(nums.get("max_loss", 0)), nums.get("rr", 0), extra))
        print("Next: /trader-broker shows the paper ticket and waits for your yes.")
    return 0 if verdict == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
