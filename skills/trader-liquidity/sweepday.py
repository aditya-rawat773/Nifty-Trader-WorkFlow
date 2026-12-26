#!/usr/bin/env python3
"""Quant Research day: closed-candle spot watches, charts, alerts and session recap.

    python3 sweepday.py run
    python3 sweepday.py research-review --day YYYY-MM-DD
    python3 sweepday.py preflight
    python3 sweepday.py schedule-status

This branch enables Quant Research only. The scheduled loop never runs legacy sweep
signals, trade stages, paper settlement or an order chain. Historical paper replay
helpers remain in source for regression coverage, outside the enabled CLI.
"""

import argparse
import datetime
import fcntl
import os
import plistlib
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "trader-analysis"), os.path.join(HERE, "..", "..", "lib")]
import niftyopt as N  # noqa: E402
import liquidity as L  # noqa: E402
import stages as ST  # noqa: E402
import tvdraw as TV  # noqa: E402

LABEL = "com.dayt.trader-sweepday"
PLIST = os.path.expanduser("~/Library/LaunchAgents/%s.plist" % LABEL)
PYTHON = "/opt/homebrew/bin/python3" if sys.platform == "darwin" and os.path.exists("/opt/homebrew/bin/python3") else sys.executable
STEP = datetime.timedelta(minutes=5)
QUANT_INTERVAL = 1


def log(msg):
    print("%s  %s" % (N.now_ist().strftime("%Y-%m-%d %H:%M:%S"), msg), flush=True)


class Once:
    """Notify about a problem once until it clears (a day-long job must not ring every minute)."""

    def __init__(self, cfg):
        self.cfg, self.active = cfg, set()

    def bad(self, key, title, msg):
        log("%s: %s" % (title, msg))
        if key not in self.active:
            self.active.add(key)
            N.notify(title, msg, self.cfg)

    def good(self, key, msg=None):
        if key in self.active:
            self.active.discard(key)
            if msg:
                log(msg)


def token_state():
    """(ok, text): the Dhan token, without a network call."""
    try:
        _, tok = N.credentials()
    except N.NiftyError as e:
        return False, str(e)
    exp = N.token_expiry(tok)
    if exp is None:
        return True, "token expiry unknown"
    now = N.now_ist()
    if exp <= now:
        return False, "the Dhan token expired at %s. Set a new one: python3 %s token --set" % (
            N.stamp(exp), os.path.join(HERE, "niftyopt.py"))
    left = exp - now
    close = datetime.datetime.combine(now.date(), N.CLOSE)
    if exp < close:
        return True, "the Dhan token expires at %s, before the close (%s left)" % (exp.strftime("%H:%M"), str(left)[:5])
    return True, "the Dhan token is valid until %s" % N.stamp(exp)


def tv_state():
    try:
        s = TV.status()
    except N.NiftyError as e:
        return False, "TradingView is not reachable (%s). Open TradingView Desktop with remote debugging on port 9222" % e
    if not s["ok"]:
        w = s["where"] or {}
        return False, "TradingView shows %s %s, not the Claude layout on NSE:NIFTY: not drawing until it does" % (
            w.get("path"), w.get("symbol"))
    return True, "TradingView is on the Claude layout, NSE:NIFTY"


def settle_paper(cfg):
    """Run the paper broker's manage once when a paper position is open (exits only, never entries)."""
    led = N.load_ledger(cfg)
    if not led["positions"]:
        return None
    p = subprocess.run([sys.executable, os.path.join(HERE, "..", "trader-broker", "paper.py"), "manage"],
                       capture_output=True, text=True, timeout=120)
    out = (p.stdout + p.stderr).strip()
    for line in out.splitlines():
        log("broker: " + line)
    return out


def notify_stage_alerts(cfg, o, alerts, tv_ok, replay=False):
    confirmation_titles = ("BUY CE ABOVE", "BUY PE BELOW")
    photo = None
    for title, msg in alerts:
        log(">>> %s: %s" % (title, msg))
        if title not in confirmation_titles:
            N.notify(title, msg, cfg)
            continue
        if photo is None and tv_ok and cfg.get("notify_telegram", True):
            try:
                drawn = L.draw_quietly(o, cfg, replay)
                if drawn and drawn.get("drawn"):
                    day = datetime.date.fromisoformat(o["session"])
                    bar = datetime.datetime.fromisoformat(o["last_bar"])
                    out = N.path("charts/confirmation-%s.png" % bar.strftime("%Y%m%d-%H%M"))
                    os.makedirs(os.path.dirname(out), exist_ok=True)
                    photo = TV.snapshot(day, out, through=bar.strftime("%H:%M"))
            except (N.NiftyError, OSError) as e:
                log("confirmation snapshot failed: %s" % e)
        N.notify(title, msg, cfg, photo=photo)


