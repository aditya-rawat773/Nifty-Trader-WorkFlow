#!/usr/bin/env python3
"""Draw /trader-liquidity's read on the TradingView "Claude " layout. Standard library only.

    spec(o, trades)  -> the shapes for a read: pools, today's sweeps and held breaks, paper trades, the
                        live cues: WATCH (a pool pierced: the close that would confirm, and by when) and
                        SETUP (a confirmed sweep with its conditional entry level, stop and target), and
                        every earlier setup of the day, kept with its result (open, target, stopped, flat);
                        with the 15m trend filter on, a label with the trend and nothing against it
    sync(o, trades)  -> draw them, replacing only the shapes this tool drew before
    remove()         -> remove the shapes this tool drew
    snapshot(day, path) -> a picture of one session, rendered by TradingView; the view is put back

The work happens in tvbridge.mjs (one node process, one CDP session), which checks before every
shape that the chart is still the Claude layout on NSE:NIFTY, and never removes a shape it did not
draw. The ids it owns live in ~/dayT/trader/tv-liquidity-drawings.json. Drawing only: no indicator,
symbol or timeframe is ever changed.
"""

import datetime
import fcntl
import hashlib
import json
import os
import shutil
import subprocess

import niftyopt as N

HERE = os.path.dirname(os.path.abspath(__file__))
CLAUDE_LAYOUT = "/chart/eM287QmV/"
LAYOUT = os.environ.get("TV_LAYOUT_PATH", CLAUDE_LAYOUT)      # the "Claude " layout (id 209698565)
SYMBOL = "NSE:NIFTY"
STATE = "tv-liquidity-drawings.json"
TICK = 0.05
RED, GREEN, GREY, BLUE = "#f23645", "#089981", "#9598a1", "#2962ff"
AMBER = "#ff9800"
FILL = {"BSL": "rgba(242,54,69,%s)", "SSL": "rgba(8,153,129,%s)"}
STYLE = {"strong": (2, 0, "0.25"), "medium": (1, 0, "0.15"), "weak": (1, 2, "0.08")}   # width, line style, fill


class TVError(N.NiftyError):
    pass


def ts(day, hhmm):
    t = datetime.datetime.combine(datetime.date.fromisoformat(day), N.parse_hhmm(hhmm))
    return int(t.replace(tzinfo=N.IST).timestamp())


def stamp_ts(text):
    return int(N.now_ist(text).replace(tzinfo=N.IST).timestamp())


def _rng(lo, hi):
    return "{:,.0f}".format(lo) if hi - lo < 1 else "{:,.0f}-{:,.0f}".format(lo, hi)


def pick(zones):
    """Up to 4 pools per side within 1 ATR: medium and strong, plus weak ones within 0.35 ATR."""
    return [z for z in zones if abs(z["dist_atr"]) <= 1.0 and (z["tier"] != "weak" or abs(z["dist_atr"]) <= 0.35)][:4]


def watch_box(start, end, trigger, invalidation, text, short):
    return {"shape": "rectangle", "point": {"time": start, "price": max(trigger, invalidation)},
            "point2": {"time": end, "price": min(trigger, invalidation)}, "text": text,
            "overrides": {"color": AMBER, "linewidth": 1, "linestyle": 2, "fillBackground": True,
                          "backgroundColor": "rgba(255,152,0,0.08)", "textColor": AMBER, "fontSize": 10,
                          "bold": False, "horzLabelsAlign": "left", "vertLabelsAlign": "top" if short else "bottom"}}


# ------------------------------------------------------------------ the Quant research chart
# One summary line; the pools as thin levels labelled at the right edge; open watches as faint amber boxes. Each
# LS-SWEEP signal is a grey box on the swept pool saying what came of it ("BSL swept 10:25 (PDH) -> short stopped",
# "... -> long SKIP (stop 49 pts away)"); an LP signal is an arrow on its candle. A pool taken without a signal is a
# grey "SSL taken 10:00" box. Each paper trade is TradingView's long / short position box from entry to exit with
# one result label. No trigger or stop-reference lines.

PURPLE = "#a78bfa"
SHORT = {"LS-SWEEP": "LS", "LP-BREAKOUT": "BO", "LP-PULLBACK": "PB", "LP-SWEPT-PULLBACK": "SP", "LP-REVERSAL": "RV"}
POOL_NAMES = {"PDH": "PDH", "PDL": "PDL"}


