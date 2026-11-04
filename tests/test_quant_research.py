"""Offline synthetic fixtures for the research workflow."""
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from pathlib import Path
import tempfile
import unittest

from quant_research.agents import Capability, Role, access
from quant_research.data import Dataset, OptionBar
from quant_research.execution import (SCENARIOS, ExecutionRules, Portfolio, RiskPolicy, choose_contract, eligible_quote,
                                      fee_config, fees, net_at, net_target, simulate)
from quant_research.experiments.runner import experiment, main
from quant_research.levels import Frames, ZoneBook, ZoneRules, level
from quant_research.models import Bar, Contract, Quote, Session, STEP
from quant_research.records import Records, canonical
from quant_research.replay import ReplayDay
from quant_research.review import IntradayScreen, session_screen
from quant_research.statistics import folds, intervals, paired
from quant_research.strategy import Candidate, Signal, SweepRules, Sweeps, VARIANTS, as_pool, filter_signal, opposing_space
from research.quant_confirmation_quality import directional_close, sample_sessions, score_session, target_hit_rate

DAY = date(2026, 11, 3)
OPEN = datetime.combine(DAY, time(9, 15))
SESSION = Session(DAY, OPEN, OPEN.replace(hour=15, minute=30))
NEXT = date(2026, 11, 4)
FUTURE = Session(NEXT, OPEN.replace(day=4), SESSION.closes.replace(day=4))
OPT = Contract("test-ce", "CE", 100, NEXT, 65, OPEN - STEP, FUTURE.closes)


def bar(index, high=103, low=99, close=102):
    return Bar(OPEN + index * STEP, close, high, low, close)


def pool(price=100, side="support", known=OPEN - STEP):
    return as_pool(level("PDL", side, "D", price, OPEN - STEP, known), SESSION.closes)


def signal():
    return Signal(Candidate(pool(), bar(1, 101, 98, 100), ()), bar(2, 105, 99, 104), 97, "normal_vol/range")


def quote(at, bid=100, ask=101, qty=65, age=0):
    return Quote(OPT.security_id, at - timedelta(seconds=age), at, bid, ask, qty, qty)


def fixture(quotes=(), candles=(), spot=None):
    bars = tuple(Bar(at, 102, 103, 99, 102) for at in SESSION.starts()) if spot is None else spot
    return Dataset("synthetic", {}, (SESSION, FUTURE), {DAY: bars}, (OPT,), {OPT.security_id: quotes},
                   {OPT.security_id: candles}, {"options": "synthetic", "calendar_coverage": [str(DAY), str(NEXT)]}, ())


