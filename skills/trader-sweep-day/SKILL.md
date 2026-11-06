---
name: trader-sweep-day
description: >-
  NIFTY Quant Research only: watch completed five-minute Dhan spot candles,
  draw research watches and confirmations on the Claude TradingView layout,
  send Quant planning and confirmation alerts, and review the research recap.
  Use for Quant Research, starting the research day, checking the research job,
  and reviewing a completed research session.
argument-hint: "[start|status|review]"
---

# NIFTY Quant Research only

Effective 6 November 2026 on `dev/quant-only`. This branch enables the Quant
workflow. Legacy strategy code and reports remain available as historical source.

`${CLAUDE_SKILL_DIR}/../trader-liquidity` holds the runtime and research package:

```bash
LIQ="${CLAUDE_SKILL_DIR}/../trader-liquidity"
```

## Workflow

- On request, `python3 "$LIQ/sweepday.py" run` watches completed five-minute
  NIFTY spot candles from Dhan. The scheduled entry point is the same command.
- A reclaimed known liquidity pool opens a numbered Quant watch. A strict close
  above the sweep high for CE, or below the sweep low for PE, can confirm within
  the next six candles. Confirmations run 09:30–15:00 IST. Invalidation takes
  precedence. Report the LS-001 through LS-005 filters each confirmation passes.
- Draw only Quant watch boxes, confirmations, structure-stop references and counts
  on the Claude layout (`209698565`, `/chart/eM287QmV/`). Never change layouts,
  indicators, symbol or timeframe. Remove only recorded drawing IDs.
- Telegram receives fresh watch, confirmation and terminal-status messages, with
  the chart when available. Restarts do not resend old messages. Invalid or
  revised spot data suppresses the research update.
- The loop does not run legacy sweep stages, entry/exit/budget/order chains,
  pyramids or paper settlement. Quant observations do not authorize a paper fill.

## Paper plan 1:1.5 (branch `dev/quant-1.5r`)

The paper plan (`quant_research/paper_plan.py`) turns confirmations into a spot-only
plan under the paper rules from `~/dayT/trader/config.json`. It places no option order.

- **Entry:** at the next 5-minute open after the confirmation.
- **Stop:** the structure stop, widened to at least max(`sweep_stop_floor_pts` 15,
  `sweep_stop_floor` 0.07 × the mean high–low of the prior 14 sessions).
- **Stop cap:** no trade if the stop is more than `sweep_max_stop` (40) pts away.
- **Target:** `quant_target_r` (default 1.5) × risk. Stop first if a candle touches
  both; time exit at `flat_by` (15:15).
- **Limits:** one position at a time, at most `max_trades_per_day` (3), and no new
  trade once the day is more than (`daily_loss_limit` ÷ `max_loss_per_trade` − 1)R
  down (1R by default).
- **Same-close signals:** LS-SWEEP, then LP-BREAKOUT, LP-PULLBACK,
  LP-SWEPT-PULLBACK, LP-REVERSAL.
- **Which families it trades:** on this branch `run`, the scheduled job and
  `research-review` use the full strategy (LS-SWEEP plus the four LP families), as
  tested. Add `--ls-only` for LS-SWEEP alone.
- **Telegram messages:** `Paper n · BUY CE/PE NOW` (levels from the confirmation
  close), `ENTERED at` the actual open, `TARGET HIT` / `STOP HIT` / `TIME EXIT`
  with R, `SKIP` with the reason, and `CANCEL` when the open moves the stop past
  the cap or opens beyond it.
- **Chart:** the last two paper trades get entry, stop and target lines.
- **Recaps:** the caption, recap and `research-review` include the plan.

**Tested results (spot, 6 Nov 2023 – 4 Nov 2026, `~/dayT/quant-v2-3yr`):**

| Version | Trades | Win | Before costs | At ₹84 a lot |
|---|---:|---:|---:|---:|
| All families | 1,763 | 39.3% | +0.03R | −0.08R |
| LS-only | 683 | 37.2% | +0.07R | −0.04R |

A 1:1.5 plan needs about 40% wins before costs and 44% after. **This is not a
validated edge.** Don't install it while the live_nov trial runs (until 2 Dec).
- State: `~/dayT/trader/quant-research.json`; daily recap:
  `~/dayT/trader/quant-research/YYYY-MM-DD.md`. Counts are spot observations,
  with no option fills or rupee P&L. An early finish is labeled incomplete.

## Commands

The experimental liquidity strategies are on by default on `dev/quant-1.5r`; add
`--ls-only` to a requested `sweepday.py run` or `research-review` to leave them out
(`--liquidity-patterns` is still accepted). LP-BREAKOUT, LP-PULLBACK, LP-SWEPT-PULLBACK and LP-REVERSAL are separate from LS
filters, and chart/Telegram labels explicitly mark them experimental. They use
the existing BSL/SSL map and create no paper orders. Defaults: 2-point break
buffer, 2 consecutive acceptance closes, 5-point retest half-band, 6-bar break/
retest/failure windows, 3-bar retest confirmation and 1-point structure-stop
buffer.

```bash
python3 "$LIQ/sweepday.py" research-review --day YYYY-MM-DD
python3 "$LIQ/sweepday.py" schedule-status
```

The review is read-only and includes only Quant Research. If a completed session
is missing from cache, `--fetch-spot` fetches it from Dhan into memory. A verified
calendar is required; pass `--sessions` after the bundled calendar expires.

`preflight` sends a real test notification. `run`, `install-schedule` and
`uninstall-schedule` act on the running workflow; use them only when requested.
The legacy paper `replay` command is disabled in this branch. Use the read-only
research review for a past session. Tests use a scratch home, offline fixtures,
no TradingView calls and no real notifications.

## Deployment

Only install from `~/dayT/nifty-trader` on a `live/` branch after the user's yes.
Never install from this Codex clone. The installer registers only this skill;
analysis, liquidity and risk directories supply supporting modules without
registering their old skills. Existing installed workflows are backed up first.

## Research limits

The historical LS comparison has no validated option P&L because historical
contract and execution evidence is incomplete. The August–October operational
spot diagnostic hit 2R on 27.6% of 105 confirmations (26.7% using the next open).
The registered confirmation-quality study scores 40 complete regular sessions
from 5 November onward, with no interim scoring. This branch does not change its
rules, thresholds, sample or promotion criteria.