def research_review():
    """Resolve the optional research package in the source tree or installed skill."""
    source_root = os.path.abspath(os.path.join(HERE, "..", ".."))
    if os.path.isdir(os.path.join(source_root, "quant_research")):
        sys.path.insert(0, source_root)
    from quant_research import review

    return review


def research_eod(d, day, include_patterns=True):
    try:
        research = research_review()
        screen = research.completed_screen(day, d["now"], d["today"], include_patterns=include_patterns,
                                           plan_rules=research.PlanRules.from_config(N.config()))
        return {**screen, "caption": research.screen_caption(screen)}
    except Exception as e:  # Report missing research evidence without fabricating a recap.
        log("Quant Research recap unavailable: %s" % e)
        return None


class LiveResearch:
    """Maintain the enabled Quant Research screen from completed spot bars."""

    def __init__(self, *, include_patterns=False, plan_rules=None, interval=None):
        self.tracker = None
        self.screen = None
        self.error = None
        self.include_patterns = include_patterns
        self.plan_rules = plan_rules
        self.interval = interval

    def update(self, data):
        if self.screen and self.screen["complete"]:
            return self.screen
        try:
            review = research_review()
            if self.tracker is None:
                day = data["day"]
                rules = self.plan_rules or review.PlanRules.from_config(N.config())
                self.tracker = review.IntradayScreen(review.local_dataset(), day, include_patterns=self.include_patterns,
                                                     plan_rules=rules, interval=self.interval)
            screen = self.tracker.update(data["now"], data["today"])
            self.screen = {**screen, "caption": review.screen_caption(screen)}
            self.error = None
            return self.screen
        except Exception as e:  # Bad or revised data must not generate research signals.
            if str(e) != self.error:
                self.error = str(e)
                log("Quant Research update unavailable: %s" % e)
            return None


def level_text(row):
    source = row.get("pool_type")
    label = {"daily_swing": "Daily swing", "historical_swing": "45m / 1H"}.get(source, TV.POOL_NAMES.get(source))
    price = N.num(row["pool"])
    return f"{price} · {label}" if label else price


def research_messages(screen):
    through = screen["through"]
    stamp = through.isoformat()
    session = through.strftime("%d %b %Y")
    interval = screen.get("interval", 5)
    structure = research_review().structure_lines(screen["structure"]) if screen.get("structure") else ()
    for plan in screen.get("pending", ()):
        if plan["sweep_known_at"] != stamp:
            continue
        side = plan["side"]
        long = side == "CE"
        title = f"Trade {plan['trade_number']} · QUANT WATCH · {'LONG' if long else 'SHORT'} ({side})"
        deadline = N.now_ist(plan["deadline"])
        first_close = N.now_ist(plan.get("valid_from", stamp))
        validity = (f"Valid · {first_close:%H:%M}–{deadline:%H:%M} IST" if through < first_close
                    else f"Valid through · {deadline:%H:%M} IST")
        text = "\n".join((
            f"NIFTY 50 · {session} · {through:%H:%M} IST · {interval}-minute spot",
            "",
            f"Trigger · Close {'above' if long else 'below'} {N.num(plan['trigger'])}",
            f"Invalidation · {'Low below' if long else 'High above'} {N.num(plan['invalidation'])}",
            validity,
            f"Swept level · {level_text(plan)}",
            *structure,
        ))
        yield title, text, "planning", side
    for signal in screen["confirmations"]:
        if signal["confirmed_at"] != stamp:
            continue
        side = signal["side"]
        long = side == "CE"
        title = f"Trade {signal['trade_number']} · QUANT CONFIRMED · {'LONG' if long else 'SHORT'} ({side})"
        opened = N.now_ist(signal["sweep_known_at"])
        text = "\n".join((
            f"NIFTY 50 · {session} · {through:%H:%M} IST · {interval}-minute spot",
            "",
            f"Confirming close · {N.num(signal['price'])}",
            f"Trigger · Close {'above' if long else 'below'} {N.num(signal['trigger'])}",
            f"Structure stop reference · {N.num(signal['stop'])}",
            f"Swept level · {level_text(signal)}",
            f"Watch opened · {opened:%H:%M} IST",
            f"Variants · {' / '.join(signal['variants'])}",
            *structure,
        ))
        yield title, text, "confirmed", side
    for watch in screen.get("closed_watches", ()):
        if watch["closed_at"] != stamp:
            continue
        side = watch["side"]
        reason = watch["reason"]
        if reason == "sweep_extreme_invalidated":
            status = "INVALIDATED"
            detail = ("Low below " if side == "CE" else "High above ") + N.num(watch["invalidation"])
        else:
            status, detail = {
                "confirmation_expired": ("EXPIRED", "No confirming close by the deadline"),
                "opposing_candidate": ("INVALIDATED", "An opposing sweep appeared"),
                "duplicate_confirmation": ("SUPERSEDED", "Another watch confirmed on this candle"),
                "before_confirmation_window": ("CLOSED", "The trigger was crossed before the confirmation window opened"),
            }[reason]
        title = f"Trade {watch['trade_number']} · QUANT {status} ({side})"
        yield title, f"{session} · {through:%H:%M} IST · {detail}.", "closed", side
    yield from pattern_messages(screen, structure)
    yield from paper_messages(screen)


