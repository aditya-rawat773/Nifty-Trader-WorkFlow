"""Three-month retest entry and original SL diagnostic, using cached Dhan candles."""
import collections
import datetime
import json
import sys
from pathlib import Path

import entry_seven_days as E


def report(result):
    trades = result["variants"]["retest"]
    months = collections.defaultdict(list)
    for trade in trades:
        months[trade["day"][:7]].append(trade)
    lines = ["# Retest entry with existing stop, 3 August–3 November 2026", "",
             "Completed Dhan NIFTY 5-minute candles, read prefix by prefix. One position at a time, "
             "at most three entries daily, 09:30–15:00 window, 40-point maximum initial stop, "
             "+1R breakeven, 1.5 ATR trail, flat at 15:15. No pyramiding.", "",
             "Gross spot results. Option premiums, costs, and rupee daily-loss constraints are excluded. "
             "Previously reviewed examples overlap this period, so this is an in-sample diagnostic.", "",
             "| Month | Sessions | Trades | Gross R | Spot points | Full stops |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for month in sorted({d[:7] for d in result["days"]}):
        rows = months[month]
        lines.append("| %s | %d | %d | %+.3f | %+.2f | %d |" %
                     (month, sum(d.startswith(month) for d in result["days"]), len(rows),
                      sum(t["R"] for t in rows), sum(t["points"] for t in rows),
                      sum(t["reason"] == "stop" for t in rows)))
    lines.append("| **Total** | **%d** | **%d** | **%+.3f** | **%+.2f** | **%d** |" %
                 (len(result["days"]), len(trades), sum(t["R"] for t in trades),
                  sum(t["points"] for t in trades), sum(t["reason"] == "stop" for t in trades)))
    lines += ["", "| Day | Entry | Side | NIFTY entry | Initial SL | Risk points | Exit | Reason | R |",
              "| --- | --- | --- | ---: | ---: | ---: | --- | --- | ---: |"]
    for t in trades:
        lines.append("| {day} | {time} | {side} | {entry:.2f} | {stop:.2f} | {risk:.2f} | {exit_time} | {reason} | {R:+.3f} |".format(**t))
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    result = E.run(datetime.date(2026, 11, 3), start=datetime.date(2026, 8, 3),
                   variants=[("retest", "retest", "daily")])
    output = Path(sys.argv[1])
    output.write_text(report(result))
    output.with_suffix(".json").write_text(json.dumps(result, indent=2))
    print("sessions", len(result["days"]), "trades", len(result["variants"]["retest"]),
          "gross_R", round(sum(t["R"] for t in result["variants"]["retest"]), 3))