class LevelsAndSweeps(unittest.TestCase):
    def test_pivot_confirmation_and_tie(self):
        frames = Frames(SESSION)
        rows = [bar(i, h) for i, h in enumerate((105, 107, 112, 112, 108))]
        self.assertTrue(all(not list(frames.update(b)) for b in rows[:4]))
        [pivot] = list(frames.update(rows[4]))
        self.assertEqual((pivot.created_at, pivot.known_at), (rows[2].start, rows[4].end))

    def test_aligned_higher_frames_and_gap(self):
        frames = Frames(SESSION)
        result = []
        for i in range(60):
            result.extend(frames.update(bar(i, {8: 115, 28: 120}.get(i, 105))))
        self.assertEqual([(p.created_at, p.known_at) for p in result if p.timeframe == "60m"],
                         [(OPEN + 24 * STEP, OPEN + 60 * STEP)])
        self.assertIn((OPEN + 6 * STEP, OPEN + 15 * STEP),
                      [(p.created_at, p.known_at) for p in result if p.timeframe == "15m"])
        gap = Frames(SESSION)
        found = [p for i in (0, 1, 2, 3, 5, 6) for p in gap.update(bar(i, 115 if i == 2 else 105))]
        self.assertFalse(found)

    def test_cluster_strength_and_history(self):
        book = ZoneBook(ZoneRules(width=1, cluster_gap=3))
        one = level("swing", "support", "5m", 100, OPEN - STEP, OPEN)
        two = level("swing", "support", "5m", 103, OPEN, OPEN + STEP)
        book.add(one, 10)
        book.add(two, 10)
        old = book.history[0][1]
        self.assertEqual(old.upper_bound, 101)
        [zone] = book.active(OPEN + STEP)
        self.assertEqual(zone.source_level_ids, (one.level_id, two.level_id))
        self.assertEqual(zone.known_at, OPEN + STEP)
        for i, row in enumerate(((106, 103, 105), (106, 103, 105), (107, 105, 106), (110, 103, 109)), 1):
            book.observe(bar(i, *row), 10)
        book.score(OPEN + 5 * STEP)
        [zone] = book.active(OPEN + 5 * STEP)
        self.assertEqual(zone.touch_count, 2)
        score = zone.strength_score
        book.score(OPEN + 5 * STEP)
        self.assertEqual(book.active(OPEN + 5 * STEP)[0].strength_score, score)

    def test_break_retest_and_failed_break(self):
        book = ZoneBook(ZoneRules(width=1))
        book.add(level("swing", "resistance", "5m", 100, OPEN - STEP, OPEN), 10)
        breakout = bar(0, 105, 99, 103)
        book.observe(breakout, 10)
        self.assertEqual([e.kind for e in book.events], ["resistance_breakout"])
        book.resolve_breaks(bar(1, 104, 100, 103), tuple(book.current.values()))
        self.assertEqual([e.kind for e in book.events[-2:]], ["breakout_retest", "resistance_to_support"])
        book.observe(bar(2, 101, 95, 97), 10)
        book.resolve_breaks(bar(3, 105, 96, 103), tuple(book.current.values()))
        self.assertEqual(book.events[-1].kind, "failed_breakout")

    def test_known_before_open_and_consumed_once(self):
        sweeps = Sweeps()
        p = pool(known=OPEN)
        sweeps.add(p)
        sweeps.update(bar(0, 103, 98, 100), tuple)
        self.assertFalse(sweeps.candidates)
        sweeps.update(bar(1, 103, 98, 100), tuple)
        sweeps.update(bar(2, 105, 99, 104), tuple)
        sweeps.update(bar(3, 103, 98, 100), tuple)
        self.assertEqual(len(sweeps.candidates), 1)
        self.assertEqual(sweeps.pools[p.pool_id].consumed_at, bar(1).end)
        self.assertEqual(sweeps.signals[0].candidate.side, "CE")

    def test_confirm_expiry_and_ambiguity(self):
        for third, reason in [(bar(2, 105, 100, 102), "confirmation_expired"),
                              (bar(2, 107, 97, 106), "sweep_extreme_invalidated")]:
            sweeps = Sweeps()
            sweeps.add(pool())
            for row in (bar(0, 104, 98, 101), bar(1, 105, 99, 102), third):
                sweeps.update(row, tuple)
            self.assertEqual(sweeps.rejections[0].reason, reason)
            self.assertFalse(sweeps.signals)

    def test_opposing_candidate(self):
        sweeps = Sweeps()
        sweeps.add(pool())
        sweeps.add(pool(105, "resistance"))
        sweeps.update(bar(0, 107, 98, 102), tuple)
        self.assertEqual([r.reason for r in sweeps.rejections], ["opposing_candidate"] * 2)

    def test_filters_use_independent_prior_zones(self):
        s = signal()
        book = ZoneBook(ZoneRules(width=1))
        book.add(level("swing", "support", "15m", 100, OPEN - STEP, OPEN), 10)
        book.add(level("swing", "resistance", "60m", 107, OPEN - STEP, OPEN), 10)
        s = replace(s, candidate=replace(s.candidate, zones=book.active(OPEN)))
        self.assertIsNone(filter_signal(s, "LS-002", SweepRules()))
        self.assertIsNone(filter_signal(s, "LS-003", SweepRules()))
        self.assertEqual(filter_signal(s, "LS-004", SweepRules()), "zone_strength_below_threshold")
        self.assertEqual(filter_signal(s, "LS-005", SweepRules()), "insufficient_price_space")
        self.assertEqual(opposing_space(s.candidate.zones, 104, "CE"), 2)
        self.assertEqual(opposing_space(s.candidate.zones, 104, "PE"), 3)


