"""The strategy's pools (PDH/PDL and 5m swings) in the research screen and on the TradingView Claude layout."""
from dataclasses import replace
from datetime import datetime, timedelta
import tempfile
import unittest
from unittest import mock

import test_nifty as TN
from test_quant_research import DAY, FUTURE, OPEN, SESSION, bar, fixture
from quant_research.models import Bar, Session
from quant_research.review import IntradayScreen, session_screen

sd = TN.load("trader-liquidity", "sweepday")
chart = sd.TV


def at(h, m, day=9):
    return datetime(2026, 11, day, h, m).isoformat()


def pool(kind, side, price, created, known, status="eligible", consumed=None):
    return {"type": kind, "side": side, "price": price, "created_at": created, "known_at": known,
            "status": status, "consumed_at": consumed}


class PoolsOnTheChart(unittest.TestCase):
    def test_screen_lists_the_pools_and_the_live_screen_matches_the_replay(self):
        previous_day = DAY - timedelta(days=1)
        previous = Session(previous_day, OPEN - timedelta(days=1), SESSION.closes - timedelta(days=1))
        prior = tuple(Bar(t, 102, 110, 100, 102) for t in previous.starts())
        current = [bar(i, 103, 100.5, 102) for i in range(75)]
        current[1] = bar(1, 103, 98, 101)                          # takes PDL 100
        data = replace(fixture(spot=tuple(current)), sessions=(previous, SESSION, FUTURE),
                       spot={previous_day: prior, DAY: tuple(current)})
        live = IntradayScreen(data, DAY)
        raw = [b.as_ta() for b in current]
        early = live.update(current[2].end, raw)
        kinds = {(p["type"], p["status"]) for p in early["pools"]}
        self.assertIn(("PDH", "eligible"), kinds)
        self.assertIn(("PDL", "consumed"), kinds)
        [pdl] = [p for p in early["pools"] if p["type"] == "PDL"]
        self.assertEqual((pdl["price"], pdl["consumed_at"]), (100, current[1].end.isoformat()))
        final = live.update(SESSION.closes, raw)
        final.pop("complete"), final.pop("through")
        self.assertEqual(final["pools"], session_screen(data, DAY)["pools"])

    def test_resting_pools_run_to_the_close_and_taken_ones_stop_grey(self):
        pools = [pool("PDH", "resistance", 25131.85, at(14, 20, 8), at(15, 30, 8)),
                 pool("PDL", "support", 24985.3, at(14, 30, 8), at(15, 30, 8), "consumed", at(10, 5)),
                 pool("swing", "resistance", 25060.0, at(9, 40), at(9, 55)),
                 pool("swing", "support", 25010.0, at(9, 50), at(10, 5)),
                 pool("swing", "support", 25014.0, at(10, 40), at(10, 55))]          # 4 pts away: one label
        pools += [pool("swing", "support", 25000.0 + i, at(9, 20 + i), at(9, 35 + i), "consumed", at(11, i))
                  for i in range(8)]
        o = {"session": "2026-11-09", "close": 25050, "day_hl": (25000, 25100),
             "research": {"caption": "Quant Research (spot only)", "confirmations": [], "pools": pools}}
        with mock.patch.object(chart, "LAYOUT", chart.CLAUDE_LAYOUT):
            shapes = chart.research_shapes(o, "boxes")
        at_price = {s["point"]["price"]: s for s in shapes}
        pdh = at_price[25131.85]
        self.assertEqual((pdh["shape"], pdh["text"], pdh["point"]["time"]),
                         ("horizontal_ray", "PDH", chart.ts("2026-11-09", "09:15")))        # a ray: no end point
        self.assertNotIn("point2", pdh)
        self.assertEqual((pdh["overrides"]["linecolor"], pdh["overrides"]["linewidth"], pdh["overrides"]["linestyle"],
                          pdh["overrides"]["horzLabelsAlign"], pdh["overrides"]["showPrice"]),
                         (chart.RED, 2, chart.SOLID, "right", True))
        swing = at_price[25060.0]                                           # a swing: dotted, its price on the axis only
        self.assertEqual((swing["shape"], swing["text"], swing["point"]["time"], swing["overrides"]["linestyle"],
                          swing["overrides"]["showLabel"], swing["overrides"]["showPrice"]),
                         ("horizontal_ray", "", chart.stamp_ts(at(9, 40)), chart.DOTTED, False, True))
        self.assertEqual((at_price[25010.0]["overrides"]["showPrice"], at_price[25014.0]["overrides"]["showPrice"]),
                         (True, False))                                     # 4 pts apart: one price tag
        grey = [s for s in shapes if s["overrides"]["linecolor"] == chart.GREY]
        self.assertEqual(len(grey), 1 + 4)                               # the PDL and the latest 4 taken swings
        self.assertTrue(all(s["shape"] == "trend_line" and not s["text"] for s in grey))   # stubs, no label
        pdl = next(s for s in grey if s["point"]["price"] == 24985.3)
        self.assertEqual((pdl["point2"]["time"], pdl["overrides"]["linestyle"]), (chart.stamp_ts(at(10, 5)), chart.SOLID))
        self.assertTrue(all(s["overrides"]["linestyle"] == chart.DOTTED for s in grey if s is not pdl))