PAPER_SKIPS = {
    "stop_over_cap": "the stop would be more than {max_stop:g} pts away",
    "max_trades": "{max_trades} paper trades already today",
    "daily_loss_limit": "the day is more than {day_loss_r:g}R down",
    "position_open": "a paper trade is still open",
    "entry_beyond_stop": "price opened beyond the stop",
    "after_flat_time": "it is after {flat_by}",
}


def paper_messages(screen):
    """The 1:1.5 paper plan: buy now, entered, target/stop/time exit, skipped or cancelled. Spot only, no orders."""
    paper = screen.get("paper")
    if not paper:
        return
    through = screen["through"]
    stamp = through.isoformat()
    r = paper["rules"]
    interval = screen.get("interval", 5)
    step = datetime.timedelta(minutes=interval)
    head = f"NIFTY 50 · {through:%d %b %Y} · {through:%H:%M} IST · {interval}-minute spot"
    for t in paper["trades"]:
        n, side = t["number"], t["side"]
        if t["confirmed_at"] == stamp:
            yield (f"Paper {n} · BUY {side} NOW · 1:{r['target_r']:g}", "\n".join((
                head, "",
                f"Enter at market (the next {interval}-minute open)",
                f"Stop · {N.num(t['stop'])} NIFTY ({t['risk']:.1f} pts)",
                f"Target · {N.num(t['target'])} NIFTY ({r['target_r']:g}R)",
                f"Signal · {' / '.join(t['families'])} · pool {' / '.join(N.num(p) for p in t['pools'])}",
                f"Today · trade {n} of {r['max_trades']} · day {paper['day_r']:+.2f}R",
                "Levels use the confirmation close until the next candle opens. Spot plan; no option order.")),
                "confirmed", side)
        if t["entry_final"] and N.now_ist(t["entry_at"]) + step == through:
            yield (f"Paper {n} · ENTERED {side} at {N.num(t['entry'])}",
                   f"{head}\nStop · {N.num(t['stop'])} ({t['risk']:.1f} pts)\nTarget · {N.num(t['target'])}", "closed", side)
        if t["exit_at"] == stamp:
            what = {"target": "TARGET HIT", "stop": "STOP HIT", "time": "TIME EXIT"}[t["status"]]
            yield (f"Paper {n} · {what} {t['R']:+.2f}R ({side})",
                   f"{head}\nExit · {N.num(t['exit'])}\nDay · {paper['day_r']:+.2f}R", "closed", side)
    for k in paper["skipped"]:
        why = PAPER_SKIPS[k["reason"]].format(**r)
        if k["confirmed_at"] == stamp and not k["entry_final"]:
            yield (f"Paper · SKIP {k['side']} signal", f"{head}\n{' / '.join(k['families'])}: {why}.", "closed", k["side"])
        elif k.get("planned_at_confirmation") and N.now_ist(k["confirmed_at"]) + step == through:
            yield (f"Paper · CANCEL {k['side']} at the open", f"{head}\n{' / '.join(k['families'])}: {why}.", "closed", k["side"])


