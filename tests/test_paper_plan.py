"""The 1:1.5 paper plan for Quant confirmations (quant_research/paper_plan.py)."""
from datetime import date, datetime, time, timedelta
import random
import sys
import unittest

from quant_research.legacy import SKILLS
from quant_research.models import Bar, Session, STEP
from quant_research.paper_plan import PlanRules, caption, daily_range, follow, plan, signal_groups

sys.path[:0] = [str(SKILLS / "trader-analysis"), str(SKILLS / "trader-liquidity")]
from sweep import outcome  # noqa: E402
sys.path.insert(0, str(SKILLS.parent / "research"))
from liquidity_session_retest import observations  # noqa: E402

DAY = date(2026, 11, 3)
OPEN = datetime.combine(DAY, time(9, 15))
SESSION = Session(DAY, OPEN, OPEN.replace(hour=15, minute=30))
STARTS = SESSION.starts()
RANGE = 300.0                       # floor = max(15, 0.07 x 300) = 21 pts
BASE = 22000.0


def at(hhmm):
    return datetime.combine(DAY, time.fromisoformat(hhmm))


def flat_bars(n=75, price=BASE):
    return [Bar(STARTS[i], price, price + 2, price - 2, price) for i in range(n)]


def with_bar(bars, hhmm, o, h, l, c):
    i = STARTS.index(at(hhmm))
    bars[i] = Bar(STARTS[i], o, h, l, c)
    return bars


def ls(confirmed, side, stop, price=BASE, number=1, pool=None):
    return {"confirmed_at": at(confirmed).isoformat(), "side": side, "stop": stop, "price": price,
            "trade_number": number, "pool": pool or stop, "candle": (at(confirmed) - STEP).isoformat()}


def screen(*confirmations, patterns=()):
    out = {"confirmations": list(confirmations)}
    if patterns:
        out["patterns"] = {"confirmations": list(patterns)}
    return out


