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
        grey = [s for s in shapes[1:] if s["shape"] == "rectangle"]
        self.assertEqual(len(grey), 1 + 4)                               # the PDL and the latest 4 taken swings
        self.assertTrue(all(s["text"].startswith("SSL taken") and s["overrides"]["color"] == chart.GREY for s in grey))
        pdl = next(s for s in grey if s["text"] == "SSL taken 10:00 (PDL)")
        self.assertEqual((pdl["point"]["price"], pdl["point2"]["price"]), (24986.8, 24983.8))
        self.assertEqual((pdl["point"]["time"], pdl["point2"]["time"]), (chart.stamp_ts(at(9, 35)), chart.stamp_ts(at(10, 5))))

class SignalsOnTheChart(unittest.TestCase):
    """The screenshot style: each sweep signal's box says what came of it; paper trades as position boxes."""
    PDL = pool("PDL", "support", 25000.0, at(14, 30, 8), at(15, 30, 8), "consumed", at(10, 25))
    PDH = pool("PDH", "resistance", 25150.0, at(13, 0, 8), at(15, 30, 8), "consumed", at(11, 5))

    def ls(self, n, side, swept, confirmed, pool_price):
        return {"trade_number": n, "side": side, "sweep_known_at": swept, "confirmed_at": confirmed, "pool": pool_price,
                "trigger": pool_price, "price": pool_price, "stop": pool_price - 20, "variants": ["LS-001"]}

    def draw(self, confirmations, paper, patterns=None, last_bar="2026-11-09 11:30:00"):
        o = {"session": "2026-11-09", "close": 25100, "day_hl": (24990, 25160), "last_bar": last_bar, "lot": 65,
             "research": {"confirmations": confirmations, "pools": [self.PDL, self.PDH], "paper": paper,
                          **({"patterns": patterns} if patterns else {})}}
        with mock.patch.object(chart, "LAYOUT", chart.CLAUDE_LAYOUT):
            return chart.research_shapes(o)

    def test_swept_boxes_say_what_came_of_each_signal(self):
        trade = {"number": 1, "side": "CE", "families": ["LS-SWEEP", "LP-REVERSAL"], "signal_ids": ["LS/1", "LP/7"],
                 "confirmed_at": at(10, 30), "entry_at": at(10, 30), "entry": 25005.0, "stop": 24985.0, "risk": 20.0,
                 "target": 25035.0, "status": "stop", "exit": 24985.0, "exit_at": at(10, 50), "R": -1.0}
        skips = [{"side": "CE", "families": ["LS-SWEEP"], "signal_ids": ["LS/2"], "confirmed_at": at(11, 0),
                  "reason": "stop_over_cap", "risk": 49.3},
                 {"side": "PE", "families": ["LS-SWEEP"], "signal_ids": ["LS/3"], "confirmed_at": at(11, 15),
                  "reason": "max_trades", "risk": 22.0},
                 {"side": "PE", "families": ["LP-BREAKOUT"], "signal_ids": ["LP/9"], "confirmed_at": at(12, 0),
                  "reason": "position_open", "risk": 25.0, "reference": 25120.0}]
        paper = {"rules": {"max_trades": 3}, "trades": [trade], "skipped": skips, "day_r": -1.0}
        conf = [self.ls(1, "CE", at(10, 25), at(10, 30), 25000.0), self.ls(2, "CE", at(10, 55), at(11, 0), 25000.0),
                self.ls(3, "PE", at(11, 5), at(11, 15), 25150.0)]
        shapes = self.draw(conf, paper)
        boxes = {s["text"]: s for s in shapes if s["shape"] == "rectangle"}
        # two signals on the PDL within an hour share one box; the PDL's own "taken" box is not drawn again
        self.assertEqual(sorted(boxes), [
            "BSL swept 11:00 (PDH) -> short SKIP (3 trades today)",
            "SSL swept 10:20 (PDL) -> long stopped (+RV); 10:50 -> long SKIP (stop 49 pts away)"])
        pdl = boxes["SSL swept 10:20 (PDL) -> long stopped (+RV); 10:50 -> long SKIP (stop 49 pts away)"]
        self.assertEqual((pdl["point"]["time"], pdl["point2"]["time"]), (chart.stamp_ts(at(9, 50)), chart.stamp_ts(at(11, 0))))
        self.assertEqual((pdl["overrides"]["color"], pdl["overrides"]["vertLabelsAlign"]), (chart.GREEN, "top"))
        self.assertEqual(boxes["BSL swept 11:00 (PDH) -> short SKIP (3 trades today)"]["overrides"]["vertLabelsAlign"], "bottom")
        [arrow] = [s for s in shapes if s["shape"].startswith("arrow")]  # the LP-only signal keeps its arrow
        self.assertEqual((arrow["shape"], arrow["text"], arrow["overrides"]["arrowColor"]),
                         ("arrow_down", "BO SKIP (a trade was open)", chart.GREY))
        again = dict(skips[2], confirmed_at=at(12, 30), signal_ids=["LP/10"])          # the same reason later: no text
        texts = [s["text"] for s in self.draw(conf, dict(paper, skipped=skips + [again])) if s["shape"].startswith("arrow")]
        self.assertEqual(texts, ["BO SKIP (a trade was open)", "BO"])
        [box] = [s for s in shapes if s["shape"] == "long_position"]
        self.assertEqual((box["point"]["price"], box["overrides"]["profitLevel"], box["overrides"]["stopLevel"]),
                         (25005.0, 600, 400))
        [label] = [s for s in shapes if s["shape"] == "text" and s["text"].startswith("LONG")]
        self.assertEqual(label["text"], "LONG P1 (CE) · LS+RV · stopped -1.00R (≈ -₹650 a lot)")
        self.assertEqual((label["point"]["price"], label["overrides"]["borderColor"]), (25035.0, chart.RED))

    def test_an_open_trade_runs_to_the_latest_candle(self):
        trade = {"number": 1, "side": "PE", "families": ["LS-SWEEP"], "signal_ids": ["LS/1"], "confirmed_at": at(11, 10),
                 "entry_at": at(11, 10), "entry": 25140.0, "stop": 25165.0, "risk": 25.0, "target": 25102.5,
                 "status": "open", "exit": 25130.0, "exit_at": None, "R": 0.4}
        paper = {"rules": {"max_trades": 3}, "trades": [trade], "skipped": [], "day_r": 0.0}
        shapes = self.draw([self.ls(1, "PE", at(11, 5), at(11, 10), 25150.0)], paper)
        [box] = [s for s in shapes if s["shape"] == "short_position"]
        self.assertEqual(box["point2"]["time"], chart.stamp_ts(at(11, 35)))      # the 11:30 candle's close
        [label] = [s for s in shapes if s["shape"] == "text" and s["text"].startswith("SHORT")]
        self.assertEqual((label["text"], label["overrides"]["borderColor"]),
                         ("SHORT P1 (PE) · LS · open +0.40R (≈ ₹325 a lot)", chart.GREY))
        self.assertIn("BSL swept 11:00 (PDH) -> short open", [s["text"] for s in shapes if s["shape"] == "rectangle"])
        waiting = dict(trade, status="awaiting_entry", exit=None, R=None)
        shapes = self.draw([self.ls(1, "PE", at(11, 5), at(11, 10), 25150.0)], dict(paper, trades=[waiting]),
                           last_bar="2026-11-09 11:05:00")
        [label] = [s for s in shapes if s["shape"] == "text" and s["text"].startswith("SHORT")]
        self.assertEqual(label["text"], "SHORT P1 (PE) · LS · entry at the next open")


if __name__ == "__main__":
    unittest.main()