def pattern_messages(screen, structure=()):
    """Experimental families remain distinct from the registered LS signals."""
    stamp = screen["through"].isoformat()
    patterns = screen.get("patterns", {})
    interval = screen.get("interval", 5)
    head = f"NIFTY spot · {screen['through']:%d %b %H:%M} IST · {interval}-minute spot"
    for plan in patterns.get("pending", ()):
        if plan["opened_at"] == stamp:
            long = plan["side"] == "CE"
            context = structure if plan["family"] == "LP-PULLBACK" else ()
            yield (f"EXPERIMENTAL {plan['family']} WATCH ({plan['side']})",
                   "\n".join((head,
                              f"Pool · {level_text(plan)}",
                              f"Trigger · Close {'above' if long else 'below'} {N.num(plan['trigger'])}",
                              f"Invalidation · {N.num(plan['invalidation'])}",
                              f"Deadline · {N.now_ist(plan['deadline']):%H:%M} IST",
                              *context)),
                   "planning", plan["side"])
    for signal in patterns.get("confirmations", ()):
        if signal["confirmed_at"] == stamp:
            if interval == 1 and signal["family"] == "LP-BREAKOUT":
                yield (f"EXPERIMENTAL LP-BREAKOUT WATCH ({signal['side']})",
                       f"{head}\nPool · {level_text(signal)}\n"
                       f"Acceptance close · {N.num(signal['price'])}\nAwaiting a retest and confirming close.",
                       "planning", signal["side"])
                continue
            context = structure if signal["family"] == "LP-PULLBACK" else ()
            yield (f"EXPERIMENTAL {signal['family']} CONFIRMED ({signal['side']})",
                   "\n".join((head,
                              f"Pool · {level_text(signal)}",
                              f"Confirming close · {N.num(signal['price'])}",
                              f"Structure stop reference · {N.num(signal['stop'])}",
                              *context, "Research observation; no option fill.")),
                   "confirmed", signal["side"])
    if interval == 1:
        for failed in patterns.get("failed_breakouts", ()):
            if failed["at"] == stamp:
                yield (f"EXPERIMENTAL LP-BREAKOUT FAILED ({failed['side']})",
                       f"{head}\nPrice closed back through {N.num(failed['pool'])}. "
                       "Reversal requires an opposite retest and confirming close.", "closed", failed["side"])


def notify_research(cfg, screen, now, *, chart_drawn=False):
    """Send fresh planning and confirmation messages, once per observed bar across restarts."""
    through = screen["through"]
    checkpoint = "research-intraday.json"
    try:
        state = N.read_json(checkpoint, {})
        if not isinstance(state, dict):
            raise ValueError("Invalid research Telegram checkpoint.")
        previous = state.get("through")
        if previous and through <= N.now_ist(previous):
            return
        N.write_json(checkpoint, {"through": through.isoformat()})
        age = now - through
        if not cfg.get("notify_telegram", True) or not datetime.timedelta(0) <= age <= datetime.timedelta(minutes=2):
            return
        messages = list(research_messages(screen))
        photo = None
        if any(stage != "closed" for _, _, stage, _ in messages) and chart_drawn and TV.LAYOUT == TV.CLAUDE_LAYOUT:
            try:
                out = N.path("charts/quant-research-%s.png" % through.strftime("%Y%m%d-%H%M"))
                os.makedirs(os.path.dirname(out), exist_ok=True)
                # Include the whole new watch box and one candle of room for its label.
                deadlines = [N.now_ist(p["deadline"]) for p in screen.get("pending", ())
                             if p["sweep_known_at"] == through.isoformat()]
                deadlines += [N.now_ist(p["deadline"]) for p in screen.get("patterns", {}).get("pending", ())
                              if p["opened_at"] == through.isoformat()]
                deadline = max(deadlines, default=through + STEP)
                right = min(max(through + 3 * STEP, deadline + STEP), through.replace(hour=15, minute=30))
                left = max(through - 15 * STEP, datetime.datetime.combine(through.date(), N.OPEN))
                photo = TV.snapshot(through.date(), out, through=right.strftime("%H:%M"), since=left.strftime("%H:%M"))
            except (N.NiftyError, OSError) as e:
                log("Quant Research snapshot unavailable: %s" % e)
        for title, text, stage, side in messages:
            if N.telegram(title, text, photo=None if stage == "closed" else photo):
                log("Quant Research Telegram: %s %s %s" % (stage, side, through.strftime("%H:%M")))
    except (N.NiftyError, OSError, ValueError) as e:
        log("Quant Research Telegram unavailable: %s" % e)