def level_line(start, end, price, text, color, width, style, above):
    return {"shape": "trend_line", "point": {"time": start, "price": price}, "point2": {"time": end, "price": price},
            "text": text, "overrides": {"linecolor": color, "textcolor": color, "linewidth": width, "linestyle": style,
                                        "showLabel": bool(text), "fontsize": 10, "horzLabelsAlign": "right",
                                        "vertLabelsAlign": "bottom" if above else "top"}}


def pool_name(p):
    """'PDH', 'PDL', 'swing high 09:50' (the swing candle)."""
    if p["type"] in ("PDH", "PDL"):
        return p["type"]
    return "swing %s %s" % ("high" if p["side"] == "resistance" else "low", N.now_ist(p["created_at"]).strftime("%H:%M"))


def zone_box(t0, t1, price, text, color, above, fill="rgba(149,152,161,0.25)"):
    """A thin grey box on a pool (price -+ 1.5), labelled above (BSL) or below (SSL) it, as the sweep chart drew."""
    return {"shape": "rectangle", "point": {"time": t0, "price": round(price + 1.5, 2)},
            "point2": {"time": max(t1, t0 + 300), "price": round(price - 1.5, 2)}, "text": text,
            "overrides": {"color": color, "linewidth": 1, "fillBackground": True, "backgroundColor": fill,
                          "textColor": color, "fontSize": 10, "horzLabelsAlign": "left",
                          "vertLabelsAlign": "bottom" if above else "top"}}


def pool_lines(o, pools, recent_used=4, swept=()):
    """Resting pools near the day's range run to 15:25 with the label at the right edge. A used PDH/PDL and the latest
    few used swings become grey "SSL taken 10:00" boxes up to the candle that took them, unless a signal's swept box
    (prices in `swept`) already marks that pool."""
    day_open, day_end = ts(o["session"], "09:15"), ts(o["session"], "15:25")
    lo, hi = o.get("day_hl") or (o["close"], o["close"])
    pad = max(30.0, 0.5 * (hi - lo))
    major = lambda p: p["type"] in ("PDH", "PDL")
    used = [p for p in pools if p["status"] == "consumed"]
    resting = [p for p in pools if p["status"] != "consumed" and (major(p) or lo - pad <= p["price"] <= hi + pad)]
    shown = resting + [p for p in used if major(p)] + [p for p in used if not major(p)][-recent_used:]
    shapes = []
    for p in [p for p in shown if p["status"] == "consumed"]:
        if any(abs(p["price"] - x) < 0.01 for x in swept):
            continue
        end = stamp_ts(p["consumed_at"])
        took = N.now_ist(p["consumed_at"]) - datetime.timedelta(minutes=5)
        high = p["side"] == "resistance"
        shapes.append(zone_box(max(end - 1800, day_open), end, p["price"], "%s taken %s (%s)" % (
            "BSL" if high else "SSL", took.strftime("%H:%M"), pool_name(p)), GREY, high))
    near = max(8.0, 0.025 * (hi - lo))           # labels closer than this would overlap: one label for the group
    labelled = []
    for p in sorted((p for p in shown if p["status"] != "consumed"), key=lambda p: p["price"]):
        high = p["side"] == "resistance"
        name = POOL_NAMES.get(p["type"]) or ("Swing H" if high else "Swing L")
        line = level_line(max(stamp_ts(p["created_at"]), day_open), day_end, p["price"], "%s %s" % (name, N.num(p["price"])),
                          RED if high else GREEN, 2 if major(p) else 1, 0 if major(p) else 2, high)
        prev = labelled[-1] if labelled else None
        if prev and prev[0]["side"] == p["side"] and p["price"] - prev[0]["price"] < near and not major(p) and not major(prev[0]):
            prev[1]["text"] += " · %s" % N.num(p["price"])
            line["text"], line["overrides"]["showLabel"] = "", False
        else:
            labelled.append((p, line))
        shapes.append(line)
    return shapes


RESULT = {"target": "target", "stop": "stopped", "time": "flat 15:15", "open": "open", "awaiting_entry": "entry at the next open"}
SKIP = {"position_open": "a trade was open", "daily_loss_limit": "day loss limit reached",
        "entry_beyond_stop": "entry beyond the stop", "after_flat_time": "after 15:15"}


