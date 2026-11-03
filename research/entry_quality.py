"""Predetermined selection/check comparison from ENTRY-QUALITY-PLAN.md."""
import datetime
import json
import sys
from pathlib import Path
import entry_seven_days as E

PROFILES = {
    "baseline": {},
    "medium": {"sweep_weak_pools": False},
    "cap30": {"sweep_max_stop": 30},
    "medium_cap30": {"sweep_weak_pools": False, "sweep_max_stop": 30},
    "break": {"sweep_retest_confirmation": "break"},
    "break_cap30": {"sweep_retest_confirmation": "break", "sweep_max_stop": 30},
}


def metrics(trades):
    equity = peak = drawdown = 0
    for trade in trades:
        equity += trade["R"]
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    n = len(trades)
    return dict(n=n, total=equity, win=sum(t["R"] > 0 for t in trades) / n if n else 0,
                average=equity / n if n else 0, drawdown=drawdown)


def qualifies(value, baseline, minimum):
    return (value["n"] >= minimum and value["total"] > 0 and value["win"] > baseline["win"]
            and value["average"] > baseline["average"] and value["drawdown"] < baseline["drawdown"])


def run():
    variants = [(name, "retest", "daily", cfg) for name, cfg in PROFILES.items()]
    training = E.run(datetime.date(2026, 9, 30), datetime.date(2026, 8, 3), variants)
    scores = {name: metrics(trades) for name, trades in training["variants"].items()}
    eligible = [name for name in PROFILES if name != "baseline" and qualifies(scores[name], scores["baseline"], 8)]
    selected = max(eligible, key=lambda name: (scores[name]["average"], -scores[name]["drawdown"])) if eligible else None
    print("TRAINING", json.dumps(scores), "SELECTED", selected, flush=True)
    check = None
    accepted = False
    if selected:
        check = E.run(datetime.date(2026, 11, 3), datetime.date(2026, 10, 1),
                      [(name, "retest", "daily", PROFILES[name]) for name in ("baseline", selected)])
        accepted = qualifies(metrics(check["variants"][selected]), metrics(check["variants"]["baseline"]), 4)
    return dict(training=training, check=check, selected=selected, accepted=accepted)


if __name__ == "__main__":
    result = run()
    path = Path(sys.argv[1])
    path.write_text(json.dumps(result, indent=2))
    lines = ["# Entry and stop quality review", "",
             "Selection uses 3 August–30 September. The selected candidate is checked on 1 October–3 November. "
             "Both windows were previously inspected and are development data. Gross spot results exclude option fills, "
             "costs, pyramiding and rupee loss limits. Maximum drawdown uses cumulative closed-trade R, not intratrade equity.", ""]
    for label in ("training", "check"):
        if result[label] is None:
            continue
        lines += ["## " + label, "", "| Profile | Trades | Win rate | Total R | Average R | Max drawdown R |",
                  "| --- | ---: | ---: | ---: | ---: | ---: |"]
        for name, trades in result[label]["variants"].items():
            m = metrics(trades)
            lines.append("| %s | %d | %.1f%% | %+.3f | %+.3f | %.3f |" %
                         (name, m["n"], 100*m["win"], m["total"], m["average"], m["drawdown"]))
    decision = ("No candidate passed selection, so the later-period comparison was not run. "
                "The medium-zone variants improved the headline metrics but had fewer than the required eight training trades. "
                "The existing default is retained.") if result["selected"] is None else (
                "Selected candidate: %s. Passed later-period acceptance criteria: %s." % (result["selected"], result["accepted"]))
    lines += ["", decision,
              "", "Profiles: medium requires medium/strong zones; cap30 limits the initial stop distance to 30 points; "
              "break waits up to two further candles for a close beyond the retest candle. Combinations apply both rules. "
              "All keep the sweep-extreme stop with daily ATR buffer. Full trade records are in the accompanying JSON."]
    path.with_suffix(".md").write_text("\n".join(lines) + "\n")