def end_of_day(cfg, o, day, replay=False, picture=True):
    """The summary file, a picture of the session, one notification (a replay only logs)."""
    os.makedirs(N.path("sweepday"), exist_ok=True)
    sweeps = [e for e in o["events"] if e["kind"] == "sweep"]
    taken = [e for e in o["events"] if e["kind"] == "accepted"]
    led = N.load_ledger(cfg, replay)
    trades = [t for t in led["trades"] if (t.get("entry_time") or "")[:10] == day.isoformat()]
    L_ = ["# Sweep day %s%s" % (day.isoformat(), " (replay)" if replay else ""), "", L.report(o), "",
          "## Paper trades today", ""]
    L_ += ["- %s %s x%d: %s -> %s, %s, %s" % (t["entry_time"][11:16], t["name"], t["lots"], N.num(t["entry"]),
                                             N.num(t["exit"]), t["reason"], N.money(t["pnl"])) for t in trades] or ["- none"]
    research = None if replay else o.get("research")
    if research:
        L_ += ["", "## Quant Research", "", research["caption"], ""]
    pic = None
    ok = picture and tv_state()[0]
    if ok:
        try:
            pic = TV.snapshot(day, N.path("charts/sweepday-%s%s.png" % (day.strftime("%Y%m%d"), "-replay" if replay else "")))
            L_ += ["", "picture: %s" % pic]
        except N.NiftyError as e:
            log("snapshot failed: %s" % e)
    path = N.path("sweepday/%s%s.md" % (day.isoformat(), "-replay" if replay else ""))
    with open(path, "w") as f:
        f.write("\n".join(L_) + "\n")
    pnl = sum(t["pnl"] for t in trades)
    msg = "%d sweeps (%d with a setup), %d held breaks; %d paper trades, %s" % (
        len(sweeps), sum(1 for e in sweeps if "none" not in e["setup"]), len(taken), len(trades), N.money(pnl))
    if research:
        msg += "\n\n" + research["caption"]
    if not replay:
        N.notify("NIFTY sweep day done", msg, cfg, photo=pic)      # Telegram gets the session picture too
    log("end of day: %s; summary %s" % (msg, path))
    return path


# ------------------------------------------------------------------ replay: the same day on past bars

def chain(cmd, *args):
    """Run one of the trader skills exactly as the workflow does; returns (exit code, output)."""
    script = {"exit": ("trader-exit", "exit.py"), "size": ("trader-budget", "size.py"), "risk": ("trader-risk", "check.py"),
              "paper": ("trader-broker", "paper.py")}[cmd]
    p = subprocess.run([sys.executable, os.path.join(HERE, "..", script[0], script[1])] + list(args),
                       capture_output=True, text=True, timeout=180)
    out = (p.stdout + p.stderr).strip()
    for line in out.splitlines():
        log("    %s| %s" % (cmd, line))
    return p.returncode, out


def take_replay(cfg, d, o, now, words):
    """Stage 3-4 on a past setup, through the real skills: entry -> exit -> budget -> risk -> ticket -> fill."""
    st = o["now"]["setup"]
    log("  TAKE the %s sweep: %s NIFTY from %s, stop %s, target %s" % (
        o["now"]["sweep_at"], st["dir"], N.num(st["entry"]), N.num(st["stop"]), N.num(st["target"])))
    try:
        out = L.make_entry(d, o, cfg, now, True)
    except N.NiftyError as e:
        log("    entry| refused: %s" % e)
        return False
    for line in out.splitlines():
        log("    entry| " + line)
    trail = L.T.args(st) if st.get("exit_model") == "trail" else []
    if chain("exit", "--stop", "spot", "--spot-stop", "%.2f" % st["stop"], "--target-r", "2", *trail)[0] != 0:
        return False
    if chain("size")[0] != 0:
        return False
    if chain("risk")[0] != 0:
        log("  risk BLOCKED it: no trade")
        return False
    chain("paper", "ticket")
    log("  yes (replay, your words): %r" % words)
    return chain("paper", "buy", "--yes", words)[0] == 0


def take_replay_add(cfg, d, o, now, words):
    """An add (pyramid.py) on a past day, through the same skills: add -> exit -> budget (1 lot) -> risk -> fill."""
    a = o["add_now"]
    log("  ADD %d of %d to the %s %s: the %s candle closed %s %s across %s" % (
        a["n"], a["max"], a["sweep_at"], a["dir"], a["at"], "above" if a["dir"] == "long" else "below", N.num(a["price"]),
        ", ".join(a["levels"])))
    try:
        out = L.make_add(d, o, cfg, now, True)
    except N.NiftyError as e:
        log("    add| refused: %s" % e)
        return False
    for line in out.splitlines():
        log("    add| " + line)
    st = next(e["setup"] for e in o["events"] if e["kind"] == "sweep" and e["bar"] == a["bar"] and e["side"] == a["side"])
    trail = L.T.args(st) if st.get("exit_model") == "trail" else []
    if chain("exit", "--stop", "spot", "--spot-stop", "%.2f" % a["stop_now"], "--target-r", "2", *trail)[0] != 0:
        return False
    if chain("size", "--lots", "1")[0] != 0:
        return False
    if chain("risk")[0] != 0:
        log("  risk BLOCKED the add")
        return False
    chain("paper", "ticket")
    log("  yes (replay, your words): %r" % words)
    return chain("paper", "buy", "--yes", words)[0] == 0


