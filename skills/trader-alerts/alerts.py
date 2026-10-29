#!/usr/bin/env python3
"""Price and time alerts for NIFTY options. Standard library only, read-only data.

Rings once per alert (terminal bell plus a macOS notification) when NIFTY or an
option's premium crosses a level, or at a time of day. Prices are Dhan's last
traded prices, one batched request per check.

    python3 alerts.py market                       # NSE open or closed, next open, expiries
    python3 alerts.py quote                        # NIFTY spot
    python3 alerts.py quote 22700CE 22700PE        # premiums, nearest tradable expiry
    python3 alerts.py add --spot-above 22800
    python3 alerts.py add --spot-below 22550
    python3 alerts.py add --premium-below 120 --contract 22700CE [--expiry 2026-10-27]
    python3 alerts.py add --premium-above 240 --contract 22700CE
    python3 alerts.py add --at 15:10 --note "square off"
    python3 alerts.py add --from-position [POS_ID] # stop, target, spot stop and flat-by of a paper position
    python3 alerts.py list | remove ID | clear
    python3 alerts.py check                        # one pass
    python3 alerts.py watch [--every 60] [--until 15:30]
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


class AlertError(N.NiftyError):
    pass


def load():
    return N.read_json("alerts.json", {"alerts": []}) or {"alerts": []}


def save(st):
    N.write_json("alerts.json", st)


def resolve(dh, cfg, text, expiry=None):
    strike, side = N.parse_contract(text)
    exps = N.expiries(dh)
    exp = datetime.date.fromisoformat(expiry) if expiry else N.pick_expiry(exps, N.now_ist().date(), cfg["roll_on_expiry_day"])
    if exp not in exps:
        raise AlertError("%s is not an active NIFTY expiry (%s)" % (exp, ", ".join(str(e) for e in exps[:4])))
    sid = N.contract_id(dh, exp, strike, side)
    return {"name": N.contract_name(exp, strike, side), "security_id": int(sid), "expiry": exp.isoformat(),
            "strike": strike, "side": side}


def new_id(st, base):
    ids = {x["id"] for x in st["alerts"]}
    i = 1
    while "%s-%d" % (base, i) in ids:
        i += 1
    return "%s-%d" % (base, i)


def describe(al):
    t = al["type"]
    if t == "time":
        return "%s at %s IST%s" % (al["day"], al["at"], " - " + al["note"] if al.get("note") else "")
    what = "NIFTY" if t.startswith("spot") else al["contract"]["name"]
    op = "above" if t.endswith("above") else "below"
    return "%s %s %s%s" % (what, op, N.num(al["level"]), " - " + al["note"] if al.get("note") else "")


def evaluate(alerts, prices, now):
    """Alerts that ring now. prices: {'spot': x, security_id: ltp}. No I/O."""
    rings = []
    for al in alerts:
        if al.get("rung"):
            continue
        t = al["type"]
        if t == "time":
            if now.date().isoformat() == al["day"] and now.time() >= N.parse_hhmm(al["at"]):
                rings.append((al, None))
            continue
        px = prices.get("spot") if t.startswith("spot") else prices.get(int(al["contract"]["security_id"]))
        if px is None:
            continue
        if (t.endswith("above") and px >= al["level"]) or (t.endswith("below") and px <= al["level"]):
            rings.append((al, px))
    return rings


def run_check(dh, cfg, st, now, quiet=False):
    pending = [x for x in st["alerts"] if not x.get("rung")]
    if not pending:
        return []
    prices = {}
    if N.market_status(now)["open"] and any(x["type"] != "time" for x in pending):
        ids = [x["contract"]["security_id"] for x in pending if x["type"].startswith("premium")]
        prices = N.ltp(dh, ids, spot=any(x["type"].startswith("spot") for x in pending))
    rings = evaluate(pending, prices, now)
    for al, px in rings:
        al["rung"] = {"at": N.stamp(now), "price": px}
        msg = describe(al) + ("  (now %s)" % N.num(px) if px is not None else "")
        print("RING %s  %s" % (now.strftime("%H:%M:%S"), msg), flush=True)
        if not quiet:
            N.notify("NIFTY alert", msg, cfg)
    if rings:
        save(st)
    return rings


def cmd_market(a, cfg):
    return N.main(["market"] + (["--now", a.now] if a.now else []))


def cmd_quote(a, cfg):
    dh = N.Dhan()
    cons = [resolve(dh, cfg, c, a.expiry) for c in a.contracts if c.upper() not in ("NIFTY", "SPOT")]
    if cons:
        q = N.quotes(dh, [c["security_id"] for c in cons])
    spot = N.ltp(dh)["spot"]
    st = N.market_status(N.now_ist())
    print("NIFTY 50  %s%s" % (N.num(spot), "" if st["open"] else "  (market %s: last price)" % st["phase"]))
    for c in cons:
        x = q.get(c["security_id"]) or {}
        print("%-24s ltp %s  bid %s  ask %s  OI %s  last trade %s" % (
            c["name"], x.get("ltp"), x.get("bid"), x.get("ask"), "{:,}".format(x.get("oi") or 0), x.get("time")))


def cmd_add(a, cfg):
    st = load()
    now = N.now_ist()
    added = []
    if a.from_position is not None:
        led = N.load_ledger(cfg)
        pos = [p for p in led["positions"] if not a.from_position or p["pos_id"] == a.from_position]
        if not pos:
            raise AlertError("no open paper position%s" % (" " + a.from_position if a.from_position else ""))
        for p in pos:
            con = {"name": p["name"], "security_id": int(p["security_id"]), "expiry": p["contract"]["expiry"],
                   "strike": p["contract"]["strike"], "side": p["side"]}
            base = p["pos_id"]
            below, above = ("spot_below", "spot_above") if p["side"] == "CE" else ("spot_above", "spot_below")
            if p.get("stop_on") == "spot":
                added.append({"id": new_id(st, base + "-stop"), "type": below, "level": p["spot_stop"],
                              "note": "STOP (NIFTY) for " + p["name"]})
                if p.get("be_level"):
                    added.append({"id": new_id(st, base + "-be"), "type": above, "level": p["be_level"],
                                  "note": "halfway: stop moves to breakeven NIFTY %s for %s" % (N.num(p["spot_entry"]), p["name"])})
            else:
                added.append({"id": new_id(st, base + "-stop"), "type": "premium_below", "level": p["stop"],
                              "contract": con, "note": "STOP for " + p["name"]})
            added.append({"id": new_id(st, base + "-target"), "type": "premium_above", "level": p["target"],
                          "contract": con, "note": "TARGET for " + p["name"]})
            if p.get("spot_stop") is not None and p.get("stop_on") != "spot":
                added.append({"id": new_id(st, base + "-spot"), "type": below,
                              "level": p["spot_stop"], "note": "spot stop for " + p["name"]})
            added.append({"id": new_id(st, base + "-flat"), "type": "time", "at": p["flat_by"],
                          "day": now.date().isoformat(), "note": "flat by: close " + p["name"]})
    else:
        kinds = [k for k in ("spot_above", "spot_below", "premium_above", "premium_below", "at")
                 if getattr(a, k) is not None]
        if len(kinds) != 1:
            raise AlertError("give exactly one of --spot-above, --spot-below, --premium-above, --premium-below, --at")
        k = kinds[0]
        if k == "at":
            t = N.parse_hhmm(a.at, "--at")
            day = now.date()
            if now.time() >= t or not N.trading_day(day)[0]:
                day = N.next_trading_day(day)
            added.append({"id": new_id(st, "time"), "type": "time", "at": t.strftime("%H:%M"), "day": day.isoformat(),
                          "note": a.note})
        elif k.startswith("spot"):
            added.append({"id": new_id(st, k.replace("_", "-")), "type": k, "level": getattr(a, k), "note": a.note})
        else:
            if not a.contract:
                raise AlertError("--%s needs --contract like 22700CE" % k.replace("_", "-"))
            con = resolve(N.Dhan(), cfg, a.contract, a.expiry)
            added.append({"id": new_id(st, "%g%s" % (con["strike"], con["side"])), "type": k,
                          "level": getattr(a, k), "contract": con, "note": a.note})
    for x in added:
        x["created"] = N.stamp(now)
        st["alerts"].append(x)
        print("added %-28s %s" % (x["id"], describe(x)))
    save(st)


def cmd_list(a, cfg):
    st = load()
    if not st["alerts"]:
        print("no alerts")
    for x in st["alerts"]:
        state = "rang %s" % x["rung"]["at"][11:16] if x.get("rung") else "waiting"
        print("%-28s %-8s %s" % (x["id"], state, describe(x)))


def cmd_remove(a, cfg):
    st = load()
    n = len(st["alerts"])
    st["alerts"] = [x for x in st["alerts"] if x["id"] != a.id]
    if len(st["alerts"]) == n:
        raise AlertError("no alert %s" % a.id)
    save(st)
    print("removed %s" % a.id)


def cmd_clear(a, cfg):
    st = load()
    keep = [x for x in st["alerts"] if not x.get("rung")] if a.rung_only else []
    st["alerts"] = keep
    save(st)
    print("cleared%s; %d left" % (" rung alerts" if a.rung_only else "", len(keep)))


def cmd_check(a, cfg):
    st = load()
    rings = run_check(N.Dhan(), cfg, st, N.now_ist(), a.quiet)
    if not rings:
        waiting = sum(1 for x in st["alerts"] if not x.get("rung"))
        print("nothing rang; %d waiting%s" % (waiting, "" if N.market_status(N.now_ist())["open"] else " (market closed: price alerts wait)"))


def cmd_watch(a, cfg):
    until = N.parse_hhmm(a.until, "--until")
    dh = N.Dhan()
    print("watching %d alerts every %ds until %s IST" % (
        sum(1 for x in load()["alerts"] if not x.get("rung")), a.every, a.until), flush=True)
    while True:
        st = load()
        now = N.now_ist()
        run_check(dh, cfg, st, now, a.quiet)
        if not any(not x.get("rung") for x in st["alerts"]):
            print("all alerts have rung")
            return
        if now.time() >= until:
            print("stopped at %s IST" % a.until)
            return
        time.sleep(max(15, a.every))


def main(argv=None):
    ap = argparse.ArgumentParser(description="NIFTY spot and option premium alerts")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("market")
    m.add_argument("--now")
    q = sub.add_parser("quote")
    q.add_argument("contracts", nargs="*")
    q.add_argument("--expiry")
    ad = sub.add_parser("add")
    ad.add_argument("--spot-above", type=float)
    ad.add_argument("--spot-below", type=float)
    ad.add_argument("--premium-above", type=float)
    ad.add_argument("--premium-below", type=float)
    ad.add_argument("--contract")
    ad.add_argument("--expiry")
    ad.add_argument("--at")
    ad.add_argument("--note")
    ad.add_argument("--from-position", nargs="?", const="")
    sub.add_parser("list")
    r = sub.add_parser("remove")
    r.add_argument("id")
    c = sub.add_parser("clear")
    c.add_argument("--rung-only", action="store_true")
    ck = sub.add_parser("check")
    ck.add_argument("--quiet", action="store_true")
    w = sub.add_parser("watch")
    w.add_argument("--every", type=int, default=60)
    w.add_argument("--until", default="15:30")
    w.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    cfg = N.config()
    try:
        out = {"market": cmd_market, "quote": cmd_quote, "add": cmd_add, "list": cmd_list, "remove": cmd_remove,
               "clear": cmd_clear, "check": cmd_check, "watch": cmd_watch}[a.cmd](a, cfg)
        return out or 0
    except N.NiftyError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