def signal_rows(review):
    """Every signal the chart marks, with what came of it: the paper plan's trades and skips (one row per same-close
    group), or, without a plan, the bare confirmations."""
    paper = review.get("paper")
    if paper is not None:
        return [dict(t, traded=True) for t in paper.get("trades", ())] + \
               [dict(k, traded=False, max_trades=paper["rules"]["max_trades"]) for k in paper.get("skipped", ())]
    rows = [{"confirmed_at": c["confirmed_at"], "side": c["side"], "families": ["LS-SWEEP"],
             "signal_ids": ["LS/%s" % c["trade_number"]]} for c in review.get("confirmations", ())]
    rows += [{"confirmed_at": c["confirmed_at"], "side": c["side"], "families": [c["family"]],
              "signal_ids": [c["pattern_id"]] if c.get("pattern_id") else []}
             for c in (review.get("patterns") or {}).get("confirmations", ())]
    return rows


def outcome(row):
    """'stopped', 'target', 'open', 'entry at the next open', 'SKIP (stop 49 pts away)'; '' without a paper plan."""
    if "reason" in row:
        why = row["reason"]
        text = ("stop %.0f pts away" % row["risk"] if why == "stop_over_cap" else
                "%d trades today" % row["max_trades"] if why == "max_trades" else SKIP.get(why, why.replace("_", " ")))
        if row.get("planned_at_confirmation"):
            text += "; announced at the confirmation"
        return "SKIP (%s)" % text
    return RESULT.get(row["status"], row["status"]) if "status" in row else ""


def swept_boxes(review, rows):
    """One grey box per swept pool, from 30 minutes before the sweep candle to the confirmation, saying what each
    LS-SWEEP signal on it came to. Signals on the same pool within an hour share one box. Returns (shapes, rows that
    were not sweeps, the swept pool prices)."""
    ls = {"LS/%s" % c["trade_number"]: c for c in review.get("confirmations", ())}
    pools = review.get("pools") or ()
    boxes, others = [], []
    for row in sorted(rows, key=lambda r: r["confirmed_at"]):
        c = next((ls[i] for i in row.get("signal_ids", ()) if i in ls), None)
        if c is None:
            others.append(row)
            continue
        long_ = c["side"] == "CE"
        price = c.get("pool", c["trigger"])
        swept = N.now_ist(c["sweep_known_at"]) - datetime.timedelta(minutes=5)
        res = outcome(row)
        more = [SHORT.get(f, f) for f in row.get("families", ()) if f != "LS-SWEEP"]
        what = "%s%s%s" % ("long" if long_ else "short", " " + res if res else "", " (+%s)" % "+".join(more) if more else "")
        last = boxes[-1] if boxes else None
        if last and last["side"] == c["side"] and abs(last["price"] - price) < 2 and \
                stamp_ts(c["sweep_known_at"]) - last["t1"] <= 3600:
            last["text"] += "; %s -> %s" % (swept.strftime("%H:%M"), what)
            last["t1"] = stamp_ts(c["confirmed_at"])
            continue
        p = next((p for p in pools if abs(p["price"] - price) < 0.01 and (p["side"] == "support") == long_), None)
        name = pool_name(p) if p else "pool %s" % N.num(price)
        boxes.append({"side": c["side"], "price": price, "t0": stamp_ts(c["sweep_known_at"]) - 300 - 1800,
                      "t1": stamp_ts(c["confirmed_at"]),
                      "text": "%s swept %s (%s) -> %s" % ("SSL" if long_ else "BSL", swept.strftime("%H:%M"), name, what)})
    shapes = [zone_box(b["t0"], b["t1"], b["price"], b["text"], GREEN if b["side"] == "CE" else RED, b["side"] == "PE")
              for b in boxes]
    return shapes, others, [b["price"] for b in boxes]