def replay_day(cfg, day, start, words, draw=True):
    """One past session through the job's loop, bar by bar, with the trade chain on each tradeable sweep."""
    hist = L.cached_history()
    if day not in hist:
        log("%s is not in the cached history" % day)
        return
    log("==== replay %s from %s IST ====" % (day, start.strftime("%H:%M")))
    tok_ok, tok = token_state()
    tv_ok, tvw = tv_state()
    log("preflight: %s; %s" % (tok, tvw))
    t0 = datetime.datetime.combine(day, start)
    d = L.load(t0, False, hist)
    o, _ = L.read(d, cfg)
    if t0.time() < N.OPEN:
        log("pre-open map: BSL %s | SSL %s" % (", ".join(L.zone_text(z)[0] for z in o["bsl"][:3]),
                                              ", ".join(L.zone_text(z)[0] for z in o["ssl"][:3])))
        if draw and tv_ok:
            log("drew the pre-open map: %s" % L.draw_quietly(o, cfg, True))
    seen, stg = set(), ST.Stages()
    for b in hist[day]:
        now = b["t"] + STEP
        if now <= t0:
            continue
        d = L.load(now, False, hist)
        o, _ = L.read(d, cfg)
        for title, msg, ring in L.new_events(o, seen):
            log("%s %s: %s" % ("RING" if ring else "    ", title, msg))
        for title, msg in stg.step(o, ST.taken_bars(N.load_ledger(cfg, True))):
            log("STAGE %s: %s" % (title, msg))                  # a replay logs its alerts, never sends them
        if N.load_ledger(cfg, True)["positions"]:
            chain("paper", "manage", "--now", N.stamp(now))
        if o["now"] and o["now"]["sweep_at"] == b["t"].strftime("%H:%M") and not N.load_ledger(cfg, True)["positions"]:
            take_replay(cfg, d, o, now, words)
        a = o.get("add_now")
        if a and a["add_bar"] == N.stamp(b["t"]) and L.held_for(N.load_ledger(cfg, True), a):
            take_replay_add(cfg, d, o, now, words)
        if draw and tv_ok:
            r = L.draw_quietly(o, cfg, True)
            if r and not r.get("skipped"):
                log("drew %s shapes" % r.get("ids"))
        log("the %s bar closed %s" % (b["t"].strftime("%H:%M"), N.num(o["close"])))
    if N.load_ledger(cfg, True)["positions"]:
        chain("paper", "manage", "--now", N.stamp(datetime.datetime.combine(day, N.CLOSE)))
    end_of_day(cfg, o, day, replay=True, picture=draw)


def replay(a):
    cfg = N.config()
    if a.fresh and os.path.exists(N.path(N.ledger_name(True))):
        keep = N.path("ledger-replay-%s.json" % N.now_ist().strftime("%Y%m%d-%H%M%S"))
        os.rename(N.path(N.ledger_name(True)), keep)
        log("started a fresh replay ledger; the old one is %s" % keep)
    first, last = datetime.date.fromisoformat(a.start[:10]), datetime.date.fromisoformat(a.end)
    start = N.parse_hhmm(a.start[11:16] if len(a.start) > 10 else "09:00")
    hist = L.cached_history()
    days = [x for x in sorted(hist) if first <= x <= last]
    for n, day in enumerate(days):
        replay_day(cfg, day, start if n == 0 else datetime.time(9, 0), a.yes, draw=not a.no_draw)
    led = N.load_ledger(cfg, True)
    tr = [t for t in led["trades"] if first.isoformat() <= t["entry_time"][:10] <= last.isoformat()]
    log("==== replay done: %d paper trades, P&L %s, replay cash %s ====" % (
        len(tr), N.money(sum(t["pnl"] for t in tr)), N.money(led["cash"])))
    return 0


