#!/usr/bin/env python3
"""SWEEP-BIAS-PLAN.md: the liquidity-sweep rule with and without the 15m trend filter
(skills/trader-liquidity/bias.py), spot mode, one trade at a time.

    python3 research/sweep_bias.py

Data: the trader-analysis 5m history cache (no Dhan calls). Writes research/sweep-bias.md.
"""

import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "skills", "trader-liquidity")]
import sweep_backtest as SB  # noqa: E402
import bias as B  # noqa: E402

SR, LB = SB.SR, SB.LB


def tag(days, cands):
    """Each candidate's 15m trend at its confirming bar, and whether the filter keeps it."""
    ds = sorted(days)
    pos = {d: n for n, d in enumerate(ds)}
    for c in cands:
        n = pos[c["day"]]
        prior = {d: days[d] for d in ds[max(0, n - B.LOOKBACK):n]}
        b = B.at(prior, days[c["day"]], c["i"])
        c["trend"] = b["trend"]
        c["keep"] = B.allows(b, "short" if c["side"] == "BSL" else "long")
    return cands


def diff(a, b):
    """Mean R_net of a minus b, and a rough t (independent samples, trade level)."""
    if len(a) < 2 or len(b) < 2:
        return "-"
    ra, rb = [x["r_net"] for x in a], [x["r_net"] for x in b]
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    va = sum((x - ma) ** 2 for x in ra) / (len(ra) - 1)
    vb = sum((x - mb) ** 2 for x in rb) / (len(rb) - 1)
    se = math.sqrt(va / len(ra) + vb / len(rb))
    return "%+.3fR (t %.1f)" % (ma - mb, (ma - mb) / se if se else 0.0)


def main():
    days = SR.history()
    cands = tag(days, SB.candidates(days)[0])
    head = ["| slice | trades | days | win | target / stop | avg R after costs | t | total R |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    frozen = SB.one_at_a_time(cands)
    withb = SB.one_at_a_time([c for c in cands if c["keep"]])
    against = SB.one_at_a_time([c for c in cands if not c["keep"]])
    up = sum(1 for c in cands if c["trend"] == "up")
    down = sum(1 for c in cands if c["trend"] == "down")
    L = ["# Liquidity-sweep rule with the 15m trend filter (SWEEP-BIAS-PLAN.md)", "",
         "%d sessions of cached 5m history, %s to %s. %d sweeps with a setup: the 15m trend was up at %d, down at %d, "
         "not yet set at %d. The filter keeps %d and hides %d. R after ₹84 per lot round trip at 0.5 delta; "
         "t on daily totals." % (len(days), min(days), max(days), len(cands), up, down, len(cands) - up - down,
                                 sum(1 for c in cands if c["keep"]), sum(1 for c in cands if not c["keep"])), ""]
    for name, tr in (("1 frozen rule, one at a time", frozen), ("2 with the 15m trend, one at a time", withb),
                     ("3 only the hidden ones (against the trend), one at a time", against)):
        L += ["## %s" % name, ""] + head
        st_test, st_pdf = LB.stats(SB.period(tr, SB.TEST)), LB.stats(SB.period(tr, SB.PDF))
        L += [LB.row(SB.TEST[0], st_test), LB.row(SB.PDF[0], st_pdf), LB.row("both", LB.stats(tr))]
        for side in ("BSL", "SSL"):
            L.append(LB.row("  %s sweeps (%s)" % (side, "short / PE" if side == "BSL" else "long / CE"),
                            LB.stats([x for x in tr if x["side"] == side])))
        if not name.startswith("3"):
            ok = bool(st_test) and st_test["avg"] > 0 and st_test["t_daily"] >= 2 and bool(st_pdf) and st_pdf["avg"] > 0
            L += ["", "**%s: %s** (needs avg > 0 with t >= 2 on daily totals in the test period, and avg > 0 in the PDF "
                  "period)." % (name, "PASSES" if ok else "fails")]
        L.append("")
    L += ["## With the trend minus the frozen rule", "", "| period | difference in avg R |", "| --- | --- |"]
    for p in (SB.TEST, SB.PDF):
        L.append("| %s | %s |" % (p[0], diff(SB.period(withb, p), SB.period(frozen, p))))
    L += ["", "Trade-level t on overlapping samples: a rough guide, not a test.", ""]
    out = os.path.join(HERE, "sweep-bias.md")
    open(out, "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    print("wrote", out, file=sys.stderr)


if __name__ == "__main__":
    main()