class Execution(unittest.TestCase):
    def setUp(self):
        self.s = signal()
        self.q = quote(self.s.at + timedelta(seconds=1))
        self.rules = ExecutionRules()
        self.scenario = SCENARIOS[1]
        self.portfolio = Portfolio(RiskPolicy())

    def test_historical_contract(self):
        late = replace(OPT, security_id="later", strike=104, known_at=self.s.at + STEP)
        same_day = replace(OPT, security_id="expiry", expiry=DAY)
        self.assertEqual(choose_contract((same_day, OPT, late), (SESSION, FUTURE), self.s), OPT)
        with self.assertRaises(ValueError):
            replace(OPT, lot=0)
        with self.assertRaises(ValueError):
            replace(OPT, underlying="BANKNIFTY")

    def test_quote_thresholds_and_partial_fills(self):
        self.assertEqual(eligible_quote(replace(self.q, event_at=self.q.event_at - STEP), OPT, self.rules, True), "stale_quote")
        self.assertEqual(eligible_quote(replace(self.q, ask=110), OPT, self.rules, True), "spread_above_limit")
        self.assertEqual(eligible_quote(replace(self.q, ask_qty=64), OPT, self.rules, True),
                         "insufficient_depth_no_partial_fill")
        self.assertIsNone(eligible_quote(self.q, OPT, self.rules, True))

    def test_trade_target_fees_and_r(self):
        data = fixture((self.q, quote(self.q.available_at + STEP, 120, 121)))
        result = simulate(self.s, data, SESSION, self.portfolio, self.rules, self.scenario, 2)
        trade = result.trade
        self.assertIsNotNone(trade, result.reason)
        self.assertEqual(trade.reason, "net_target")
        self.assertEqual(trade.r, trade.net / trade.planned_risk)
        self.assertGreaterEqual(trade.r, 2)
        target = net_target(trade.entry.price, trade.planned_risk, 65, DAY, 0.05, 2)
        self.assertEqual(trade.target, target)
        self.assertLess(net_at(trade.entry.price, target - 0.05, 65, DAY), 2 * trade.planned_risk)
        self.assertEqual(fee_config(date(2026, 3, 31))["stt_sell_pct"], 0.10)
        self.assertEqual(fee_config(date(2026, 4, 1))["stt_sell_pct"], 0.15)
        self.assertGreater(fees(101, 120, 65, DAY), fees(101, 120, 65, date(2026, 3, 31)))
        again = simulate(self.s, data, SESSION, self.portfolio, self.rules, self.scenario, 2)
        self.assertEqual(again.reason, "duplicate_signal_or_order")

    def test_force_exit_missing_exit_and_suspension(self):
        trade = simulate(self.s, fixture((self.q, quote(SESSION.flat))), SESSION, self.portfolio,
                         self.rules, self.scenario, 2).trade
        self.assertEqual(trade.reason, "force_exit")
        fresh = Portfolio(RiskPolicy())
        missing = simulate(self.s, fixture((self.q,)), SESSION, fresh, self.rules, self.scenario, 2)
        self.assertEqual(missing.reason, "missing_exit_evidence")
        self.assertTrue(fresh.unresolved)
        self.assertIsNone(missing.trade)
        after = replace(self.s, confirmation=bar(4))
        data = fixture((quote(after.at + timedelta(seconds=1)),))
        self.assertEqual(simulate(after, data, SESSION, fresh, self.rules, self.scenario, 2).reason, "portfolio_position_open")

    def test_cutoff_and_risk(self):
        self.assertEqual(simulate(replace(self.s, confirmation=bar(71)), fixture(), SESSION,
                                  self.portfolio, self.rules, self.scenario, 2).reason, "past_session_cutoff")
        data = fixture((self.q,))
        self.assertEqual(simulate(self.s, data, SESSION, Portfolio(RiskPolicy(per_trade=0.0001)),
                                  self.rules, self.scenario, 2).reason, "trade_risk_limit")
        self.assertEqual(simulate(self.s, data, SESSION, Portfolio(RiskPolicy(concurrent=0.0001)),
                                  self.rules, self.scenario, 2).reason, "concurrent_risk_limit")
        self.assertEqual(simulate(self.s, data, SESSION, Portfolio(RiskPolicy(daily=0.0001)),
                                  self.rules, self.scenario, 2).reason, "daily_loss_limit")
        self.assertEqual(simulate(self.s, data, SESSION, Portfolio(RiskPolicy(emergency_at=self.s.at)),
                                  self.rules, self.scenario, 2).reason, "trading_suspended")

    def test_emergency_exit(self):
        emergency = self.q.available_at + STEP
        prices = (self.q, quote(emergency + timedelta(seconds=1)))
        trade = simulate(self.s, fixture(prices), SESSION, Portfolio(RiskPolicy(emergency_at=emergency)),
                         self.rules, self.scenario, 2).trade
        self.assertEqual(trade.reason, "emergency_exit")

    def test_candle_stop_takes_precedence_and_uses_next_open(self):
        def option(i, o, h, l, c):
            return OptionBar(OPT.security_id, Bar(OPEN + i * STEP, o, h, l, c), 100)
        candles = (option(3, 100, 101, 99, 100), option(4, 100, 200, 50, 100), option(5, 85, 90, 80, 85))
        opts = replace(self.rules, mode="candles", stop_model="FIXED_PREMIUM_STOP", premium_stop_pct=.05)
        result = simulate(self.s, fixture(candles=candles), SESSION, self.portfolio, opts, self.scenario, 2)
        self.assertIsNotNone(result.trade, result.reason)
        self.assertEqual(result.trade.reason, "premium_stop")
        self.assertEqual(result.trade.exit.reference, 85)

    def test_spot_stop_beats_equal_timestamp_target(self):
        spot = tuple(bar(i, 103, 96 if i == 3 else 99) for i in range(8))
        stop_at = bar(3).end
        data = fixture((self.q, quote(stop_at, 200, 201), quote(stop_at + timedelta(seconds=1), 89, 90)), spot=spot)
        trade = simulate(self.s, data, SESSION, self.portfolio, self.rules, self.scenario, 2).trade
        self.assertEqual((trade.reason, trade.trigger_at), ("spot_stop", stop_at))
        self.assertEqual(trade.exit.reference, 89.5)