def run(a):
    os.makedirs(N.path("."), exist_ok=True)
    with open(N.path(".sweepday.lock"), "w") as lockf:
        try:
            fcntl.flock(lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            log("another sweep day is already running: leaving")
            return 0
        return _day(a)


def quant_read(data, screen):
    """Chart and saved-state envelope, with no legacy signals or paper ledger."""
    bars = data["today"]
    prior = data["prior"]
    close = bars[-1]["c"] if bars else prior[max(prior)][-1]["c"]
    return {"workflow": "quant-only", "session": data["day"].isoformat(), "as_of": N.stamp(data["now"]),
            "last_bar": N.stamp(bars[-1]["t"]) if bars else None, "close": close,
            "day_hl": (min(b["l"] for b in bars), max(b["h"] for b in bars)) if bars else (close, close),
            "research": screen}


def draw_quant(o):
    try:
        drawn = TV.sync(o)
        if not drawn.get("drawn"):
            log("Quant Research not drawn: %s" % drawn.get("why"))
        return drawn
    except N.NiftyError as e:
        log("Quant Research drawing unavailable: %s" % e)
        return None


def quant_pass(data, tracker, cfg, tv_ok):
    if tracker.interval == QUANT_INTERVAL:
        through = tracker.screen["through"] if tracker.screen else datetime.datetime.min
        cutoff = data["now"] - datetime.timedelta(minutes=2)
        for i, bar in enumerate(data["today"][:-1]):
            at = bar["t"] + datetime.timedelta(minutes=QUANT_INTERVAL)
            if at > through and at >= cutoff:
                recent = tracker.update(dict(data, now=at, today=data["today"][:i + 1]))
                if recent is None:
                    raise N.NiftyError(tracker.error or "Quant Research screen unavailable")
                notify_research(cfg, recent, data["now"])
    screen = tracker.update(data)
    if screen is None:
        raise N.NiftyError(tracker.error or "Quant Research screen unavailable")
    o = quant_read(data, screen)
    N.write_json("quant-research.json", o)
    if screen.get("interval") == QUANT_INTERVAL and screen["complete"]:
        N.write_json(research_review().minute_cache(data["day"]), data["today"])
    drawn = draw_quant(o) if tv_ok else None
    notify_research(cfg, screen, N.now_ist(), chart_drawn=bool(drawn and drawn.get("drawn")))
    return o


def quant_end_of_day(cfg, o, day, *, picture=True):
    """Research-only recap; never opens, reads or settles a paper ledger."""
    screen = o["research"]
    caption = screen["caption"]
    status = "Complete session" if screen["complete"] else "Incomplete session; counts are provisional"
    lines = ["# Quant Research %s" % day.isoformat(), "", status, "", caption, "",
             "Spot observations only. No option fills or P&L."]
    pic = None
    if picture and tv_state()[0]:
        try:
            out = N.path("charts/quant-research-%s.png" % day.strftime("%Y%m%d"))
            os.makedirs(os.path.dirname(out), exist_ok=True)
            if screen.get("interval") == QUANT_INTERVAL:
                pic = TV.snapshot(day, out, through="15:29")
            else:
                pic = TV.snapshot(day, out)
            lines += ["", "picture: %s" % pic]
        except (N.NiftyError, OSError) as e:
            log("Quant Research snapshot unavailable: %s" % e)
    path = N.path("quant-research/%s.md" % day.isoformat())
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    N.notify("NIFTY Quant Research done", status + "\n\n" + caption, cfg, photo=pic)
    log("Quant Research recap: %s" % path)
    return path


def _day(a):
    cfg = N.config()
    now = N.now_ist()
    ok, why = N.trading_day(now.date())
    if not ok:
        log("not a trading day (%s): nothing to do" % why)
        return 0
    until = min(N.parse_hhmm(a.until), N.CLOSE)
    once = Once(cfg)
    last_bar, preopen_drawn, last_o = None, False, None
    live_research = LiveResearch(include_patterns=getattr(a, "liquidity_patterns", True), interval=QUANT_INTERVAL)
    log("Quant Research one-minute spot; watching until %s IST" % until.strftime("%H:%M"))
    while True:
        poll_started = time.monotonic()
        now = N.now_ist()
        if now.time() >= until:
            break
        try:
            tok_ok, tok = token_state()
            if not tok_ok:
                once.bad("token", "Quant Research: Dhan token", tok)
                time.sleep(max(a.every, 300))
                continue
            once.good("token", "Dhan token is back: " + tok)
            if "before the close" in tok:
                once.bad("token-soon", "Quant Research: Dhan token", tok)
            tv_ok, tvw = tv_state()
            if tv_ok:
                once.good("tv", tvw)
            else:
                once.bad("tv", "Quant Research: TradingView", tvw)
            opened = now >= datetime.datetime.combine(now.date(), N.OPEN) + datetime.timedelta(minutes=QUANT_INTERVAL)
            if not opened:
                if not preopen_drawn:
                    data = L.load(now, True, interval=QUANT_INTERVAL)
                    last_o = quant_pass(data, live_research, cfg, tv_ok)
                    preopen_drawn = True
            else:
                data = L.load(now, True, interval=QUANT_INTERVAL)
                if data["today"] and data["today"][-1]["t"] != last_bar:
                    last_o = quant_pass(data, live_research, cfg, tv_ok)
                    last_bar = data["today"][-1]["t"]
                    log("Quant Research: the %s bar closed %s" % (N.clock(last_bar), N.num(last_o["close"])))
            once.good("error")
        except Exception as e:
            once.bad("error", "Quant Research: a pass failed", "%s: %s" % (type(e).__name__, e))
        time.sleep(max(0, a.every - (time.monotonic() - poll_started)))
    try:
        data = L.load(N.now_ist(), True, interval=QUANT_INTERVAL)
        last_o = quant_pass(data, live_research, cfg, tv_state()[0])
        quant_end_of_day(cfg, last_o, now.date())
    except Exception as e:
        once.bad("eod", "Quant Research: end of day failed", "%s: %s" % (type(e).__name__, e))
        if last_o:
            log("last research read was at %s" % last_o["as_of"])
    return 0


def preflight(a):
    cfg = N.config()
    tok_ok, tok = token_state()
    tv_ok, tvw = tv_state()
    print("workflow:    Quant Research only")
    print("Dhan:        %s" % tok)
    print("TradingView: %s" % tvw)
    print("schedule:    %s" % schedule_text())
    N.notify("NIFTY Quant Research: preflight", "Dhan %s; TradingView %s" % ("ok" if tok_ok else "NOT OK", "ok" if tv_ok else "NOT OK"),
             cfg)
    return 0 if tok_ok and tv_ok else 1


def plist_dict():
    logs = N.path("logs")
    return {"Label": LABEL,
            "ProgramArguments": [PYTHON, "-u", os.path.join(HERE, "sweepday.py"), "run"],
            "StartCalendarInterval": [{"Weekday": w, "Hour": 9, "Minute": 0} for w in range(1, 6)],
            "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
                                     "NIFTY_TRADER_HOME": N.HOME},
            "StandardOutPath": os.path.join(logs, "sweepday.log"),
            "StandardErrorPath": os.path.join(logs, "sweepday.log"),
            "ProcessType": "Background"}


