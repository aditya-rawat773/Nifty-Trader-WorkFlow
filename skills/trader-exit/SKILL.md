---
name: trader-exit
description: >-
  NIFTY option Exit Planner. Sets the stop, the target and the time exit for the
  CE or PE in entry.json before you buy: a premium stop (30% below the entry
  premium by default, or derived from a NIFTY spot stop through the option's
  delta, or your price), a spot stop (the opening-range midpoint by default),
  a target at 2R on the premium, and flat by 3:15 PM IST. Snaps to the 0.05
  tick and refuses a stop at or above the entry, a target at or below it, or a
  stop inside the bid-ask noise. For the playbook (Setups A / B) the stop sits
  on NIFTY itself (a 5-minute bar touching it), the target is a resting sell at
  entry + 0.5 x 1.5R in points, the stop moves to breakeven once NIFTY covers
  half the way, and the time exit is 14:00. Writes plan.json. Use when the user says
  "where's my stop", "set stop and target", "SL", "plan the exit", "when do I
  get out", "what's my R", "risk reward", or right after /trader-entry triggers.
argument-hint: "[--stop spot|pct|delta|price] [--pct N] [--spot-stop orb-mid|orb-far|none|LEVEL] [--target-r R] [--breakeven 0.5|off] [--flat-by HH:MM]"
---

# trader-exit (NIFTY option)

Know the way out before you go in. For a bought CE or PE there are four exits,
and the first one hit ends the trade:

1. **Premium stop**: default 30% below the entry premium (`stop_pct`).
2. **Spot stop**: a NIFTY 5-minute close back through the opening-range
   midpoint (below it for a CE, above it for a PE): the idea is wrong.
3. **Target**: 2R on the premium by default (`target_r`), i.e. entry + 2 x (entry - stop).
4. **Time**: flat by 3:15 PM IST (`flat_by`). No overnight option buys.

`${CLAUDE_SKILL_DIR}` is this skill's folder.

```bash
python3 "${CLAUDE_SKILL_DIR}/exit.py"                         # your rules
python3 "${CLAUDE_SKILL_DIR}/exit.py" --stop pct --pct 25 --target-r 2.5
python3 "${CLAUDE_SKILL_DIR}/exit.py" --stop delta            # premium stop = entry - |delta| x (spot - spot stop)
python3 "${CLAUDE_SKILL_DIR}/exit.py" --stop price --price 118 --target 240
python3 "${CLAUDE_SKILL_DIR}/exit.py" --spot-stop orb-far     # range low for a CE, range high for a PE
python3 "${CLAUDE_SKILL_DIR}/exit.py" --entry 158.5           # a different entry premium than the signal's
python3 "${CLAUDE_SKILL_DIR}/exit.py" show                    # print plan.json
```

## The playbook's exits (`--stop spot`, the default for Setups A / B)

```bash
python3 "${CLAUDE_SKILL_DIR}/exit.py"                         # Setup A / B entry: spot stop, 1.5R, breakeven 50%, flat 14:00
python3 "${CLAUDE_SKILL_DIR}/exit.py" --breakeven off
python3 "${CLAUDE_SKILL_DIR}/exit.py" --stop spot --spot-stop orb-mid --min-stop 40 --breakeven 0.5 --flat-by 14:00   # ORB, playbook-style
```

- **Stop**: the signal's NIFTY level, at least 40 points away (`pdh_min_stop`).
  A 5-minute bar touching it sells the option at the bid. The premium "stop" in
  plan.json is only the expected price there: entry - 0.5 x the distance
  (`option_delta`), used for sizing and the risk check.
- **Target**: a resting sell at entry + 0.5 x 1.5 x the distance (`pdh_rr`), so
  20 option points of risk for 30 of reward on a 40-point stop.
- **Breakeven**: once NIFTY touches entry + 50% of the target distance
  (`pdh_breakeven`), the stop moves to the entry spot from the next bar.
- **Time**: flat by 14:00 (`pdh_flat_by`).

## Refusals (and why)

- the stop at or above the entry, or at or below zero
- the target at or below the entry
- a stop closer than twice the bid-ask spread (it would be hit by noise)
- a CE spot stop above the entry spot, or a PE spot stop below it
- `--stop delta` without a delta (replays assume 0.5 only for ATM)

A plan under your `min_rr` (1.5) is saved with a warning; `/trader-risk` will block it.

## Files

| file | what |
| --- | --- |
| `~/dayT/trader/entry.json` | from `/trader-entry` (required) |
| `~/dayT/trader/plan.json` | entry.json plus `plan`: entry, stop, target, risk per unit and per lot, reward:risk, stop %, target %, spot stop, flat_by |

## Rules for Claude

- Show the plan in rupees per lot as well as premium points.
- Next: `/trader-timemachine` (the odds on real past option prices), then `/trader-budget`.
- Paper trading only; nothing here places an order.
