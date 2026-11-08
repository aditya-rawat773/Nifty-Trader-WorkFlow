"""The strategy's pools (PDH/PDL and 5m swings) in the research screen and on the TradingView Claude layout."""
from dataclasses import replace
from datetime import datetime, timedelta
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
            shapes = chart.research_shapes(o)
        self.assertEqual(shapes[0]["text"], "Quant · LS 0 · PDL taken 10:00")
        lines = {s["text"]: s for s in shapes[1:] if s["text"]}
        pdh = lines["PDH 25,131.85"]
        self.assertEqual((pdh["point"]["time"], pdh["point2"]["time"]),
                         (chart.ts("2026-11-09", "09:15"), chart.ts("2026-11-09", "15:25")))
        self.assertEqual((pdh["overrides"]["linecolor"], pdh["overrides"]["linewidth"], pdh["overrides"]["horzLabelsAlign"]),
                         (chart.RED, 2, "right"))
        swing = lines["Swing H 25,060.00"]
        self.assertEqual((swing["point"]["time"], swing["overrides"]["linestyle"]), (chart.stamp_ts(at(9, 40)), 2))
        self.assertIn("Swing L 25,010.00 · 25,014.00", lines)            # close levels share one label
        grey = [s for s in shapes[1:] if s["overrides"].get("linecolor") == chart.GREY]
        self.assertEqual(len(grey), 1 + 4)                               # the PDL and the latest 4 taken swings
        self.assertTrue(all(not s["text"] for s in grey))                # taken pools carry no label
        pdl = next(s for s in grey if s["point"]["price"] == 24985.3)
        self.assertEqual(pdl["point2"]["time"], chart.stamp_ts(at(10, 5)))

if __name__ == "__main__":
    unittest.main()