class CleanChart(unittest.TestCase):
    """config quant_chart "boxes": levels, watch boxes and position boxes: no arrows, labels, results or P&L."""
    PDL = pool("PDL", "support", 25000.0, at(14, 30, 8), at(15, 30, 8), "consumed", at(10, 25))

    def draw(self, paper, pending=(), last_bar="2026-11-09 11:30:00", mode="boxes"):
        conf = [{"trade_number": 1, "side": "CE", "sweep_known_at": at(10, 25), "confirmed_at": at(10, 30), "pool": 25000.0,
                 "trigger": 25004.0, "price": 25005.0, "stop": 24985.0, "variants": ["LS-001"]}]
        o = {"session": "2026-11-09", "close": 25100, "day_hl": (24990, 25160), "last_bar": last_bar,
             "research": {"confirmations": conf, "pools": [self.PDL], "paper": paper, "pending": list(pending),
                          "patterns": {"confirmations": [{"family": "LP-BREAKOUT", "side": "PE", "confirmed_at": at(12, 0),
                                                          "pattern_id": "LP/9", "price": 25120.0, "stop": 25140.0}]}}}
        with mock.patch.object(chart, "LAYOUT", chart.CLAUDE_LAYOUT):
            return chart.research_shapes(o, mode)

    def test_trades_are_position_boxes_and_nothing_else_marks_a_signal(self):
        trade = {"number": 1, "side": "CE", "families": ["LS-SWEEP"], "signal_ids": ["LS/1"], "confirmed_at": at(10, 30),
                 "entry_at": at(10, 30), "entry": 25005.0, "stop": 24985.0, "risk": 20.0, "target": 25035.0,
                 "status": "stop", "exit": 24985.0, "exit_at": at(10, 50), "R": -1.0}
        skip = {"side": "PE", "families": ["LP-BREAKOUT"], "signal_ids": ["LP/9"], "confirmed_at": at(12, 0),
                "reason": "position_open", "risk": 25.0}
        shapes = self.draw({"rules": {"max_trades": 3}, "trades": [trade], "skipped": [skip], "day_r": -1.0})
        self.assertEqual(sorted({s["shape"] for s in shapes}), ["long_position", "trend_line"])   # taken PDL stub
        [box] = [s for s in shapes if s["shape"] == "long_position"]
        self.assertEqual((box["point"]["price"], box["overrides"]["profitLevel"], box["overrides"]["stopLevel"],
                          box["overrides"]["showPriceLabels"]), (25005.0, 600, 400, False))
        self.assertEqual((box["point"]["time"], box["point2"]["time"]), (chart.stamp_ts(at(10, 30)), chart.stamp_ts(at(10, 50))))
        self.assertNotIn("text", box)

    def test_a_watch_box_until_it_resolves_then_the_running_trade(self):
        watch = {"side": "PE", "sweep_known_at": at(11, 5), "deadline": at(11, 20), "trigger": 25140.0,
                 "invalidation": 25160.0, "pool": 25150.0, "trade_number": 2}
        shapes = self.draw({"rules": {"max_trades": 3}, "trades": [], "skipped": [], "day_r": 0.0}, [watch])
        [box] = [s for s in shapes if s["shape"] == "rectangle"]
        self.assertEqual((box["overrides"]["color"], box["point"]["price"], box["point2"]["price"]), (chart.AMBER, 25160.0, 25140.0))
        trade = {"number": 2, "side": "PE", "families": ["LS-SWEEP"], "signal_ids": ["LS/2"], "confirmed_at": at(11, 10),
                 "entry_at": at(11, 10), "entry": 25140.0, "stop": 25165.0, "risk": 25.0, "target": 25102.5,
                 "status": "open", "exit": 25130.0, "exit_at": None, "R": 0.4}
        shapes = self.draw({"rules": {"max_trades": 3}, "trades": [trade], "skipped": [], "day_r": 0.0})
        [box] = [s for s in shapes if s["shape"] == "short_position"]
        self.assertEqual(box["point2"]["time"], chart.stamp_ts(at(11, 35)))      # to the 11:30 candle's close
        self.assertFalse([s for s in shapes if s["shape"] == "rectangle"])

    def test_by_default_only_the_levels_are_drawn(self):
        watch = {"side": "PE", "sweep_known_at": at(11, 5), "deadline": at(11, 20), "trigger": 25140.0,
                 "invalidation": 25160.0, "pool": 25150.0, "trade_number": 2}
        trade = {"number": 1, "side": "CE", "families": ["LS-SWEEP"], "signal_ids": ["LS/1"], "confirmed_at": at(10, 30),
                 "entry_at": at(10, 30), "entry": 25005.0, "stop": 24985.0, "risk": 20.0, "target": 25035.0,
                 "status": "stop", "exit": 24985.0, "exit_at": at(10, 50), "R": -1.0}
        paper = {"rules": {"max_trades": 3}, "trades": [trade], "skipped": [], "day_r": -1.0}
        with tempfile.TemporaryDirectory() as home, mock.patch.object(chart.N, "HOME", home):
            shapes = self.draw(paper, [watch], mode=None)                  # no config key: levels
            self.assertEqual([(s["shape"], s["text"]) for s in shapes], [("horizontal_ray", "PDL")])
            chart.N.write_json("config.json", {"quant_chart": "boxes"})
            kinds = {s["shape"] for s in self.draw(paper, [watch], mode=None)}
            self.assertEqual(kinds, {"trend_line", "rectangle", "long_position"})


