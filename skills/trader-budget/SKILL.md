---
name: trader-budget
description: >-
  NIFTY options Budget Manager. Sizes the planned CE or PE in whole LOTS (lot
  size from Dhan's scrip master, 65 now) inside five limits: max loss per trade
  at the stop with charges, the room left under today's loss limit, max premium
  outlay, paper cash and max lots. Says which limit decided it and writes ONE
  paper BUY order to order.json. If one lot already breaks a limit, that is a
  plain refusal, not a smaller order. Also shows and changes your rules
  (capital, max loss, daily limit, strike, stop %, entry window, flat-by...).
  Nothing is placed. Use when the user says "how many lots", "size this trade",
  "how much should I buy", "I have 2 lakh", "I only want to risk 2000 a trade",
  "set my rules", "change my max loss", or after /trader-exit.
argument-hint: "[--lots N] | rules [key=value ...]"
---

# trader-budget (lots)

`${CLAUDE_SKILL_DIR}` is this skill's folder.

```bash
python3 "${CLAUDE_SKILL_DIR}/size.py"                    # size plan.json, write order.json
python3 "${CLAUDE_SKILL_DIR}/size.py" --lots 1           # fewer lots than the limits allow
python3 "${CLAUDE_SKILL_DIR}/size.py" rules              # all rules, with yours marked
python3 "${CLAUDE_SKILL_DIR}/size.py" rules max_loss_per_trade=3000 max_lots=4 strike=ITM1
```

## The limits

| limit | rule (config.json) | default |
| --- | --- | --- |
| max loss | (entry - stop) x qty + round-trip charges <= `max_loss_per_trade` | ₹4,000 |
| daily room | that loss <= `daily_loss_limit` - today's realized losses - open risk | ₹8,000 |
| outlay | premium paid <= `max_premium_outlay` | ₹60,000 |
| cash | premium + charges <= paper cash (ledger.json) | ₹2,00,000 start |
| lots | <= `max_lots` | 10 |
| playbook | Setup A / B orders: <= `pdh_lots` | 1 |
| sweep adds | a sweep entry or add while `sweep_pyramid` is on: <= `sweep_pyramid_lots` (1 lot + up to 2 adds of 1, as tested) | 1 |

Other rules: `stop_pct` 30, `target_r` 2, `min_rr` 1.5, `strike` ATM,
`spot_stop` orb-mid, `no_entries_before` 09:30, `no_entries_after` 14:30,
`flat_by` 15:15, `max_trades_per_day` 3, `min_premium` 20, `max_spread_pct` 3,
`roll_on_expiry_day` true, `lot_size` (blank = auto), the playbook's
(`levels` body, `pdh_min_range` 40, `pdh_min_stop` 40, `pdh_rr` 1.5,
`pdh_breakeven` 0.5, `pdh_first_entry` 09:15, `pdh_last_entry` 13:00,
`pdh_last_entry_expiry` 12:00, `pdh_flat_by` 14:00, `pdh_max_trades` 2,
`pdh_lots` 1, `pdh_stale_minutes` 10, `option_delta` 0.5), charge rates
(`brokerage_per_order` 20, `stt_sell_pct` 0.15, `exchange_pct` 0.03503,
`sebi_pct`, `stamp_buy_pct`, `gst_pct`). The defaults are placeholders: ask the
user for their own capital and risk per trade and set them with `rules`.

## Files

| file | what |
| --- | --- |
| `~/dayT/trader/plan.json` | from `/trader-exit` (required) |
| `~/dayT/trader/config.json` | your rules |
| `~/dayT/trader/ledger.json` | paper cash, open positions, today's trades (`ledger-replay.json` for replays) |
| `~/dayT/trader/order.json` | the one paper BUY: contract, lots, qty, limit price, stop, target, spot stop, flat_by, max loss, outlay, charges, the deciding limit |

## Rules for Claude

- A refusal is an answer: explain which limit and what would change it
  (tighter stop, cheaper strike, a different rule). Never shrink below one lot
  or quietly raise a limit.
- Change a rule only when the user asks for that change.
- Next: `/trader-risk`, always, before `/trader-broker`.
