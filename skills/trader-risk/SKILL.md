---
name: trader-risk
description: >-
  NIFTY options Risk Manager. Checks the paper order in order.json against your
  rules before the paper broker may fill it: paper only, NIFTY 50 index options
  only, BUY of a CE or PE only (no option writing), whole lots, a stop below
  and a target above the entry, loss at the stop (from the higher of the plan's
  entry and a fresh live ask) within max loss per trade, reward:risk, the daily
  loss limit and trades per day, NSE open and inside your IST entry window and
  before flat-by, premium and bid-ask spread, outlay and paper cash, expiry, and
  duplicates. Prints PASS or BLOCK with every reason and records the verdict.
  Use when the user says "check my order", "is this safe", "risk check", "can I
  take this trade", "how much have I lost today", or before /trader-broker, always.
argument-hint: "[--no-fresh] [--json]"
---

# trader-risk (NIFTY options)

`${CLAUDE_SKILL_DIR}` is this skill's folder.

```bash
python3 "${CLAUDE_SKILL_DIR}/check.py"              # order.json; fresh ask from Dhan when the market is open
python3 "${CLAUDE_SKILL_DIR}/check.py" --no-fresh   # skip the live quote
python3 "${CLAUDE_SKILL_DIR}/check.py" --json       # exit code 0 = PASS, 2 = BLOCK
```

## What blocks

| check | blocks when |
| --- | --- |
| scope | not a paper order; not NSE_FNO OPTIDX on NIFTY; not a BUY; side not CE/PE |
| format | qty not whole lots; over `max_lots`; no stop; stop not between 0 and entry; target not above entry; a sweep entry or add over `sweep_pyramid_lots` (1) while `sweep_pyramid` is on |
| max loss | (entry - stop) x qty + charges over `max_loss_per_trade`, at max(plan entry, live ask) |
| reward:risk | under `min_rr` at that price |
| daily | today's realized loss + open risk + this trade over `daily_loss_limit`; entries today at `max_trades_per_day` |
| time | NSE closed (weekend, holiday, outside 9:15-3:30 IST), before `no_entries_before`, after `no_entries_after`, at or past `flat_by`; a signal from another day |
| premium | under `min_premium`; spread over `max_spread_pct` |
| money | premium over `max_premium_outlay`; cost over paper cash |
| expiry | contract already expired |
| duplicate | already holding the contract; the order already filled |
| add | an add to an open sweep position (`add_to`, from `/trader-liquidity add`): that position not open, another contract, `sweep_pyramid_max` adds already in, or `sweep_pyramid` off. Max loss is then the whole position's: what the lots held lose at this order's stop (a lot in profit there counts as a gain) plus this lot, against `max_loss_per_trade`. An add is not a new entry for `max_trades_per_day` |
| win-gate | playbook orders (Setup A / B): a playbook trade still open; trade 1 lost today; `pdh_max_trades` (2) taken |
| playbook time | entries between `pdh_first_entry` and `pdh_last_entry` (13:00, or `pdh_last_entry_expiry` 12:00 on expiry day); past the order's flat-by (14:00) |

Warnings only: a signal over 15 minutes old, the ask 5% or more away from the
plan, buying a contract that expires today.

## Files

| file | what |
| --- | --- |
| `~/dayT/trader/order.json` | from `/trader-budget` (required) |
| `~/dayT/trader/ledger.json` | today's trades and open risk (`ledger-replay.json` for replay orders) |
| `~/dayT/trader/risk.json` | every verdict with the order's fingerprint; the paper broker only fills an order whose exact contents PASSed (live: within 15 minutes) |

## Rules for Claude

- Run it before every paper buy. Never edit order.json or risk.json by hand to
  get a PASS, and never weaken a rule unless the user asks for that rule change.
- A BLOCK is final for that order: show every reason and what would fix it.
- Getting OUT is never blocked: closes and stops go through `/trader-broker`.