def schedule_text():
    if sys.platform != "darwin":
        return "not supported on %s (launchd is macOS-only)" % sys.platform
    if not os.path.exists(PLIST):
        return "not installed"
    p = subprocess.run(["launchctl", "print", "gui/%d/%s" % (os.getuid(), LABEL)], capture_output=True, text=True)
    return "installed (%s), weekdays 09:00 IST, log %s" % ("loaded" if p.returncode == 0 else "NOT loaded",
                                                         os.path.join(N.path("logs"), "sweepday.log"))


def install_schedule(a):
    if sys.platform != "darwin":
        print("launchd scheduling is macOS-only (current platform: %s)" % sys.platform, file=sys.stderr)
        return 1
    os.makedirs(N.path("logs"), exist_ok=True)
    os.makedirs(os.path.dirname(PLIST), exist_ok=True)
    with open(PLIST, "wb") as f:
        plistlib.dump(plist_dict(), f)
    dom = "gui/%d" % os.getuid()
    subprocess.run(["launchctl", "bootout", "%s/%s" % (dom, LABEL)], capture_output=True)
    p = subprocess.run(["launchctl", "bootstrap", dom, PLIST], capture_output=True, text=True)
    if p.returncode != 0:
        print("launchctl bootstrap failed: %s" % (p.stderr or p.stdout).strip(), file=sys.stderr)
        return 1
    print("installed %s: weekdays 09:00 IST (macOS local time must be IST), %s" % (PLIST, schedule_text()))
    return 0


def uninstall_schedule(a):
    if sys.platform != "darwin":
        print("launchd scheduling is macOS-only (current platform: %s)" % sys.platform, file=sys.stderr)
        return 1
    subprocess.run(["launchctl", "bootout", "gui/%d/%s" % (os.getuid(), LABEL)], capture_output=True)
    if os.path.exists(PLIST):
        os.remove(PLIST)
    print("removed the sweep-day schedule")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "research-review":
        try:
            return research_review().main(argv[1:])
        except ImportError as e:
            print("Quant Research is unavailable in this copy: %s" % e, file=sys.stderr)
            return 2
    ap = argparse.ArgumentParser(description="NIFTY Quant Research only: spot watches, charts, alerts and recap")
    ap.add_argument("cmd", choices=("run", "preflight", "install-schedule", "uninstall-schedule", "schedule-status", "research-review"))
    ap.add_argument("--every", type=int, default=60, help="run: seconds between checks")
    ap.add_argument("--until", default="15:30", help="run: stop watching at this IST time")
    ap.add_argument("--liquidity-patterns", dest="liquidity_patterns", action="store_true", default=True,
                    help="run: LS-SWEEP plus the LP families (the default; kept for old command lines)")
    ap.add_argument("--ls-only", dest="liquidity_patterns", action="store_false",
                    help="run: LS-SWEEP only, without the LP breakout/pullback/reversal families")
    a = ap.parse_args(argv)
    if a.cmd == "schedule-status":
        print(schedule_text())
        return 0
    return {"run": run, "preflight": preflight, "install-schedule": install_schedule,
            "uninstall-schedule": uninstall_schedule}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