def signal_marks(o, rows):
    """An arrow on each LP signal's candle: green up / red down if it became a paper trade, grey if it was skipped.
    A skip names its reason the first time that reason comes up in the day; later ones are bare grey arrows."""
    lo, hi = o.get("day_hl") or (o["close"], o["close"])
    gap = max(2.0, 0.015 * (hi - lo))
    candles = o.get("candles") or {}
    marks, seen, said = [], set(), set()
    for row in sorted(rows, key=lambda r: (r["confirmed_at"], not r.get("traded", True))):
        if (row["confirmed_at"], row["side"]) in seen:
            continue
        seen.add((row["confirmed_at"], row["side"]))
        candle = (N.now_ist(row["confirmed_at"]) - datetime.timedelta(minutes=5)).isoformat()
        price = row.get("reference", o["close"])
        low, high = candles.get(candle) or (price, price)
        up = row["side"] == "CE"
        traded = row.get("traded", True)
        color = (GREEN if up else RED) if traded else GREY
        why = "" if traded else outcome(row)
        text = "+".join(SHORT.get(f, f) for f in row["families"]) + (" " + why if why and why not in said else "")
        said.add(why)
        marks.append({"shape": "arrow_up" if up else "arrow_down",
                      "point": {"time": stamp_ts(candle), "price": round(low - gap if up else high + gap, 2)},
                      "text": text, "overrides": {"arrowColor": color, "color": color, "fontsize": 10, "bold": True}})
    return marks


def position_shapes(t, upto, lot=None):
    """A paper trade as TradingView's long / short position box (entry, stop, target) from its entry to its exit, or
    to the latest candle while it runs, and one result label on the target side."""
    start = stamp_ts(t["entry_at"])
    end = stamp_ts(t["exit_at"]) if t.get("exit_at") else max(upto, start + 300)
    short = t["side"] == "PE"
    box = {"shape": "short_position" if short else "long_position",
           "point": {"time": start, "price": t["entry"]}, "point2": {"time": max(end, start + 600), "price": t["entry"]},
           "overrides": {"profitLevel": round(abs(t["target"] - t["entry"]) / TICK),
                         "stopLevel": round(abs(t["entry"] - t["stop"]) / TICK), "showPriceLabels": False}}
    r = t.get("R")
    res = RESULT.get(t["status"], t["status"])
    if r is not None and t["status"] != "awaiting_entry":
        res += " %+.2fR" % r
        if lot:                                                # spot points at 0.5 delta, before costs
            rs = r * t["risk"] * 0.5 * lot
            res += " (≈ %s₹{:,.0f} a lot)".format(abs(rs)) % ("-" if rs < 0 else "")
    text = "%s P%s (%s) · %s · %s" % ("SHORT" if short else "LONG", t["number"], t["side"],
                                       "+".join(SHORT.get(f, f) for f in t["families"]), res)
    col = GREY if t["status"] in ("open", "awaiting_entry") or not r else GREEN if r > 0 else RED
    label = {"shape": "text", "point": {"time": start, "price": t["target"]}, "text": text,
             "overrides": {"color": col, "fontsize": 11, "bold": True, "fillBackground": True,
                           "backgroundColor": "rgba(19,23,34,0.85)", "drawBorder": True, "borderColor": col}}
    return [box, label]


def headline_price(o):
    """Where the summary line sits at 09:15: in the middle of the empty space above (or below) the first hour's
    candles, inside the day's range so it is always on the picture."""
    lo, hi = o.get("day_hl") or (o["close"], o["close"])
    candles = o.get("candles") or {}
    hour_end = "%sT10:15:00" % o["session"]
    early = [v for k, v in candles.items() if k < hour_end]
    if not early:
        return round(hi, 2)
    top, bottom = hi - max(h for _, h in early), min(l for l, _ in early) - lo
    if top >= bottom:
        return round(hi - top / 2, 2)
    return round(lo + bottom / 2, 2)


def headline(review):
    """One line: what the strategy saw and did today."""
    patterns = review.get("patterns") or {}
    paper = review.get("paper")
    parts = ["Quant", "LS %d" % len(review.get("confirmations", ()))]
    taken = ["%s taken %s" % (p["type"], (N.now_ist(p["consumed_at"]) - datetime.timedelta(minutes=5)).strftime("%H:%M"))
             for p in review.get("pools") or () if p["type"] in ("PDH", "PDL") and p["status"] == "consumed"]
    if patterns:
        parts.append("LP %d" % sum(patterns.get("counts", {}).values()))
    if paper is not None:
        trades = paper.get("trades", ())
        results = ", ".join("P%s %s" % (t["number"], "%+.2fR" % t["R"] if t.get("R") is not None and t["status"] != "open"
                                        else "open" if t["status"] == "open" else "waiting")
                            for t in trades)
        parts.append("paper %s = %+.2fR" % (results, paper.get("day_r", 0.0)) if trades else "no paper trade")
    return " · ".join(parts + taken)


