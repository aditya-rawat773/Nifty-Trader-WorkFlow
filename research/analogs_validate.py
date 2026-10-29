#!/usr/bin/env python3
"""Walk-forward check of the analog odds, exactly as pre-registered in ANALOGS.md.

    python3 research/analogs_validate.py            # writes research/analogs-validation.json

The library is built from P1 (Jul 2024 - Feb 2026); every P2+P3 episode (Mar - 22 Oct 2026)
is scored. Multiclass Brier score, kNN (k=150) against the base rate per level type and side.
"""

import datetime
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "lib"), os.path.join(ROOT, "skills", "trader-analysis")]
import niftyopt as N  # noqa: E402
import ta  # noqa: E402

P1 = (datetime.date(2024, 7, 1), datetime.date(2026, 2, 28))
TEST = (datetime.date(2026, 3, 1), datetime.date(2026, 10, 22))


def main():
    t0 = time.time()
    days = N.history_5m(N.Dhan())
    eps = ta.episodes(days)
    lib = [e for e in eps if P1[0] <= e["day"] <= P1[1]]
    test = [e for e in eps if TEST[0] <= e["day"] <= TEST[1]]
    zs = ta.zstats(lib)
    rows = {}
    tot = {"knn": 0.0, "base": 0.0, "n": 0}
    per_day = {}
    for e in test:
        base = ta.base_rates(lib, e["side"], e["type"])
        nn = ta.knn(lib, e["side"], e["type"], e["f"], zs)
        if not base or not nn:
            continue
        bk, bb = ta.brier(nn["p"], e["outcome"]), ta.brier(base["p"], e["outcome"])
        key = "%s %s" % (e["side"], e["type"])
        r = rows.setdefault(key, {"knn": 0.0, "base": 0.0, "n": 0})
        for x in (r, tot):
            x["knn"] += bk
            x["base"] += bb
            x["n"] += 1
        pdy = per_day.setdefault(e["day"], [0.0, 0.0])
        pdy[0] += bk
        pdy[1] += bb
    out = {"library": len(lib), "test": tot["n"], "skill": 1 - tot["knn"] / tot["base"],
           "by_type": {k: {"n": v["n"], "skill": round(1 - v["knn"] / v["base"], 4)} for k, v in sorted(rows.items())},
           "base_rates_P1": {}, "test_rates": {}, "seconds": round(time.time() - t0, 1)}
    for side in ("R", "S"):
        for kind in ta.PRIORITY[side]:
            b = ta.base_rates(lib, side, kind)
            if b:
                out["base_rates_P1"]["%s %s" % (side, kind)] = {"n": b["n"], **{o: round(b["p"][o], 3) for o in ta.OUTCOMES}}
            b = ta.base_rates(test, side, kind)
            if b:
                out["test_rates"]["%s %s" % (side, kind)] = {"n": b["n"], **{o: round(b["p"][o], 3) for o in ta.OUTCOMES}}
    out["display"] = "knn" if out["skill"] >= 0.01 else "base"
    # day-block bootstrap: episodes within a session overlap, so resample whole sessions
    import random
    rnd = random.Random(2026)
    days_ = list(per_day.values())
    sk = []
    for _ in range(1000):
        pick = [days_[rnd.randrange(len(days_))] for _ in days_]
        sk.append(1 - sum(x[0] for x in pick) / sum(x[1] for x in pick))
    sk.sort()
    out["bootstrap"] = {"sessions": len(days_), "p2.5": round(sk[25], 4), "p97.5": round(sk[974], 4),
                        "share_above_0": round(sum(1 for x in sk if x > 0) / len(sk), 3)}
    with open(os.path.join(ROOT, "research", "analogs-validation.json"), "w") as f:
        json.dump(out, f, indent=2)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
