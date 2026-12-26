#!/usr/bin/env python3
"""Offline tests for the NIFTY options paper-trading skills. Standard library only.

    python3 -m unittest discover -s tests -v      # from the nifty-trader folder

No network and no credentials: the Dhan client serves saved responses from
tests/fixtures/dhan (real Oct 19 and Oct 22 2026 sessions) and state goes to a temp folder.
"""

import atexit
import datetime
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures", "dhan")
sys.dont_write_bytecode = True
HOME = tempfile.mkdtemp(prefix="nifty-test-")
atexit.register(shutil.rmtree, HOME, True)
os.environ["NIFTY_TRADER_HOME"] = HOME
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
os.environ["DHAN_FIXTURES"] = FIX
os.environ["TELEGRAM_CREDENTIALS"] = os.path.join(HOME, "no-telegram.json")   # tests never message your chat
os.environ.pop("DHAN_RECORD", None)
sys.path.insert(0, os.path.join(ROOT, "lib"))
import niftyopt as N  # noqa: E402


def load(skill, name):
    spec = importlib.util.spec_from_file_location("t_" + name, os.path.join(ROOT, "skills", skill, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


entry = load("trader-entry", "entry")
exitp = load("trader-exit", "exit")
size = load("trader-budget", "size")
check = load("trader-risk", "check")
paper = load("trader-broker", "paper")
tm = load("trader-timemachine", "timemachine")
sys.path.insert(0, os.path.join(ROOT, "skills", "trader-analysis"))
ta = load("trader-analysis", "ta")
sys.modules["ta"] = ta
an = load("trader-analysis", "analyze")
alerts = load("trader-alerts", "alerts")
lvl = load("trader-level", "level")
sys.path.insert(0, os.path.join(ROOT, "skills", "trader-liquidity"))
sw = load("trader-liquidity", "sweep")
liq = load("trader-liquidity", "liquidity")

D = datetime.date(2026, 10, 22)
CFG = dict(N.DEFAULTS)


def bars(closes, day=D, start="09:15", step=5, spread=5.0):
    t = datetime.datetime.combine(day, N.parse_hhmm(start))
    out = []
    for c in closes:
        out.append({"t": t, "o": c, "h": c + spread, "l": c - spread, "c": c, "v": 0, "oi": 0})
        t += datetime.timedelta(minutes=step)
    return out


def at(hhmm, day=D):
    return datetime.datetime.combine(day, N.parse_hhmm(hhmm))


ENTRY = {"day": "2026-10-22", "time": "2026-10-22 10:25:00", "bar": "2026-10-22 10:20:00", "setup": "orb",
         "side": "CE", "spot": 22726.10, "level": 22697.55,
         "or": {"high": 22697.55, "low": 22557.95, "mid": 22627.75, "minutes": 15}, "interval": 5,
         "contract": {"expiry": "2026-10-27", "strike": 22750, "side": "CE", "security_id": 51342,
                      "name": "NIFTY 27 OCT 22750 CE", "lot_size": 65, "strike_choice": "ATM"},
         "premium": {"entry": 162.6, "ltp": 162.6, "bid": None, "ask": None, "iv": None, "delta": 0.5,
                     "source": "replay"}, "mode": "replay"}


class Guard(unittest.TestCase):
    def test_order_paths_refused(self):
        dh = N.Dhan()
        for p in ("/orders", "/super/orders", "/orders/slicing", "/killswitch", "/positions", "/positions/convert",
                  "/fundlimit", "/alerts/orders", "/RenewToken", "/marketfeed/ltp/../../orders"):
            with self.assertRaises(N.DhanError, msg=p):
                dh.post(p, {})

    def test_no_order_code_in_skills(self):
        bad = ("/orders", "place_order", "placeorder", "super/orders", "killswitch", "alpaca", "sandbox.dhan")
        for dirpath, _, files in os.walk(os.path.join(ROOT, "skills")):
            for f in files:
                if f.endswith(".py"):
                    with open(os.path.join(dirpath, f)) as fh:
                        text = fh.read().lower()
                    for b in bad:
                        self.assertNotIn(b, text, "%s mentions %s" % (f, b))


class Calendar(unittest.TestCase):
    def test_holidays_and_sessions(self):
        self.assertFalse(N.trading_day(datetime.date(2026, 10, 20))[0])      # Dussehra
        self.assertFalse(N.trading_day(datetime.date(2026, 10, 24))[0])      # Saturday
        self.assertTrue(N.trading_day(datetime.date(2026, 2, 1))[0])         # Budget Sunday
        self.assertTrue(N.trading_day(datetime.date(2026, 3, 20))[0])        # was wrongly listed before
        st = N.market_status(at("09:00"))
        self.assertEqual(st["phase"], "pre-open")
        self.assertTrue(N.market_status(at("10:00"))["open"])
        self.assertEqual(N.market_status(at("15:30"))["phase"], "closed")

    def test_weekly_expiries_move_before_holidays(self):
        e = N.weekly_expiry_days(datetime.date(2026, 10, 1), datetime.date(2026, 11, 30))
        for d in ("2026-10-06", "2026-10-13", "2026-10-19", "2026-10-27", "2026-11-03", "2026-11-09", "2026-11-23"):
            self.assertIn(datetime.date.fromisoformat(d), e)
        self.assertNotIn(datetime.date(2026, 10, 20), e)


class Options(unittest.TestCase):
    def test_strikes(self):
        self.assertEqual(N.pick_strike(22687.65, "CE", "ATM"), 22700)
        self.assertEqual(N.pick_strike(22687.65, "CE", "ITM1"), 22650)
        self.assertEqual(N.pick_strike(22687.65, "PE", "ITM1"), 22750)
        self.assertEqual(N.pick_strike(22687.65, "CE", "OTM2"), 22800)
        self.assertEqual(N.pick_strike(22687.65, "PE", "OTM2"), 22600)
        with self.assertRaises(N.NiftyError):
            N.strike_offset("DEEP", "CE")

    def test_expiry_roll(self):
        exps = [datetime.date(2026, 10, 27), datetime.date(2026, 11, 3)]
        self.assertEqual(N.pick_expiry(exps, datetime.date(2026, 10, 23)), exps[0])
        self.assertEqual(N.pick_expiry(exps, exps[0], True), exps[1])
        self.assertEqual(N.pick_expiry(exps, exps[0], False), exps[0])

    def test_ticks_and_contracts(self):
        self.assertEqual(N.tick_down(113.82), 113.8)
        self.assertEqual(N.tick_up(260.21), 260.25)
        self.assertEqual(N.tick_down(113.80), 113.8)
        self.assertEqual(N.parse_contract("22700ce"), (22700.0, "CE"))
        self.assertEqual(N.parse_contract("NIFTY 22700 PUT"), (22700.0, "PE"))
        self.assertEqual(N.contract_name(datetime.date(2026, 10, 27), 22750, "CE"), "NIFTY 27 OCT 22750 CE")

    def test_bar_exit(self):
        b = {"o": 100, "h": 110, "l": 90, "c": 100}
        self.assertEqual(N.bar_exit(b, 95, 120), ("stop", 95))
        self.assertEqual(N.bar_exit(b, 85, 105), ("target", 105))
        self.assertEqual(N.bar_exit(b, 95, 105), ("stop", 95))                  # both: the stop
        self.assertEqual(N.bar_exit({"o": 80, "h": 85, "l": 78, "c": 82}, 90, 120), ("stop", 80))  # gap
        self.assertIsNone(N.bar_exit(b, 80, 120))

    def test_charges(self):
        c = N.charges(10000, 12000, CFG)
        self.assertGreater(c, 40)       # two orders of brokerage plus taxes
        self.assertLess(c, 80)


class Signal(unittest.TestCase):
    # 9:15, 9:20, 9:25 make the range 95..115 (closes 100, 110, 105 +/- 5)
    RANGE = [100, 110, 105]

    def test_building_then_waiting(self):
        b = bars(self.RANGE + [108])
        self.assertEqual(N.signal(b, at("09:25"), CFG, 5, 15)["status"], "building")
        s = N.signal(b, at("09:35"), CFG, 5, 15)
        self.assertEqual(s["status"], "waiting")
        self.assertEqual((s["up"], s["down"]), (115, 95))

    def test_ce_and_pe_triggers(self):
        s = N.signal(bars(self.RANGE + [108, 116]), at("09:45"), CFG, 5, 15)
        self.assertEqual((s["status"], s["side"], s["spot"]), ("triggered", "CE", 116))
        self.assertEqual(s["time"], at("09:40"))
        s = N.signal(bars(self.RANGE + [94]), at("09:40"), CFG, 5, 15)
        self.assertEqual((s["status"], s["side"]), ("triggered", "PE"))
        s = N.signal(bars(self.RANGE + [94, 116]), at("09:45"), CFG, 5, 15, side="ce")
        self.assertEqual((s["status"], s["side"]), ("triggered", "CE"))

    def test_wick_and_open_bar_do_not_trigger(self):
        b = bars(self.RANGE + [112])
        b[-1]["h"] = 130                      # a wick far above the range
        self.assertEqual(N.signal(b, at("09:40"), CFG, 5, 15)["status"], "waiting")
        b = bars(self.RANGE + [120])           # 9:30 bar still forming at 9:33
        self.assertEqual(N.signal(b, at("09:33"), CFG, 5, 15)["status"], "waiting")

    def test_window_and_closed_days(self):
        cfg = dict(CFG, no_entries_after="09:35")
        s = N.signal(bars(self.RANGE + [108, 116]), at("10:00"), cfg, 5, 15)
        self.assertEqual(s["status"], "expired")
        self.assertEqual(N.signal([], at("10:00", datetime.date(2026, 10, 20)), CFG, 5, 15)["status"], "closed")

    def test_level_setup(self):
        s = N.signal(bars([100, 101, 99, 102, 98]), at("09:45"), CFG, 5, 15, above=101.5)
        self.assertEqual((s["status"], s["side"], s["setup"]), ("triggered", "CE", "level"))


class Exit(unittest.TestCase):
    def test_default_plan(self):
        p = exitp.plan(ENTRY, CFG)
        self.assertEqual((p["entry"], p["stop"], p["target"]), (162.6, 113.8, 260.2))
        self.assertEqual(p["spot_stop"], 22627.75)
        self.assertEqual(p["rr"], 2.0)

    def test_delta_and_refusals(self):
        p = exitp.plan(ENTRY, CFG, stop="delta")
        self.assertAlmostEqual(p["stop"], N.tick_down(162.6 - 0.5 * (22726.10 - 22627.75)))
        with self.assertRaises(exitp.ExitError):
            exitp.plan(ENTRY, CFG, stop="price", price=170)
        with self.assertRaises(exitp.ExitError):
            exitp.plan(ENTRY, CFG, spot_stop="22800")          # above the spot for a CE
        with self.assertRaises(exitp.ExitError):
            exitp.plan(ENTRY, CFG, target=150)
        e = json.loads(json.dumps(ENTRY))
        e["premium"].update({"bid": 150.0, "ask": 162.6})
        with self.assertRaises(exitp.ExitError):
            exitp.plan(e, CFG, stop="price", price=150)        # inside twice the spread


def plan_rec(**over):
    rec = json.loads(json.dumps(ENTRY))
    rec["plan"] = exitp.plan(ENTRY, CFG)
    rec.update(over)
    return rec


def ledger(cash=200000):
    return {"capital": cash, "cash": cash, "positions": [], "trades": []}


class Budget(unittest.TestCase):
    def test_one_lot_by_max_loss(self):
        order, limits, _ = size.size(plan_rec(), CFG, ledger(), D)
        self.assertEqual((order["lots"], order["qty"], order["decided_by"]), (1, 65, "max loss per trade"))
        self.assertTrue(order["paper"])
        self.assertEqual(order["action"], "BUY")

    def test_refuses_when_one_lot_is_too_much(self):
        with self.assertRaises(size.SizeError):
            size.size(plan_rec(), dict(CFG, max_loss_per_trade=2000), ledger(), D)
        with self.assertRaises(size.SizeError):
            size.size(plan_rec(), CFG, ledger(cash=5000), D)

    def test_more_room_more_lots(self):
        cfg = dict(CFG, max_loss_per_trade=20000, daily_loss_limit=50000, max_premium_outlay=40000)
        order, _, _ = size.size(plan_rec(), cfg, ledger(), D)
        self.assertEqual((order["lots"], order["decided_by"]), (3, "premium outlay"))


class Risk(unittest.TestCase):
    def setUp(self):
        self.order, _, _ = size.size(plan_rec(), CFG, ledger(), D)

    def test_pass(self):
        v, blocks, warns, nums = check.check(self.order, CFG, ledger(), at("10:25"))
        self.assertEqual(v, "PASS", blocks)

    def blocked(self, order=None, led=None, now=None, cfg=None, fresh=None):
        v, blocks, _, _ = check.check(order or self.order, cfg or CFG, led or ledger(), now or at("10:25"), fresh)
        self.assertEqual(v, "BLOCK")
        return " | ".join(blocks)

    def test_scope(self):
        for k, val in (("action", "SELL"), ("underlying", "BANKNIFTY"), ("paper", False), ("instrument", "OPTSTK")):
            o = dict(self.order, **{k: val})
            self.assertIn("scope", self.blocked(o))

    def test_time(self):
        self.assertIn("time", self.blocked(now=at("09:20")))
        self.assertIn("no entries after", self.blocked(now=at("14:45")))
        self.assertIn("not open", self.blocked(now=at("10:25", datetime.date(2026, 10, 24))))

    def test_archived_session_applies_only_to_replay(self):
        now = at("10:25")
        archived = (at("12:00"), at("15:30"))
        live = dict(self.order, mode="live")
        replay = dict(self.order, mode="replay")
        self.assertEqual(check.check(live, CFG, ledger(), now, replay_session=archived)[0], "PASS")
        verdict, blocks, _, _ = check.check(replay, CFG, ledger(), now, replay_session=archived)
        self.assertEqual(verdict, "BLOCK")
        self.assertTrue(any("outside the archived session" in block for block in blocks))

    def test_daily_and_duplicates(self):
        led = ledger()
        led["trades"] = [{"entry_time": "2026-10-22 09:40:00", "exit_time": "2026-10-22 10:00:00", "pnl": -6000.0}]
        self.assertIn("daily_loss_limit", self.blocked(led=led))
        led = ledger()
        led["positions"] = [{"security_id": 51342, "entry": 150, "stop": 120, "qty": 65,
                             "entry_time": "2026-10-22 09:40:00", "order_id": "x"}]
        self.assertIn("duplicate", self.blocked(led=led))

    def test_fresh_price_and_spread(self):
        self.assertIn("max loss", self.blocked(fresh={"bid": 185.0, "ask": 186.0}))
        self.assertIn("spread", self.blocked(fresh={"bid": 150.0, "ask": 163.0}))


class Broker(unittest.TestCase):
    def test_close_math(self):
        led = ledger()
        order, _, _ = size.size(plan_rec(), CFG, led, D)
        v = {"at": "2026-10-22 10:25:00"}
        pos = paper._fill_record(order, 162.6, at("10:25"), "yes", CFG, v)
        led["cash"] -= 162.6 * 65 + pos["entry_charges"]
        led["positions"].append(pos)
        t = paper.close_position(led, pos, 260.2, at("11:30"), "target", CFG)
        self.assertEqual(t["r"], 2.0)
        self.assertAlmostEqual(t["pnl"], (260.2 - 162.6) * 65 - pos["entry_charges"] - t["exit_charges"], places=2)
        self.assertFalse(led["positions"])
        self.assertAlmostEqual(led["cash"], 200000 + t["pnl"], places=2)


class Ledger(unittest.TestCase):
    def test_locked_writers_do_not_lose_updates(self):
        code = ("import sys, time; sys.path.insert(0, %r); import niftyopt as N\n"
                "cfg = N.config()\n"
                "with N.ledger_lock(False):\n"
                "    led = N.load_ledger(cfg)\n"
                "    time.sleep(0.4)\n"
                "    led['positions'].append({'pos_id': sys.argv[1]})\n"
                "    N.save_ledger(led)\n") % os.path.join(ROOT, "lib")
        home = tempfile.mkdtemp(prefix="nifty-lock-")
        env = dict(os.environ, NIFTY_TRADER_HOME=home)
        procs = [subprocess.Popen([sys.executable, "-c", code, name], env=env) for name in ("A", "B")]
        for pr in procs:
            self.assertEqual(pr.wait(), 0)
        with open(os.path.join(home, "ledger.json")) as fh:
            ids = sorted(x["pos_id"] for x in json.load(fh)["positions"])
        shutil.rmtree(home, True)
        self.assertEqual(ids, ["A", "B"])


class FakeSeries:
    """Strike 100-wide grid; premium of strike k at bar i = base[i] + (atm - k) / 10."""

    def __init__(self, day, closes):
        self.day = day
        self.closes = closes

    def bar(self, side, strike, t, code):
        i = int((t - at("09:15", self.day)).total_seconds() // 300)
        if not 0 <= i < len(self.closes):
            return None
        c = self.closes[i]
        return {"t": t, "o": c, "h": c + 1, "l": c - 1, "c": c, "k": strike}


class TimeMachine(unittest.TestCase):
    def rule(self, **kw):
        r = {"side": "both", "strike": "ATM", "stop_pct": 30, "target_pct": 60, "spot_stop": "none",
             "or_minutes": 15, "slip_pct": 0, "roll": True, "expiry_days": set(), "lot": 65}
        r.update(kw)
        return r

    def test_target_and_stop(self):
        ib = bars([100, 110, 105, 108, 116] + [116] * 70)
        prem = [100.0] * 5 + [120, 140, 159, 170] + [170] * 66
        r = tm.replay_day(D, ib, FakeSeries(D, prem), CFG, self.rule())
        self.assertEqual((r["side"], r["reason"]), ("CE", "target"))
        self.assertAlmostEqual(r["r"], 2.0, places=2)
        prem = [100.0] * 5 + [90, 80, 71, 60] + [60] * 66
        r = tm.replay_day(D, ib, FakeSeries(D, prem), CFG, self.rule())
        self.assertEqual(r["reason"], "stop")
        self.assertAlmostEqual(r["r"], -1.0, places=2)

    def test_time_exit_and_no_trigger(self):
        ib = bars([100, 110, 105, 108, 116] + [116] * 70)
        r = tm.replay_day(D, ib, FakeSeries(D, [100.0] * 75), CFG, self.rule())
        self.assertEqual((r["reason"], r["out"]), ("time", at("15:15")))
        r = tm.replay_day(D, bars([100, 110, 105] + [105] * 72), FakeSeries(D, [100.0] * 75), CFG, self.rule())
        self.assertEqual(r["skip"], "no trigger")

    def test_summary(self):
        res = [{"day": D, "side": "CE", "r": r, "rupees_per_lot": r * 1000, "reason": "x"} for r in [2, -1, -1, 2, -1] * 5]
        s = tm.summarize(res, 1000, 20)
        self.assertEqual(s["trades"], 25)
        self.assertAlmostEqual(s["avg_r"], 0.2)
        self.assertIn("verdict", s)


class Alerts(unittest.TestCase):
    def test_evaluate(self):
        al = [{"id": "a", "type": "spot_above", "level": 22800},
              {"id": "b", "type": "premium_below", "level": 120, "contract": {"security_id": 51342}},
              {"id": "c", "type": "time", "at": "15:10", "day": "2026-10-22"},
              {"id": "d", "type": "spot_below", "level": 22500, "rung": {"at": "x"}}]
        rings = alerts.evaluate(al, {"spot": 22810, 51342: 125}, at("15:12"))
        self.assertEqual(sorted(x[0]["id"] for x in rings), ["a", "c"])


def ohlc(rows, day=D, start="09:15"):
    t = datetime.datetime.combine(day, N.parse_hhmm(start))
    out = []
    for o, h, l, c in rows:
        out.append({"t": t, "o": o, "h": h, "l": l, "c": c, "v": 0, "oi": 0})
        t += datetime.timedelta(minutes=5)
    return out


PRIOR = {"prev_day": "2026-10-21", "o": 1000.0, "h": 1150.0, "l": 950.0, "c": 1100.0, "avg_range": 20.0}
A_DAY = [(1050, 1060, 1045, 1055), (1090, 1106, 1088, 1104), (1104, 1121, 1103, 1120)] + [(1120, 1125, 1115, 1121)] * 40
B_DAY = [(1050, 1060, 1045, 1055), (1090, 1106, 1088, 1104), (1106, 1107, 1090, 1091)] + [(1091, 1095, 1085, 1090)] * 40


class Playbook(unittest.TestCase):
    def test_setup_a_two_candles(self):
        s = N.pdh_scan(ohlc(A_DAY), at("09:31"), PRIOR, CFG)
        self.assertEqual((s["status"], s["setup"], s["side"], s["spot"]), ("triggered", "A", "CE", 1120))
        self.assertEqual((s["stop"], s["target"], s["dist"]), (1080, 1180, 40))      # stop widened to 40
        self.assertEqual(s["time"], at("09:30"))

    def test_setup_b_trap_and_filters(self):
        s = N.pdh_scan(ohlc(B_DAY), at("09:31"), PRIOR, CFG)
        self.assertEqual((s["status"], s["setup"], s["side"], s["spot"], s["stop"]), ("triggered", "B", "PE", 1091, 1131))
        self.assertEqual(N.pdh_scan(ohlc(B_DAY), at("09:31"), PRIOR, CFG, setups=("A",))["status"], "waiting")
        narrow = dict(PRIOR, c=1030.0)
        self.assertEqual(N.pdh_scan(ohlc(A_DAY), at("09:31"), narrow, CFG)["status"], "no-trade")
        wick = dict(CFG, levels="wick")                                               # PDH 1150: no break
        self.assertEqual(N.pdh_scan(ohlc(A_DAY), at("09:31"), PRIOR, wick)["status"], "waiting")

    def test_range_and_attempt_limits_switch_off(self):
        narrow = dict(PRIOR, c=1030.0)
        off = N.pdh_scan(ohlc(A_DAY), at("09:31"), narrow, dict(CFG, pdh_min_range=0))
        self.assertEqual(off["status"], "waiting")                                   # scanned (it gaps above PDH)
        fail = [(1090, 1105, 1089, 1103), (1103, 1104, 1095, 1098)]                # a cross, then back inside (no 60/20)
        bars_ = ohlc([(1090, 1095, 1085, 1090)] + fail * 2 + [(1098, 1105, 1097, 1103), (1103, 1121, 1102, 1120)])
        third = lambda m: N.level_signal(bars_, 0, 1100, 1000, 20, {}, ("A", "B"), max_attempts=m)[0]
        self.assertIsNone(third(2))
        s = third(0)
        self.assertEqual((s["setup"], s["side"], s["spot"], s["attempt"]), ("A", "CE", 1120, 3))

    def test_large_candle_enters_on_candle_one(self):
        rows = [(1050, 1060, 1045, 1055), (1056, 1110, 1055, 1108)] + [(1108, 1112, 1104, 1109)] * 40
        s = N.pdh_scan(ohlc(rows), at("09:26"), PRIOR, CFG)
        self.assertEqual((s["setup"], s["spot"], s["bar"]), ("A", 1108, at("09:20")))

    def test_taken_stale_and_cutoff(self):
        bars_ = ohlc(A_DAY)
        s = N.pdh_scan(bars_, at("09:45"), PRIOR, CFG)
        self.assertEqual(s["status"], "waiting")
        self.assertEqual(s["skipped"][0]["setup"], "A")
        s = N.pdh_scan(bars_, at("10:00"), PRIOR, CFG, taken={"2026-10-22 09:30:00": None})
        self.assertEqual(s["status"], "in-trade")
        s = N.pdh_scan(bars_, at("10:00"), PRIOR, CFG, taken={"2026-10-22 09:30:00": "2026-10-22 09:50:00"})
        self.assertEqual((s["status"], s["skipped"]), ("waiting", []))
        late = dict(CFG, pdh_last_entry="09:25")
        self.assertEqual(N.pdh_scan(bars_, at("09:40"), PRIOR, late)["status"], "expired")

    def test_win_gate(self):
        led = ledger()
        self.assertIsNone(N.win_gate(led, D, CFG))
        lost = {"setup": "A", "entry_time": "2026-10-22 09:30:00", "pnl": -1900.0, "name": "x"}
        won = dict(lost, pnl=1500.0)
        led["trades"] = [lost]
        self.assertIn("trade 1 lost", N.win_gate(led, D, CFG))
        led["trades"] = [won]
        self.assertIsNone(N.win_gate(led, D, CFG))
        led["trades"] = [won, dict(won, entry_time="2026-10-22 10:30:00")]
        self.assertIn("2 playbook trades", N.win_gate(led, D, CFG))
        led["trades"] = [dict(lost, setup="orb")]
        self.assertIsNone(N.win_gate(led, D, CFG))
        led = ledger()
        led["positions"] = [dict(won, pos_id="p")]
        self.assertIn("still open", N.win_gate(led, D, CFG))

    def test_option_at_spot(self):
        ib = {"o": 120, "h": 200, "l": 100, "c": 150}
        ob = {"o": 30, "h": 60, "l": 10, "c": 40}
        self.assertEqual(N.option_at_spot(ob, ib, 110, "CE"), 15)      # CE stop below: 10% up the bar, 10% up the option
        self.assertEqual(N.option_at_spot(ob, ib, 150, "PE"), 35)      # PE stop above: halfway, the PE halfway down
        self.assertEqual(N.option_at_spot(ob, dict(ib, o=90), 110, "CE"), 30)      # opened through the stop


PB_ENTRY = dict(ENTRY, setup="A", side="CE", spot=1120.0, spot_stop=1080.0, spot_target=1180.0, dist=40.0,
                level=1100.0, level_key="hi", attempt=1, time="2026-10-22 09:30:00", bar="2026-10-22 09:25:00",
                premium={"entry": 100.0, "ltp": 100.0, "bid": None, "ask": None, "delta": 0.5, "source": "replay"})


def pb_plan(**over):
    rec = json.loads(json.dumps(PB_ENTRY))
    rec["plan"] = exitp.plan(PB_ENTRY, CFG, **over)
    return rec


class PlaybookOrders(unittest.TestCase):
    def test_exit_plan(self):
        p = exitp.plan(PB_ENTRY, CFG)
        self.assertEqual((p["stop_on"], p["stop"], p["target"], p["rr"]), ("spot", 80.0, 130.0, 1.5))
        self.assertEqual((p["spot_stop"], p["spot_target"], p["be_level"], p["flat_by"]), (1080.0, 1180.0, 1150.0, "14:00"))
        self.assertIsNone(exitp.plan(PB_ENTRY, CFG, breakeven=0)["be_level"])
        self.assertEqual(exitp.plan(PB_ENTRY, CFG, stop="pct")["stop_on"], "premium")
        with self.assertRaises(exitp.ExitError):
            exitp.plan(ENTRY, CFG, stop="pct", breakeven=0.5)                         # breakeven sits on NIFTY

    def test_budget_one_lot(self):
        order, _, _ = size.size(pb_plan(), dict(CFG, max_loss_per_trade=20000), ledger(), D)
        self.assertEqual((order["lots"], order["decided_by"], order["setup"], order["stop_on"]),
                         (1, "playbook lots", "A", "spot"))
        self.assertEqual((order["be_level"], order["spot_entry"]), (1150.0, 1120.0))

    def test_risk_window_and_gate(self):
        order, _, _ = size.size(pb_plan(), CFG, ledger(), D)
        v, blocks, _, _ = check.check(order, CFG, ledger(), at("09:35"))
        self.assertEqual(v, "PASS", blocks)
        o2 = dict(order, signal_time="2026-10-27 12:25:00")
        v, blocks, _, _ = check.check(o2, CFG, ledger(), at("12:30", datetime.date(2026, 10, 27)))
        self.assertIn("after 12:00 IST (expiry day)", " ".join(blocks))
        led = ledger()
        led["trades"] = [{"setup": "B", "entry_time": "2026-10-22 09:20:00", "exit_time": "2026-10-22 09:25:00",
                          "pnl": -1500.0, "name": "x"}]
        v, blocks, _, _ = check.check(order, CFG, led, at("09:35"))
        self.assertIn("win-gate", " ".join(blocks))

    def test_ask_drift_keeps_the_playbook_rr(self):
        order, _, _ = size.size(pb_plan(), CFG, ledger(), D)
        v, blocks, _, nums = check.check(order, CFG, ledger(), at("09:35"), {"bid": 100.0, "ask": 100.05, "ltp": 100.0})
        self.assertEqual(v, "PASS", blocks)
        self.assertEqual(nums["rr"], 1.5)
        lv = paper.anchor_spot_order(order, 102.0, 1125.0, CFG)                  # filled 2 points higher, NIFTY 5 higher
        self.assertEqual(lv["target"], 132.0)                                     # still +30 over the fill
        self.assertEqual(lv["stop"], N.tick_down(102.0 - 0.5 * (1125.0 - 1080.0)))
        with self.assertRaises(paper.BrokerError):
            paper.anchor_spot_order(order, 90.0, 1079.0, CFG)                     # NIFTY already through the stop

    def walk(self, ibars, obars, trail=None, buffer=0):
        order, _, _ = size.size(pb_plan(), CFG, ledger(), D)
        pos = paper._fill_record(dict(order, trail=trail, trail_buffer=buffer), 100.0, at("09:30"), "yes", CFG, {"at": "x"})
        with mock.patch.object(N, "option_bars", lambda *a, **k: obars), \
                mock.patch.object(N, "index_bars", lambda *a, **k: ibars):
            return paper._bar_walk(None, pos, at("14:30"), CFG)

    def test_paper_breakeven_target_and_stop(self):
        flat = [(1125, 1128, 1122, 1125)] * 60
        # 09:30 bar touches the halfway level 1150; 09:35 comes back to the entry 1120: breakeven
        ib = ohlc([(0, 0, 0, 0)] * 3 + [(1121, 1152, 1118, 1148), (1148, 1149, 1115, 1117)] + flat)
        ob = ohlc([(0, 0, 0, 0)] * 3 + [(100, 120, 99, 118), (118, 119, 96, 97)] + [(97, 98, 96, 97)] * 60)
        hit, _, state = self.walk(ib, ob)
        self.assertEqual((hit[0], hit[2]), ("breakeven", at("09:40")))
        self.assertTrue(state["armed"])
        self.assertAlmostEqual(hit[1], 96 + (1120 - 1115) / 34 * 23, places=1)
        # the option trades through the resting target first
        ob2 = ohlc([(0, 0, 0, 0)] * 3 + [(100, 131, 99, 128)] + [(128, 129, 127, 128)] * 60)
        self.assertEqual(self.walk(ib, ob2)[0][:2], ("target", 130.0))
        # NIFTY touches the original stop before the halfway mark
        ib3 = ohlc([(0, 0, 0, 0)] * 3 + [(1121, 1124, 1078, 1080)] + flat)
        ob3 = ohlc([(0, 0, 0, 0)] * 3 + [(100, 101, 79, 80)] + [(80, 81, 79, 80)] * 60)
        self.assertEqual(self.walk(ib3, ob3)[0][0], "stop")
        # nothing happens: out at 14:00
        ib4 = ohlc([(1125, 1128, 1122, 1125)] * 75)
        ob4 = ohlc([(100, 101, 99, 100)] * 75)
        self.assertEqual(self.walk(ib4, ob4)[0][:3:2], ("time", at("14:00")))

    def test_paper_trail_after_breakeven(self):
        flat = [(1125, 1128, 1122, 1125)] * 60
        # 09:30 touches breakeven 1150 (stop -> 1120, then the bar's low 1118 is below it); 09:35 runs on (stop -> 1140);
        # 09:40 dips to 1138: out on the trail. The option traded through the 130 target on the way: ignored when trailing.
        ib = ohlc([(0, 0, 0, 0)] * 3 + [(1121, 1152, 1118, 1148), (1148, 1165, 1140, 1160), (1160, 1162, 1138, 1139)] + flat)
        ob = ohlc([(0, 0, 0, 0)] * 3 + [(100, 120, 99, 118), (118, 140, 116, 138), (138, 139, 125, 126)] +
                  [(126, 127, 125, 126)] * 60)
        hit, _, state = self.walk(ib, ob, trail="candle")
        self.assertEqual((hit[0], hit[2], state["stop_spot"]), ("trail", at("09:45"), 1140))
        self.assertEqual(paper.stop_text(dict(spot_entry=1120, stop_on="spot"), state), "stop NIFTY 1,140.00 (trailing)")
        self.assertEqual(self.walk(ib, ob)[0][0], "target")                    # without the trail: the resting target
        hit, _, state = self.walk(ib, ob, trail="candle", buffer=5)             # 5 pts of space: 1135, the 1138 dip holds
        self.assertEqual((hit[0], hit[2], state["stop_spot"]), ("trail", at("09:50"), 1135))
        # the ATR trail on the broker: 1.5 ATR(5m) under the best NIFTY price, ATR as ta.atr computes it
        ib = ohlc([(1120, 1123, 1117, 1120)] * 3 + [(1121, 1152, 1118, 1148), (1148, 1175, 1146, 1172),
                                                     (1172, 1173, 1150, 1152)] + flat)
        ob = ohlc([(100, 101, 99, 100)] * 3 + [(100, 120, 99, 118), (118, 131, 117, 130), (130, 131, 118, 119)] +
                  [(119, 120, 118, 119)] * 60)
        hit, _, state = self.walk(ib, ob, trail="atr")
        self.assertEqual((hit[0], hit[2]), ("trail", at("09:45")))
        self.assertAlmostEqual(state["stop_spot"], 1175 - 1.5 * ta.atr(ib)[4], places=6)
        pl = exitp.plan(PB_ENTRY, CFG, trail="candle")
        self.assertEqual(pl["trail"], "candle")
        self.assertTrue(pl["target_rule"].startswith("no resting target"))
        with self.assertRaises(exitp.ExitError):
            exitp.plan(PB_ENTRY, CFG, breakeven=0, trail="candle")             # the trail starts at breakeven
        self.assertEqual((exitp.plan(PB_ENTRY, CFG, trail="atr")["trail"], exitp.plan(PB_ENTRY, CFG, trail="atr")["trail_atr"]),
                         ("atr", 1.5))


def walk_days(n=40, seed=7, start=datetime.date(2026, 8, 3), with_fut=False):
    """Deterministic random-walk sessions of 75 five-minute bars."""
    import random
    rnd = random.Random(seed)
    days, fut, p, oi = {}, {}, 22000.0, 1.0e7
    d = start
    while len(days) < n:
        if d.weekday() < 5:
            bars, fb = [], []
            t = datetime.datetime.combine(d, N.OPEN)
            for _ in range(75):
                o = p
                c = o + rnd.gauss(0, 12)
                h, l_ = max(o, c) + abs(rnd.gauss(0, 6)), min(o, c) - abs(rnd.gauss(0, 6))
                bars.append({"t": t, "o": o, "h": h, "l": l_, "c": c})
                oi += rnd.gauss(0, 2e4)
                fb.append({"t": t, "o": o + 20, "h": h + 20, "l": l_ + 20, "c": c + 20, "v": 1e5 + rnd.random() * 1e5, "oi": oi})
                p = c
                t += datetime.timedelta(minutes=5)
            days[d], fut[d] = bars, fb
        d += datetime.timedelta(days=1)
    return (days, fut) if with_fut else days


class Analysis(unittest.TestCase):
    def test_swings_known_two_bars_later(self):
        b = ohlc([(10, 11, 9, 10), (10, 12, 9, 11), (11, 15, 10, 14), (14, 14, 12, 13), (13, 13, 11, 12), (12, 13, 11, 12)])
        hs = [x for x in ta.swings(b, 2) if x["kind"] == "H"]
        self.assertEqual([(x["i"], x["price"], x["known"]) for x in hs], [(2, 15, 4)])

    def test_bos_then_choch(self):
        rows = [(100, 102, 99, 101), (101, 105, 100, 104), (104, 110, 103, 108), (108, 109, 104, 105), (105, 106, 101, 102),
                (102, 104, 98, 99), (99, 101, 96, 97), (97, 112, 97, 111),     # breaks the 110 swing high: BOS up
                (111, 113, 108, 109), (109, 110, 104, 105), (105, 106, 100, 101), (101, 102, 93, 94)]   # closes under the 96 low
        b = ohlc(rows)
        ev, trend = ta.structure(b, ta.swings(b, 2))
        self.assertEqual([(e["kind"], e["dir"]) for e in ev][:2], [("BOS", "up"), ("CHoCH", "down")])
        self.assertEqual(trend, "down")

    def test_fvg_states(self):
        b = ohlc([(100, 101, 99, 100), (100, 110, 100, 109), (109, 115, 104, 114), (114, 116, 112, 115)])
        z = ta.fvgs(b, [5.0] * len(b))
        self.assertEqual((z[0]["dir"], z[0]["bottom"], z[0]["top"], z[0]["state"]), ("bull", 101, 104, "open"))
        b2 = b + ohlc([(115, 115, 103, 104)], start="09:35")
        self.assertEqual(ta.fvgs(b2, [5.0] * len(b2))[0]["state"], "touched")
        b3 = b + ohlc([(115, 115, 100, 101)], start="09:35")
        self.assertEqual(ta.fvgs(b3, [5.0] * len(b3))[0]["state"], "filled")

    def test_order_block_from_displacement(self):
        rows = [(98, 100, 97, 99), (99, 101, 98, 100), (100, 104, 99, 103), (103, 108, 102, 107),   # swing high 108
                (107, 107, 101, 102), (102, 103, 98, 99), (99, 100, 97, 98),                        # last bearish: 97-100
                (98, 121, 98, 120), (120, 122, 118, 121)]                                           # displacement breaks 108
        b = ohlc(rows)
        atrs = [6.0] * len(b)
        ev, _ = ta.structure(b, ta.swings(b, 2))
        obs = ta.order_blocks(b, ev, atrs)
        self.assertTrue(obs)
        self.assertEqual((obs[-1]["dir"], obs[-1]["top"], obs[-1]["bottom"]), ("bull", 100, 97))

    def test_double_bottom_fails_on_a_close_below_both_lows(self):
        rows = [(110, 112, 108, 109), (109, 110, 104, 105), (105, 106, 100, 101), (101, 106, 101, 105),
                (105, 112, 104, 111), (111, 115, 110, 114), (114, 114, 106, 107), (107, 108, 103, 104),
                (104, 106, 100.05, 102), (102, 107, 101, 106), (106, 109, 104, 108), (108, 108, 96, 97),
                (97, 99, 95, 96)]
        b = ohlc(rows)
        db = [p for p in ta.patterns(b, ta.swings(b, 2), ta.atr(b), window=48) if p["name"] == "double bottom"]
        self.assertTrue(db)
        self.assertTrue(db[0]["failed"])
        self.assertIn("failed", db[0]["detail"])

    def test_outcomes(self):
        datr = 100.0                                         # u = 25, b = 5, p = 12
        base = [(100, 101, 99, 100)]
        hold = ohlc(base + [(100, 112, 100, 111), (111, 130, 110, 128)])
        self.assertEqual(ta.outcome("R", hold, 0, 105, datr)[0], "hold")
        fail = ohlc(base + [(100, 112, 100, 111), (111, 112, 100, 101)])
        self.assertEqual(ta.outcome("R", fail, 0, 105, datr)[0], "fail")
        rej = ohlc(base + [(100, 101, 74, 75)])
        self.assertEqual(ta.outcome("R", rej, 0, 105, datr)[0], "reject")
        pull = ohlc(base + [(100, 100, 87, 90), (90, 112, 90, 111), (111, 131, 110, 130)])
        self.assertEqual(ta.outcome("R", pull, 0, 105, datr), ("hold", True))
        self.assertEqual(ta.outcome("S", ohlc(base + [(100, 101, 88, 89), (89, 90, 70, 72)]), 0, 95, datr)[0], "hold")

    def test_no_lookahead_in_episodes(self):
        days = walk_days(36)
        ds = sorted(days)
        full = ta.episodes(days)
        cut = ta.episodes({d: days[d] for d in ds[:-3]})
        key = lambda e: (e["t"], e["side"], e["type"], round(e["level"], 4), tuple(round(x, 9) for x in e["f"]), e["outcome"])
        self.assertTrue(cut)
        self.assertEqual([key(e) for e in cut], [key(e) for e in full if e["day"] <= ds[-4]])

    def test_live_query_matches_library_episodes(self):
        """The live odds query must describe a bar exactly as the validated library does."""
        days = walk_days(36, seed=11)
        ds = sorted(days)
        lib = ta.episodes(days)
        checked = 0
        for day in ds[-3:]:
            hist = {d: days[d] for d in ds if d < day}
            datr = ta.daily_atr(days)[day]
            for e in [x for x in lib if x["day"] == day][:12]:
                t = next(i for i, b in enumerate(days[day]) if b["t"] == e["t"])
                today = days[day][:t + 1]
                series = ta.build_series({**hist, day: today})
                q = ta.live_query(e["side"], hist[max(hist)], today, datr, series)
                self.assertEqual((q["type"], q["level"], q["testing"]), (e["type"], e["level"], True))
                self.assertEqual([round(x, 9) for x in q["f"]], [round(x, 9) for x in e["f"]])
                checked += 1
        self.assertGreater(checked, 10)

    def test_report_renders(self):
        days, fut = walk_days(40, with_fut=True)
        ds = sorted(days)
        today = ds[-1]
        d = {"day": today, "session": today, "pre_open": False, "hist": {x: days[x] for x in ds[:-1]},
             "today": days[today][:40], "forming": days[today][40], "prev_day": ds[-2], "fut_id": 1,
             "fut_expiry": today + datetime.timedelta(days=5), "fut_prev": fut[ds[-2]], "fut_today": fut[today][:40],
             "spot": None, "fut_q": None, "chain": None}
        o, frames = an.analyse(d, CFG)
        text = an.report(o)
        for part in ("LEVELS", "TREND AND MOMENTUM", "SMART MONEY CONCEPTS", "PATTERNS", "ODDS AT THE NEAREST LEVELS", "READ"):
            self.assertIn(part, text)
        self.assertIn(o["read"]["lean"], ("bullish", "bearish", "mixed"))
        self.assertTrue(o["levels"])
        page = an.chart(o, frames, os.path.join(HOME, "chart.html"))
        with open(page) as fh:
            self.assertIn("<svg", fh.read())


class Level(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(lvl.parse_level("22,800"), (22800.0, 22800.0))
        self.assertEqual(lvl.parse_level("22820-22780"), (22780.0, 22820.0))
        with self.assertRaises(N.NiftyError):
            lvl.parse_level("pdh")

    def test_verdicts_and_label(self):
        none = {"turns": 0, "sessions": 0, "of": 20, "highs": 0, "lows": 0}
        lv = [("PDH (wick)", 100.0, "daily"), ("VWAP", 201.0, "intraday"), ("CE OI wall 50 L", 200.0, "options")]
        s = lvl.significance(lv, 200.3, 200.3, 2.0, none, 120.0, "PDH")
        self.assertEqual((s["verdict"], s["families"]), ("major", ["intraday", "options", "round"]))
        self.assertEqual((s["label_check"]["ok"], s["label_check"]["real"][0]["off_by"]), (False, 100.3))
        s = lvl.significance(lv, 130.3, 130.3, 2.0, none, 120.0)
        self.assertEqual(s["verdict"], "not a known level")
        self.assertEqual((s["nearest_above"][0]["label"], s["nearest_below"][0]["label"]), ("CE OI wall 50 L", "PDH (wick)"))
        hist = dict(none, turns=3, sessions=2)
        self.assertEqual(lvl.significance(lv, 130.3, 130.3, 2.0, hist, 120.0)["families"], ["history"])

    def test_nearest_major(self):
        hist = walk_days(25)                                                         # prices near 22000: no swings here
        lv = [("PDH (wick)", 100.0, "daily"), ("VWAP", 201.0, "intraday"), ("CE OI wall 50 L", 200.0, "options")]
        m = lvl.nearest_major(lv, hist, 150.0, 150.0, 2.0, 150.0, 100.0)
        self.assertEqual((m["above"]["lo"], m["above"]["hi"], m["above"]["dist"]), (200.0, 200.0, 50.0))
        self.assertEqual(m["above"]["families"], ["intraday", "options", "round"])
        self.assertIsNone(m["below"])                                                # PDH 100 + round 100: only minor

    def test_approach(self):
        up = ohlc([(100, 101, 99, 100)] + [(100 + 4 * i, 104 + 4 * i, 99.5 + 4 * i, 103.5 + 4 * i) for i in range(6)])
        self.assertTrue(lvl.approach(up, "R", 100.0)["kind"].startswith("impulsive"))
        chop = ohlc([(100, 101, 99, 100)] + [(100, 103, 98, 101), (101, 103, 98, 100)] * 3)
        self.assertTrue(lvl.approach(chop, "R", 100.0)["kind"].startswith("grinding"))
        self.assertTrue(lvl.approach(up, "S", 100.0)["kind"].startswith("moving away"))

    def test_plan_single_level(self):
        lv = [("a", 1012.0, "daily"), ("b", 1040.0, "daily"), ("c", 960.0, "daily")]
        p = lvl.plan({"chain": None}, CFG, "R", 1000.0, 1000.0, 100.0, lv, 970.0, 65)
        b, r = p["breakout"], p["reversal"]
        self.assertEqual((b["trigger"], b["stop"], b["risk_pts"], b["option"]), (1005.0, 990.0, 15.0, "CE"))
        self.assertEqual([t["level"] for t in b["targets"]], [1012.0, 1040.0])        # in the way (0.5R), first 1R+
        self.assertEqual((r["trigger"], r["stop"], r["option"]), (995.0, 1010.0, "PE"))
        self.assertEqual([t["level"] for t in r["targets"]], [970.0, 960.0])         # VWAP first, then below

    def test_watch_states(self):
        touch = [(980, 999, 978, 990)]
        b = ohlc(touch + [(990, 996, 985, 992)] * 3)
        t0 = lvl.first_touch(b, 1000.0, 1000.0, 100.0, b[0]["t"])
        self.assertEqual((t0, lvl.state(b, "R", 1000.0, 1000.0, 100.0, t0)), (0, "testing (3 of 12 bars)"))
        held = ohlc(touch + [(990, 1012, 989, 1010), (1010, 1030, 1008, 1028)])
        self.assertEqual(lvl.state(held, "R", 1000.0, 1000.0, 100.0, 0), "breakout holds")
        trap = ohlc(touch + [(990, 1012, 989, 1010), (1010, 1011, 990, 995)])
        self.assertEqual(lvl.state(trap, "R", 1000.0, 1000.0, 100.0, 0), "trap (the break failed)")

    def test_plan_events_ring_once(self):
        p = lvl.plan({"chain": None}, CFG, "R", 1000.0, 1000.0, 100.0, [], None, 65)
        r = {"zone": {"lo": 1000.0, "hi": 1000.0}, "side": "R", "plan": p}
        b = ohlc([(990, 1001, 989, 1007), (1007, 1009, 997, 998), (998, 999, 990, 994), (994, 996, 980, 985)])
        fired = set()
        msgs = [m for x in b for m in lvl.plan_events([x], r, b[0]["t"], fired)]
        self.assertEqual([m.split(":")[0] for m in msgs], ["BREAKOUT trigger", "the breakout failed", "REJECTION trigger"])
        self.assertEqual(lvl.plan_events(b, r, b[0]["t"], fired), [])

    def test_read_renders(self):
        days, fut = walk_days(40, with_fut=True)
        ds = sorted(days)
        today = ds[-1]
        d = {"day": today, "session": today, "pre_open": False, "hist": {x: days[x] for x in ds[:-1]},
             "today": days[today][:40], "forming": None, "prev_day": ds[-2], "fut_id": 1,
             "fut_expiry": today + datetime.timedelta(days=5), "fut_prev": fut[ds[-2]], "fut_today": fut[today][:40],
             "spot": None, "fut_q": None, "chain": None}
        o, frames = an.analyse(d, CFG)
        pdh = o["prev"]["h"]
        r = lvl.read(d, o, frames, CFG, pdh, pdh, "PDH", 65)
        self.assertTrue(r["significance"]["label_check"]["ok"])
        self.assertIn("daily", r["significance"]["families"])
        self.assertEqual(r["side"], "R" if o["spot"] < pdh else "S")
        text = lvl.report(r)
        for part in ("IS IT A LEVEL", "PRICE ACTION", "SMART MONEY", "FLOW", "OPTIONS", "MOMENTUM", "ODDS", "THE PLAN", "LEAN"):
            self.assertIn(part, text)
        self.assertIn(r["lean"]["lean"], ("breakout", "breakdown", "rejection (reversal down)", "bounce (reversal up)", "mixed"))


def fixture_days():
    """The recorded NIFTY 5m bars (4 Sep - 19 Oct 2026) as {date: [bars]}."""
    with open(os.path.join(FIX, "b0c6cc16a1656cec71d8.json")) as fh:
        raw = json.load(fh)
    by = {}
    for b in N._bars(raw):
        if N.OPEN <= b["t"].time() < N.CLOSE:
            by.setdefault(b["t"].date(), []).append({k: b[k] for k in "tohlc"})
    return by


class Pyramid(unittest.TestCase):
    """Adding lots to a working sweep trade (pyramid.py): a 5m close across PDH / PDL / PDC / PW or a round 100."""
    RULES = dict(N.DEFAULTS, no_entries_after="15:00", sweep_max_stop=40, sweep_pyramid="level", sweep_pyramid_max=2,
                 sweep_pyramid_after_r=0)

    def test_what_counts_as_crossing_a_level(self):
        P, lv = liq.P, [("PDH", 22950.0)]
        self.assertEqual(P.crossed(22890, 22960, lv, 1), ["round 22,900", "PDH 22,950"])
        self.assertEqual(P.crossed(22960, 22890, lv, 1), [])                       # down: not for a long
        self.assertEqual(P.crossed(22960, 22890, lv, -1), ["PDH 22,950", "round 22,900"])
        self.assertEqual(P.crossed(22910, 22940, lv, 1), [])                       # nothing in between
        self.assertEqual(P.crossed(22950, 22960, lv, 1), [])                       # from the level, not across it
        self.assertEqual(P.crossed(22890, 22900, [], 1), ["round 22,900"])         # a close on the round number counts
        self.assertEqual(P.next_level(22910, lv, 1), (22950.0, "PDH 22,950"))
        self.assertEqual(P.next_level(22910, lv, -1), (22900, "round 22,900"))

    def test_add_candles(self):
        P, lv = liq.P, [("PDH", 1120.0)]
        st = {"dir": "long", "entry": 1090.0, "risk": 20.0, "stop": 1070.0}
        bars = ohlc([(1080, 1092, 1078, 1090), (1090, 1104, 1089, 1102),          # 09:20 closes across 1,100
                     (1102, 1110, 1098, 1105), (1105, 1125, 1104, 1124),          # 09:30 across PDH 1,120
                     (1124, 1135, 1120, 1130)])
        cut = datetime.time(15, 0)
        got = lambda *a, **k: [x["i"] for x in P.adds(bars, *a, **k)]
        self.assertEqual(got(0, st, 4, "trail", lv, cut), [1, 3])
        self.assertEqual(got(0, st, 4, "trail", lv, cut, max_adds=1), [1])
        self.assertEqual(got(1, dict(st, entry=1102.0), 4, "trail", lv, cut), [3])   # never the entry candle
        self.assertEqual(got(0, st, 3, "trail", lv, cut), [1])                      # nor the candle the stop is hit in
        self.assertEqual(got(0, st, 3, "open", lv, cut), [1, 3])                    # an open trade's latest candle counts
        self.assertEqual(got(0, st, 4, "trail", lv, datetime.time(9, 25)), [1])     # none closing after the cutoff
        self.assertEqual(got(0, st, 4, "trail", lv, cut, after_r=1), [3])           # +1R first (the 09:25 high, 1,110)
        self.assertEqual(P.adds(bars, 0, st, 4, "trail", lv, cut)[0], {"n": 1, "i": 1, "price": 1102, "levels": ["round 1,100"]})

    def read_1016(self, hhmm, cfg=None):
        days = fixture_days()
        d = datetime.date(2026, 10, 16)
        today = [b for b in days[d] if b["t"] + datetime.timedelta(minutes=5) <= at(hhmm, d)]
        return liq.read({"day": d, "now": at(hhmm, d), "prior": {x: v for x, v in days.items() if x < d}, "today": today,
                         "dh": None, "offline": "test", "live": False}, cfg or self.RULES)[0]

    def test_16_oct_long_adds_twice(self):
        """16 Oct, the 09:35 long: adds on the 09:55 close (across PDC 22,997 and 23,000) and the 10:05 close (PDH)."""
        o = self.read_1016("10:00")
        st = next(e["setup"] for e in o["events"] if e["kind"] == "sweep" and "none" not in e["setup"])
        self.assertEqual([(a["at"], a["price"], a["levels"]) for a in st["adds"]],
                         [("09:55", 23026.95, ["PDC 22,997", "round 23,000"])])
        self.assertEqual((st["add_next"]["price"], st["add_next"]["level"], st["add_next"]["n"]), (23056.4, "PDH 23,056", 2))
        self.assertEqual((o["add_now"]["n"], o["add_now"]["at"], o["add_now"]["stop_now"]), (1, "09:55", 22938.0))
        sp = liq.TV.spec(o)
        texts = [s.get("text", "") for s in sp]
        self.assertIn("\u25b2 ADD +1 lot (1 of 2) at 23,027: closed above PDC 22,997, round 23,000", texts)
        self.assertIn("NEXT ADD: +1 lot on a 5m close above 23,056 (PDH 23,056), add 2 of 2, by 15:00", texts)
        self.assertTrue(any(s["shape"] == "trend_line" and s["point"]["price"] == 23056.4 for s in sp))
        seen = set()
        rings = [(t, ring) for t, _, ring in liq.new_events(o, seen) if "ADD" in t]
        self.assertEqual(rings, [("NIFTY sweep trade: ADD 1 lot", True)])
        self.assertFalse([t for t, _, _ in liq.new_events(o, seen) if "ADD" in t])   # once
        self.assertIn("ADD NOW (the 09:35 long setup, still open)", liq.report(o))
        late = self.read_1016("15:30")
        st = next(e["setup"] for e in late["events"] if e["kind"] == "sweep" and "none" not in e["setup"])
        self.assertEqual([a["at"] for a in st["adds"]], ["09:55", "10:05"])
        self.assertEqual((st["add_next"], late["add_now"]), (None, None))           # done: no next add, nothing to take
        self.assertFalse(any(x.get("text", "").startswith("NEXT ADD") for x in liq.TV.spec(late)))
        off = self.read_1016("10:00", dict(self.RULES, sweep_pyramid="off"))
        self.assertEqual(off["add_now"], None)
        self.assertFalse(any("ADD" in x.get("text", "") for x in liq.TV.spec(off)))
        a = o["add_now"]
        led = ledger()
        led["positions"] = [{"pos_id": "P1", "setup": "sweep", "side": "CE", "signal_time": "2026-10-16 09:40:00",
                             "entry_time": "2026-10-16 09:58:00"}]                 # taken 18 minutes after the signal
        self.assertEqual(liq.held_for(led, a)["pos_id"], "P1")
        led["positions"][0]["signal_time"] = "2026-10-16 10:40:00"                 # another setup's trade
        self.assertIsNone(liq.held_for(led, a))
        self.assertIs(liq.without_add(o["events"][0], None), o["events"][0])
        ev = next(e for e in o["events"] if e["bar"] == a["bar"] and e["kind"] == "sweep")
        self.assertEqual(liq.without_add(ev, a)["setup"]["adds"], [])              # a late start rings only the live add

    def add_order(self, **over):
        rec = plan_rec(add_to="P1", add={"n": 1, "max": 2, "trigger_bar": "2026-10-22 10:20:00", "at": "10:20",
                                         "levels": ["round 22,800"]})
        order, _, _ = size.size(rec, CFG, ledger(), D, 1)
        return dict(order, **over)

    def held(self, order, **over):
        return dict({"pos_id": "P1", "security_id": order["contract"]["security_id"], "name": order["contract"]["name"],
                     "entry": 110.0, "stop": 120.0, "qty": 65, "lots": 1, "entry_time": "2026-10-22 09:40:00",
                     "order_id": "x", "setup": "sweep"}, **over)

    def test_risk_checks_an_add_as_part_of_its_trade(self):
        order = self.add_order()
        self.assertEqual((order["add_to"], order["lots"]), ("P1", 1))
        led = ledger()
        led["positions"] = [self.held(order)]
        led["trades"] = [{"entry_time": "2026-10-22 09:%02d:00" % m, "exit_time": "2026-10-22 09:50:00", "pnl": 0.0}
                         for m in (20, 25)]                                        # 3 entries today with the open one
        v, blocks, _, nums = check.check(order, CFG, led, at("10:25"))
        self.assertEqual(v, "PASS", blocks)                                        # not a duplicate, not a 4th entry
        self.assertLess(nums["held_at_stop"], 0)                                   # the held lot is in profit at that stop
        for held, want in ((self.held(order, entry=150.0), "with this add the position (2 lots) loses"),
                           (self.held(order, adds=[{}, {}]), "already has 2 adds"),
                           (self.held(order, security_id=1), "is not the contract of P1")):
            led["positions"] = [held]
            v, blocks, _, _ = check.check(order, CFG, led, at("10:25"))
            self.assertEqual(v, "BLOCK")
            self.assertIn(want, " | ".join(blocks))
        led["positions"] = []
        self.assertIn("position P1 is not open", " | ".join(check.check(order, CFG, led, at("10:25"))[1]))
        led["positions"] = [self.held(order)]
        self.assertIn("sweep_pyramid off", " | ".join(check.check(order, dict(CFG, sweep_pyramid="off"), led, at("10:25"))[1]))

    def test_broker_joins_an_add_to_its_position(self):
        led = ledger()
        order, _, _ = size.size(plan_rec(), CFG, led, D)
        v = {"at": "2026-10-22 10:25:00"}
        pos = paper._fill_record(order, 162.6, at("10:25"), "yes", CFG, v)
        add = dict(order, id="A1", add_to=pos["pos_id"], stop=170.0, spot_stop=22790.0,
                   add={"n": 1, "max": 2, "trigger_bar": "2026-10-22 10:40:00", "at": "10:40", "levels": ["round 22,800"]})
        self.assertIn("PAPER ADD", "\n".join(paper.ticket_lines(add, None)))
        self.assertIn("joins      %s, add 1 of 2" % pos["pos_id"], "\n".join(paper.ticket_lines(add, None)))
        new, cost = paper.merge_add(pos, add, 182.6, at("10:45"), "add it", CFG, v, {})
        self.assertEqual((new["lots"], new["qty"], new["entry"], new["stop"]), (2, 130, 172.6, 170.0))
        self.assertEqual(new["base"], {"entry": 162.6, "stop": pos["stop"], "qty": 65, "lots": 1})
        self.assertEqual([(x["n"], x["premium"], x["order_id"]) for x in new["adds"]], [(1, 182.6, "A1")])
        for k in ("spot_stop", "spot_entry", "be_level", "entry_time", "trail", "pos_id"):
            self.assertEqual(new[k], pos[k], k)                                    # it rides the same stop
        self.assertAlmostEqual(cost, 182.6 * 65 + new["adds"][0]["charges"], places=2)
        t = paper.close_position(led, new, 262.6, at("11:30"), "trail", CFG)
        self.assertEqual(t["r"], round((262.6 - 172.6) * 130 / ((162.6 - pos["stop"]) * 65), 2))   # R on the first lot's risk


class FakeChart:
    """Stands in for tvbridge.mjs: a chart with some user drawings, ids, and the state file."""

    def __init__(self, user=()):
        self.ids, self.n, self.wrong = list(user), 0, False

    def __call__(self, req, timeout=180):
        if self.wrong:
            return [{"stop": "not the Claude layout on NSE:NIFTY", "where": {"path": "/chart/other/"}}]
        if req["action"] == "status":
            return [{"status": "ok", "where": {}}]
        ev, state = [], {"ids": list(req.get("remove", [])), "hash": None}
        for i in req.get("remove", []):
            if i in self.ids:
                self.ids.remove(i)
                ev.append({"removed": i})
            state["ids"].remove(i)
        for _ in (req.get("shapes", []) if req["action"] == "sync" else []):
            self.n += 1
            self.ids.append("S%d" % self.n)
            state["ids"].append("S%d" % self.n)
            ev.append({"created": "S%d" % self.n})
        with open(req["state"], "w") as fh:
            json.dump(state, fh)
        return ev + [{"done": True, "count": len(state["ids"])}]


LIQ_PREV = [(1030, 1035, 1025, 1030)] * 20 + [(1030, 1050, 1025, 1032)] + [(1030, 1035, 1025, 1030)] * 54   # PDH 1050


class Liquidity(unittest.TestCase):
    D0 = datetime.date(2026, 10, 21)

    def setUp(self):
        """The rule as frozen: the 15m trend filter off (the bias tests switch it on)."""
        for d in (N.DEFAULTS, CFG):
            p = mock.patch.dict(d, {"sweep_bias": "off", "sweep_strong": False, "sweep_max_stop": 0, "sweep_overlap": "all",
                                    "sweep_exit": "target", "sweep_htf_labels": False, "sweep_weak_pools": False,
                                    "sweep_trail_style": "candle", "sweep_stop_floor": 0.10, "sweep_stop_floor_pts": 20,
                                    "sweep_pyramid": "off"})
            p.start()
            self.addCleanup(p.stop)

    def day(self, rows):
        days = {self.D0: ohlc(LIQ_PREV, day=self.D0)}
        today = ohlc(rows)
        ctx = sw.context(days, D, today, datr=40.0)
        return ctx, today

    def test_two_bar_sweep_of_pdh(self):
        rows = [(1032, 1040, 1028, 1038), (1038, 1046, 1036, 1045), (1045, 1058, 1044, 1055),   # pierces 1050, closes above
                (1055, 1057, 1040, 1042),                                                       # closes back below: the sweep
                (1042, 1043, 1030, 1032), (1032, 1033, 1015, 1017), (1017, 1018, 1001, 1003)]
        ctx, today = self.day(rows)
        ev, pending = sw.scan(ctx, today)
        kinds = [(e["kind"], e["side"], e["i"]) for e in ev]
        self.assertIn(("pierce", "BSL", 2), kinds)
        s = next(e for e in ev if e["kind"] == "sweep")
        self.assertEqual((s["side"], s["i"], s["bars"], s["ext"]), ("BSL", 3, 2, 1058))
        self.assertIn("PDH", s["zone"]["kinds"])
        st = s["setup"]
        self.assertEqual((st["dir"], st["option"], st["entry"], st["stop"], st["risk"], st["target"], st["widened"]),
                         ("short", "PE", 1042, 1062, 20, 1002, True))              # 1058 + 2 = 1060 widened to the 20-pt floor
        self.assertEqual(sw.outcome(today, s["i"], st)["why"], "target")
        self.assertFalse([x for x in pending if x["zone"]["side"] == "BSL"])          # (the drop is now piercing PDL)
        bsl, _ = sw.pools_at(ctx, today, len(today))
        self.assertFalse(any("PDH" in z["kinds"] for z in bsl))                       # swept: gone for the session

    def test_one_bar_wick_sweep(self):
        ctx, today = self.day([(1032, 1040, 1028, 1038), (1038, 1046, 1036, 1045), (1045, 1058, 1040, 1044)])
        s = [e for e in sw.scan(ctx, today)[0] if e["kind"] == "sweep"]
        self.assertEqual([(e["i"], e["bars"], e["closes_beyond"]) for e in s], [(2, 1, 0)])

    def test_held_break_is_accepted_not_swept(self):
        rows = [(1032, 1040, 1028, 1038), (1038, 1046, 1036, 1045), (1045, 1058, 1044, 1055)] + [(1055, 1062, 1052, 1060)] * 6
        ctx, today = self.day(rows)
        ev, _ = sw.scan(ctx, today)
        self.assertFalse([e for e in ev if e["kind"] == "sweep" and e["side"] == "BSL"])
        acc = [e for e in ev if e["kind"] == "accepted"]
        self.assertEqual([(e["side"], e["i"]) for e in acc][:1], [("BSL", 7)])         # 6 bars from the 09:25 pierce

    def test_pending_says_what_confirms(self):
        ctx, today = self.day([(1032, 1040, 1028, 1038), (1038, 1046, 1036, 1045), (1045, 1058, 1044, 1055)])
        _, pending = sw.scan(ctx, today)
        p = next(x for x in pending if x["zone"]["side"] == "BSL")
        self.assertEqual((p["confirm_level"], p["deadline_i"], p["bars_left"]), (1050, 7, 5))

    def test_stop_first_when_a_bar_touches_both(self):
        today = ohlc([(100, 101, 99, 100), (100, 125, 75, 100)])
        st = {"dir": "long", "entry": 100, "stop": 90, "risk": 10, "target_r": 2.0}
        self.assertEqual(sw.outcome(today, 0, st)["why"], "stop")

    def test_no_lookahead(self):
        days = walk_days(30, seed=5)
        ds = sorted(days)
        for d in ds[-3:]:
            prior = {x: days[x] for x in ds if x < d}
            full, _ = sw.scan(sw.context(prior, d, days[d]), days[d])
            for k in (12, 30, 55):
                cut, _ = sw.scan(sw.context(prior, d, days[d][:k]), days[d][:k])
                key = lambda e: (e["kind"], e["side"], e["i"], round(e["zone"]["lo"], 4), round(e["zone"]["hi"], 4))
                self.assertEqual([key(e) for e in cut], [key(e) for e in full if e["i"] < k], (d, k))

    def test_real_19_oct_pdh_sweep(self):
        """The PDF's first example: PDH 23,149.85 swept at the open, the 09:20 bar closes back below."""
        days = fixture_days()
        d = datetime.date(2026, 10, 19)
        prior = {x: v for x, v in days.items() if x < d}
        today = days[d]
        ev, _ = sw.scan(sw.context(prior, d, today), today)
        s = next(e for e in ev if e["kind"] == "sweep" and e["side"] == "BSL")
        self.assertEqual((s["t"], s["setup"]["entry"], s["setup"]["option"]), (at("09:20", d), 23106.55, "PE"))
        self.assertIn("PDH", s["zone"]["kinds"])
        self.assertAlmostEqual(s["zone"]["lo"], 23149.85, places=2)

    def test_read_report_and_watch_messages(self):
        days = fixture_days()
        d = datetime.date(2026, 10, 19)
        prior = {x: v for x, v in days.items() if x < d}
        today = [b for b in days[d] if b["t"] + datetime.timedelta(minutes=5) <= at("09:27", d)]
        o, _ = liq.read({"day": d, "now": at("09:27", d), "prior": prior, "today": today, "dh": None,
                         "offline": "test", "live": False}, CFG)
        txt = liq.report(o)
        self.assertIn("BUY-SIDE SWEEP of 23,150 (PDH", txt)
        self.assertIn("SETUP NOW (the 09:20 sweep", txt)
        self.assertIn("outside your entry window", txt)
        self.assertIn("No edge", txt)
        seen = set()
        msgs = liq.new_events(o, seen)
        self.assertTrue(any("SWEEP confirmed" in t for t, _, _ in msgs))
        self.assertEqual(liq.new_events(o, seen), [])                                  # each rings once

    def test_watch_on_a_fake_clock(self):
        """watch prints the map on its first closed bar, then rings the 09:20 PDH sweep once, and stops at --until."""
        import argparse
        import contextlib
        import io
        days = fixture_days()
        d = datetime.date(2026, 10, 19)
        prior = {x: v for x, v in days.items() if x < d}
        clock = [at(t, d) for t in ("09:16", "09:21", "09:22", "09:26", "09:31", "09:36", "09:41")]
        fake_load = lambda now, live: {"day": d, "now": now, "prior": prior, "dh": None, "offline": None, "live": live,
                                       "today": [b for b in days[d] if b["t"] + datetime.timedelta(minutes=5) <= now]}
        rang, out = [], io.StringIO()
        with mock.patch.object(liq.N, "now_ist", side_effect=clock), mock.patch.object(liq.time, "sleep"), \
                mock.patch.object(liq, "load", side_effect=fake_load), \
                mock.patch.object(liq.N, "notify", side_effect=lambda t, m, c=None: rang.append(t)), \
                contextlib.redirect_stdout(out):
            self.assertEqual(liq.watch(argparse.Namespace(until="09:40", every=60, draw=False), CFG), 0)
        text = out.getvalue()
        self.assertIn("NIFTY liquidity, Mon 19 Oct 2026", text)                       # the first read (09:15 bar)
        self.assertEqual(rang.count("NIFTY buy-side SWEEP confirmed"), 1)
        self.assertIn("stopped (time)", text)

    def test_weekend_maps_the_next_session(self):
        days = fixture_days()
        with mock.patch.object(liq.N, "Dhan", side_effect=N.DhanError("offline")), \
                mock.patch.object(liq, "cached_history", return_value=days):
            d = liq.load(datetime.datetime(2026, 10, 18, 10, 0), False)                 # a Sunday
        self.assertEqual((d["day"], d["today"], max(d["prior"])), (datetime.date(2026, 10, 19), [], datetime.date(2026, 10, 16)))
        ctx = sw.context(d["prior"], d["day"], [])
        week = [b for x in d["prior"] if datetime.date(2026, 10, 12) <= x <= datetime.date(2026, 10, 16) for b in d["prior"][x]]
        self.assertEqual(ctx["pwh"], max(b["h"] for b in week))                         # the week of 12-16 Oct, not 5-9 Oct

    def read_1019(self, hhmm="09:27", cfg=None, d=datetime.date(2026, 10, 19)):
        days = fixture_days()
        prior = {x: v for x, v in days.items() if x < d}
        today = [b for b in days[d] if b["t"] + datetime.timedelta(minutes=5) <= at(hhmm, d)]
        dd = {"day": d, "now": at(hhmm, d), "prior": prior, "today": today, "dh": None, "offline": "test", "live": False}
        return liq.read(dd, cfg or CFG)[0], dd

    def test_replay_confirmation_names_the_option_without_a_quote(self):
        o, _ = self.read_1019("09:27")
        alert, = [(title, msg) for title, msg in stg.Stages().step(o) if title == "BUY PE BELOW"]
        self.assertIn("Buy PE below NIFTY 23,106.55.", alert[1])
        self.assertIn("Option NIFTY 27 OCT 23100 PE.", alert[1])  # 19 Oct expiry rolls forward
        self.assertNotIn("quoted ask", alert[1])

    def test_bias_hides_setups_against_the_15m_trend(self):
        """19 Oct: the 15m trend is up (CHoCH on Fri's 15:15 candle), so the 09:20 PDH sweep's short is hidden."""
        on = dict(CFG, sweep_bias="15m")
        o, _ = self.read_1019("09:27", on)
        self.assertEqual((o["bias"]["trend"], o["bias"]["kind"]), ("up", "CHoCH"))
        bsl = next(e for e in o["events"] if e["kind"] == "sweep" and e["side"] == "BSL")
        self.assertTrue(bsl["against"])
        self.assertEqual(bsl["setup"], {"none": "against the 15m uptrend (CHoCH, Fri 15:15 candle)"})
        self.assertEqual(o["now"]["setup"]["dir"], "long")                    # the 09:15 long is still the live setup
        sp = liq.TV.spec(o)
        texts = [s.get("text", "") for s in sp]
        self.assertFalse(any(s["shape"] == "short_position" for s in sp))
        self.assertFalse(any(t.startswith(("BSL swept", "WATCH: SHORT", "SHORT")) for t in texts), texts)
        self.assertIn("15m uptrend (CHoCH, Fri 15:15 candle): longs only", texts)
        self.assertFalse(any(ring and "buy-side" in t for t, _, ring in liq.new_events(o, set())))
        early, _ = self.read_1019("09:21", on)                                 # the PDH pierce: no WATCH for a short
        self.assertFalse(any(s.get("text", "").startswith("WATCH: SHORT") for s in liq.TV.spec(early)))
        self.assertEqual(early["pending"], [])
        off, _ = self.read_1019("09:27")
        self.assertIn("Buy PE below", " ".join(s.get("text", "") for s in liq.TV.spec(off)))   # off: the frozen rule

    def test_strong_needs_a_seen_pool_and_a_rejection_candle(self):
        prior = {self.D0: ohlc(LIQ_PREV, day=self.D0)}
        head = [(1032, 1040, 1028, 1038), (1038, 1046, 1036, 1045)]
        cases = (([(1045, 1058, 1044, 1055), (1055, 1057, 1040, 1042)], (True, "medium pool, engulfing (09:30 candle)")),
                 ([(1045, 1058, 1044, 1047)], (True, "medium pool, pin bar (09:25 candle)")),        # one-candle sweep
                 ([(1045, 1058, 1044, 1055), (1052, 1054, 1045, 1048)],
                  (False, "no rejection candle (pin bar or engulfing)")))
        for rows, want in cases:
            ctx, today = self.day(head + rows)
            e = next(x for x in sw.scan(ctx, today)[0] if x["kind"] == "sweep")
            self.assertEqual(e["zone"]["tier"], "medium")
            self.assertEqual(liq.Q.check(e, prior, today), want)
        weak = dict(e, zone=dict(e["zone"], tier="weak"))
        self.assertEqual(liq.Q.check(weak, prior, today), (False, "the swept pool is weak"))
        ctx, today = self.day(head + [(1045, 1058, 1044, 1047)])                   # a pin bar, on a weak pool
        e = next(x for x in sw.scan(ctx, today)[0] if x["kind"] == "sweep")
        weak = dict(e, zone=dict(e["zone"], tier="weak"))
        self.assertEqual(liq.Q.check(weak, prior, today, weak_ok=True), (True, "weak pool, pin bar (09:25 candle)"))
        self.assertEqual(liq.Q.check(weak, prior, today), (False, "the swept pool is weak"))

    def test_only_strong_setups_are_drawn_or_rung(self):
        """19 Oct, the trend filter off: the 09:20 PDH short has no rejection candle and the 13:40 pool is weak."""
        o, _ = self.read_1019("15:30", dict(CFG, sweep_strong=True))
        by = {(e["at"], e["side"]): e for e in o["events"] if e["kind"] == "sweep"}
        self.assertEqual(by[("09:15", "SSL")]["setup"]["strength"], "medium pool, pin bar (09:15 candle)")
        self.assertEqual(by[("09:20", "BSL")]["setup"], {"none": "not strong: no rejection candle (pin bar or engulfing)"})
        self.assertTrue(by[("09:20", "BSL")]["weak"])
        self.assertEqual(by[("13:40", "SSL")]["setup"], {"none": "not strong: the swept pool is weak"})
        texts = [s.get("text", "") for s in liq.TV.spec(o)]
        self.assertFalse(any(t.startswith(("BSL swept 09:20", "SHORT", "SSL swept 13:40", "SKIPPED")) for t in texts),
                         texts)                                                         # skipped sweeps: not drawn
        self.assertTrue(any(t.startswith("Buy CE above") and "medium pool, pin bar (09:15 candle)" in t
                            for t in texts), texts)
        rang = [t for t, _, ring in liq.new_events(o, set()) if ring]
        self.assertEqual(rang.count("NIFTY buy-side SWEEP confirmed"), 0)
        early, _ = self.read_1019("09:21", dict(CFG, sweep_strong=True))           # PDH pierced: WATCH says what it needs
        self.assertTrue(any(s.get("text", "").endswith("with a pin bar or engulfing candle") for s in liq.TV.spec(early)))

    def test_against_the_trend_only_as_a_strong_setup(self):
        """19 Oct, both filters on: against the trend needs the same as with it; the 12:55 pin bar is kept."""
        both = dict(CFG, sweep_bias="15m", sweep_strong=True)
        o, _ = self.read_1019("15:30", both)
        by = {(e["at"], e["side"]): e for e in o["events"] if e["kind"] == "sweep"}
        self.assertEqual(by[("12:55", "SSL")]["setup"]["strength"],
                         "strong pool, pin bar (12:55 candle), against the 15m downtrend (BOS, Mon 11:30 candle)")
        self.assertEqual(by[("09:20", "BSL")]["setup"]["none"],                   # strong pool, but no rejection candle
                         "against the 15m uptrend (CHoCH, Fri 15:15 candle): no rejection candle (pin bar or engulfing)")
        self.assertEqual(by[("09:30", "SSL")]["setup"]["none"],                   # medium pool, no rejection candle
                         "against the 15m downtrend (CHoCH, Mon 09:15 candle): no rejection candle (pin bar or engulfing)")
        self.assertEqual(by[("13:40", "SSL")]["setup"]["none"],
                         "against the 15m downtrend (BOS, Mon 11:30 candle): the swept pool is weak")
        texts = [s.get("text", "") for s in liq.TV.spec(o)]
        self.assertIn("15m downtrend (BOS, Mon 11:30 candle): longs are against it", texts)
        self.assertTrue(any(t.startswith("Buy CE above") and "strong pool, pin bar (12:55 candle), against" in t for t in texts))
        early, _ = self.read_1019("09:21", both)                  # PDH + prior week high pierced against the uptrend
        self.assertTrue(any(s.get("text", "").startswith("WATCH: SHORT (PE)") for s in liq.TV.spec(early)))

    def test_against_the_trend_a_weak_pool_is_never_enough(self):
        """15 Oct, weak pools on: the 10:15 and 10:35 weak-pool pin bars are shorts against the 15m uptrend, so no
        setup and no WATCH; the 09:35 medium-pool pin bar against it stays, and 16 Oct's weak pool with the trend too."""
        rules = dict(CFG, sweep_bias="15m", sweep_strong=True, sweep_weak_pools=True)
        d = datetime.date(2026, 10, 15)
        o, _ = self.read_1019("15:30", rules, d)
        by = {(e["at"], e["side"]): e for e in o["events"] if e["kind"] == "sweep"}
        self.assertEqual(by[("09:35", "BSL")]["setup"]["strength"],
                         "medium pool, pin bar (09:35 candle), against the 15m uptrend (CHoCH, Thu 09:15 candle)")
        for hhmm in ("10:15", "10:35"):
            self.assertEqual(by[(hhmm, "BSL")]["zone"]["tier"], "weak")
            self.assertEqual(by[(hhmm, "BSL")]["setup"],
                             {"none": "against the 15m uptrend (CHoCH, Thu 09:15 candle): the swept pool is weak"})
            self.assertTrue(by[(hhmm, "BSL")]["against"])
        self.assertFalse(any(t.startswith("BSL swept 10:") for t in (s.get("text", "") for s in liq.TV.spec(o))))
        early, _ = self.read_1019("09:30", rules, d)              # weak pools pierced against the uptrend: no WATCH
        self.assertEqual([p for p in early["pending"] if p["zone"]["tier"] == "weak"], [])
        o, _ = self.read_1019("15:30", rules, datetime.date(2026, 10, 16))
        kept = next(e for e in o["events"] if e["kind"] == "sweep" and (e["at"], e["side"]) == ("09:35", "SSL"))
        self.assertEqual(kept["setup"]["strength"], "weak pool, pin bar (09:35 candle)")    # with the trend: still a setup

    def test_a_stop_over_the_limit_is_no_setup(self):
        """19 Oct with the default rules: only the 12:55 long has its stop within 40 pts (31)."""
        o, _ = self.read_1019("15:30", dict(N.DEFAULTS, sweep_bias="15m", sweep_strong=True, sweep_max_stop=40))
        kept = [(e["at"], e["side"]) for e in o["events"] if e["kind"] == "sweep" and "none" not in e["setup"]]
        self.assertEqual(kept, [("12:55", "SSL")])
        by = {(e["at"], e["side"]): e for e in o["events"] if e["kind"] == "sweep"}
        self.assertEqual(by[("13:00", "SSL")]["setup"], {"none": "stop 48 pts away, over the 40-pt limit"})
        self.assertTrue(by[("13:00", "SSL")]["weak"])
        self.assertEqual(sum(1 for s in liq.TV.spec(o) if s.get("text", "").startswith(("Buy CE above", "Buy PE below"))), 1)
        both, _ = self.read_1019("15:30", dict(CFG, sweep_strong=True, sweep_max_stop=10))   # over the cap AND no candle
        pdh = next(e for e in both["events"] if e["kind"] == "sweep" and (e["at"], e["side"]) == ("09:20", "BSL"))
        self.assertRegex(pdh["setup"]["none"],
                         r"^stop \d+ pts away, over the 10-pt limit; no rejection candle \(pin bar or engulfing\)$")
        tight, _ = self.read_1019("09:21", dict(CFG, sweep_max_stop=10))         # 0.05 ATR of buffer alone is 15 pts
        self.assertEqual(tight["pending"], [])
        loose, _ = self.read_1019("09:21", dict(CFG, sweep_max_stop=0))
        self.assertTrue(loose["pending"])

    def test_overlapping_setups_keep_the_stronger_pool(self):
        """19 Oct: the 13:00 long confirms while the 12:55 one (same pool score) is open, so it is hidden;
        give the 13:00 pool a higher score and it replaces the 12:55 one instead."""
        rules = dict(CFG, sweep_strong=True, sweep_overlap="stronger")
        o, _ = self.read_1019("15:30", rules)
        by = {(e["at"], e["side"]): e for e in o["events"] if e["kind"] == "sweep"}
        self.assertEqual(by[("13:00", "SSL")]["setup"], {"none": "the 12:55 setup (pool 5) was still open"})
        self.assertIn("strength", by[("12:55", "SSL")]["setup"])
        self.assertEqual(sum(1 for s in liq.TV.spec(o) if s.get("text", "").startswith("Buy CE above")), 2)   # 09:15 and 12:55
        real = liq.S.scan

        def bump(ctx, bars):
            ev, pend = real(ctx, bars)
            return [dict(e, zone=dict(e["zone"], strength=6)) if e["kind"] == "sweep" and e["t"].strftime("%H:%M") == "13:00"
                    else e for e in ev], pend
        with mock.patch.object(liq.S, "scan", side_effect=bump):
            o, _ = self.read_1019("15:30", rules)
        by = {(e["at"], e["side"]): e for e in o["events"] if e["kind"] == "sweep"}
        self.assertEqual(by[("12:55", "SSL")]["setup"], {"none": "replaced by the stronger 13:00 setup (pool 6)"})
        self.assertIn("strength", by[("13:00", "SSL")]["setup"])

    def test_trail_breakeven_then_the_previous_candle(self):
        T = liq.T
        s = {"dir": "long", "entry": 100.0, "risk": 10.0, "stop": 90.0}
        head = [(100, 101, 99, 100), (100, 105, 98, 104)]
        cases = (([(104, 111, 103, 110), (110, 115, 108, 114), (114, 116, 112, 113), (113, 114, 111, 111)],
                  ("trail", 112, 1.2, 5)),                          # +1R at 110, stop 103 -> 108 -> 112, hit
                 ([(104, 111, 99, 110), (110, 110, 99, 100)], ("breakeven", 100, 0.0, 3)),   # back to the entry
                 ([(100, 101, 89, 90)], ("stop", 90, -1.0, 2)))     # never reached +1R
        for rows, want in cases:
            oc = T.outcome(ohlc(head + rows), 0, s, buffer=0)
            self.assertEqual((oc["why"], oc["exit"], round(oc["R"], 2), oc["i"]), want, rows)
        roomy = T.outcome(ohlc(head + cases[0][0]), 0, s, buffer=5)            # 5 pts of space: 100 -> 103 -> 107
        self.assertEqual((roomy["why"], roomy["stop_now"]), ("open", 107))     # the 111 dip no longer takes it out
        oc = T.outcome(ohlc(head + [(104, 111, 103, 110), (110, 115, 108, 114)]), 0, s, buffer=0)
        self.assertEqual((oc["why"], oc["stop_now"], oc["armed"]), ("open", 108, True))   # still running, stop at 108
        short = T.outcome(ohlc([(100, 101, 99, 100), (100, 101, 89, 90), (90, 93, 88, 92), (92, 95, 91, 94)]), 0,
                          {"dir": "short", "entry": 100.0, "risk": 10.0, "stop": 110.0}, buffer=0)
        self.assertEqual((short["why"], short["exit"]), ("trail", 93))   # short: the stop follows candle highs

    def test_atr_trail_follows_the_best_price(self):
        """Breakeven at +1R (bar 2), then the stop sits 1.5 ATR(5m) under the best price: 125 - 1.5 x 3.777."""
        bars = ohlc([(100, 101, 99, 100), (100, 105, 98, 104), (104, 111, 103, 110), (110, 125, 108, 124),
                     (124, 126, 118, 119), (119, 120, 105, 106)])
        oc = liq.T.outcome(bars, 0, {"dir": "long", "entry": 100.0, "risk": 10.0, "stop": 90.0}, style="atr", atr_mult=1.5)
        self.assertEqual((oc["why"], oc["i"]), ("trail", 4))
        self.assertAlmostEqual(oc["exit"], 125 - 1.5 * ta.atr(bars)[3], places=6)
        st = {"trail_style": "atr", "trail_atr": 1.5, "trail_buffer": 5}
        self.assertEqual(liq.T.text(st), "trail 1.5 ATR(5m) behind the best price")
        self.assertEqual(liq.T.args(st), ["--breakeven", "0.5", "--trail", "atr", "--trail-atr", "1.5"])
        o, _ = self.read_1019("15:30", dict(N.DEFAULTS, sweep_bias="15m", sweep_strong=True, sweep_max_stop=40,
                                            sweep_overlap="stronger", sweep_exit="trail", sweep_trail_style="atr"))
        st = next(e["setup"] for e in o["events"] if e["kind"] == "sweep" and "none" not in e["setup"])
        self.assertEqual((st["trail_style"], st["trail_text"]), ("atr", "trail 1.5 ATR(5m) behind the best price"))
        self.assertTrue(any("then trail 1.5 ATR(5m) behind the best price |" in x.get("text", "") for x in liq.TV.spec(o)))

    def test_trailing_setups_on_the_chart(self):
        """19 Oct, 12:55 long: +1R reached, the stop trailed, out at 22,921 (vs a -1R stop with the 2R target)."""
        rules = dict(N.DEFAULTS, sweep_bias="15m", sweep_strong=True, sweep_max_stop=40, sweep_overlap="stronger")
        o, _ = self.read_1019("15:30", dict(rules, sweep_exit="trail", sweep_trail_buffer=0))
        st = next(e["setup"] for e in o["events"] if e["kind"] == "sweep" and "none" not in e["setup"])
        self.assertEqual((st["exit_model"], st["be_level"], st["result"]["why"], st["result"]["exit"]),
                         ("trail", 22951.13, "trail", 22921.25))
        sp = liq.TV.spec(o)
        line = next(s for s in sp if s["shape"] == "trend_line")
        self.assertEqual(line["point"]["price"], 22921.25)
        level = next(s for s in sp if s.get("text", "").startswith("Buy CE above"))
        self.assertEqual(level["point"]["price"], 22920.4)
        self.assertIn("breakeven at 22,951 (+1R)", level["text"])
        self.assertIn("trailing stop hit in the 13:10 candle", level["text"])
        self.assertNotIn("+0.0R", level["text"])
        trade = {"side": "CE", "name": "NIFTY 20 OCT 22900 CE", "lots": 1, "entry_time": "2026-10-19 13:00:00",
                 "spot_entry": 22920.4, "spot_stop": st["stop"], "spot_target": st["target"], "setup": "sweep",
                 "trail": "atr", "be_level": 22951.13, "pnl": 100.0, "reason": "trail"}
        taken = liq.TV.spec(o, [trade])                      # taken: still the trailed stop, the box to +1R, no target
        self.assertEqual(next(s for s in taken if s["shape"] == "trend_line")["point"]["price"], 22921.25)
        box = next(s for s in taken if s["shape"] == "long_position")
        self.assertEqual(box["overrides"]["profitLevel"], round((22951.13 - 22920.4) / 0.05))
        self.assertFalse(any(s.get("text", "").startswith("Buy CE above") for s in taken))
        self.assertEqual(next(s for s in taken if s.get("text", "").startswith("LONG NIFTY"))["point"]["price"], 22951.13)
        o, _ = self.read_1019("15:30", dict(rules, sweep_exit="trail", sweep_trail_buffer=5))
        st = next(e["setup"] for e in o["events"] if e["kind"] == "sweep" and "none" not in e["setup"])
        self.assertEqual((st["trail_buffer"], st["result"]["why"], st["result"]["exit"]), (5, "breakeven", 22920.4))
        o, _ = self.read_1019("15:30", dict(rules, sweep_exit="target"))
        st = next(e["setup"] for e in o["events"] if e["kind"] == "sweep" and "none" not in e["setup"])
        self.assertEqual((st["result"]["why"], "exit_model" in st), ("stop", False))

    def test_late_sweeps_follow_your_entry_window(self):
        rows = [(1030, 1035, 1025, 1030)] * 64 + [(1030, 1058, 1029, 1055), (1055, 1057, 1040, 1042)]   # 14:35 / 14:40
        ctx, today = self.day(rows)
        ev = sw.scan(ctx, today)[0]
        e = next(x for x in ev if x["kind"] == "sweep")
        self.assertEqual(e["setup"]["none"], "confirmed after 14:30")                  # the frozen rule
        kept = next(x for x in liq.window_setups(ev, dict(CFG, no_entries_after="15:00")) if x["kind"] == "sweep")
        self.assertEqual((kept["setup"]["entry"], kept["setup"]["stop"], "none" in kept["setup"]), (1042, 1062, False))
        same = next(x for x in liq.window_setups(ev, dict(CFG, no_entries_after="14:30")) if x["kind"] == "sweep")
        self.assertIn("none", same["setup"])

    def test_higher_timeframe_levels_label_a_pool_without_regrading_it(self):
        z = sw.zones([("PDH", 1050.0, ""), ("SWH", 1052.0, "Thu 10:00")], "BSL", 5.0)[0]
        extra = [{"kind": "S15", "high": True, "price": 1052.0, "w": 2, "note": "Wed 11:30"},
                 {"kind": "S45", "high": True, "price": 1052.0, "w": 3, "note": "Wed 11:30"},   # the same swing, higher
                 {"kind": "PM", "high": True, "price": 1049.0, "w": 3, "note": ""},
                 {"kind": "D1", "high": False, "price": 1051.0, "w": 3, "note": "22 Oct"},     # a low: not this side
                 {"kind": "CW", "high": True, "price": 1080.0, "w": 2, "note": ""}]            # outside the zone
        a = liq.M.annotate(z, extra, 5.0)
        self.assertEqual(a["htf"], ["prior month high", "45m swing high Wed 11:30"])     # equal weight: longer first
        self.assertNotIn("htf", liq.M.annotate(z, extra, 5.0, hi=1053.0))       # today already traded above both
        self.assertEqual((a["strength"], a["tier"], a["labels"]), (z["strength"], z["tier"], z["labels"]))
        self.assertEqual(liq.M.regrade(z, extra, 5.0)["strength"], z["strength"] + 2 + 3)   # research: 45m over SWH, PM
        o, _ = self.read_1019("09:27", dict(CFG, sweep_htf_labels=True))
        tagged = [z for z in o["bsl"] + o["ssl"] if z.get("htf")]
        self.assertTrue(tagged)
        off, _ = self.read_1019("09:27")
        self.assertEqual([(z["lo"], z["hi"], z["tier"]) for z in o["bsl"] + o["ssl"]],
                         [(z["lo"], z["hi"], z["tier"]) for z in off["bsl"] + off["ssl"]])   # same pools, same grades

    def test_lower_minimum_stop(self):
        """The PDH sweep's stop is 18 pts (1058 + 0.05 x 40): the frozen rule widens it to 20; max(15, 0.07 ATR) keeps 18."""
        ctx, today = self.day([(1032, 1040, 1028, 1038), (1038, 1046, 1036, 1045), (1045, 1058, 1044, 1055),
                               (1055, 1057, 1040, 1042)])
        ev = sw.scan(ctx, today)[0]
        e = next(x for x in ev if x["kind"] == "sweep")
        self.assertEqual((e["setup"]["stop"], e["setup"]["risk"], e["setup"]["widened"]), (1062, 20, True))
        new = next(x for x in liq.restop(ev, 40.0, 0.07, 15) if x["kind"] == "sweep")["setup"]
        self.assertEqual((new["stop"], new["risk"], new["target"], new["widened"]), (1060, 18, 1006, False))
        wide = next(x for x in liq.restop(ev, 40.0, 0.07, 25) if x["kind"] == "sweep")["setup"]
        self.assertEqual((wide["stop"], wide["risk"], wide["widened"]), (1067, 25, True))

    def test_bias_is_fixed_when_a_setup_confirms(self):
        """No look-ahead: each sweep's bias uses only bars up to its own close, so later bars never change it."""
        on = dict(CFG, sweep_bias="15m")
        late, dd = self.read_1019("15:30", on)
        for e in late["events"]:
            if e["kind"] != "sweep":
                continue
            at_close, _ = self.read_1019((datetime.datetime.strptime(e["at"], "%H:%M")
                                          + datetime.timedelta(minutes=5)).strftime("%H:%M"), on)
            same = next(x for x in at_close["events"]
                        if x["kind"] == "sweep" and x["bar"] == e["bar"] and x["side"] == e["side"])
            self.assertEqual(same.get("against"), e.get("against"), e["at"])
            self.assertEqual(liq.B.at(dd["prior"], dd["today"], e["i"]), liq.B.at(dd["prior"], dd["today"][:e["i"] + 1], e["i"]))

    def test_rings_only_for_tradeable_sweeps(self):
        o, _ = self.read_1019()
        msgs = liq.new_events(o, set())
        self.assertTrue(any(ring and "SWEEP" in t for t, _, ring in msgs))
        self.assertFalse(any(ring for t, _, ring in msgs if t.startswith("NIFTY took")))   # pierces: log only

    def test_draw_spec_is_stable_and_complete(self):
        o, _ = self.read_1019()
        sp = liq.TV.spec(o)
        self.assertEqual(liq.TV.digest(sp), liq.TV.digest(liq.TV.spec(o)))
        texts = [s.get("text", "") for s in sp]
        self.assertTrue(any(t.startswith("BSL swept 09:20 (PDH") for t in texts), texts)
        self.assertTrue(any(s["shape"] in ("horizontal_ray", "rectangle") and t.startswith(("BSL ", "SSL "))
                            for s, t in zip(sp, texts)))
        trade = {"side": "PE", "name": "NIFTY 20 OCT 23100 PE", "lots": 1, "entry_time": "2026-10-19 09:26:00",
                 "spot_entry": 23106.55, "spot_stop": 23190.61, "spot_target": 22938.42, "setup": "sweep"}
        pos = [s for s in liq.TV.spec(o, [trade]) if s["shape"] == "short_position"]
        self.assertEqual(pos[0]["overrides"]["stopLevel"], round((23190.61 - 23106.55) / 0.05))

    def test_watch_then_setup_cues(self):
        """19 Oct: the 09:15 candle closes above PDH 23,150 (WATCH), the 09:20 candle closes back below (SETUP)."""
        o, _ = self.read_1019("09:21")
        texts = [s.get("text", "") for s in liq.TV.spec(o)]
        self.assertIn("WATCH: SHORT (PE) if a 5m candle closes below 23,150 by 09:45", texts)
        late = dict(o, pending=[dict(o["pending"][0], since="14:30", deadline="14:55")])
        self.assertFalse(any(s.get("text", "").startswith("WATCH") for s in liq.TV.spec(late)))   # past the cutoff
        capped = dict(o, pending=[dict(o["pending"][0], since="14:10", deadline="14:35")])
        self.assertTrue(any(s.get("text", "").endswith("by 14:30") for s in liq.TV.spec(capped)))
        o, _ = self.read_1019("09:27")
        sp = liq.TV.spec(o)
        setup = [s for s in sp if s.get("text", "").startswith("Buy PE below")]
        self.assertEqual(len(setup), 1)
        self.assertEqual(setup[0]["point"]["price"], 23106.55)
        self.assertEqual(setup[0]["shape"], "trend_line")
        label = setup[0]["text"]
        self.assertIn("Buy PE below NIFTY 23,106.55 | stop 23,190.61 | target 22,938", label)
        self.assertIn("outside your 09:30-14:30 window", label)
        trade = {"side": "PE", "name": "NIFTY 20 OCT 23100 PE", "lots": 1, "entry_time": "2026-10-19 09:26:00",
                 "spot_entry": 23106.55, "spot_stop": 23190.61, "spot_target": 22938.42, "setup": "sweep"}
        with_trade = liq.TV.spec(o, [trade])
        self.assertFalse(any(s.get("text", "").startswith("Buy PE below") for s in with_trade))   # the filled trade replaces it
        self.assertEqual(sum(1 for s in with_trade if s["shape"] == "short_position"), 1)

    def test_entry_levels_stay_all_day_with_results(self):
        o, _ = self.read_1019("15:30")
        sp = liq.TV.spec(o)
        levels = [s for s in sp if s.get("text", "").startswith(("Buy CE above", "Buy PE below"))]
        setups = [e for e in o["events"] if e["kind"] == "sweep" and "none" not in e["setup"]]
        self.assertGreaterEqual(len(setups), 2)
        self.assertEqual(len(levels), len(setups))
        short = next(s for s in levels if s["text"].startswith("Buy PE below"))
        self.assertEqual(short["point"]["price"], 23106.55)
        self.assertEqual(short["point2"]["time"], liq.TV.ts("2026-10-19", "12:20"))
        self.assertIn("target hit in the 12:15 candle", short["text"])
        first = next(s for s in levels if s["text"].startswith("Buy CE above"))
        self.assertIn("stop hit in the 09:25 candle", first["text"])
        trade = {"side": "PE", "name": "NIFTY 20 OCT 23100 PE", "lots": 1, "entry_time": "2026-10-19 09:26:00",
                 "spot_entry": 23106.55, "spot_stop": 23190.61, "spot_target": 22938.42, "setup": "sweep"}
        with_trade = liq.TV.spec(o, [trade])
        self.assertFalse(any(s.get("text", "").startswith("Buy PE below NIFTY 23,106.55") for s in with_trade))
        self.assertEqual(sum(1 for s in with_trade if s["shape"] == "short_position"), 1)
        o, _ = self.read_1019("09:45")
        short = next(s for s in liq.TV.spec(o) if s.get("text", "").startswith("Buy PE below"))
        self.assertEqual(short["point2"]["time"], liq.TV.ts("2026-10-19", "09:45"))

    def test_sync_redraws_only_its_own_shapes(self):
        o, _ = self.read_1019()
        chart = FakeChart(user=["USER1"])
        with mock.patch.object(liq.TV, "bridge", chart):
            r1 = liq.TV.sync(o)
            n = r1["ids"]
            self.assertTrue(r1["drawn"] and n > 3)
            self.assertTrue(liq.TV.sync(o).get("skipped"))                       # nothing changed: no redraw
            r3 = liq.TV.sync(o, force=True)
            self.assertEqual((r3["removed"], r3["created"]), (n, n))
            self.assertEqual(len(chart.ids), n + 1)
            liq.TV.remove()
            self.assertEqual(chart.ids, ["USER1"])                               # the user's drawing is untouched
            chart.wrong = True
            r = liq.TV.sync(o, force=True)
            self.assertFalse(r["drawn"])
            self.assertIn("not the Claude layout", r["why"])
            self.assertEqual(chart.ids, ["USER1"])

    def test_entry_refuses_without_a_setup_or_with_an_open_position(self):
        o, dd = self.read_1019("11:00")                                          # the 09:20 setup has expired
        with mock.patch.object(liq, "load", return_value=dd), mock.patch.object(liq.N, "now_ist", return_value=at("11:00", dd["day"])):
            with self.assertRaisesRegex(N.NiftyError, "no sweep setup right now"):
                liq.cmd_entry(CFG)
        o, dd = self.read_1019()
        led = {"cash": 200000, "positions": [{"name": "NIFTY 20 OCT 23000 CE"}], "trades": []}
        with mock.patch.object(liq, "load", return_value=dd), mock.patch.object(liq.N, "load_ledger", return_value=led), \
                mock.patch.object(liq.N, "now_ist", return_value=at("09:27", dd["day"])):
            with self.assertRaisesRegex(N.NiftyError, "already open"):
                liq.cmd_entry(CFG)

    def test_entry_hands_off_to_exit_budget_and_risk(self):
        """liquidity entry -> exit.plan(stop spot) -> size -> check, on the 19 Oct 09:20 PDH sweep."""
        o, dd = self.read_1019()
        fake = mock.Mock()
        fake.price_contract.return_value = (
            {"expiry": "2026-10-20", "strike": 23100, "side": "PE", "security_id": 99001,
             "name": "NIFTY 20 OCT 23100 PE", "lot_size": 65, "strike_choice": "ATM"},
            {"entry": 120.0, "ltp": 119.5, "bid": 119.0, "ask": 120.0, "iv": 14.0, "delta": -0.5, "source": "test"})
        shutil.rmtree(HOME, ignore_errors=True)
        with mock.patch.object(liq, "load", return_value=dd), mock.patch.dict(sys.modules, {"entry": fake}), \
                mock.patch.object(liq.N, "now_ist", return_value=at("09:27", dd["day"])):
            out = liq.cmd_entry(CFG)
        self.assertIn("--stop spot --spot-stop 23190.61 --target-r 2", out)
        self.assertIn("outside your entry window", out)
        rec = N.read_json("entry.json")
        self.assertEqual((rec["setup"], rec["side"], rec["spot"], rec["spot_stop"]), ("sweep", "PE", 23106.55, 23190.61))
        pl = exitp.plan(rec, CFG, stop="spot", spot_stop=rec["spot_stop"], target_r=2)
        self.assertEqual((pl["stop_on"], pl["spot_stop"], pl["rr"]), ("spot", 23190.61, 2.0))
        plan_rec = dict(rec, plan=pl)
        order, _, _ = size.size(plan_rec, CFG, {"cash": 200000, "positions": [], "trades": []}, dd["day"])
        self.assertGreaterEqual(order["lots"], 1)
        one, _, _ = size.size(plan_rec, dict(CFG, sweep_pyramid="level", max_loss_per_trade=20000),
                              {"cash": 200000, "positions": [], "trades": []}, dd["day"])
        self.assertEqual((one["lots"], one["decided_by"]), (1, "sweep lots with adds"))   # 1 lot + 1-lot adds, as tested
        _, blocks, _, _ = check.check(dict(order, lots=2, qty=130), dict(CFG, sweep_pyramid="level"),
                                      {"cash": 200000, "positions": [], "trades": []}, at("10:27", dd["day"]))
        self.assertTrue(any("with adds on a sweep entry is 1 lot" in b for b in blocks), blocks)
        verdict, blocks, _, _ = check.check(order, CFG, {"cash": 200000, "positions": [], "trades": []}, at("09:27", dd["day"]))
        self.assertEqual(verdict, "BLOCK")
        self.assertTrue(any("no entries before 09:30" in b for b in blocks), blocks)

    def test_research_eod_uses_existing_recap_and_claude_drawings(self):
        sd = load("trader-liquidity", "sweepday")
        chart = sd.TV
        research = {"caption": "Quant Research (spot only) · 1 confirmation", "confirmations": [
            {"candle": f"{D.isoformat()}T10:20:00", "known": "10:25", "price": 22726.10,
             "side": "CE", "variants": ["LS-001", "LS-003"], "sweep_known_at": at("10:20").isoformat(),
             "trigger": 22720, "stop": 22702, "confirmed_at": at("10:25").isoformat(), "trade_number": 1}]}
        report = {"session": D.isoformat(), "events": [], "close": 22726.10,
                  "day_hl": (22600, 22800), "research": research}
        with mock.patch.object(chart, "LAYOUT", chart.CLAUDE_LAYOUT):
            shapes = chart.research_shapes(report)
        self.assertEqual(shapes, [])                 # a confirmation alone draws nothing: no arrow, text or lines
        with mock.patch.object(chart, "LAYOUT", "/chart/another-layout/"):
            self.assertEqual(chart.research_shapes(report), [])

        with tempfile.TemporaryDirectory() as home, mock.patch.object(N, "HOME", home), \
                mock.patch.object(sd.L, "report", return_value="existing summary"), \
                mock.patch.object(N, "load_ledger", return_value={"trades": []}), \
                mock.patch.object(N, "notify") as notify, mock.patch.object(sd, "log"), \
                mock.patch.object(sd, "tv_state", return_value=(True, "ok")), \
                mock.patch.object(chart, "snapshot", return_value="fake-picture.png"):
            path = sd.end_of_day(CFG, report, D)
            with open(path) as file:
                self.assertIn(research["caption"], file.read())
            notify.assert_called_once()
            self.assertIn(research["caption"], notify.call_args.args[1])
            self.assertEqual(notify.call_args.kwargs["photo"], "fake-picture.png")
            path = sd.end_of_day(CFG, report, D, replay=True, picture=False)
            with open(path) as file:
                self.assertNotIn(research["caption"], file.read())
            notify.assert_called_once()

    def test_research_planning_then_confirmation_and_restart_dedup(self):
        sd = load("trader-liquidity", "sweepday")
        chart = sd.TV
        plan = {"side": "CE", "sweep_known_at": at("10:20").isoformat(), "deadline": at("10:50").isoformat(),
                "valid_from": at("09:30").isoformat(),
                "trigger": 22720, "invalidation": 22703, "pool": 22710, "trade_number": 1}
        confirmed = dict(plan, known="10:25", confirmed_at=at("10:25").isoformat(), price=22726.10,
                         stop=22702, variants=["LS-001", "LS-003"])
        structure = {"60": {"bias": "bearish"},
                     "15": {"bias": "bullish", "protected": 22690, "continuation": 22740,
                            "closed_at": at("10:15").isoformat(),
                            "last_break": {"kind": "bos", "level": 22710, "at": at("10:00").isoformat()},
                            "sweeps": [{"side": "high", "level": 22740}]}}
        with tempfile.TemporaryDirectory() as home, mock.patch.object(N, "HOME", home), \
                mock.patch.object(N, "telegram", return_value=True) as send, mock.patch.object(sd, "log"), \
                mock.patch.object(chart, "LAYOUT", chart.CLAUDE_LAYOUT), \
                mock.patch.object(chart, "snapshot", side_effect=["planning.png", "confirmed.png"]) as snap:
            pending = {"through": at("10:20"), "pending": [plan], "confirmations": [], "structure": structure}
            sd.notify_research(CFG, pending, at("10:21"), chart_drawn=True)
            sd.notify_research(CFG, pending, at("10:21"), chart_drawn=True)
            self.assertEqual(send.call_count, 1)
            self.assertEqual(send.call_args.args[0], "Trade 1 · QUANT WATCH · LONG (CE)")
            self.assertIn("Trigger · Close above 22,720.00\nInvalidation · Low below 22,703.00\n"
                          "Valid through · 10:50 IST", send.call_args.args[1])
            self.assertIn("1H bearish · 15m bullish", send.call_args.args[1])
            self.assertIn("BOS above 22,710.00 · 22 Oct 10:00 IST · Protected low 22,690.00", send.call_args.args[1])
            self.assertIn("Continuation high 22,740.00", send.call_args.args[1])
            self.assertIn("15m wick sweep · high 22,740.00", send.call_args.args[1])
            self.assertEqual(send.call_args.kwargs["photo"], "planning.png")
            self.assertEqual(snap.call_args.kwargs["through"], "10:55")
            self.assertEqual(snap.call_args.kwargs["since"], "09:15")

            later = dict(pending, through=at("10:25"), pending=[], confirmations=[confirmed])
            sd.notify_research(CFG, later, at("10:26"), chart_drawn=True)
            sd.notify_research(CFG, later, at("10:26"), chart_drawn=True)
            self.assertEqual(send.call_count, 2)
            self.assertEqual(send.call_args.args[0], "Trade 1 · QUANT CONFIRMED · LONG (CE)")
            self.assertIn("Confirming close · 22,726.10", send.call_args.args[1])
            self.assertIn("Watch opened · 10:20 IST\nVariants · LS-001 / LS-003", send.call_args.args[1])
            self.assertIn("1H bearish · 15m bullish", send.call_args.args[1])
            self.assertEqual(send.call_args.kwargs["photo"], "confirmed.png")
            self.assertEqual(snap.call_count, 2)
            self.assertEqual(snap.call_args.kwargs["through"], "10:40")

            stale = {"through": at("10:30"), "confirmations": [dict(confirmed, known="10:30",
                     confirmed_at=at("10:30").isoformat())]}
            sd.notify_research(CFG, stale, at("10:35"), chart_drawn=True)
            sd.notify_research(CFG, stale, at("10:31"), chart_drawn=True)
            self.assertEqual(send.call_count, 2)
            self.assertEqual(N.read_json("research-intraday.json")["through"], at("10:30").isoformat())

    def test_research_short_plan_falls_back_to_text_and_marks_levels(self):
        sd = load("trader-liquidity", "sweepday")
        chart = sd.TV
        plan = {"side": "PE", "sweep_known_at": at("10:20").isoformat(), "deadline": at("10:30").isoformat(),
                "trigger": 22703, "invalidation": 22720, "pool": 22710, "trade_number": 2}
        screen = {"through": at("10:20"), "caption": "Research", "pending": [plan], "confirmations": []}
        o = {"session": D.isoformat(), "close": 22711, "research": screen}
        with tempfile.TemporaryDirectory() as home, mock.patch.object(N, "HOME", home), \
                mock.patch.object(N, "telegram", return_value=True) as send, mock.patch.object(sd, "log"), \
                mock.patch.object(chart, "LAYOUT", chart.CLAUDE_LAYOUT), \
                mock.patch.object(chart, "snapshot", side_effect=chart.TVError("unavailable")) as snapshot:
            shapes = chart.research_shapes(o, "boxes")
            [watch] = shapes
            self.assertEqual(watch["shape"], "rectangle")
            self.assertEqual((watch["point"]["price"], watch["point2"]["price"]), (22720, 22703))
            self.assertEqual(watch["text"], "LS PE watch · close < 22,703.00 by 10:30 · invalid > 22,720.00")
            self.assertEqual(watch["overrides"]["color"], chart.AMBER)
            self.assertEqual(watch["point"]["time"], chart.stamp_ts(plan["sweep_known_at"]))
            self.assertEqual(watch["point2"]["time"], chart.stamp_ts(plan["deadline"]))
            self.assertEqual(chart.research_shapes(dict(o, research=dict(screen, pending=[]))), [])
            sd.notify_research(CFG, screen, at("10:21"), chart_drawn=True)
            send.assert_called_once()
            self.assertEqual(send.call_args.args[0], "Trade 2 · QUANT WATCH · SHORT (PE)")
            self.assertIn("Trigger · Close below 22,703.00\nInvalidation · High above 22,720.00", send.call_args.args[1])
            self.assertIsNone(send.call_args.kwargs["photo"])

            closed = dict(screen, through=at("10:25"), pending=[], closed_watches=[
                dict(plan, closed_at=at("10:25").isoformat(), reason="sweep_extreme_invalidated")])
            sd.notify_research(CFG, closed, at("10:26"), chart_drawn=True)
            sd.notify_research(CFG, closed, at("10:26"), chart_drawn=True)
            self.assertEqual(send.call_count, 2)
            self.assertEqual(send.call_args.args[0], "Trade 2 · QUANT INVALIDATED (PE)")
            self.assertIn("10:25 IST · High above 22,720.00", send.call_args.args[1])
            self.assertIsNone(send.call_args.kwargs["photo"])
            snapshot.assert_called_once()

    def test_paper_plan_alerts_and_chart_lines(self):
        sd = load("trader-liquidity", "sweepday")
        chart = sd.TV
        from quant_research.models import Bar, Session
        from quant_research.paper_plan import plan
        session = Session(D, at("09:15"), at("15:30"))
        starts = session.starts()
        base = 22000.0

        def bars(upto, gap=False):
            out = []
            for s in starts[:starts.index(at(upto))]:
                o, h, l, c = base, base + 2, base - 2, base
                if s == at("10:00"):
                    o, h, l, c = (base - 40, base - 39, base - 41, base - 40) if gap else (base, base + 5, base - 1, base + 4)
                if s == at("10:05") and not gap:
                    o, h, l, c = base + 4, base + 32, base + 3, base + 30
                out.append(Bar(s, o, h, l, c))
            return out

        conf = [{"confirmed_at": at("10:00").isoformat(), "side": "CE", "stop": base - 5, "price": base,
                 "trade_number": 1, "pool": base - 6},
                {"confirmed_at": at("10:00").isoformat(), "side": "PE", "stop": base + 25, "price": base,
                 "trade_number": 2, "pool": base + 20}]

        def titles(upto, gap=False):
            paper = plan({"confirmations": conf}, bars(upto, gap), 300.0)
            return [m[0] for m in sd.paper_messages({"through": at(upto), "paper": paper})], paper

        self.assertEqual(titles("10:00")[0], ["Paper 1 · BUY CE NOW · 1:1.5", "Paper · SKIP PE signal"])
        self.assertEqual(titles("10:05")[0], ["Paper 1 · ENTERED CE at 22,000.00"])
        done, paper = titles("10:10")
        self.assertEqual(done, ["Paper 1 · TARGET HIT +1.50R (CE)"])
        self.assertEqual(titles("10:05", gap=True)[0], ["Paper · CANCEL CE at the open"])
        self.assertEqual(list(sd.paper_messages({"through": at("10:00"), "confirmations": []})), [])
        report = {"session": D.isoformat(), "close": base, "day_hl": (base - 50, base + 50),
                  "research": {"caption": "Quant", "confirmations": [], "paper": paper}}
        with mock.patch.object(chart, "LAYOUT", chart.CLAUDE_LAYOUT):
            shapes = chart.research_shapes(report, "boxes")
        [box] = [s for s in shapes if s["shape"] == "long_position"]
        self.assertEqual((box["point"]["price"], box["overrides"]["profitLevel"], box["overrides"]["stopLevel"]),
                         (base, 630, 420))                              # target +31.5, stop -21, in 0.05 ticks
        self.assertEqual((box["point"]["time"], box["point2"]["time"]),
                         (chart.stamp_ts(at("10:00").isoformat()), chart.stamp_ts(at("10:10").isoformat())))
        self.assertEqual(shapes, [box])                                   # no labels, arrows or P&L

    def test_research_eod_failure_does_not_raise(self):
        sd = load("trader-liquidity", "sweepday")
        source = mock.Mock()
        source.completed_screen.side_effect = ValueError("incomplete bars")
        data = {"now": at("15:30"), "today": []}
        with mock.patch.object(sd, "research_review", return_value=source), mock.patch.object(sd, "log") as log:
            self.assertIsNone(sd.research_eod(data, D))
        source.completed_screen.assert_called_once_with(D, data["now"], data["today"], include_patterns=True,
                                                        plan_rules=source.PlanRules.from_config.return_value)
        log.assert_called_once_with("Quant Research recap unavailable: incomplete bars")

    def test_sweepday_pieces(self):
        sd = load("trader-liquidity", "sweepday")
        p = sd.plist_dict()
        self.assertEqual(p["ProgramArguments"][:2], [sd.PYTHON, "-u"])
        self.assertEqual([(x["Weekday"], x["Hour"], x["Minute"]) for x in p["StartCalendarInterval"]],
                         [(w, 9, 0) for w in range(1, 6)])
        with mock.patch.object(sd.sys, "platform", "linux"):
            self.assertIn("not supported", sd.schedule_text())
            self.assertEqual(sd.install_schedule(mock.Mock()), 1)
            self.assertEqual(sd.uninstall_schedule(mock.Mock()), 1)
        rang = []
        with mock.patch.object(sd.N, "notify", side_effect=lambda t, m, c=None: rang.append(t)):
            once = sd.Once(CFG)
            once.bad("tv", "TV down", "x")
            once.bad("tv", "TV down", "x")
            once.good("tv")
            once.bad("tv", "TV down", "x")
        self.assertEqual(rang, ["TV down", "TV down"])                          # once per outage
        with mock.patch.object(sd.N, "credentials", return_value=("1", "t")), \
                mock.patch.object(sd.N, "token_expiry", return_value=datetime.datetime(2026, 10, 19, 8, 0)), \
                mock.patch.object(sd.N, "now_ist", return_value=at("09:00", datetime.date(2026, 10, 19))):
            ok, why = sd.token_state()
        self.assertFalse(ok)
        self.assertIn("token --set", why)
        with mock.patch.object(sd.N, "now_ist", return_value=datetime.datetime(2026, 10, 18, 9, 0)):   # a Sunday
            self.assertEqual(sd.run(mock.Mock(until="15:30", every=60)), 0)

    def test_late_start_keeps_poll_interval_after_catch_up(self):
        sd = load("trader-liquidity", "sweepday")
        started = datetime.datetime(2026, 11, 4, 10, 0)
        closed = started.replace(hour=15, minute=30)
        bar = {"t": started - sd.STEP, "c": 23000, "l": 22990, "h": 23010}
        data = {"day": started.date(), "now": started, "today": [bar], "prior": {}}
        intraday = {"complete": False, "through": started}
        final = {"complete": True, "through": closed}
        with mock.patch.object(sd.N, "now_ist", side_effect=[started, started, started, closed, closed, closed]), \
                mock.patch.object(sd, "log"), \
                mock.patch.object(sd, "token_state", return_value=(True, "ok")), \
                mock.patch.object(sd, "tv_state", return_value=(True, "ok")), \
                mock.patch.object(sd, "settle_paper") as settle, \
                mock.patch.object(sd, "quant_end_of_day") as recap, \
                mock.patch.object(sd.LiveResearch, "update", side_effect=[intraday, final]), \
                mock.patch.object(sd, "notify_research") as research_alert, \
                mock.patch.object(sd.N, "write_json"), \
                mock.patch.object(sd.N, "load_ledger", side_effect=AssertionError("paper ledger called")) as ledger, \
                mock.patch.object(sd.L, "load", return_value=data), \
                mock.patch.object(sd.L, "read", side_effect=AssertionError("legacy rule engine called")) as legacy, \
                mock.patch.object(sd.ST, "Stages") as stages, \
                mock.patch.object(sd, "notify_stage_alerts") as stage_alerts, \
                mock.patch.object(sd, "draw_quant") as draw, mock.patch.object(sd.time, "sleep") as sleep, \
                mock.patch.object(sd.time, "monotonic", side_effect=[100, 104, 160]):
            self.assertEqual(sd._day(mock.Mock(until="15:30", every=60)), 0)
            sleep.assert_called_once_with(56)
            self.assertIs(draw.call_args_list[0].args[0]["research"], intraday)
            self.assertIs(recap.call_args.args[1]["research"], final)
            self.assertEqual(research_alert.call_count, 2)
            self.assertIs(research_alert.call_args_list[0].args[1], intraday)
            self.assertIs(research_alert.call_args_list[1].args[1], final)
            self.assertEqual(draw.call_args_list[0].args[0]["workflow"], "quant-only")
            self.assertNotIn("research", data)
            for disabled in (ledger, legacy, settle, stages, stage_alerts):
                disabled.assert_not_called()

    def test_quant_only_chart_and_recap_never_read_paper_state(self):
        sd = load("trader-liquidity", "sweepday")
        screen = {"caption": "Quant Research (spot only) · 0 confirmations", "complete": False,
                  "confirmations": [], "pending": [], "through": at("10:00")}
        data = {"day": D, "now": at("10:00"), "today": [], "prior": {D: [{"c": 22700}]}}
        observation = sd.quant_read(data, screen)
        with mock.patch.object(sd.TV, "LAYOUT", sd.TV.CLAUDE_LAYOUT):
            self.assertEqual(sd.TV.spec(observation, [{"legacy": "paper position"}]),
                             sd.TV.research_shapes(observation))
        with mock.patch.object(sd.TV, "sync", return_value={"drawn": True}) as sync:
            self.assertEqual(sd.draw_quant(observation), {"drawn": True})
            sync.assert_called_once_with(observation)
        with tempfile.TemporaryDirectory() as home, mock.patch.object(N, "HOME", home), \
                mock.patch.object(N, "load_ledger", side_effect=AssertionError("paper ledger called")), \
                mock.patch.object(N, "notify") as notify, mock.patch.object(sd, "log"):
            path = sd.quant_end_of_day(CFG, observation, D, picture=False)
            self.assertEqual(path, os.path.join(home, "quant-research", f"{D}.md"))
            with open(path) as file:
                summary = file.read()
            self.assertIn("Incomplete session; counts are provisional", summary)
            self.assertIn(screen["caption"], summary)
            self.assertNotIn("Paper trades", summary)
            self.assertFalse(os.path.exists(os.path.join(home, "ledger.json")))
            notify.assert_called_once_with("NIFTY Quant Research done",
                                          "Incomplete session; counts are provisional\n\n" + screen["caption"],
                                          CFG, photo=None)

    def test_quant_failure_has_no_legacy_fallback_and_paper_replay_cli_is_disabled(self):
        sd = load("trader-liquidity", "sweepday")
        tracker = mock.Mock(error="Revised bars")
        tracker.update.return_value = None
        with mock.patch.object(N, "write_json") as write, mock.patch.object(sd, "draw_quant") as draw, \
                mock.patch.object(sd, "notify_research") as alert:
            with self.assertRaisesRegex(N.NiftyError, "Revised bars"):
                sd.quant_pass({}, tracker, CFG, True)
            for disabled in (write, draw, alert):
                disabled.assert_not_called()
        with mock.patch.object(sd, "replay") as replay, mock.patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaises(SystemExit) as error:
                sd.main(["replay"])
            self.assertEqual(error.exception.code, 2)
            replay.assert_not_called()

    def test_quant_review_cli_reports_only_research(self):
        sd = load("trader-liquidity", "sweepday")
        review = sd.research_review()
        data = mock.Mock()
        session = mock.Mock(day=D)
        screen = {"candidates": 3, "confirmations": [{}], "counts": {"LS-001": 1, "LS-002": 0},
                  "rejections": {"confirmation_expired": 2}}
        with mock.patch.object(review, "read_dataset", return_value=data), \
                mock.patch.object(review, "local_spot_paths", return_value=[]), \
                mock.patch.object(review, "completed_session", return_value=session), \
                mock.patch.object(review, "session_screen", return_value=screen) as session_screen, \
                mock.patch.object(review.N, "load_ledger", side_effect=AssertionError("paper ledger called")), \
                mock.patch.object(review.Path, "read_text", side_effect=AssertionError("paper recap read")), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as output:
            self.assertEqual(sd.main(["research-review", "--day", D.isoformat(), "--interval", "5"]), 0)
            session_screen.assert_called_once_with(data, D, include_patterns=True, plan_rules=mock.ANY)
            self.assertEqual(sd.main(["research-review", "--day", D.isoformat(), "--interval", "5", "--ls-only"]), 0)
            self.assertEqual(session_screen.call_args, mock.call(data, D, include_patterns=False, plan_rules=mock.ANY))
            self.assertEqual(sd.main(["research-review", "--day", D.isoformat(), "--interval", "5",
                                      "--liquidity-patterns"]), 0)
            self.assertEqual(session_screen.call_args, mock.call(data, D, include_patterns=True, plan_rules=mock.ANY))
        self.assertIn("NIFTY Quant Research review", output.getvalue())
        self.assertIn("LS-001  1 passed", output.getvalue())
        self.assertIn("confirmation expired  2", output.getvalue())
        self.assertNotIn("Paper", output.getvalue())

    def test_experimental_liquidity_alerts_chart_and_restart_checkpoint(self):
        sd = load("trader-liquidity", "sweepday")
        plan = {"pattern_id": "pool/LP-PULLBACK", "family": "LP-PULLBACK", "side": "CE", "pool": 22700,
                "opened_at": at("10:20").isoformat(), "deadline": at("10:35").isoformat(),
                "trigger": 22715, "invalidation": 22701}
        signal = dict(plan, confirmed_at=at("10:25").isoformat(), price=22717, stop=22700)
        patterns = {"counts": {"LP-PULLBACK": 0}, "pending": [plan], "confirmations": []}
        screen = {"through": at("10:20"), "caption": "Quant Research", "confirmations": [],
                  "patterns": patterns, "structure": {"60": {"bias": "bullish"},
                                                      "15": {"bias": "unconfirmed", "last_break": None, "sweeps": []}}}
        with tempfile.TemporaryDirectory() as home, mock.patch.object(N, "HOME", home), \
                mock.patch.object(N, "telegram", return_value=True) as send, mock.patch.object(sd, "log"), \
                mock.patch.object(sd.TV, "LAYOUT", sd.TV.CLAUDE_LAYOUT), \
                mock.patch.object(sd.TV, "snapshot", return_value="pattern.png") as snapshot:
            sd.notify_research(CFG, screen, at("10:21"), chart_drawn=True)
            sd.notify_research(CFG, screen, at("10:21"), chart_drawn=True)
            send.assert_called_once()
            self.assertEqual(send.call_args.args[0], "EXPERIMENTAL LP-PULLBACK WATCH (CE)")
            self.assertIn("Close above 22,715.00", send.call_args.args[1])
            self.assertIn("1H bullish · 15m unconfirmed", send.call_args.args[1])
            self.assertEqual(snapshot.call_args.kwargs["through"], "10:40")
            observation = {"session": D.isoformat(), "close": 22710, "research": screen}
            shapes = sd.TV.research_shapes(observation, "boxes")
            self.assertTrue(any(shape.get("text", "").startswith("PB CE watch · close > 22,715.00") for shape in shapes))
            self.assertTrue(any(shape["shape"] == "rectangle" for shape in shapes))
            later = dict(screen, through=at("10:25"), patterns=dict(patterns, pending=[], confirmations=[signal]))
            sd.notify_research(CFG, later, at("10:26"), chart_drawn=True)
            sd.notify_research(CFG, later, at("10:26"), chart_drawn=True)
            self.assertEqual(send.call_count, 2)
            self.assertEqual(send.call_args.args[0], "EXPERIMENTAL LP-PULLBACK CONFIRMED (CE)")
            self.assertIn("stop reference · 22,700.00", send.call_args.args[1])
            self.assertIn("1H bullish · 15m unconfirmed", send.call_args.args[1])
            shapes = sd.TV.research_shapes(dict(observation, research=later))
            self.assertEqual(shapes, [])                                  # confirmed, not traded: the watch box goes

    def test_pattern_opt_in_reaches_live_screen_and_review_without_orders(self):
        sd = load("trader-liquidity", "sweepday")
        review = mock.Mock()
        review.screen_caption.return_value = "Quant and experimental liquidity"
        review.IntradayScreen.return_value.update.return_value = {"complete": False}
        with mock.patch.object(sd, "research_review", return_value=review):
            tracker = sd.LiveResearch(include_patterns=True, interval=1)
            result = tracker.update({"day": D, "now": at("10:00"), "today": []})
        self.assertEqual(result["caption"], "Quant and experimental liquidity")
        review.IntradayScreen.assert_called_once_with(review.local_dataset.return_value, D, include_patterns=True,
                                                      plan_rules=review.PlanRules.from_config.return_value, interval=1)
        with mock.patch.object(sd, "run", return_value=0) as run:
            self.assertEqual(sd.main(["run", "--liquidity-patterns"]), 0)
        self.assertTrue(run.call_args.args[0].liquidity_patterns)
        with mock.patch.object(sd, "run", return_value=0) as run:
            self.assertEqual(sd.main(["run"]), 0)
        self.assertTrue(run.call_args.args[0].liquidity_patterns)       # the full strategy is the default
        with mock.patch.object(sd, "run", return_value=0) as run:
            self.assertEqual(sd.main(["run", "--ls-only"]), 0)
        self.assertFalse(run.call_args.args[0].liquidity_patterns)
        source = mock.Mock()
        with mock.patch.object(sd, "research_review", return_value=source):
            sd.research_eod({"now": at("15:30"), "today": []}, D, include_patterns=False)
        self.assertFalse(source.completed_screen.call_args.kwargs["include_patterns"])

    def test_confirmation_alert_attaches_fresh_chart_and_falls_back_to_text(self):
        sd = load("trader-liquidity", "sweepday")
        o = {"session": "2026-10-28", "last_bar": "2026-10-28 10:20:00"}
        alerts = [("PLAN CANCELLED", "cancelled"), ("BUY CE ABOVE", "buy CE above"),
                  ("BUY PE BELOW", "buy PE below")]
        out = N.path("charts/confirmation-20261028-1020.png")
        with mock.patch.object(sd.L, "draw_quietly", return_value={"drawn": True}) as draw, \
                mock.patch.object(sd.TV, "snapshot", return_value=out) as snapshot, \
                mock.patch.object(sd.N, "notify") as notify:
            sd.notify_stage_alerts(CFG, o, alerts, tv_ok=True)
            draw.assert_called_once_with(o, CFG, False)
            snapshot.assert_called_once_with(datetime.date(2026, 10, 28), out, through="10:20")
            self.assertEqual(notify.call_args_list, [
                mock.call(*alerts[0], CFG),
                mock.call(*alerts[1], CFG, photo=out),
                mock.call(*alerts[2], CFG, photo=out),
            ])
            snapshot.side_effect = N.NiftyError("screenshot failed")
            notify.reset_mock()
            sd.notify_stage_alerts(CFG, o, alerts[1:2], tv_ok=True)
            notify.assert_called_once_with(*alerts[1], CFG, photo=None)

    def test_replay_expiry_and_fixed_strike_bars(self):
        self.assertEqual(N.replay_expiry(datetime.date(2026, 10, 22)), (datetime.date(2026, 10, 27), 1))
        self.assertEqual(N.replay_expiry(datetime.date(2026, 10, 27)), (datetime.date(2026, 11, 3), 2))   # rolls on expiry day
        self.assertEqual(N.replay_expiry(datetime.date(2026, 10, 27), False), (datetime.date(2026, 10, 27), 1))
        t0 = at("09:15", datetime.date(2026, 10, 22))
        atm_k = [22600, 22600, 22650, 22700]                                  # ATM drifts up over four bars

        def fake_rolling(dh, side, off, d0, d1, code=1, *a, **k):
            return [{"t": t0 + datetime.timedelta(minutes=5 * i), "o": 1, "h": 2, "l": 0.5, "c": 100 + 10 * i - off,
                     "k": atm_k[i] + 50 * off, "spot": 0, "iv": 12} for i in range(4)]
        with mock.patch.object(N, "rolling", side_effect=fake_rolling):
            b = N.rolling_strike_bars(None, "CE", 22600, datetime.date(2026, 10, 22))
        self.assertEqual([x["c"] for x in b], [100, 110, 121, 132])            # offsets 0, 0, -1, -2 for the same strike
        self.assertEqual([(x["o"], x["h"], x["l"]) for x in b[1:]], [(100, 110, 100), (110, 121, 110), (121, 132, 121)])
        with mock.patch.object(N, "rolling_strike_bars", return_value=["r"]) as r, \
                mock.patch.object(N, "option_bars", return_value=["o"]) as o:
            self.assertEqual(N.contract_bars(None, {"side": "CE", "strike": 22600, "rolling": {"code": 1}}, D), ["r"])
            self.assertEqual(N.contract_bars(None, {"security_id": 5}, D), ["o"])
        self.assertEqual(r.call_args[0][1:], ("CE", 22600, D, 1))

    def test_rolling_falls_back_to_one_day_requests(self):
        """Dhan refuses multi-day rollingoption ranges with DH-905: fetch the requested days one by one."""
        d0 = datetime.date(2026, 10, 22)
        calls = []

        class FakeDhan:
            fixtures = None

            def post(self, path, body):
                f, t = datetime.date.fromisoformat(body["fromDate"]), datetime.date.fromisoformat(body["toDate"])
                calls.append((f, t))
                if (t - f).days > 1:
                    raise N.DhanError("Dhan could not serve /charts/rollingoption: bad values (DH-905).")
                ts = [int(datetime.datetime.combine(x, N.OPEN).replace(tzinfo=N.IST).timestamp()) for x in (f, t)]
                return {"data": {"ce": {"timestamp": ts, "open": [1, 1], "high": [2, 2], "low": [0, 0], "close": [9, 8],
                                        "iv": [10, 10], "spot": [0, 0], "strike": [22600, 22600]}}}
        shutil.rmtree(HOME, ignore_errors=True)
        with mock.patch.object(N, "now_ist", return_value=at("02:00", datetime.date(2026, 10, 30))), \
                mock.patch.object(N.time, "sleep"):
            b = N.rolling(FakeDhan(), "CE", 0, d0, d0, 1)
            again = N.rolling(FakeDhan(), "CE", 0, d0, d0, 1)
        self.assertEqual([(x["t"], x["c"]) for x in b], [(at("09:15", d0), 9)])   # only 22 Oct, not the next day's bar
        self.assertEqual(again, b)
        self.assertIn((d0, d0 + datetime.timedelta(days=1)), calls)
        self.assertEqual(sum(1 for f, t in calls if (t - f).days == 1), 1)     # the day is cached after one request

    def test_replay_contract_prices_an_expired_week(self):
        bar = at("09:35", datetime.date(2026, 10, 22))
        sig = {"time": bar + datetime.timedelta(minutes=5), "bar": bar, "spot": 22626.55, "side": "CE", "interval": 5}
        with mock.patch.object(liq.N, "expiries", return_value=[datetime.date(2026, 11, 3)]), \
                mock.patch.object(liq.N, "rolling_strike_bars", return_value=[{"t": bar, "c": 151.25, "iv": 13.1}]):
            c, p = liq.replay_contract(None, CFG, sig, mock.Mock())
        self.assertEqual((c["expiry"], c["strike"], c["rolling"], c["name"]), ("2026-10-27", 22650, {"code": 1}, "NIFTY 27 OCT 22650 CE"))
        self.assertEqual((p["entry"], p["delta"]), (151.25, 0.5))
        self.assertTrue(c["security_id"].startswith("ROLLING-"))

    def test_cli_replay_from_cache_without_dhan(self):
        shutil.rmtree(HOME, ignore_errors=True)
        rows = [[b["t"].isoformat(), b["o"], b["h"], b["l"], b["c"]] for d in sorted(fixture_days()) for b in fixture_days()[d]]
        N.write_json("cache/history-5m.json", {"checked": "2026-10-19", "bars": rows})
        p = subprocess.run([sys.executable, os.path.join(ROOT, "skills", "trader-liquidity", "liquidity.py"),
                            "--now", "2026-10-19 09:30"], capture_output=True, text=True, env=dict(os.environ))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("BUY-SIDE SWEEP of 23,150", p.stdout)
        self.assertTrue(os.path.exists(os.path.join(HOME, "liquidity.json")))


stg = load("trader-liquidity", "stages")


def ev_sweep(at_, side, setup, pierced=None, edge=23000.0):
    return {"kind": "sweep", "side": side, "bar": "2026-11-02 %s:00" % at_, "at": at_, "pierced_at": pierced or at_,
            "edge": edge, "zone": {"lo": edge, "hi": edge, "labels": ["round"]}, "setup": setup}


def st_open(d="long", why="open", R=0.0, armed=False, adds=()):
    return {"dir": d, "option": "CE" if d == "long" else "PE", "entry": 23000.0, "stop": 22970.0, "risk": 30.0,
            "target": 23060.0, "be_level": 23030.0, "exit_model": "trail",
            "result": {"why": why, "R": R, "exit": 23000.0, "at": "11:00", "armed": armed, "stop_now": 22970.0},
            "adds": list(adds)}


def pend(side, since, level):
    return {"side": side, "since": since, "confirm_level": level, "extreme": level + (10 if side == "BSL" else -10),
            "confirm_close": "below" if side == "BSL" else "above", "deadline": "10:30",
            "zone": {"lo": level, "hi": level, "labels": ["round"]}}


def read_o(events=(), pending=(), now=None, add_now=None):
    return {"events": list(events), "pending": list(pending), "now": now, "add_now": add_now, "datr": 300.0, "tol": 12.0}


class Stages(unittest.TestCase):
    """stages.py: one alert per trade stage, in the user's words, never twice, never for what already happened."""

    def titles(self, s, o, taken=()):
        return [t for t, _ in s.step(o, set(taken))]

    def test_plan_then_cancel_for_each_reason(self):
        s = stg.Stages()
        self.assertEqual(self.titles(s, read_o(pending=[pend("BSL", "10:00", 23100), pend("BSL", "10:00", 23200),
                                                        pend("SSL", "10:05", 22900)])),
                         ["PLANNING SHORT ENTRY", "PLANNING SHORT ENTRY", "PLANNING LONG ENTRY"])   # two pools, one bar
        self.assertEqual(self.titles(s, read_o(pending=[pend("BSL", "10:00", 23104), pend("BSL", "10:00", 23200),
                                                        pend("SSL", "10:05", 22900)])), [])   # re-clustered: same plan
        held = dict(ev_sweep("10:30", "BSL", {}, "10:00", 23100), kind="accepted")
        no = ev_sweep("10:10", "SSL", {"none": "stop 52 pts away, over the 40-pt limit"}, "10:05", 22900)
        out = s.step(read_o(events=[held, no], pending=[pend("BSL", "10:00", 23200)]), set())
        self.assertEqual([t for t, _ in out], ["PLAN CANCELLED", "PLAN CANCELLED"])
        self.assertIn("the break held", out[0][1])
        self.assertIn("stop 52 pts away", out[1][1])
        out = s.step(read_o(events=[held, no]), set())                         # 23,200 left the WATCH list
        self.assertEqual(out[0][0], "PLAN CANCELLED")
        self.assertIn("went too far", out[0][1])
        self.assertEqual(self.titles(s, read_o(events=[held, no])), [])

    def test_a_setup_from_ce_level_to_book_profit(self):
        s = stg.Stages()
        s.step(read_o(pending=[pend("SSL", "09:30", 23000)]), set())
        e = ev_sweep("09:35", "SSL", st_open(), "09:30")
        out = s.step(read_o(events=[e]))
        self.assertEqual(out[0][0], "BUY CE ABOVE")
        self.assertTrue(out[0][1].startswith("Buy CE above NIFTY 23,000.00."))
        add = {"n": 1, "max": 2, "at": "09:55", "price": 23040.0, "levels": ["PDC 23,035"]}
        e = ev_sweep("09:35", "SSL", st_open(armed=True, adds=[add]), "09:30")
        self.assertEqual(self.titles(s, read_o(events=[e])), ["MOVE SL TO BREAKEVEN", "ADD NOW · +1 lot CE"])
        e = ev_sweep("09:35", "SSL", st_open(why="trail", R=3.5, armed=True, adds=[add]), "09:30")
        out = s.step(read_o(events=[e]), set())
        self.assertEqual([t for t, _ in out], ["BOOK PROFIT · trailing stop"])
        self.assertNotIn("+3.5R", out[0][1])
        self.assertEqual(self.titles(s, read_o(events=[e])), [])

    def test_pe_level_and_stop_alert(self):
        s = stg.Stages()
        e = ev_sweep("10:25", "BSL", st_open("short"))
        now = {"bar": e["bar"], "side": "BSL", "contract": {"name": "NIFTY 09 NOV 23700 PE", "ask": 120.5}}
        out = s.step(read_o(events=[e], now=now), set())
        self.assertEqual(out[0][0], "BUY PE BELOW")
        self.assertTrue(out[0][1].startswith("Buy PE below NIFTY 23,000.00."), out[0][1])
        self.assertIn("Option NIFTY 09 NOV 23700 PE (quoted ask 120.50).", out[0][1])
        e = ev_sweep("10:25", "BSL", st_open("short", why="stop", R=-1.0))
        self.assertEqual(self.titles(s, read_o(events=[e])), ["CLOSE TRADE · SL hit"])

    def test_a_paper_trade_leaves_the_exit_to_the_broker(self):
        s = stg.Stages()
        e = ev_sweep("10:25", "BSL", st_open("short"))
        s.step(read_o(events=[e]), set())
        e = ev_sweep("10:25", "BSL", st_open("short", why="stop", R=-1.0))
        led = {"positions": [], "trades": [{"setup": "sweep", "signal_time": "2026-11-02 10:30:00"}]}
        self.assertEqual(stg.taken_bars(led), {"2026-11-02 10:25:00"})
        self.assertEqual(self.titles(s, read_o(events=[e]), stg.taken_bars(led)), [])
        self.assertEqual(paper.exit_title({"reason": "stop", "pnl": -900}), "CLOSE TRADE · SL hit")
        self.assertEqual(paper.exit_title({"reason": "trail", "pnl": 7164}), "BOOK PROFIT · trailing stop")
        self.assertEqual(paper.exit_title({"reason": "time", "pnl": -50}), "CLOSE TRADE · 15:15")

    def test_a_replaced_setup_says_plan_changed(self):
        s = stg.Stages()
        s.step(read_o(events=[ev_sweep("10:00", "BSL", st_open("short"))]), set())
        out = s.step(read_o(events=[ev_sweep("10:00", "BSL", {"none": "replaced by the stronger 10:10 setup (pool 3)"}),
                                    ev_sweep("10:10", "BSL", st_open("short"))]), set())
        self.assertEqual([t for t, _ in out], ["PLAN CHANGED", "BUY PE BELOW"])
        self.assertIn("replaced by the stronger 10:10 setup", out[0][1])

    def test_a_late_start_alerts_only_what_is_still_live(self):
        done = ev_sweep("09:35", "SSL", st_open(why="stop", R=-1.0))
        armed = ev_sweep("10:20", "BSL", st_open("short", armed=True))
        live = ev_sweep("11:05", "SSL", st_open())
        o = read_o(events=[done, armed, live], pending=[pend("BSL", "11:00", 23300)],
                   now={"bar": live["bar"], "side": "SSL"})
        s = stg.Stages()
        s.seed(o)
        self.assertEqual(self.titles(s, o), ["PLANNING SHORT ENTRY", "BUY CE ABOVE"])
        armed = ev_sweep("10:20", "BSL", st_open("short", why="trail", R=1.8, armed=True))
        self.assertEqual(self.titles(s, read_o(events=[done, armed, live])), ["PLAN CANCELLED", "BOOK PROFIT · trailing stop"])

    def test_19_oct_bar_by_bar_and_a_replay_never_notifies(self):
        days = fixture_days()
        d = datetime.date(2026, 10, 19)
        prior = {x: v for x, v in days.items() if x < d}
        s, got = stg.Stages(), []
        for b in days[d]:
            now = b["t"] + datetime.timedelta(minutes=5)
            today = [x for x in days[d] if x["t"] + datetime.timedelta(minutes=5) <= now]
            o = liq.read({"day": d, "now": now, "prior": prior, "today": today, "dh": None, "offline": "t",
                          "live": False}, CFG)[0]
            got += [t for t, _ in s.step(o, set())]
        self.assertEqual(len(got), len(set((t, i) for i, t in enumerate(got))))
        self.assertIn("BUY CE ABOVE", got)                            # the 09:15 long (see the bias test)
        self.assertEqual(sum(t.startswith(("BOOK PROFIT", "CLOSE TRADE")) for t in got),
                         sum(t.startswith(("BUY CE ABOVE", "BUY PE BELOW")) for t in got) - sum(t == "PLAN CHANGED" for t in got))
        sd = load("trader-liquidity", "sweepday")
        rang, logged = [], []
        with mock.patch.object(sd.L, "cached_history", return_value=days), \
                mock.patch.object(sd, "token_state", return_value=(True, "ok")), \
                mock.patch.object(sd, "tv_state", return_value=(False, "off")), \
                mock.patch.object(sd, "take_replay"), mock.patch.object(sd, "take_replay_add"), \
                mock.patch.object(sd, "end_of_day"), mock.patch.object(sd, "log", side_effect=logged.append), \
                mock.patch.object(sd.N, "notify", side_effect=lambda *a, **k: rang.append(a)):
            sd.replay_day(CFG, d, datetime.time(9, 0), "test", draw=False)
        self.assertEqual(rang, [])
        self.assertTrue(any(l.startswith("STAGE BUY CE ABOVE") for l in logged), logged[:20])


class LiquiditySessionRetest(unittest.TestCase):
    def test_next_open_dedup_stop_first_and_combined_overlap(self):
        from quant_research.models import Bar, Session
        from research.liquidity_session_retest import audit
        session = Session(D, at("09:15"), at("15:30"))
        rows = [Bar(t, 110, 111, 109, 110) for t in session.starts()]
        rows[3] = Bar(at("09:30"), 110, 120, 109, 115)
        rows[4] = Bar(at("09:35"), 112, 132, 111, 131)
        rows[5] = Bar(at("09:40"), 120, 141, 109, 120)
        first = {"confirmed_at": at("09:30").isoformat(), "side": "CE", "stop": 100, "pool": 101,
                 "trade_number": 1}
        screen = {"confirmations": [first], "patterns": {"confirmations": [
            dict(first, family="LP-BREAKOUT", pattern_id="pool-a"),
            dict(first, family="LP-BREAKOUT", pattern_id="pool-b", pool=102),
            {"confirmed_at": at("09:35").isoformat(), "side": "PE", "stop": 125, "pool": 120,
             "family": "LP-REVERSAL", "pattern_id": "pool-c"},
            {"confirmed_at": at("09:40").isoformat(), "side": "CE", "stop": 110, "pool": 115,
             "family": "LP-PULLBACK", "pattern_id": "pool-d"}]}}
        result = audit(session, rows, screen)
        a, b, c = result["groups"]
        self.assertEqual(len(a["signal_ids"]), 3)
        self.assertEqual((a["entry"], a["target"], a["reason"], a["spot_R"]), (110, 130, "target", 2))
        self.assertEqual(a["exit_bar_end"], at("09:40").isoformat())
        self.assertFalse(b["combined_taken"])
        self.assertEqual((c["entry"], c["target"], c["reason"], c["spot_R"]), (120, 140, "stop", -1))
        self.assertTrue(c["combined_taken"])
        self.assertEqual(result["illustrative_combined"]["sum_spot_R"], 1)
        self.assertAlmostEqual(result["illustrative_combined"]["sum_stress_R"], 0.9908)
        rows[3] = Bar(at("09:30"), 99, 111, 98, 110)
        self.assertEqual(audit(session, rows, screen)["groups"][0]["blocked"], "entry_at_or_beyond_stop")
        with self.assertRaisesRegex(ValueError, "complete"):
            audit(session, rows[:-1], screen)


class QuantMarketStructure(unittest.TestCase):
    def test_one_minute_levels_draw_major_map_and_distinct_paper_setup_rays(self):
        chart = load("trader-liquidity", "tvdraw")
        base = {"created_at": at("09:35").isoformat(), "status": "eligible", "side": "support"}
        major = dict(base, type="PWH", price=22700)
        swings = [dict(base, type="swing", price=price, status="consumed")
                  for price in (22720, 22740, 22740.85, 22760)]
        trades = [
            {"pools": [22720], "side": "PE", "status": "target", "stop": 22735, "target": 22695},
            {"pools": [22740], "side": "CE", "status": "target", "stop": 22725, "target": 22765},
            {"pools": [22740.85], "side": "CE", "status": "stop", "stop": 22725, "target": 22765},
        ]
        review = {"interval": 1, "major_levels": [major], "pools": swings, "paper": {"trades": trades}}
        observation = {"session": str(D), "close": 22730, "research": review}
        with mock.patch.object(chart, "LAYOUT", chart.CLAUDE_LAYOUT):
            shapes = chart.research_shapes(observation, "levels")
        self.assertTrue(all(s["shape"] == "horizontal_ray" for s in shapes))
        self.assertEqual({s["point"]["price"]: s["text"] for s in shapes},
                         {22700: "PWH", 22720: "BUY PE · SL 22,735.00 · T 22,695.00", 22740: ""})

    def test_one_minute_sweeps_use_daily_pools_and_breakouts_use_major_levels(self):
        from quant_research.data import Dataset
        from quant_research.models import Bar, MINUTE, Session
        from quant_research.review import IntradayScreen

        day = datetime.date(2026, 11, 12)
        dates = [datetime.date(2026, 11, d) for d in (4, 5, 6, 9, 11, 12)]
        sessions = tuple(Session(d, at("09:15", d), at("15:30", d)) for d in dates)
        extremes = [(110, 90), (132, 95), (112, 80), (120, 92), (115, 94)]
        spot = {s.day: tuple(Bar(start, 100, high, low, 100) for start in s.starts())
                for s, (high, low) in zip(sessions, extremes)}
        data = Dataset("synthetic", {}, sessions, spot, (), {}, {},
                       {"calendar_coverage": ["2026-11-04", str(day)]}, ())
        live = IntradayScreen(data, day, interval=1, include_patterns=True)
        prices = [(106 if i == 5 else 105, 97, 100) for i in range(15)]
        prices.extend(((110, 101, 109), (111, 108, 110),
                       (120, 109, 118), (121, 117, 119),
                       (133.1, 120, 126), (130, 118, 119)))
        rows = [Bar(at("09:15", day) + i * MINUTE, close, high, low, close, MINUTE).as_ta()
                for i, (high, low, close) in enumerate(prices)]
        minor = live.update(at("09:32", day), rows)
        self.assertTrue(any(p["type"] == "swing" and p["price"] == 106 and p["status"] == "consumed"
                            for p in minor["pools"]))
        self.assertEqual(minor["patterns"]["episodes"], 0)

        major = live.update(at("09:34", day), rows)
        [breakout] = major["patterns"]["confirmations"]
        self.assertEqual((breakout["family"], breakout["pool_type"], breakout["pool"]),
                         ("LP-BREAKOUT", "PDH", 115))
        self.assertEqual(major["paper"]["trades"], [])
        final = live.update(at("09:36", day), rows)
        [sweep] = final["confirmations"]
        self.assertEqual((sweep["side"], sweep["pool_type"], sweep["pool"]), ("PE", "daily_swing", 132))
        self.assertFalse(any(p["price"] == 132 for p in final["daily_liquidity_pools"]))

    def test_daily_pools_are_rechecked_on_each_closed_minute(self):
        from dataclasses import replace
        from quant_research.data import Dataset
        from quant_research.models import Bar, MINUTE, Session
        from quant_research.review import IntradayScreen

        day = datetime.date(2026, 11, 12)
        dates = [datetime.date(2026, 10, d) for d in (22, 23, 26, 27, 28)] + [
            datetime.date(2026, 11, 11), day,
        ]
        sessions = tuple(Session(d, at("09:15", d), at("15:30", d)) for d in dates)
        extremes = [(110, 90), (130, 95), (112, 80), (132, 92), (120, 97), (115, 94)]
        spot = {s.day: tuple(Bar(start, 100, high, low, 100) for start in s.starts())
                for s, (high, low) in zip(sessions, extremes)}
        data = Dataset("synthetic", {}, sessions, spot, (), {}, {},
                       {"calendar_coverage": [str(dates[0]), str(day)]}, ())
        live = IntradayScreen(data, day, interval=1)
        opened = live.update(at("09:15", day), [])
        self.assertEqual({p["price"] for p in opened["daily_liquidity_pools"]}, {80, 132})
        daily = {p["price"]: p for p in opened["reference_levels"] if p["type"] == "daily_swing"}
        self.assertEqual({p: row["label"] for p, row in daily.items()}, {80: "Daily SSL", 132: "Daily BSL"})
        self.assertEqual(daily[132]["known_at"], at("15:30", dates[4]).isoformat())

        rows = [Bar(at("09:15", day) + i * MINUTE, 100, high, low, 100, MINUTE).as_ta()
                for i, (high, low) in enumerate(((132.9, 96), (133, 95), (110, 79)))]
        for hhmm, expected in (("09:16", {80, 132}), ("09:17", {80}), ("09:18", set())):
            screen = live.update(at(hhmm, day), rows)
            self.assertEqual({p["price"] for p in screen["daily_liquidity_pools"]}, expected)
            self.assertEqual({p["price"] for p in screen.get("reference_levels", ())
                              if p["type"] == "daily_swing"}, expected)

        partial = replace(data, spot={d: rows for d, rows in spot.items() if d != dates[4]})
        screen = IntradayScreen(partial, day, interval=1).update(at("09:15", day), [])
        self.assertEqual(screen["daily_liquidity_pools"], [])

    def test_historical_chart_levels_use_closed_swings_from_the_preceding_60_days(self):
        from quant_research.data import Dataset
        from quant_research.levels import historical_level_rows
        from quant_research.models import Bar, Session

        day = datetime.date(2026, 11, 12)
        dates = [datetime.date(2026, 9, 1), datetime.date(2026, 11, 9), datetime.date(2026, 11, 11), day]
        sessions = tuple(Session(d, at("09:15", d), at("15:30", d)) for d in dates)
        extremes = [(115, 85), (120, 80), (102, 98), (113, 87)]
        spot = {s.day: tuple(Bar(start, 100, high if i == 26 else 102, low if i == 45 else 98, 100)
                            for i, start in enumerate(s.starts()))
                for s, (high, low) in zip(sessions, extremes)}
        data = Dataset("synthetic", {}, sessions, spot, (), {}, {}, {}, ())
        rows = historical_level_rows(data, day, ())
        self.assertEqual([(r["price"], r["side"], r["label"]) for r in rows],
                         [(80, "support", "45m / 1H"), (120, "resistance", "45m / 1H")])
        self.assertTrue(all(r["known_at"][:10] < str(day) for r in rows))
        self.assertEqual([r["price"] for r in historical_level_rows(data, day, (120,))], [80])
        sd = load("trader-liquidity", "sweepday")
        observation = {"session": str(day), "research": {"reference_levels": rows},
                       "close": 200, "day_hl": (195, 205)}
        with mock.patch.object(sd.TV, "LAYOUT", sd.TV.CLAUDE_LAYOUT):
            shapes = sd.TV.research_shapes(observation, "levels")
        self.assertEqual([(s["point"]["price"], s["text"]) for s in shapes],
                         [(80, "45m / 1H"), (120, "45m / 1H")])

    def test_chart_marks_completed_week_and_month_levels_midweek(self):
        from dataclasses import replace
        from quant_research.data import Dataset
        from quant_research.models import Bar, Session
        from quant_research.review import IntradayScreen

        day = datetime.date(2026, 11, 12)
        prices = {
            datetime.date(2026, 10, 1): (120, 80),
            datetime.date(2026, 10, 30): (130, 90),
            datetime.date(2026, 11, 2): (220, 180),
            datetime.date(2026, 11, 6): (230, 190),
            datetime.date(2026, 11, 9): (310, 290),
            datetime.date(2026, 11, 11): (330, 300),
        }
        sessions = tuple(Session(d, at("09:15", d), at("15:30", d)) for d in (*prices, day))
        spot = {s.day: tuple(Bar(start, low, high, low, high) for start in s.starts())
                for s in sessions[:-1] for high, low in (prices[s.day],)}
        data = Dataset("synthetic", {}, sessions, spot, (), {}, {},
                       {"calendar_coverage": ["2026-10-01", str(day)]}, ())
        screen = IntradayScreen(data, day, interval=1).update(at("09:15", day), [])
        expected = {"PWH": 230, "PWL": 180, "PMH": 130, "PML": 80}
        self.assertEqual({row["type"]: row["price"] for row in screen["reference_levels"]
                          if row["type"] in expected}, expected)
        self.assertTrue(any(p["type"] == "PWH" and p["side"] == "support" for p in screen["major_levels"]))
        self.assertFalse(any(p["type"] == "PWH" for p in screen["pools"]))
        self.assertTrue(any(p["type"] == "PWL" for p in screen["pools"]))
        sd = load("trader-liquidity", "sweepday")
        observation = {"session": str(day), "research": screen, "close": 330, "day_hl": (325, 335)}
        with mock.patch.object(sd.TV, "LAYOUT", sd.TV.CLAUDE_LAYOUT):
            drawn = sd.TV.research_shapes(observation, "levels")
        self.assertEqual({s["text"]: s["point"]["price"] for s in drawn if s["text"] in expected}, expected)
        self.assertTrue(all(s["shape"] == "horizontal_ray" for s in drawn))

        partial = replace(data, spot={d: rows for d, rows in spot.items() if d != datetime.date(2026, 11, 6)})
        screen = IntradayScreen(partial, day, interval=1).update(at("09:15", day), [])
        self.assertEqual({row["type"]: row["price"] for row in screen["reference_levels"]
                          if row["type"] in expected},
                         {"PMH": 130, "PML": 80})

    def test_one_minute_live_pass_dispatches_each_fresh_close_after_a_delay(self):
        sd = load("trader-liquidity", "sweepday")
        now = at("10:03") + datetime.timedelta(seconds=30)
        rows = bars([100, 101, 102], start="10:00", step=1)
        data = {"day": D, "now": now, "today": rows, "prior": {}}
        earlier = {"through": at("10:02"), "interval": 1, "complete": False}
        latest = dict(earlier, through=at("10:03"))
        tracker = mock.Mock(interval=1, screen={"through": at("10:00")})
        tracker.update.side_effect = [earlier, latest]
        with mock.patch.object(sd, "notify_research") as alerts, mock.patch.object(sd.N, "write_json"), \
                mock.patch.object(sd.N, "now_ist", return_value=now):
            sd.quant_pass(data, tracker, CFG, tv_ok=False)
        self.assertEqual(tracker.update.call_args_list, [
            mock.call(dict(data, now=at("10:02"), today=rows[:2])), mock.call(data),
        ])
        self.assertEqual([call.args[1]["through"] for call in alerts.call_args_list],
                         [at("10:02"), at("10:03")])

    def test_one_minute_breakout_needs_a_confirmed_retest_for_the_paper_plan(self):
        from quant_research.levels import level
        from quant_research.liquidity_patterns import LiquidityPatterns
        from quant_research.models import Bar, MINUTE, Session
        from quant_research.paper_plan import plan
        from quant_research.strategy import as_pool

        sd = load("trader-liquidity", "sweepday")
        session = Session(D, at("09:30"), at("10:30"), MINUTE)
        pool = as_pool(level("swing", "resistance", "1m", 100, at("09:28"), at("09:29")), session.closes)
        scenarios = {
            "LP-PULLBACK": [(104, 100, 103), (109, 102, 108)],
            "LP-REVERSAL": [(104, 97, 97.5), (101, 96, 97), (99, 93, 95)],
        }
        for family, tail in scenarios.items():
            with self.subTest(family=family):
                engine = LiquidityPatterns(session)
                prices = [(105, 99, 104), (107, 103, 106), *tail]
                rows = []
                for i, (high, low, close) in enumerate(prices):
                    bar = Bar(session.opens + i * MINUTE, close, high, low, close, MINUTE)
                    rows.append(bar)
                    engine.update(bar, (pool,), ())
                    screen = {"through": bar.end, "interval": 1, "confirmations": [],
                              "patterns": engine.snapshot()}
                    if i == 1:
                        [message] = sd.research_messages(screen)
                        self.assertIn("LP-BREAKOUT WATCH", message[0])
                        self.assertEqual(plan(screen, rows, None)["trades"], [])
                    if i == 2 and family == "LP-REVERSAL":
                        [message] = sd.research_messages(screen)
                        self.assertIn("LP-BREAKOUT FAILED", message[0])
                        self.assertEqual(plan(screen, rows, None)["trades"], [])
                [trade] = plan(screen, rows, None)["trades"]
                self.assertEqual(trade["families"], [family])
                self.assertEqual(trade["entry_at"], rows[-1].end.isoformat())

    def test_one_minute_screen_builds_pools_and_matches_the_completed_review(self):
        from quant_research.data import Dataset
        from quant_research.models import Bar, MINUTE, Session
        from quant_research.review import IntradayScreen, session_screen, with_session_bars

        day_before = D - datetime.timedelta(days=1)
        previous = Session(day_before, at("09:15", day_before), at("15:30", day_before))
        session = Session(D, at("09:15"), at("15:30"))
        prior = tuple(Bar(start, 100, 102, 98, 101) for start in previous.starts())
        data = Dataset("synthetic", {}, (previous, session), {day_before: prior}, (), {}, {},
                       {"calendar_coverage": [str(day_before), str(D)]}, ())
        live = IntradayScreen(data, D, include_patterns=True, interval=1)
        rows = [{"t": session.opens + i * MINUTE, "o": 101, "h": 110 if i == 2 else 102, "l": 100, "c": 101}
                for i in range(375)]
        before = live.update(at("09:20") - datetime.timedelta(seconds=1), rows)
        self.assertEqual(before["through"], at("09:19"))
        self.assertFalse(any(p["price"] == 110 for p in before["pools"]))
        after = live.update(at("09:20"), rows)
        self.assertTrue(any(p["price"] == 110 for p in after["pools"]))
        context = live.update(at("10:15"), rows)["structure"]
        self.assertEqual([context[m]["closed_at"] for m in ("15", "60")], [at("10:15").isoformat()] * 2)
        final = live.update(session.closes, rows)
        self.assertTrue(final.pop("complete"))
        self.assertEqual(final.pop("through"), at("15:30"))
        replay = with_session_bars(data, session, rows, step=MINUTE)
        self.assertEqual(final, session_screen(replay, D, include_patterns=True))

    def test_wick_sweeps_continuations_and_protected_swing_shifts(self):
        from quant_research.market_structure import MarketStructure
        from quant_research.models import Bar

        step = datetime.timedelta(minutes=15)
        prices = [
            (105, 97, 101), (106, 96, 101), (110, 90, 101), (107, 97, 102), (108, 99, 104),
            (112, 98, 109), (114, 100, 112), (120, 105, 115), (118, 103, 110), (117, 104, 111),
            (123, 102, 120), (125, 104, 122), (124, 100, 102), (120, 99, 101), (118, 97, 99),
            (116, 92, 96), (115, 94, 97), (113, 95, 100), (114, 90, 91), (116, 94, 114),
            (118, 95, 116),
        ]
        structure = MarketStructure()
        states = []
        for i, (high, low, close) in enumerate(prices):
            structure.observe(Bar(at("09:15") + i * step, close, high, low, close, step))
            states.append(structure.snapshot())

        self.assertIsNone(states[5]["last_break"])
        self.assertEqual(states[5]["sweeps"], [{"boundary": "range", "side": "high", "level": 110}])
        self.assertEqual((states[6]["bias"], states[6]["protected"]), ("bullish", 97))
        self.assertEqual(states[6]["last_break"]["kind"], "initial_break")
        self.assertIsNone(states[8]["continuation"])
        self.assertEqual(states[9]["continuation"], 120)
        self.assertEqual(states[10]["sweeps"], [{"boundary": "continuation", "side": "high", "level": 120}])
        self.assertEqual(states[11]["last_break"], {"kind": "bos", "level": 120, "at": at("12:15").isoformat()})
        self.assertEqual(states[11]["protected"], 102)
        self.assertEqual(states[12]["sweeps"], [{"boundary": "protected", "side": "low", "level": 102}])
        self.assertEqual(states[12]["bias"], "bullish")
        self.assertEqual((states[13]["last_break"]["kind"], states[13]["bias"], states[13]["protected"]),
                         ("market_shift", "bearish", 125))
        self.assertEqual((states[18]["last_break"]["kind"], states[18]["protected"]), ("bos", 115))
        self.assertEqual(states[19]["sweeps"], [{"boundary": "protected", "side": "high", "level": 115}])
        self.assertEqual((states[20]["last_break"]["kind"], states[20]["bias"], states[20]["protected"]),
                         ("market_shift", "bullish", 90))

    def test_live_and_review_use_only_full_higher_timeframe_candles(self):
        from quant_research.data import Dataset
        from quant_research.models import Bar, Session
        from quant_research.review import IntradayScreen, session_screen

        previous_day = D - datetime.timedelta(days=1)
        previous = Session(previous_day, at("09:15", previous_day), at("15:30", previous_day))
        session = Session(D, at("09:15"), at("15:30"))
        spot = {s.day: tuple(Bar(start, 100, 102, 98, 101) for start in s.starts())
                for s in (previous, session)}
        data = Dataset("synthetic", {}, (previous, session), spot, (), {}, {},
                       {"calendar_coverage": [str(previous_day), str(D)]}, ())
        live = IntradayScreen(data, D, include_patterns=True)
        rows = [bar.as_ta() for bar in spot[D]]

        early = live.update(at("10:15") - datetime.timedelta(seconds=1), rows)["structure"]
        self.assertEqual(early["15"]["closed_at"], at("10:00").isoformat())
        self.assertEqual(early["60"]["closed_at"], at("15:15", previous_day).isoformat())
        on_close = live.update(at("10:15"), rows)["structure"]
        self.assertEqual([on_close[m]["closed_at"] for m in ("15", "60")], [at("10:15").isoformat()] * 2)
        final = live.update(session.closes, rows)["structure"]
        self.assertEqual(final["15"]["closed_at"], at("15:30").isoformat())
        self.assertEqual(final["60"]["closed_at"], at("15:15").isoformat())
        self.assertEqual(final, session_screen(data, D, include_patterns=True)["structure"])


class Telegram(unittest.TestCase):
    """Alerts to the user's own Telegram bot: never in tests, never raises, the token never in an error."""
    C = {"bot_token": "123:SECRET", "chat_id": 42}

    def test_off_in_tests_and_fixtures(self):
        self.assertIsNone(N.telegram_creds())
        self.assertFalse(N.telegram("BUY NOW · long NIFTY", "x"))

    def test_text_photo_and_failures(self):
        calls = []
        with mock.patch.object(N, "_tg", side_effect=lambda c, m, f, photo=None, timeout=10: calls.append((m, f, photo))):
            self.assertTrue(N.telegram("SELL NOW · short NIFTY", "BUY the PE <now> & go", creds=self.C))
            self.assertTrue(N.telegram("NIFTY sweep day done", "x", photo=__file__, creds=self.C))
        m, f, _ = calls[0]
        self.assertEqual((m, f["chat_id"], f["parse_mode"]), ("sendMessage", 42, "HTML"))
        self.assertEqual(f["text"], "🔴 <b>SELL NOW · short NIFTY</b>\nBUY the PE &lt;now&gt; &amp; go")
        self.assertEqual((calls[1][0], calls[1][2]), ("sendPhoto", __file__))
        with mock.patch.object(N, "_tg", side_effect=N.NiftyError("Telegram sendMessage: HTTP 401 Unauthorized")):
            self.assertFalse(N.telegram("BUY NOW", "x", creds=self.C))      # logged, not raised
        err = urllib.error.HTTPError("https://api.telegram.org/bot123:SECRET/sendMessage", 401, "no", {}, None)
        with mock.patch.object(N.urllib.request, "urlopen", side_effect=err):
            with self.assertRaises(N.NiftyError) as e:
                N._tg(self.C, "sendMessage", {"chat_id": 42, "text": "x"})
        self.assertNotIn("SECRET", str(e.exception))

    def test_notify_sends_unless_turned_off(self):
        with mock.patch.object(N, "telegram") as t, mock.patch.object(N.sys, "platform", "linux"):
            N.notify("BOOK PROFIT · trailing stop", "+3.5R", dict(CFG))
            N.notify("x", "y", dict(CFG, notify_telegram=False))
        self.assertEqual(t.call_args_list, [mock.call("BOOK PROFIT · trailing stop", "+3.5R", None)])

    def test_setup_finds_the_chat_and_saves_privately(self):
        path = os.path.join(HOME, "tg", "credentials.json")
        answers = {"getMe": {"username": "flying_bull_bot"},
                   "getUpdates": [{"message": {"chat": {"id": 777, "type": "private", "first_name": "A"}}}]}
        with mock.patch.object(N, "TG_FILE", path), mock.patch.object(N.getpass, "getpass", return_value="9:TOKEN"), \
                mock.patch.object(N, "_tg", side_effect=lambda c, m, f, photo=None, timeout=10: answers.get(m, {})), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            N.main(["telegram", "--set"])
        with open(path) as f:
            saved = json.load(f)
        self.assertEqual((saved["bot_token"], saved["chat_id"], saved["bot_username"]), ("9:TOKEN", 777, "flying_bull_bot"))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertNotIn("9:TOKEN", out.getvalue())


class Pipeline(unittest.TestCase):
    """The whole chain on the recorded Oct 22 session, as the skills run it."""

    def run_skill(self, skill, script, *args, ok=(0,)):
        p = subprocess.run([sys.executable, os.path.join(ROOT, "skills", skill, script)] + list(args),
                           capture_output=True, text=True, env=dict(os.environ))
        self.assertIn(p.returncode, ok, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def test_replay_chain(self):
        shutil.rmtree(HOME, ignore_errors=True)
        os.makedirs(HOME)
        out = self.run_skill("trader-entry", "entry.py", "check", "--now", "2026-10-22 11:00", "--write")
        self.assertIn("TRIGGERED CE", out)
        self.assertIn("NIFTY 27 OCT 22750 CE", out)
        self.run_skill("trader-exit", "exit.py")
        out = self.run_skill("trader-budget", "size.py")
        self.assertIn("PAPER BUY 1 lot", out)
        out = self.run_skill("trader-broker", "paper.py", "buy", "--yes", "yes", ok=(1,))
        self.assertIn("no risk verdict", out)
        self.assertIn("PASS", self.run_skill("trader-risk", "check.py"))
        out = self.run_skill("trader-broker", "paper.py", "buy", ok=(1,))
        self.assertIn("needs the user's yes", out)
        out = self.run_skill("trader-broker", "paper.py", "buy", "--yes", "yes, paper buy it")
        self.assertIn("PAPER FILLED", out)
        out = self.run_skill("trader-broker", "paper.py", "manage", "--now", "2026-10-22 15:25")
        self.assertIn("STOP NIFTY 27 OCT 22750 CE", out)
        with open(os.path.join(HOME, "ledger-replay.json")) as fh:
            led = json.load(fh)
        self.assertEqual(len(led["trades"]), 1)
        self.assertEqual(led["trades"][0]["approved"]["words"], "yes, paper buy it")
        self.assertFalse(os.path.exists(os.path.join(HOME, "ledger.json")))   # the real paper account is untouched
        self.assertIn("BLOCK", self.run_skill("trader-risk", "check.py", ok=(2,)))

    def test_playbook_replay(self):
        """Oct 19 2026 (an expiry day): Setup A PE at 09:30, NIFTY touches the spot stop at 09:35, win-gate shuts the day."""
        shutil.rmtree(HOME, ignore_errors=True)
        os.makedirs(HOME)
        out = self.run_skill("trader-entry", "entry.py", "check", "--setup", "pdh", "--now", "2026-10-19 09:36", "--write")
        self.assertIn("TRIGGERED Setup A (breakout) PE", out)
        self.assertIn("NIFTY 27 OCT 23000 PE", out)
        out = self.run_skill("trader-exit", "exit.py")
        self.assertIn("NIFTY touches 23,039.05", out)
        self.assertIn("flat by 14:00", out)
        self.assertIn("playbook lots", self.run_skill("trader-budget", "size.py"))
        self.assertIn("PASS", self.run_skill("trader-risk", "check.py"))
        self.assertIn("Setup A", self.run_skill("trader-broker", "paper.py", "ticket"))
        self.run_skill("trader-broker", "paper.py", "buy", "--yes", "yes")
        out = self.run_skill("trader-broker", "paper.py", "manage", "--now", "2026-10-19 14:05")
        self.assertIn("09:35 STOP NIFTY 27 OCT 23000 PE", out)
        self.assertIn("(-1.03R)", out)
        out = self.run_skill("trader-entry", "entry.py", "check", "--setup", "pdh", "--now", "2026-10-19 11:00")
        self.assertIn("win-gate", out)
        self.assertIn("win-gate", self.run_skill("trader-risk", "check.py", ok=(2,)))

    def test_live_manage_settles_from_bars(self):
        """A live paper position nobody watched: manage finds the stop in the bars it missed."""
        shutil.rmtree(HOME, ignore_errors=True)
        os.makedirs(HOME)
        order, _, _ = size.size(plan_rec(mode="live"), CFG, ledger(), D)
        pos = paper._fill_record(order, 162.6, at("10:25"), "yes", CFG, {"at": "2026-10-22 10:25:00"})
        led = ledger()
        led["cash"] -= 162.6 * 65 + pos["entry_charges"]
        led["positions"].append(pos)
        N.save_ledger(led)
        out = self.run_skill("trader-broker", "paper.py", "manage")
        self.assertIn("STOP NIFTY 27 OCT 22750 CE", out)
        with open(os.path.join(HOME, "ledger.json")) as fh:
            led = json.load(fh)
        self.assertEqual((len(led["positions"]), led["trades"][0]["exit_time"]), (0, "2026-10-22 11:50:00"))


if __name__ == "__main__":
    unittest.main()