def research_shapes(o):
    """The Quant research chart: summary, pools, open watches, swept boxes, LP arrows and paper position boxes."""
    review = o.get("research")
    if not review or LAYOUT != CLAUDE_LAYOUT:
        return []
    lo, hi = o.get("day_hl") or (o["close"], o["close"])
    shapes = [{"shape": "text", "point": {"time": ts(o["session"], "09:15"), "price": headline_price(o)},
               "text": headline(review), "overrides": {"color": PURPLE, "fontsize": 11, "bold": True}}]
    for setup in review.get("pending", ()):
        short = setup["side"] == "PE"
        deadline = N.now_ist(setup["deadline"]).strftime("%H:%M")
        text = "LS %s watch · close %s %s by %s · invalid %s %s" % (
            setup["side"], "<" if short else ">", N.num(setup["trigger"]), deadline,
            ">" if short else "<", N.num(setup["invalidation"]))
        shapes.append(watch_box(stamp_ts(setup["sweep_known_at"]), stamp_ts(setup["deadline"]),
                                setup["trigger"], setup["invalidation"], text, short))
    for plan in (review.get("patterns") or {}).get("pending", ())[-2:]:
        short = plan["side"] == "PE"
        text = "%s %s watch · close %s %s" % (SHORT.get(plan["family"], plan["family"]), plan["side"],
                                             "<" if short else ">", N.num(plan["trigger"]))
        shapes.append(watch_box(stamp_ts(plan["opened_at"]), stamp_ts(plan["deadline"]),
                                plan["trigger"], plan["invalidation"], text, short))
    swept, others, prices = swept_boxes(review, signal_rows(review))
    shapes.extend(pool_lines(o, review.get("pools") or (), swept=prices))
    shapes.extend(swept)
    shapes.extend(signal_marks(o, others))
    upto = stamp_ts(o["last_bar"]) + 300 if o.get("last_bar") else ts(o["session"], "15:15")
    for trade in (review.get("paper") or {}).get("trades", ()):
        if trade.get("entry_at"):
            shapes.extend(position_shapes(trade, upto, o.get("lot")))
    return shapes