class Experiment(unittest.TestCase):
    def test_prospective_target_rate_counts_stops_and_timed_exits(self):
        day = [("target", 2, 2), ("target", 2, 2), ("stop", -1, -1), ("time", 0, 0), ("time", 0, 0)]
        result = target_hit_rate([day, [], day, [], day])
        self.assertEqual(result["target_hit_rate"], 0.4)
        self.assertEqual(result["target_hit_rate_ci_95"], [0.4, 0.4])
        self.assertTrue(result["meets_target_rate"])
        self.assertTrue(result["supports_minimum_rate"])
        self.assertFalse(target_hit_rate([day[1:], day[1:]])["meets_target_rate"])
        self.assertIsNone(target_hit_rate([[], []])["target_hit_rate"])

    def test_prospective_confirmation_quality_boundaries(self):
        self.assertTrue(directional_close(bar(2, 104, 100, 103), "CE"))
        self.assertFalse(directional_close(bar(2, 104, 100, 102.99), "CE"))
        self.assertTrue(directional_close(bar(2, 104, 100, 101), "PE"))
        self.assertFalse(directional_close(bar(2, 104, 100, 101.01), "PE"))
        self.assertFalse(directional_close(bar(2, 100, 100, 100), "CE"))
        with self.assertRaisesRegex(ValueError, "40 verified regular sessions"):
            sample_sessions(fixture(), OPEN)

    def test_prospective_confirmation_quality_scores_from_next_open(self):
        rows = (bar(0), bar(1), bar(2, 104, 100, 102), Bar(bar(3).start, 105, 116, 104, 106))
        frame = ReplayDay(SESSION, rows, (), (), (), (), 0, (), ())
        confirmations = [{"candle": rows[2].start.isoformat(), "confirmed_at": rows[2].end.isoformat(),
                          "side": "CE", "stop": 100, "trade_number": number} for number in (1, 2)]
        [trade] = score_session(frame, confirmations, filtered=False)
        self.assertEqual(trade[:2], ("target", 2.0))
        self.assertAlmostEqual(trade[2], 2.0 - 0.0004 * 105 / 5)
        self.assertEqual(score_session(frame, confirmations, filtered=True), [])

    def test_missing_data_blocks_cli(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "spot.json"
            path.write_text("[]")
            self.assertEqual(main(["--spot", str(path), "--output", root]), 2)
            [artifact] = Path(root).glob("*/record.json")
            record = Records(root).read(artifact.parent.name)
            self.assertIn("historical_contract_master_missing", record["data_quality"]["blockers"])
            self.assertEqual(record["results"]["full"], {})

    def test_intraday_screen_waits_for_close_and_matches_completed_replay(self):
        previous_day = DAY - timedelta(days=1)
        previous = Session(previous_day, OPEN - timedelta(days=1), SESSION.closes - timedelta(days=1))
        prior = tuple(Bar(at, 102, 110, 100, 102) for at in previous.starts())
        current = [bar(i, 103, 100, 102) for i in range(75)]
        current[1] = bar(1, 103, 98, 101)
        current[2] = bar(2, 106, 101, 105)
        data = replace(fixture(spot=tuple(current)), sessions=(previous, SESSION, FUTURE),
                       spot={previous_day: prior, DAY: tuple(current)})
        live = IntradayScreen(data, DAY)
        raw = [b.as_ta() for b in current]
        before = live.update(current[2].end - timedelta(seconds=1), raw)
        self.assertEqual(before["through"], current[1].end)
        self.assertEqual(before["candidates"], 1)
        self.assertFalse(before["confirmations"])
        [plan] = before["pending"]
        self.assertEqual((plan["side"], plan["trigger"], plan["invalidation"]), ("CE", 103, 98))
        self.assertEqual(plan["trade_number"], 1)
        self.assertEqual(plan["deadline"], current[7].end.isoformat())
        after = live.update(current[2].end, raw)
        self.assertFalse(after["pending"])
        self.assertEqual(after["confirmations"][0]["sweep_known_at"], plan["sweep_known_at"])
        self.assertEqual(after["confirmations"][0]["trade_number"], plan["trade_number"])
        self.assertEqual(IntradayScreen(data, DAY).update(current[2].end, raw), after)
        self.assertEqual(after["confirmations"][0]["stop"], 97)
        self.assertEqual(after["confirmations"][0]["known"], "09:30")
        self.assertFalse(after["complete"])
        self.assertEqual(live.update(current[2].end, raw), after)
        revised = list(raw)
        revised[0] = dict(revised[0], h=104)
        with self.assertRaisesRegex(ValueError, "revised"):
            live.update(current[2].end, revised)
        with self.assertRaisesRegex(ValueError, "gap"):
            live.update(current[3].end, raw[:2] + raw[3:])
        result = live.update(SESSION.closes, raw)
        self.assertTrue(result.pop("complete"))
        self.assertEqual(result.pop("through"), SESSION.closes)
        self.assertEqual(result, session_screen(data, DAY))

    def test_intraday_pending_level_disappears_when_invalidated_or_expired(self):
        previous_day = DAY - timedelta(days=1)
        previous = Session(previous_day, OPEN - timedelta(days=1), SESSION.closes - timedelta(days=1))
        prior = tuple(Bar(at, 102, 110, 100, 102) for at in previous.starts())
        data = replace(fixture(), sessions=(previous, SESSION, FUTURE), spot={previous_day: prior})
        for low, reason in ((97, "sweep_extreme_invalidated"), (100, "confirmation_expired")):
            live = IntradayScreen(data, DAY)
            rows = [bar(0, 103, 100, 102), bar(1, 103, 98, 101), bar(2, 103, low, 102)]
            rows += [bar(i, 103, 100, 102) for i in range(3, 8)]
            raw = [b.as_ta() for b in rows]
            [watch] = live.update(rows[1].end, raw)["pending"]
            later = live.update(rows[2 if low == 97 else 7].end, raw)
            self.assertFalse(later["pending"])
            self.assertFalse(later["confirmations"])
            self.assertEqual(later["rejections"][reason], 1)
            [closed] = later["closed_watches"]
            self.assertEqual((closed["trade_number"], closed["closed_at"], closed["reason"]),
                             (watch["trade_number"], later["through"].isoformat(), reason))

    def test_intraday_confirms_on_sixth_candle_but_not_seventh(self):
        previous_day = DAY - timedelta(days=1)
        previous = Session(previous_day, OPEN - timedelta(days=1), SESSION.closes - timedelta(days=1))
        prior = tuple(Bar(at, 102, 110, 100, 102) for at in previous.starts())
        data = replace(fixture(), sessions=(previous, SESSION, FUTURE), spot={previous_day: prior})
        for qualifying in (7, 8):
            live = IntradayScreen(data, DAY)
            rows = [bar(i, 103, 100, 102) for i in range(9)]
            rows[1] = bar(1, 103, 98, 101)
            rows[qualifying] = bar(qualifying, 106, 101, 105)
            raw = [b.as_ta() for b in rows]
            before = live.update(rows[6].end, raw)
            self.assertEqual(len(before["pending"]), 1)
            self.assertFalse(before["confirmations"])
            after = live.update(rows[8].end, raw)
            self.assertFalse(after["pending"])
            self.assertEqual([c["confirmed_at"] for c in after["confirmations"]],
                             [rows[7].end.isoformat()] if qualifying == 7 else [])

    def test_intraday_confirmation_window_is_inclusive_and_caps_watches(self):
        previous_day = DAY - timedelta(days=1)
        previous = Session(previous_day, OPEN - timedelta(days=1), SESSION.closes - timedelta(days=1))
        prior = tuple(Bar(at, 102, 110, 100, 102) for at in previous.starts())
        data = replace(fixture(), sessions=(previous, SESSION, FUTURE), spot={previous_day: prior})
        for swept, crosses, expected in ((0, 1, None), (0, 2, "09:30"), (67, 68, "15:00"),
                                          (67, 69, None), (68, 69, None)):
            with self.subTest(swept=swept, crosses=crosses):
                rows = [bar(i, 103, 100, 102) for i in range(75)]
                rows[swept] = bar(swept, 103, 98, 101)
                rows[crosses] = bar(crosses, 106, 101, 105)
                raw = [b.as_ta() for b in rows]
                live = IntradayScreen(data, DAY)
                plan = live.update(rows[swept].end, raw)
                if swept == 68:
                    self.assertFalse(plan["pending"])
                else:
                    [watch] = plan["pending"]
                    self.assertEqual(watch["valid_from"][11:16], "09:30")
                    if swept == 67:
                        self.assertEqual(watch["deadline"][11:16], "15:00")
                cutoff = live.update(rows[68].end, raw)
                end = live.update(SESSION.closes, raw)
                self.assertEqual([c["known"] for c in end["confirmations"]], [expected] if expected else [])
                self.assertEqual(end["closed_watches"], cutoff["closed_watches"])
                if swept == 67 and crosses == 69:
                    [expired] = cutoff["closed_watches"]
                    self.assertEqual((expired["closed_at"][11:16], expired["reason"]), ("15:00", "confirmation_expired"))

    def test_walk_forward_boundaries(self):
        windows, holdout = folds(date(2024, 11, 4), DAY)
        self.assertEqual(len(windows), 3)
        for fold in windows:
            self.assertLess(fold["train_end"], fold["start"])
            self.assertLess(fold["end"], holdout["start"])
        self.assertEqual(holdout["start"], date(2026, 5, 4))

    def test_reproducible_records_and_role_permissions(self):
        data = fixture((quote(OPEN + STEP),))
        kwargs = dict(mode="full", seed=42, variants=VARIANTS, replay_days=(DAY,))
        args = (data, DAY, DAY, SweepRules(), ZoneRules(), ExecutionRules(), RiskPolicy())
        first, frames = experiment(*args, **kwargs)
        second, again = experiment(*args, **kwargs)
        self.assertEqual(canonical(first), canonical(second))
        self.assertEqual(first["execution_evidence"], "synthetic")
        self.assertEqual(first["validation_decision"], "promotion_withheld")
        with tempfile.TemporaryDirectory() as root:
            store = Records(root)
            path = store.save(first, frames)
            self.assertEqual(path, store.save(second, again))
            frame = store.frame(first["experiment_id"], OPEN + STEP)
            self.assertEqual(len(frame["bars"]), 1)
            self.assertFalse(frame["signals"])
            altered = dict(first, status="altered")
            with self.assertRaises(ValueError):
                store.save(altered)
        with self.assertRaises(PermissionError):
            access(Role.SCIENTIST, Capability.RESULTS, {Capability.RESULTS: {}})

    def test_paired_and_cluster_results(self):
        result = simulate(signal(), fixture((quote(signal().at + timedelta(seconds=1)), quote(SESSION.flat, 120, 121))),
                          SESSION, Portfolio(RiskPolicy()), ExecutionRules(), SCENARIOS[1], 2)
        [trade] = [result.trade]
        other = replace(trade, entry=replace(trade.entry, available_at=trade.entry.available_at + timedelta(days=1)))
        rows = [trade, other]
        self.assertEqual(intervals(rows, [DAY, NEXT], 13), intervals(rows, [DAY, NEXT], 13))
        self.assertEqual(paired(rows, rows, [DAY, NEXT], 13)["paired_bonferroni_ci"], [0, 0])

    def test_full_cli_quote_run_and_timestamp_gated_execution(self):
        prior_day = date(2026, 11, 2)
        prior = Session(prior_day, OPEN.replace(day=2), SESSION.closes.replace(day=2))
        current = [bar(i, 103, 100, 102) for i in range(75)]
        current[1] = bar(1, 103, 98, 101)
        current[2] = bar(2, 106, 101, 105)
        entry_at = current[2].end + timedelta(seconds=1)
        exit_at = entry_at + STEP
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            spot, sessions, options = (directory / f"{name}.json" for name in ("spot", "sessions", "options"))
            rows = [Bar(at, 102, 110, 100, 102) for at in prior.starts()] + current
            spot.write_bytes(canonical([[b.start, b.o, b.h, b.l, b.c] for b in rows]))
            sessions.write_bytes(canonical({
                "source": "synthetic", "coverage_start": "2026-10-04", "coverage_end": NEXT,
                "sessions": [[s.day, s.opens.time(), s.closes.time()] for s in (prior, SESSION, FUTURE)]}))
            options.write_bytes(canonical({"source": "synthetic", "contracts": [OPT],
                                          "quotes": [quote(entry_at), quote(exit_at, 120, 121)]}))
            args = ["--period-months", "1", "--mode", "full", "--spot", str(spot),
                    "--sessions", str(sessions), "--options", str(options), "--output", root,
                    "--replay-day", DAY.isoformat()]
            self.assertEqual(main(args), 0)
            self.assertEqual(main(args), 0)
            [record_path] = directory.glob("*/record.json")
            key = record_path.parent.name
            records = Records(root)
            document = records.read(key)
            self.assertEqual(document["results"]["summary"]["realistic"]["LS-001"]["trades"], 1)
            self.assertEqual(document["results"]["summary"]["realistic"]["LS-002"]["trades"], 0)
            self.assertFalse(records.frame(key, entry_at - timedelta(seconds=1))["execution"])
            before = records.frame(key, entry_at)["execution"]
            after = records.frame(key, exit_at)["execution"]
            self.assertTrue(before)
            self.assertTrue(all("exit" not in row for row in before))
            self.assertTrue(all("exit" in row for row in after))
