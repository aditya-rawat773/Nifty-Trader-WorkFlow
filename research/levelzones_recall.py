#!/usr/bin/env python3
"""Compare level models against the PDF's example timings, using cached Dhan bars.

No trade outcomes or P&L. These are development examples, not an independent test.
Run with NIFTY_TRADER_HOME pointing to a scratch home with cache/history-5m.json.
"""
import datetime

import sweep_recall as R


def compare(days):
    results = []
    for model in ("legacy", "reference", "structure"):
        rows, sessions = [], {}
        for date, hhmm, side, timeframe, page in R.EXAMPLES:
            day = datetime.date.fromisoformat(date)
            at = datetime.datetime.fromisoformat(date + "T" + hhmm)
            if day not in days or R.S.atr_for(days, day) is None:
                rows.append((date, hhmm, side, page, "missing data"))
                continue
            if day not in sessions:
                ctx = R.S.context(days, day, days[day], level_model=model)
                events, _ = R.S.scan(ctx, days[day])
                sessions[day] = [e for e in events if e["kind"] == "sweep"]
            near = [e for e in sessions[day] if e["side"] == side and at - R.BEFORE <= e["t"] <= at + R.AFTER]
            match = "miss"
            if near:
                event = min(near, key=lambda e: abs(e["t"] - at))
                zone = event["zone"]
                match = "%s / %.2f–%.2f / %s" % (event["t"].strftime("%H:%M"), zone["lo"], zone["hi"], ", ".join(zone["labels"][:3]))
            rows.append((date, hhmm, side, page, match))
        results.append({"model": model, "rows": rows, "sessions": len(sessions),
                        "sweeps": sum(len(v) for v in sessions.values()),
                        "hits": sum(row[-1] not in ("miss", "missing data") for row in rows),
                        "available": sum(row[-1] != "missing data" for row in rows)})
    return results


def report(results):
    lines = ["# Liquidity level comparison — dev/levels", "",
             "Source: cached Dhan NIFTY 5-minute OHLC and the 42 annotated examples in LIQUIDITY SWEEP.pdf (pages 4–24).",
             "A timing match means a same-side sweep within 20 minutes before to 15 minutes after the PDF entry candle. "
             "Some PDF charts use 3-minute candles. Zone boundaries are not automatically scored.", "",
             "| Model | Timing matches | All sweep events across example sessions | Sessions |",
             "| --- | --- | --- | --- |"]
    for r in results:
        lines.append("| %s | %d/%d | %d | %d |" % (r["model"], r["hits"], r["available"], r["sweeps"], r["sessions"]))
    lines += ["", "The new model detects more events. Higher timing recall alone does not establish higher precision or better level placement. "
              "These same examples informed development; this is not an out-of-sample test or a profitability test.", "",
              "| PDF page | Date | PDF time / side | Original | Static reference | New structure |",
              "| --- | --- | --- | --- | --- | --- |"]
    for old, reference, new in zip(*(r["rows"] for r in results)):
        date, hhmm, side, page, match = old
        lines.append("| %d | %s | %s %s | %s | %s | %s |" % (page, date, hhmm, side, match, reference[-1], new[-1]))
    return "\n".join(lines)


if __name__ == "__main__":
    print(report(compare(R.history())))