def spec(o, trades=()):
    """The shapes for a read `o` (liquidity.read) and today's paper trades/positions (sweep setups).
    Pure: same input, same shapes."""
    if o.get("workflow") == "quant-only":
        return research_shapes(o)
    day = o["session"]
    start = ts(o["prev"]["day"], "09:15")                     # pools start at the prior session's open
    end = ts(day, "15:25")
    out = []
    for z in pick(o["bsl"]) + pick(o["ssl"]):
        col = RED if z["side"] == "BSL" else GREEN
        w, ls, alpha = STYLE[z["tier"]]
        text = "%s %s  %s  (%s)" % (z["side"], _rng(z["lo"], z["hi"]), ", ".join(z["labels"][:3]), z["tier"])
        if z.get("htf"):                                      # higher-timeframe levels inside it (labels only)
            text += "  + " + ", ".join(z["htf"][:2])
        valign = "bottom" if z["side"] == "BSL" else "top"   # TradingView: "bottom" puts text above the line
        if z["hi"] - z["lo"] < 1:
            out.append({"shape": "horizontal_ray", "point": {"time": start, "price": z["hi"]}, "text": text,
                        "overrides": {"linecolor": col, "linewidth": w, "linestyle": ls, "textcolor": col, "fontsize": 11,
                                      "horzLabelsAlign": "left", "vertLabelsAlign": valign, "showPrice": True}})
        else:
            out.append({"shape": "rectangle", "point": {"time": start, "price": z["hi"]},
                        "point2": {"time": end, "price": z["lo"]}, "text": text,
                        "overrides": {"color": col, "linewidth": w, "linestyle": ls, "fillBackground": True,
                                      "backgroundColor": FILL[z["side"]] % alpha, "textColor": col, "fontSize": 11,
                                      "horzLabelsAlign": "left", "vertLabelsAlign": valign, "extendRight": True}})
    for e in o["events"]:
        if e["kind"] not in ("sweep", "accepted") or e.get("against") or e.get("weak"):
            continue                                          # against the 15m trend, or not strong: hidden completely
        z = e["zone"]
        lo, hi = z["lo"], z["hi"]
        if hi - lo < 1:
            lo, hi = lo - 1.5, hi + 1.5
        t0 = ts(day, e["pierced_at"]) - 1800
        t1 = ts(day, e["at"]) + 300
        if e["kind"] == "sweep":
            st = e["setup"]
            res = st["none"] if "none" in st else {"target": "target", "stop": "stopped", "time": "flat 15:15",
                                                   "open": "open", "breakeven": "breakeven",
                                                   "trail": "trailed out"}[st["result"]["why"]]
            text = "%s swept %s (%s) -> %s %s" % (e["side"], e["at"], ", ".join(z["labels"][:2]),
                                                  st.get("dir", "-"), res)
            col = RED if e["side"] == "BSL" else GREEN
        else:
            text = "%s taken %s, break held" % (e["side"], e["at"])
            col = GREY
        out.append({"shape": "rectangle", "point": {"time": t0, "price": hi}, "point2": {"time": t1, "price": lo},
                    "text": text, "overrides": {"color": col, "linewidth": 1, "fillBackground": True,
                                                "backgroundColor": "rgba(149,152,161,0.25)", "textColor": col,
                                                "fontSize": 10, "horzLabelsAlign": "left",
                                                "vertLabelsAlign": "bottom" if e["side"] == "BSL" else "top"}})
    b = o.get("bias") or {}
    if b.get("on") and b.get("trend"):                        # why only one side's setups are drawn
        lo, hi = o.get("day_hl") or (o["close"], o["close"])
        top = hi + 0.06 * max(hi - lo, 0.2 * o["datr"])     # just above the session (text hangs below its point)
        out.append({"shape": "text", "point": {"time": ts(day, "09:15"), "price": round(top, 2)},
                    "text": "%s: %s" % (b["text"], ("%s are against it" % ("shorts" if b["trend"] == "up" else "longs"))
                                        if o.get("strong_only") else "%s only" % ("longs" if b["trend"] == "up" else "shorts")),
                    "overrides": {"color": GREEN if b["trend"] == "up" else RED, "fontsize": 12, "bold": True}})
    amber = AMBER
    last = (o.get("window") or [None, "14:30"])[1]             # a sweep must confirm by then to be a setup
    for p in o.get("pending") or []:                         # a pool pierced, the close back not in yet
        if p["since"] >= last:
            continue                                         # pierced too late: no setup can come of it
        up = p["side"] == "BSL"
        by = min((datetime.datetime.combine(datetime.date.fromisoformat(day), N.parse_hhmm(p["deadline"]))
                  + datetime.timedelta(minutes=5)).strftime("%H:%M"), last)
        lvl, ext = p["confirm_level"], p["extreme"]
        text = "WATCH: %s if a 5m candle closes %s %s by %s" % ("SHORT (PE)" if up else "LONG (CE)", p["confirm_close"],
                                                               "{:,.0f}".format(lvl), by)
        if o.get("strong_only"):
            text += ", with a pin bar or engulfing candle"
        out.append(watch_box(ts(day, p["since"]), ts(day, by), lvl, ext, text, up))
    n = o.get("now")
    w = o.get("window")
    upto = stamp_ts(o["last_bar"]) + 300 if o.get("last_bar") else ts(day, "15:15")   # the latest candle's close
    for e in o["events"]:                                     # every setup today stays on the chart, with its result
        st = e.get("setup") or {}
        if e["kind"] != "sweep" or "none" in st:
            continue
        short = st["dir"] == "short"
        e_t = stamp_ts(e["bar"]) + 300                        # the confirming candle's close
        out += add_shapes(st, day, upto)                      # where lots were (or can be) added, taken or not
        res = st["result"]
        x_t = {"open": upto, "time": ts(day, "15:15")}.get(res["why"]) or ts(day, res["at"]) + 300   # to stop / target
        trail = st.get("exit_model") == "trail"               # the green zone is then the +1R breakeven trigger
        if trail and res.get("armed"):                        # where the stop has trailed to (or went out), taken or not
            out.append({"shape": "trend_line", "point": {"time": max(e_t, x_t - 1800), "price": res["stop_now"]},
                        "point2": {"time": max(x_t, e_t + 600), "price": res["stop_now"]},
                        "overrides": {"linecolor": amber, "linewidth": 2, "linestyle": 2}})
        if any(abs(stamp_ts(t["entry_time"]) - e_t) <= 900 and (t["side"] == "PE") == short
               for t in trades if t.get("entry_time")):
            continue                                          # taken: the paper trade is drawn instead
        live = bool(n) and n["bar"] == e["bar"] and n["side"] == e["side"]
        at = datetime.datetime.fromtimestamp(e_t, N.IST).strftime("%H:%M")
        outside = bool(w) and not w[0] <= at <= w[1]
        strong = " [%s]" % st["strength"] if st.get("strength") else ""
        exit_ = ("breakeven at %s (+1R), then %s" % ("{:,.0f}".format(st["be_level"]), st["trail_text"]) if trail else
                 "target %s" % "{:,.0f}".format(st["target"]))
        text = "%s%s | stop %s | %s" % (
            N.sweep_entry_level(st), strong, N.num(st["stop"]), exit_)
        if live:
            col = amber
        else:
            done = {"target": "target hit in the %s candle" % res["at"], "stop": "stop hit in the %s candle" % res["at"],
                    "breakeven": "breakeven in the %s candle" % res["at"],
                    "trail": "trailing stop hit in the %s candle" % res["at"],
                    "time": "flat 15:15", "open": "open"}[res["why"]]
            text += " | " + done
            col = GREY
        if outside:
            text += " | outside your %s-%s window" % tuple(w)
        out.append({"shape": "trend_line", "point": {"time": e_t, "price": st["entry"]},
                    "point2": {"time": max(x_t, e_t + 600), "price": st["entry"]}, "text": text,
                    "overrides": {"linecolor": col, "linewidth": 2, "showLabel": True,
                                  "textcolor": col, "fontsize": 12}})
    for t in trades:
        if t.get("spot_entry") is None or t.get("spot_stop") is None or t.get("spot_target") is None:
            continue
        e_t = stamp_ts(t["entry_time"])
        x_t = max(stamp_ts(t["exit_time"]) if t.get("exit_time") else upto, e_t + 600)
        long_ = t["side"] == "CE"
        top = t["be_level"] if t.get("trail") and t.get("be_level") is not None else t["spot_target"]   # trailing: no target
        out.append({"shape": "long_position" if long_ else "short_position",
                    "point": {"time": e_t, "price": t["spot_entry"]}, "point2": {"time": x_t, "price": t["spot_entry"]},
                    "overrides": {"profitLevel": round(abs(top - t["spot_entry"]) / TICK),
                                  "stopLevel": round(abs(t["spot_entry"] - t["spot_stop"]) / TICK),
                                  "showPriceLabels": False}})
        pnl = t.get("pnl")
        label = "%s %s x%d  %s" % ("LONG" if long_ else "SHORT", t["name"], t["lots"],
                                   "open" if pnl is None else "%s (%s)" % (t.get("reason", ""), N.money(pnl)))
        col = GREY if pnl is None else GREEN if pnl > 0 else RED
        out.append({"shape": "text", "point": {"time": e_t, "price": top}, "text": label,
                    "overrides": {"color": col, "fontsize": 12, "bold": True, "fillBackground": True,
                                  "backgroundColor": "rgba(19,23,34,0.85)", "drawBorder": True, "borderColor": col}})
    return out + research_shapes(o)


