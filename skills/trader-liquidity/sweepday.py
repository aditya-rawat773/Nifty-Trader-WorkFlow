#!/usr/bin/env python3
"""The sweep day, run in the background by launchd at 09:00 IST on weekdays. Standard library only.

    python3 sweepday.py run               # the day: preflight, pre-open map, watch to 15:30, end of day
    python3 sweepday.py preflight         # check Dhan, TradingView and notifications once
    python3 sweepday.py install-schedule  # a LaunchAgent: weekdays 09:00 (holidays exit at once)
    python3 sweepday.py uninstall-schedule
    python3 sweepday.py schedule-status
    python3 sweepday.py research-review --day YYYY-MM-DD

What it does on its own: draws the liquidity map on the TradingView "Claude " layout, redraws it
after every closed 5-minute bar (sweeps, held breaks, paper positions), notifies each trade stage
(stages.py: PLANNING LONG / SHORT ENTRY, PLAN CANCELLED, BUY CE ABOVE / BUY PE BELOW, ADD NOW, MOVE SL TO
BREAKEVEN, BOOK PROFIT, CLOSE TRADE), settles open PAPER positions at their stop, target or flat-by (it never opens one), and
writes an end-of-day summary with a picture of the session. Taking a trade stays in Claude,
after your yes (/trader-sweep-day). Never a real order.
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
PYTHON = "/opt/homebrew/bin/python3"
STEP = datetime.timedelta(minutes=5)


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


def research_eod(d, day):
    try:
        research = research_review()
        screen = research.completed_screen(day, d["now"], d["today"])
        return {**screen, "caption": research.screen_caption(screen)}
    except Exception as e:  # The existing summary still runs if research evidence or tooling is unavailable.
        log("Quant Research recap unavailable: %s" % e)
        return None


class LiveResearch:
    """Best-effort research updates alongside the scheduled paper loop."""

    def __init__(self):
        self.tracker = None
        self.screen = None
        self.error = None

    def update(self, data):
        if self.screen and self.screen["complete"]:
            return self.screen
        try:
            review = research_review()
            if self.tracker is None:
                day = data["day"]
                self.tracker = review.IntradayScreen(review.local_dataset(), day)
            screen = self.tracker.update(data["now"], data["today"])
            self.screen = {**screen, "caption": review.screen_caption(screen)}
            self.error = None
            return self.screen
        except Exception as e:  # Research failures must leave the paper loop available.
            if str(e) != self.error:
                self.error = str(e)
                log("Quant Research update unavailable: %s" % e)
            return None


def research_messages(screen):
    through = screen["through"]
    stamp = through.isoformat()
    session = through.strftime("%d %b %Y")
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
            f"NIFTY 50 · {session} · {through:%H:%M} IST · 5-minute spot",
            "",
            f"Trigger · Close {'above' if long else 'below'} {N.num(plan['trigger'])}",
            f"Invalidation · {'Low below' if long else 'High above'} {N.num(plan['invalidation'])}",
            validity,
            f"Swept level · {N.num(plan['pool'])}",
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
            f"NIFTY 50 · {session} · {through:%H:%M} IST · 5-minute spot",
            "",
            f"Confirming close · {N.num(signal['price'])}",
            f"Trigger · Close {'above' if long else 'below'} {N.num(signal['trigger'])}",
            f"Structure stop reference · {N.num(signal['stop'])}",
            f"Watch opened · {opened:%H:%M} IST",
            f"Variants · {' / '.join(signal['variants'])}",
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
                deadline = max((N.now_ist(p["deadline"]) for p in screen.get("pending", ())
                                if p["sweep_known_at"] == through.isoformat()), default=through + STEP)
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


def _day(a):
    cfg = N.config()
    now = N.now_ist()
    ok, why = N.trading_day(now.date())
    if not ok:
        log("not a trading day (%s): nothing to do" % why)
        return 0
    until = min(N.parse_hhmm(a.until), N.CLOSE)
    once = Once(cfg)
    seen, last_bar, preopen_drawn, last_o, last_trend = set(), None, False, None, None
    stg = ST.Stages()
    live_research = LiveResearch()
    catch_up = now >= datetime.datetime.combine(now.date(), N.OPEN) + STEP   # started late: a restart, or the Mac woke
    log("sweep day started; watching until %s IST" % until.strftime("%H:%M"))
    while True:
        now = N.now_ist()
        if now.time() >= until:
            break
        try:
            tok_ok, tok = token_state()
            if not tok_ok:
                once.bad("token", "NIFTY sweep day: Dhan token", tok)
                time.sleep(max(a.every, 300))
                continue
            once.good("token", "Dhan token is back: " + tok)
            if "before the close" in tok:
                once.bad("token-soon", "NIFTY sweep day: Dhan token", tok)
            tv_ok, tvw = tv_state()
            if tv_ok:
                once.good("tv", tvw)
            else:
                once.bad("tv", "NIFTY sweep day: TradingView", tvw)
            opened = now >= datetime.datetime.combine(now.date(), N.OPEN) + STEP
            if not opened:
                if not preopen_drawn:
                    d = L.load(now, True)
                    o, _ = L.read(d, cfg)
                    N.write_json("liquidity.json", o)
                    log("pre-open map: BSL %s | SSL %s" % (
                        ", ".join(L.zone_text(z)[0] for z in o["bsl"][:3]), ", ".join(L.zone_text(z)[0] for z in o["ssl"][:3])))
                    if o["bias"]["on"]:
                        last_trend = o["bias"]["text"]
                        log("trend: %s" % last_trend)
                    if tv_ok:
                        r = L.draw_quietly(o, cfg)
                        log("drew the pre-open map: %s" % r)
                    preopen_drawn = True
                time.sleep(a.every)
                continue
            d = L.load(now, True)
            if d["today"] and d["today"][-1]["t"] != last_bar:
                last_bar = d["today"][-1]["t"]
                o, _ = L.read(d, cfg)
                last_o = o
                N.write_json("liquidity.json", o)
                if o["bias"]["on"] and o["bias"]["text"] != last_trend:
                    last_trend = o["bias"]["text"]
                    log("trend: %s" % last_trend)
                if catch_up:                                     # log what came before, ring only a setup / add still live
                    n, add_now = o["now"], o.get("add_now")
                    old = [L.without_add(e, add_now) for e in o["events"]
                           if not (n and e["kind"] == "sweep" and e["bar"] == n["bar"] and e["side"] == n["side"])]
                    for title, msg, _ in L.new_events(dict(o, events=old), seen):
                        log("    (earlier today) %s: %s" % (title, msg))
                    stg.seed(o)                                  # what already happened is not alerted again
                    catch_up = False
                alerts = stg.step(o, ST.taken_bars(N.load_ledger(cfg)))
                cancelled = any(t == "PLAN CANCELLED" for t, _ in alerts)
                for title, msg, ring in L.new_events(o, seen):
                    log("    %s: %s" % (title, msg))
                    if ring and "break held" in title and not cancelled:  # a strong pool's held break, not already
                        N.notify(title, msg, cfg)                         # told as a cancelled plan
                notify_stage_alerts(cfg, o, alerts, tv_ok)
                settle_paper(cfg)
                screen = live_research.update(d)
                if screen:
                    o = dict(o, research=screen)
                drawn = L.draw_quietly(o, cfg) if tv_ok else None
                if drawn and not drawn.get("skipped"):
                    log("drew: %s" % drawn)
                if screen:
                    notify_research(cfg, screen, N.now_ist(), chart_drawn=bool(drawn and drawn.get("drawn")))
                log("the %s bar closed %s" % (N.clock(last_bar), N.num(o["close"])))
            once.good("error")
        except Exception as e:                                   # a bad pass must not end the day
            once.bad("error", "NIFTY sweep day: a pass failed", "%s: %s" % (type(e).__name__, e))
        time.sleep(a.every)
    try:
        d = L.load(N.now_ist(), True)
        o, _ = L.read(d, cfg)
        N.write_json("liquidity.json", o)
        settle_paper(cfg)
        screen = live_research.update(d)
        if not screen or not screen["complete"]:
            screen = research_eod(d, now.date())
        if screen:
            o = dict(o, research=screen)
        drawn = L.draw_quietly(o, cfg) if tv_state()[0] else None
        if screen and screen.get("complete"):
            notify_research(cfg, screen, N.now_ist(), chart_drawn=bool(drawn and drawn.get("drawn")))
        end_of_day(cfg, o, now.date())
    except Exception as e:
        once.bad("eod", "NIFTY sweep day: end of day failed", "%s: %s" % (type(e).__name__, e))
        if last_o:
            log("last read was at %s" % last_o["as_of"])
    return 0


def preflight(a):
    cfg = N.config()
    tok_ok, tok = token_state()
    tv_ok, tvw = tv_state()
    print("Dhan:        %s" % tok)
    print("TradingView: %s" % tvw)
    print("schedule:    %s" % schedule_text())
    N.notify("NIFTY sweep day: preflight", "Dhan %s; TradingView %s" % ("ok" if tok_ok else "NOT OK", "ok" if tv_ok else "NOT OK"),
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
    if not os.path.exists(PLIST):
        return "not installed"
    p = subprocess.run(["launchctl", "print", "gui/%d/%s" % (os.getuid(), LABEL)], capture_output=True, text=True)
    return "installed (%s), weekdays 09:00 IST, log %s" % ("loaded" if p.returncode == 0 else "NOT loaded",
                                                         os.path.join(N.path("logs"), "sweepday.log"))


def install_schedule(a):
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
    ap = argparse.ArgumentParser(description="The NIFTY sweep day in the background (paper only)")
    ap.add_argument("cmd", choices=("run", "preflight", "install-schedule", "uninstall-schedule", "schedule-status", "replay", "research-review"))
    ap.add_argument("--start", help="replay: first session, 'YYYY-MM-DD HH:MM' (default 09:00)")
    ap.add_argument("--end", help="replay: last session, YYYY-MM-DD")
    ap.add_argument("--yes", default="replay test", help="replay: the user's words, recorded on each paper fill")
    ap.add_argument("--no-draw", action="store_true", help="replay: do not draw on TradingView (no picture either)")
    ap.add_argument("--fresh", action="store_true", help="replay: start a new replay ledger (the old one is kept aside)")
    ap.add_argument("--every", type=int, default=60, help="run: seconds between checks")
    ap.add_argument("--until", default="15:30", help="run: stop watching at this IST time")
    a = ap.parse_args(argv)
    if a.cmd == "schedule-status":
        print(schedule_text())
        return 0
    return {"run": run, "preflight": preflight, "install-schedule": install_schedule,
            "uninstall-schedule": uninstall_schedule, "replay": replay}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
