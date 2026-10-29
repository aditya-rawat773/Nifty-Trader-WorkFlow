---
name: trader-timemachine
description: >-
  NIFTY options Time Machine. Replays the opening-range-breakout options rule on
  every past session using REAL option prices from Dhan's expired-options data
  (rolling ATM +/- strikes, 5-minute bars): buys the same strike choice at the
  signal bar's close, keeps that strike fixed, applies the same premium stop,
  target, spot stop and flat-by time, takes slippage on each side, then
  resamples the results 10,000 times for the next 20 trades. Prints target /
  stop / time odds, average R, rupees per lot after charges, the worst losing
  streak and one honest verdict. Use when the user says "run the time machine",
  "backtest this", "what are the odds", "how often does ORB work on nifty",
  "simulate this trade", "monte carlo", "is this a coin flip", or after
  /trader-exit writes a plan, before /trader-budget.
argument-hint: "[--days N] [--side both|ce|pe] [--strike ATM|ITM1|OTM1] [--stop-pct P] [--target-r R] [--list]"
---

# trader-timemachine (NIFTY options)

Before risking a rupee, see how the same rule did on every recent session, on
the actual premiums of the options it would have bought.

`${CLAUDE_SKILL_DIR}` is this skill's folder.

```bash
python3 "${CLAUDE_SKILL_DIR}/timemachine.py"                     # 60 sessions, plan.json's stop/target % if present
python3 "${CLAUDE_SKILL_DIR}/timemachine.py" --list              # one line per session
python3 "${CLAUDE_SKILL_DIR}/timemachine.py" --days 120 --side ce
python3 "${CLAUDE_SKILL_DIR}/timemachine.py" --stop-pct 25 --target-r 2 --strike ITM1 --spot-stop none
python3 "${CLAUDE_SKILL_DIR}/timemachine.py" --write             # save odds.json
```

Other flags: `--target-pct P`, `--or-minutes N`, `--slip-pct 0.3`, `--sims`,
`--horizon`, `--json`.

**Slow the first time.** Dhan's expired-options endpoint answers slowly (often
5-40 seconds a request, with 504s at night). The script works out exactly which
strikes each trade needs and fetches those 10-day windows four at a time, cached
in `~/dayT/trader/cache/rolling/`. A fresh 60-session run made about 180
requests in 15 minutes; a cached rerun takes seconds, and each new day adds a
few requests. Run a cold start in the background and tell the user. A window
Dhan keeps refusing is skipped for that run and reported.

## How a session is replayed

1. NIFTY 5-minute bars: the same rule as `/trader-entry` (shared code) finds
   the first close through the 15-minute opening range inside the entry window.
2. The strike is picked from that close (ATM / ITMn / OTMn) and found in Dhan's
   rolling series (ATM, ATM+1, ATM-1...) at that bar. The strike stays FIXED as
   NIFTY moves; the script follows it across the ATM+n series (up to +/-10).
3. Entry = that bar's close + 0.3% slippage. Stop and target are the plan's
   percentages. Each later bar: low through the stop = stopped (a bar touching
   both counts as the stop), high through the target = target, NIFTY close
   through the spot stop = out at the bar close, flat-by = out at the bar close.
4. Expiry days follow `roll_on_expiry_day` (next weekly's prices).
5. Rupees per lot are after brokerage, STT, exchange charges, stamp duty and GST.

Dhan posts a day's option bars about a day late, so the latest session may
show as "without option data".

## Reading the verdict

`t` is mean R over its standard error. Under 20 trades: too few to judge.
|t| < 2: no clear edge, treat it as a coin flip with costs. The Monte Carlo
line shows the spread of the next 20 trades if the future looks like this
sample, which it may not.

## Rules for Claude

- Report the numbers plainly, including a bad verdict. Never call a backtest a
  promise. Mention costs: option buyers pay the spread, charges and decay.
- Next: `/trader-budget` to size it, if the user still wants the trade.