class LevelsOnly(unittest.TestCase):
    """The default chart: PDH/PDL for the whole day (grey once taken), resting swings, nothing else."""

    def test_taken_swings_leave_and_a_taken_pdl_stays_grey_with_its_label(self):
        pools = [pool("PDH", "resistance", 25131.85, at(14, 20, 8), at(15, 30, 8)),
                 pool("PDL", "support", 24985.3, at(14, 30, 8), at(15, 30, 8), "consumed", at(10, 5)),
                 pool("swing", "resistance", 25060.0, at(9, 40), at(9, 55)),
                 pool("swing", "support", 25010.0, at(9, 50), at(10, 5))]
        pools += [pool("swing", "support", 25000.0 + i, at(9, 20 + i), at(9, 35 + i), "consumed", at(11, i))
                  for i in range(8)]
        o = {"session": "2026-11-09", "close": 25050, "day_hl": (25000, 25100),
             "research": {"caption": "Quant Research (spot only)", "confirmations": [], "pools": pools,
                          "pending": [{"side": "PE", "sweep_known_at": at(11, 5), "deadline": at(11, 20),
                                       "trigger": 25140.0, "invalidation": 25160.0, "pool": 25150.0, "trade_number": 2}]}}
        with mock.patch.object(chart, "LAYOUT", chart.CLAUDE_LAYOUT):
            shapes = chart.research_shapes(o, "levels")
        self.assertEqual(sorted((s["point"]["price"], s["text"]) for s in shapes),
                         [(24985.3, "PDL"), (25010.0, ""), (25060.0, ""), (25131.85, "PDH")])
        self.assertTrue(all(s["shape"] == "horizontal_ray" and s["overrides"]["showPrice"] for s in shapes))
        pdl = next(s for s in shapes if s["text"] == "PDL")
        self.assertEqual(pdl["point"]["time"], chart.ts("2026-11-09", "09:15"))
        self.assertEqual((pdl["overrides"]["linecolor"], pdl["overrides"]["linestyle"], pdl["overrides"]["showLabel"]),
                         (chart.GREY, chart.SOLID, True))
        swing = next(s for s in shapes if s["point"]["price"] == 25010.0)
        self.assertEqual((swing["overrides"]["linecolor"], swing["overrides"]["linestyle"]), (chart.GREEN, chart.DOTTED))

    def test_the_level_of_a_running_trade_is_highlighted_until_the_trade_is_over(self):
        pools = [pool("PDH", "resistance", 25131.85, at(14, 20, 8), at(15, 30, 8), "consumed", at(11, 0)),
                 pool("swing", "support", 25010.0, at(9, 50), at(10, 5), "consumed", at(10, 40)),
                 pool("swing", "resistance", 25060.0, at(9, 40), at(9, 55))]

        def draw(*trades):
            o = {"session": "2026-11-09", "close": 25050, "day_hl": (25000, 25140),
                 "research": {"confirmations": [], "pools": pools,
                              "paper": {"rules": {"max_trades": 3}, "trades": list(trades), "skipped": [], "day_r": 0.0}}}
            with mock.patch.object(chart, "LAYOUT", chart.CLAUDE_LAYOUT):
                return chart.research_shapes(o, "levels")

        def trade(side, level, status, **more):
            return {"number": 1, "side": side, "families": ["LS-SWEEP"], "pools": [level], "confirmed_at": at(10, 45),
                    "entry_at": at(10, 45), "entry": 25020.0, "stop": 24995.0, "risk": 25.0, "target": 25057.5,
                    "status": status, "exit_at": None, **more}

        [hot] = [s for s in draw(trade("CE", 25010.0, "awaiting_entry")) if s["overrides"]["linecolor"] == chart.AMBER]
        self.assertEqual(hot["text"], "BUY CE · SL 24,995.00 · T 25,057.50")
        self.assertEqual((hot["point"]["price"], hot["overrides"]["linewidth"], hot["overrides"]["linestyle"]),
                         (25010.0, 3, chart.SOLID))
        self.assertEqual((hot["shape"], hot["point"]["time"], hot["overrides"]["showPrice"], hot["front"]),
                         ("horizontal_ray", chart.stamp_ts(at(9, 50)), True, True))
        [hot] = [s for s in draw(trade("CE", 25010.0, "open")) if s["overrides"]["linecolor"] == chart.AMBER]
        self.assertEqual(hot["text"], "CE running · SL 24,995.00 · T 25,057.50")
        shapes = draw(trade("PE", 25131.85, "open"))                       # on the PDH: one line, not two
        [pdh] = [s for s in shapes if s["point"]["price"] == 25131.85]
        self.assertEqual((pdh["overrides"]["linecolor"], pdh["text"]),
                         (chart.AMBER, "PDH · PE running · SL 24,995.00 · T 25,057.50"))
        done = draw(trade("CE", 25010.0, "target", exit_at=at(11, 20)))
        self.assertFalse([s for s in done if s["overrides"]["linecolor"] == chart.AMBER])
        self.assertTrue(all(s["shape"] == "horizontal_ray" for s in shapes + done))


if __name__ == "__main__":
    unittest.main()