class PaperPlan(unittest.TestCase):
    def test_floor_widens_the_stop_and_the_target_is_one_and_a_half_r(self):
        bars = flat_bars()
        with_bar(bars, "10:00", BASE, BASE + 5, BASE - 1, BASE + 4)
        with_bar(bars, "10:05", BASE + 4, BASE + 32, BASE + 3, BASE + 30)     # reaches entry + 31.5
        p = plan(screen(ls("10:00", "CE", BASE - 5)), bars, RANGE)
        t, = p["trades"]
        self.assertEqual((t["entry"], t["stop"], t["risk"], t["target"]), (BASE, BASE - 21, 21.0, BASE + 31.5))
        self.assertEqual((t["status"], t["R"], t["exit_at"]), ("target", 1.5, at("10:10").isoformat()))
        self.assertEqual((p["day_r"], p["wins"], p["closed"]), (1.5, 1, 1))
        self.assertIn("Paper plan 1:1.5 · 1 trades (1 target / 0 stop / 0 time)", caption(p))

    def test_a_wide_structure_stop_is_kept_and_over_the_cap_is_skipped(self):
        bars = flat_bars()
        p = plan(screen(ls("10:00", "PE", BASE + 30), ls("11:00", "PE", BASE + 45, number=2)), bars, RANGE)
        self.assertEqual(p["trades"][0]["stop"], BASE + 30)          # 30 pts > 21 floor: unchanged
        self.assertEqual([(k["reason"], k["risk"]) for k in p["skipped"]], [("stop_over_cap", 45.0)])

    def test_stop_first_and_time_exit(self):
        bars = flat_bars()
        with_bar(bars, "10:00", BASE, BASE + 40, BASE - 30, BASE)        # touches both: the stop counts
        first = plan(screen(ls("10:00", "CE", BASE - 21)), bars, RANGE)["trades"][0]
        self.assertEqual((first["status"], first["R"]), ("stop", -1.0))
        quiet = plan(screen(ls("14:00", "PE", BASE + 21)), flat_bars(), RANGE)["trades"][0]
        self.assertEqual((quiet["status"], quiet["exit_at"]), ("time", at("15:15").isoformat()))

    def test_one_position_three_trades_and_the_daily_loss_stop(self):
        bars = flat_bars()
        with_bar(bars, "10:00", BASE, BASE + 1, BASE - 25, BASE - 22)      # trade 1 stopped at 10:05
        with_bar(bars, "10:30", BASE, BASE + 1, BASE - 25, BASE - 22)      # trade 2 stopped at 10:35
        signals = [ls("10:00", "CE", BASE - 21, number=1), ls("10:00", "PE", BASE + 25, number=2),
                   ls("10:30", "CE", BASE - 21, number=3), ls("11:00", "CE", BASE - 21, number=4)]
        p = plan(screen(*signals), bars, RANGE)
        self.assertEqual([t["status"] for t in p["trades"]], ["stop", "stop"])
        self.assertEqual([k["reason"] for k in p["skipped"]], ["position_open", "daily_loss_limit"])
        wins = flat_bars()
        for hhmm in ("10:00", "10:30", "11:00"):
            with_bar(wins, hhmm, BASE, BASE + 40, BASE - 1, BASE + 35)
        p = plan(screen(*[ls(h, "CE", BASE - 21, number=n) for n, h in enumerate(("10:00", "10:30", "11:00", "11:30"), 1)]),
                 wins, RANGE)
        self.assertEqual(len(p["trades"]), 3)
        self.assertEqual([k["reason"] for k in p["skipped"]], ["max_trades"])

    def test_live_plan_is_provisional_until_the_entry_candle_closes(self):
        bars = flat_bars(STARTS.index(at("10:00")))                        # closed through 10:00
        signals = screen(ls("10:00", "CE", BASE - 5, price=BASE + 1), ls("10:00", "PE", BASE + 30, number=2))
        p = plan(signals, bars, RANGE)
        t, = p["trades"]
        self.assertEqual((t["status"], t["entry_final"], t["entry"], t["stop"]), ("awaiting_entry", False, BASE + 1, BASE - 20))
        self.assertEqual(p["skipped"][0]["reason"], "position_open")
        self.assertTrue(p["open"])
        bars = flat_bars(STARTS.index(at("10:05")))
        t = plan(signals, bars, RANGE)["trades"][0]
        self.assertEqual((t["status"], t["entry_final"], t["entry"], t["stop"]), ("open", True, BASE, BASE - 21))

    def test_a_gap_through_the_stop_at_the_open_cancels(self):
        bars = flat_bars()
        with_bar(bars, "10:00", BASE - 40, BASE - 39, BASE - 41, BASE - 40)
        p = plan(screen(ls("10:00", "CE", BASE - 21)), bars, RANGE)
        self.assertEqual(p["trades"], [])
        self.assertEqual((p["skipped"][0]["reason"], p["skipped"][0]["planned_at_confirmation"]), ("entry_beyond_stop", True))

    def test_follow_matches_the_shared_sweep_outcome(self):
        rng = random.Random(7)
        for _ in range(300):
            price, bars = BASE, []
            for s in STARTS:
                o = price + rng.uniform(-3, 3)
                c = o + rng.uniform(-15, 15)
                bars.append(Bar(s, o, max(o, c) + rng.uniform(0, 8), min(o, c) - rng.uniform(0, 8), c))
                price = c
            k = rng.randrange(3, 68)
            d = rng.choice((1, -1))
            entry = bars[k + 1].o
            risk = rng.uniform(15, 40)
            stop = entry - d * risk
            mine = follow(bars, k + 1, d, entry, stop, risk, 1.5, time(15, 15))
            ref = outcome([b.as_ta() for b in bars], k, {"dir": "long" if d > 0 else "short", "entry": entry,
                                                          "stop": stop, "risk": risk, "target_r": 1.5})
            self.assertEqual((mine[0], mine[3]), (ref["why"], ref["i"]))
            self.assertAlmostEqual(mine[2], ref["R"])

    def test_signal_groups_match_the_session_retest_grouping(self):
        a = ls("10:00", "CE", BASE - 21, number=1)
        b = {"family": "LP-BREAKOUT", "pattern_id": "p1/LP-BREAKOUT", "confirmed_at": a["confirmed_at"], "side": "CE",
             "stop": BASE - 21, "price": BASE, "pool": BASE - 10}
        c = {"family": "LP-REVERSAL", "pattern_id": "p2/LP-REVERSAL", "confirmed_at": a["confirmed_at"], "side": "PE",
             "stop": BASE + 25, "price": BASE, "pool": BASE + 5}
        s = screen(a, patterns=(c, b))
        mine = [(g["confirmed_at"], g["side"], g["stop"], g["families"], g["signal_ids"], g["pools"]) for g in signal_groups(s)]
        ref = [(g["confirmed_at"], g["side"], g["stop"], g["families"], g["signal_ids"], g["pools"]) for g in observations(s)]
        self.assertEqual(mine, ref)
        self.assertEqual(mine[0][3], ["LS-SWEEP", "LP-BREAKOUT"])

    def test_rules_from_config_and_daily_range(self):
        cfg = {"sweep_stop_floor": 0.1, "sweep_stop_floor_pts": 20, "sweep_max_stop": 50, "max_trades_per_day": 2,
               "max_loss_per_trade": 4000, "daily_loss_limit": 12000, "flat_by": "15:00", "quant_target_r": 2}
        r = PlanRules.from_config(cfg)
        self.assertEqual((r.floor_range, r.floor_pts, r.max_stop, r.max_trades, r.day_loss_r, r.flat_by, r.target_r),
                         (0.1, 20.0, 50.0, 2, 2.0, time(15, 0), 2.0))
        self.assertEqual(PlanRules.from_config({}), PlanRules())
        days = [[Bar(STARTS[0], 100, 110, 90, 100)], [Bar(STARTS[0], 100, 130, 100, 120)]]
        self.assertEqual(daily_range(days), 25.0)
        self.assertIsNone(daily_range([]))

    def test_prior_range_ignores_special_short_sessions(self):
        from quant_research.review import prior_range

        class Data:
            def __init__(self, sessions, bars):
                self.sessions, self.bars = sessions, bars

            def complete(self, s):
                return True

            def session_bars(self, s):
                return self.bars[s.day]

        days = [DAY - timedelta(days=k) for k in (3, 2, 1)]
        regular = [Session(d, datetime.combine(d, time(9, 15)), datetime.combine(d, time(15, 30))) for d in days[:2]]
        muhurat = Session(days[2], datetime.combine(days[2], time(18, 0)), datetime.combine(days[2], time(19, 0)))
        bars = {regular[0].day: [Bar(regular[0].opens, 100, 400, 100, 300)],
                regular[1].day: [Bar(regular[1].opens, 100, 200, 100, 150)],
                muhurat.day: [Bar(muhurat.opens, 100, 110, 100, 105)]}
        self.assertEqual(prior_range(Data(regular + [muhurat, SESSION], bars), DAY), 200.0)


if __name__ == "__main__":
    unittest.main()