def add_shapes(st, day, upto):
    """A marker at each add candle's close (pyramid.py) and, while the trade is open with room for more,
    a dashed line at the level the next close must cross for the next add."""
    out = []
    up = st["dir"] == "long"
    for a in st.get("adds") or []:
        out.append({"shape": "text", "point": {"time": stamp_ts(a["bar"]) + 300, "price": a["price"]},
                    "text": "%s ADD +1 lot (%d of %d) at %s: closed %s %s" % (
                        "\u25b2" if up else "\u25bc", a["n"], a["max"], "{:,.0f}".format(a["price"]),
                        "above" if up else "below", ", ".join(a["levels"])),
                    "overrides": {"color": BLUE, "fontsize": 11, "bold": True}})
    nx = st.get("add_next")
    if nx:
        end = ts(day, nx["by"])
        if end > upto:
            out.append({"shape": "trend_line", "point": {"time": upto, "price": nx["price"]},
                        "point2": {"time": end, "price": nx["price"]},
                        "overrides": {"linecolor": BLUE, "linewidth": 2, "linestyle": 2}})
            out.append({"shape": "text", "point": {"time": upto, "price": nx["price"]},
                        "text": "NEXT ADD: +1 lot on a 5m close %s %s (%s), add %d of %d, by %s%s" % (
                            nx["close"], "{:,.0f}".format(nx["price"]), nx["level"], nx["n"], nx["max"], nx["by"],
                            ", once the trade is +%gR" % nx["after_r"] if nx.get("after_r") else ""),
                        "overrides": {"color": BLUE, "fontsize": 11, "bold": True}})
    return out


