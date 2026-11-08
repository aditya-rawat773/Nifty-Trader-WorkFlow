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


# ------------------------------------------------------------------ the Quant research chart (neat by design)
# One summary line; the pools as thin levels labelled at the right edge; one arrow per signal on its candle
# (colour if it became a paper trade, grey if skipped); each paper trade as a green target box and a red stop box
# with one result label; open watches as faint amber boxes. No trigger or stop-reference lines.

PURPLE = "#a78bfa"
SHORT = {"LS-SWEEP": "LS", "LP-BREAKOUT": "BO", "LP-PULLBACK": "PB", "LP-SWEPT-PULLBACK": "SP", "LP-REVERSAL": "RV"}
POOL_NAMES = {"PDH": "PDH", "PDL": "PDL"}


def level_line(start, end, price, text, color, width, style, above):
    return {"shape": "trend_line", "point": {"time": start, "price": price}, "point2": {"time": end, "price": price},
            "text": text, "overrides": {"linecolor": color, "textcolor": color, "linewidth": width, "linestyle": style,
                                        "showLabel": bool(text), "fontsize": 10, "horzLabelsAlign": "right",
                                        "vertLabelsAlign": "bottom" if above else "top"}}


def pool_lines(o, pools, recent_used=4):
    """Resting pools near the day's range run to 15:25 with the label at the right edge; a used PDH/PDL stops grey at
    the candle that took it; the latest few used swings stay as faint grey lines without labels."""
    day_open, day_end = ts(o["session"], "09:15"), ts(o["session"], "15:25")
    lo, hi = o.get("day_hl") or (o["close"], o["close"])
    pad = max(30.0, 0.5 * (hi - lo))
    major = lambda p: p["type"] in ("PDH", "PDL")
    used = [p for p in pools if p["status"] == "consumed"]
    resting = [p for p in pools if p["status"] != "consumed" and (major(p) or lo - pad <= p["price"] <= hi + pad)]
    shown = resting + [p for p in used if major(p)] + [p for p in used if not major(p)][-recent_used:]
    shapes = []
    for p in [p for p in shown if p["status"] == "consumed"]:
        start = max(stamp_ts(p["created_at"]), day_open)
        shapes.append(level_line(start, max(stamp_ts(p["consumed_at"]), start + 300), p["price"], "", GREY, 1, 2,
                                 p["side"] == "resistance"))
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


def signal_marks(o, review):
    """One arrow per signal candle: green up / red down if it became a paper trade, small grey if it was skipped."""
    lo, hi = o.get("day_hl") or (o["close"], o["close"])
    gap = max(2.0, 0.015 * (hi - lo))
    candles = o.get("candles") or {}
    paper = review.get("paper")
    if paper is not None:
        rows = [(t["confirmed_at"], t["side"], t["families"], True) for t in paper.get("trades", ())]
        rows += [(k["confirmed_at"], k["side"], k["families"], False) for k in paper.get("skipped", ())]
    else:
        rows = [(c["confirmed_at"], c["side"], ["LS-SWEEP"], True) for c in review.get("confirmations", ())]
        rows += [(c["confirmed_at"], c["side"], [c["family"]], True)
                 for c in (review.get("patterns") or {}).get("confirmations", ())]
    prices = {c["confirmed_at"]: c["price"] for c in review.get("confirmations", ())}
    prices.update({c["confirmed_at"]: c["price"] for c in (review.get("patterns") or {}).get("confirmations", ())})
    marks, seen = [], set()
    for confirmed, side, families, traded in sorted(rows, key=lambda r: (r[0], not r[3])):
        if (confirmed, side) in seen:
            continue
        seen.add((confirmed, side))
        candle = (N.now_ist(confirmed) - datetime.timedelta(minutes=5)).isoformat()
        low, high = candles.get(candle) or (prices.get(confirmed, o["close"]),) * 2
        up = side == "CE"
        color = (GREEN if up else RED) if traded else GREY
        text = "+".join(SHORT.get(f, f) for f in families) if traded else ""
        marks.append({"shape": "arrow_up" if up else "arrow_down",
                      "point": {"time": stamp_ts(candle), "price": round(low - gap if up else high + gap, 2)},
                      "text": text, "overrides": {"arrowColor": color, "color": color, "fontsize": 10, "bold": True}})
    return marks


def trade_boxes(t):
    """A paper trade as a position: green box entry -> target, red box entry -> stop, from entry to exit."""
    start = stamp_ts(t["entry_at"])
    end = stamp_ts(t["exit_at"]) if t.get("exit_at") else start + 1800
    up = t["side"] == "CE"

    def box(far, color, fill, text, top):
        return {"shape": "rectangle", "point": {"time": start, "price": max(t["entry"], far)},
                "point2": {"time": end, "price": min(t["entry"], far)}, "text": text,
                "overrides": {"color": color, "linewidth": 1, "linestyle": 0, "fillBackground": True,
                              "backgroundColor": fill, "textColor": "#e2e8f0", "fontSize": 10, "bold": False,
                              "horzLabelsAlign": "left", "vertLabelsAlign": "top" if top else "bottom"}}
    return [box(t["target"], GREEN, "rgba(8,153,129,0.14)", "P%s" % t["number"], up),     # the result is in the
            box(t["stop"], RED, "rgba(242,54,69,0.14)", "", not up)]                       # summary line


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
    """The Quant research chart: summary, pools, open watches, signal arrows and paper trades."""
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
    shapes.extend(pool_lines(o, review.get("pools") or ()))
    shapes.extend(signal_marks(o, review))
    for trade in (review.get("paper") or {}).get("trades", ()):
        if trade.get("entry_at"):
            shapes.extend(trade_boxes(trade))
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
