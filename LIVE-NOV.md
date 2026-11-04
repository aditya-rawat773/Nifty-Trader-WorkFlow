# November 2026 paper workflow (branch `live/November`)

The user ended the November rule freeze on 4 November. Use the active paper workflow and record the effective date of any future strategy change so the December review can separate rule versions. Each paper fill still requires the user's explicit yes and goes to the local ledger.

## Starting rules on 2 November

At the start of the trial, the user's config (`~/dayT/trader/config.json`) holds three rules
that differ from the code defaults: `no_entries_after` 15:00, `sweep_max_stop` 40, **`sweep_bias` off**.
Check them any time with `python3 ~/.claude/skills/trader-budget/size.py rules`.

| rule | value |
| --- | --- |
| 15m trend filter (`sweep_bias`) | **off** (longs and shorts every day) |
| strong setups only (`sweep_strong`) | on: a pin bar or engulfing candle at the sweep |
| weak pools (`sweep_weak_pools`) | count too |
| stop cap (`sweep_max_stop`) | 40 pts; minimum stop max(15 pts, 0.07 ATR) |
| one setup at a time (`sweep_overlap`) | the stronger pool stays |
| exit (`sweep_exit`) | breakeven at +1R, then trail 1.5 × ATR(5m) behind the best price; flat by 15:15 |
| adds (`sweep_pyramid`) | +1 lot on a 5-min close across PDH / PDL / PDC / prior week H/L / round 100, max 2, none after 15:00 |
| size | 1 lot entry + 1 lot per add (`sweep_pyramid_lots`); max loss ₹4,000 a trade, ₹8,000 a day, 3 trades a day |
| entry window | 09:30 – 15:00 |

Quant Research runs during market hours on completed five-minute spot candles. Its TradingView labels and Telegram confirmations are research observations. Paper decisions use the existing ticket chain.

## What the backtest says to expect

`research/rules_grid.py`, these rules, May 2024 – Oct 2026, NIFTY spot (not option premiums), adds that
`/trader-risk` would block dropped (research/rules-grid.md):

- 525 trades, +100.7R over 30 months; worst drawdown −34.8R; 1.53 lots a trade.
- **A month:** about 17 trades (3 – 31). Mean +3.4R, but the **median month is −0.7R**; 15 of 30 months were
  positive. Middle half of months: −7.2R to +11.6R; 10th – 90th percentile: −9.3R to +15.2R. Worst −16.9R
  (Jun 2026), best +46.6R (Sep 2024). Last six: May +25.1, Jun −16.9, Jul +14.7, Aug −4.3, Sep +4.4, Oct +15.2.
- The rules were chosen on these same 30 months (the trend filter off beat it in both halves, but it's still a
  pick), so +100.7R is an optimistic estimate.

So one month can't prove or disprove the edge: anything from about −10R to +15R is an ordinary month. What the
month can test:

1. **The workflow runs:** the job starts at 09:00 each weekday, rings on setups and adds, draws, settles exits,
   writes the end-of-day summary; no missed or double alerts.
2. **Paper fills track the model:** for each trade, compare the paper ledger's R (real premiums, bid / ask,
   charges) with the spot R of the same setup in `liquidity.py scan`. On 7 – 8 Jul the options lost −0.62R and
   −0.64R where spot lost −1R; the question is whether winners shrink the same way.
3. **Taken vs rung:** how many rung setups were taken, and whether the skipped ones did better or worse.
4. **Suggested stop for the trial:** if the paper account is down more than −20R (worse than any month in the
   backtest), stop and review before the month ends.

## Review on 2 Dec

`python3 ~/.claude/skills/trader-liquidity/liquidity.py scan --days 22` (the rule's own trades) and
`python3 ~/.claude/skills/trader-broker/paper.py journal` (what was taken), against the numbers above.
