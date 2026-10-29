---
name: trader-entry
description: >-
  NIFTY Entry Timer for options buyers. Watches NIFTY 50 index 5-minute bars
  from Dhan, builds the opening range (first 15 minutes) and calls the entry on
  the first COMPLETED bar that closes above the range high (buy a CE) or below
  the range low (buy a PE), or beyond a level you give. Then picks the contract
  (nearest weekly expiry, the next one on expiry day; ATM / ITM / OTM strike
  from your rules) and prices it at the live ask from the option chain. Says
  building, waiting and how far, triggered, or expired, and writes entry.json
  for /trader-exit. Also runs the user's playbook: Setup A (PDH/PDL breakout,
  two-candle confirmation) and Setup B (trap) at the prior day's candle-body
  levels, with the 13:00 cutoff (12:00 on expiry day) and the win-gate. Never
  places an order. Use when the user says "tell me when to buy", "watch nifty",
  "has nifty broken out", "ORB", "opening range breakout", "PDH", "PDL",
  "setup A", "setup B", "trap", "my playbook", "should I buy CE or PE", "entry
  signal", "time my entry", or after /trader-scanner, before /trader-exit.
argument-hint: "[check|watch] [--setup orb|level|pdh|pdh-a|pdh-b] [--side both|ce|pe] [--write]"
---

# trader-entry (NIFTY CE / PE)

The Entry Timer turns the opening-range breakout into one moment: the 5-minute
bar that CLOSES through the range. A wick through the level is not an entry.
Up through the range high means buy a CE; down through the low means buy a PE.
Both are option BUYS: this suite never writes (sells to open) options.

`${CLAUDE_SKILL_DIR}` is this skill's folder.

```bash
python3 "${CLAUDE_SKILL_DIR}/entry.py" check                     # now, both sides
python3 "${CLAUDE_SKILL_DIR}/entry.py" check --write             # on a trigger, pick the contract and save entry.json
python3 "${CLAUDE_SKILL_DIR}/entry.py" check --side pe           # puts only
python3 "${CLAUDE_SKILL_DIR}/entry.py" check --setup level --above 22800 --below 22550 --write
python3 "${CLAUDE_SKILL_DIR}/entry.py" watch                     # a line per closed bar until it triggers (writes entry.json)
python3 "${CLAUDE_SKILL_DIR}/entry.py" check --now "2026-10-22 11:00" --write   # replay a recent day
```

Your playbook (Setups A and B at PDH / PDL):

```bash
python3 "${CLAUDE_SKILL_DIR}/entry.py" check --setup pdh           # A or B, whichever the candles decide
python3 "${CLAUDE_SKILL_DIR}/entry.py" watch --setup pdh           # until a signal, the cutoff, or the win-gate
python3 "${CLAUDE_SKILL_DIR}/entry.py" check --setup pdh-b --write # traps only
python3 "${CLAUDE_SKILL_DIR}/entry.py" check --setup pdh --now "2026-10-19 09:36" --write   # replay
```

Other flags: `--interval 1|5|15`, `--or-minutes N`, `--strike ATM|ITM1|ITM2|OTM1|OTM2`,
`--until HH:MM` and `--every SECONDS` for watch, `--json`. `watch` runs until a
trigger or `no_entries_after`; run it in the background and tell the user it
is running.

## The rule

- **Opening range**: high and low of the bars starting 9:15 to 9:29 IST (15 minutes).
- **Trigger**: the first completed bar after the range whose close is above the
  high (CE) or below the low (PE), and that closes inside the entry window
  `no_entries_before` (09:30) to `no_entries_after` (14:30). Later than that:
  expired for the day.
- **Contract**: expiry from Dhan's expiry list (never computed): the nearest
  weekly, or the next one on expiry day (`roll_on_expiry_day`). Strike from the
  trigger close: ATM by default; ITM1 is one strike in the money (a lower strike
  for a CE, a higher one for a PE). Priced at the chain's best ask.
- **Replays** (`--now`): price the contract from its own 5-minute bars (bar
  close, no spread) and go to a separate replay ledger later. They work only
  while that day's expiry is still active.

## The playbook rule (`--setup pdh`, shared code with research/backtest.py)

- **Levels**: PDH / PDL = the prior session's candle **body** (max / min of its
  open and close, from Dhan's 5-minute bars); `levels: wick` uses high / low.
  PDH - PDL under 40 points (`pdh_min_range`, 0 = off): no-trade day.
- **Candle 1**: a 5-minute close that CROSSES a level (the previous close was
  inside). A gap open beyond a level is no setup until price re-crosses.
- **Setup A** (with the break): candle 2 or 3 closes further beyond, same colour,
  body >= 60% of its range and the wrong-side wick <= 20% (the 60/20 test). If
  candle 1 is at least 2x the 20-session average 5-minute range, enter on its
  close (stop at its middle). Stop: candle 1's far side + 10% of its range.
- **Setup B** (trap): the first close back inside, on candle 2, 3 or 4, passing
  60/20 the other way: buy against the break. Stop: beyond the failed break's
  extreme + 10%.
- Stops widen to 40 points; target 1.5 x the stop distance. At most 2 attempts
  per level per day (`pdh_max_attempts`, 0 = no limit). Entries until 13:00
  (12:00 on expiry day).
- **Win-gate**: trade 1 loses, the day is over; trade 1 wins, one more; never two
  at once, never a third. The scan resumes after each taken trade's exit; a
  signal not taken within 10 minutes (`pdh_stale_minutes`) is passed over.
- Statuses: waiting (levels, distance, attempts), triggered, in-trade, done
  (win-gate), no-trade, expired.
- Backtest (23 Oct 2026, research/RESULTS.md): no variant of this playbook beat
  break-even out of sample. Paper-trade it to measure it; do not present it as an edge.

## Files

| file | what |
| --- | --- |
| `~/dayT/trader/entry.json` | day, signal time, side CE/PE, spot, level, opening range, contract (expiry, strike, security id, lot size), premium (entry, bid, ask, IV, delta, theta), mode live/replay |
| `~/dayT/trader/config.json` | `or_minutes`, `interval`, `strike`, `roll_on_expiry_day`, `no_entries_before`, `no_entries_after` |

## Rules for Claude

- A trigger is a signal, not an order. Next is always `/trader-exit` (stop and
  target before anything else), then `/trader-timemachine`, `/trader-budget`,
  `/trader-risk`, `/trader-broker` (paper).
- NIFTY 50 index options only. Paper trading only.
- Most intraday option buyers lose money. A clean signal does not change that.