def digest(shapes):
    return hashlib.sha256(json.dumps(shapes, sort_keys=True).encode()).hexdigest()[:16]


def _node():
    return os.environ.get("NODE") or shutil.which("node") or "/opt/homebrew/bin/node"


def bridge(req, timeout=180):
    """Run tvbridge.mjs with `req`; returns the list of JSON events it printed."""
    req = dict(req, layout=LAYOUT, symbol=SYMBOL)
    try:
        p = subprocess.run([_node(), os.path.join(HERE, "tvbridge.mjs")], input=json.dumps(req),
                           capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise TVError("TradingView bridge did not run: %s" % e)
    events = []
    for line in p.stdout.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
    if not events:
        raise TVError("TradingView bridge failed: %s" % (p.stderr.strip()[-300:] or "no output"))
    return events


class lock:
    """One writer at a time for the chart and the id file (the background job and a manual draw)."""

    def __enter__(self):
        os.makedirs(N.path("."), exist_ok=True)
        self.f = open(N.path(".tv-draw.lock"), "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def status():
    """{'ok': bool, 'where': {...}} or raises TVError when TradingView is unreachable."""
    ev = bridge({"action": "status"}, timeout=30)
    e = ev[-1]
    if "error" in e:
        raise TVError("TradingView: %s" % e["error"])
    return {"ok": e.get("status") == "ok", "where": e.get("where")}


def _finish(events, shapes_hash):
    st = N.read_json(STATE, {"ids": []}) or {"ids": []}
    last = events[-1]
    if "error" in last:
        raise TVError("TradingView: %s" % last["error"])
    if "stop" in last:
        return {"drawn": False, "why": "%s (%s)" % (last["stop"], last.get("where")), "ids": len(st.get("ids", []))}
    st["hash"] = shapes_hash if last.get("done") else None
    N.write_json(STATE, st)
    return {"drawn": True, "ids": len(st["ids"]), "created": sum(1 for x in events if "created" in x),
            "removed": sum(1 for x in events if "removed" in x)}


def sync(o, trades=(), force=False):
    """Draw the read; skips when nothing changed. {'drawn', 'why' | 'ids', 'created', 'removed', 'skipped'}."""
    shapes = spec(o, trades)
    h = digest(shapes)
    with lock():
        st = N.read_json(STATE, {"ids": []}) or {"ids": []}
        if not force and st.get("hash") == h and st.get("ids"):
            return {"drawn": True, "skipped": True, "ids": len(st["ids"])}
        ev = bridge({"action": "sync", "state": N.path(STATE), "remove": st.get("ids", []), "shapes": shapes})
        return _finish(ev, h)


def remove():
    with lock():
        st = N.read_json(STATE, {"ids": []}) or {"ids": []}
        if not st.get("ids"):
            return {"drawn": True, "ids": 0, "removed": 0, "created": 0}
        ev = bridge({"action": "remove", "state": N.path(STATE), "remove": st["ids"]})
        return _finish(ev, None)


def snapshot(day, out, through="15:25", *, since="09:15"):
    """A TradingView picture of the requested session range; the visible range is restored after."""
    with lock():
        ev = bridge({"action": "snapshot", "out": out, "from": ts(day.isoformat(), since),
                     "to": ts(day.isoformat(), through)}, timeout=60)
    last = ev[-1]
    if "snapshot" not in last:
        raise TVError("TradingView snapshot: %s" % (last.get("error") or last.get("stop")))
    return out
