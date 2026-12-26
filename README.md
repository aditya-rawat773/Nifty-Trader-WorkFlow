# NIFTY Quant Research

Effective 6 November 2026, branch `dev/quant-only` enables **Quant Research only**.
`sweepday.py run` produces Quant watches, confirmations, chart drawings, Telegram
messages and a research-only recap. It does not run the legacy sweep alerts,
pyramids, paper settlement or order chain. `research-review` also shows only Quant.
The installer exposes only `/trader-sweep-day`; other installed directories contain
supporting modules without registering legacy skills. Installation still requires
the user’s approval from the main checkout on a `live/` branch.

State is saved to `~/dayT/trader/quant-research.json`; session recaps go to
`~/dayT/trader/quant-research/YYYY-MM-DD.md`. The legacy paper `replay` CLI is disabled.
The historical reports and strategy source below are retained for comparison.

Research documentation describes [liquidity-led breakout acceptance,
pullback continuation and failed-breakout reversal](docs/research/BREAKOUT_PULLBACK_REVERSAL_THEORY.md).
Each starts from the same known BSL/SSL pool map; an optional pullback model also
requires a fresh opposite-side sweep. An [experimental implementation](docs/research/LIQUIDITY_PATTERN_IMPLEMENTATION.md)
is on by default on `dev/quant-1.5r` for `sweepday.py run` and `research-review`
(`--ls-only` leaves it out). It adds separate LP-BREAKOUT, LP-PULLBACK,
LP-SWEPT-PULLBACK and LP-REVERSAL observations, chart annotations and fresh alerts.
On this branch the confirmations also feed a 1:1.5 spot paper plan
(`quant_research/paper_plan.py`). Over 6 Nov 2023 – 4 Nov 2026 that plan made
+0.03R a trade before costs and −0.08R after realistic costs (1,763 trades, 39.3% wins):
not a validated edge.

## Historical paper workflow

These skills are built for one job: **buying NIFTY 50 index options (CE / PE)** and **paper trading** them. Market data comes from the **Dhan v2 Data APIs**.

**No real orders, ever.** The shared Dhan client (`lib/niftyopt.py`) only calls these market-data endpoints:

- `marketfeed/ltp|ohlc|quote`
- `optionchain`, `optionchain/expirylist`
- `charts/intraday|historical|rollingoption`

Any other path, including orders, positions, funds and the kill switch, raises an error before a request is made. The one exception is `RenewToken`, which `niftyopt.py token --renew` uses to extend your token. Fills, positions and P&L live in local JSON files.

## The workflow

| step | skill | what it does | writes |
| --- | --- | --- | --- |
| any | `/trader-analysis` | full read now: 5m/15m structure (BOS/CHoCH), EMA, RSI, futures VWAP and OI, CPR, levels by confluence, FVGs, order blocks, liquidity, patterns, option chain, and validated breakout/reversal odds at the nearest levels; `--chart` | `analysis.json` |
| any | `/trader-liquidity` | liquidity map: buy-side pools above (PDH, equal highs, swing highs, day high, round numbers) and sell-side below, today's sweeps (traded beyond, closed back) and held breaks, a sweep in progress, the trade a confirmed sweep offers; `scan`, `watch`, `--chart`. Its frozen backtest found no edge (`research/sweep-backtest.md`) | `liquidity.json` |
| daily | `/trader-sweep-day` | the liquidity-sweep workflow: a background job (weekdays 09:00) draws the map on TradingView's Claude layout, redraws each bar and rings on tradeable sweeps; a setup goes entry → exit → budget → risk → your yes → paper broker; end-of-day summary and picture | `sweepday/<date>.md` |
| 1 | `/trader-scanner` | spot, gap, levels, ATR, expiry, chain: ATM IV, straddle, PCR, max pain, OI walls | `context.json` |
| 2 | `/trader-entry` | 15-min opening range on NIFTY 5-min bars; close above = buy CE, below = buy PE; picks expiry and strike, prices at the ask | `entry.json` |
| 3 | `/trader-exit` | premium stop (30%), spot stop (range mid), target (2R), flat by 15:15 | `plan.json` |
| 4 | `/trader-timemachine` | same rule on ~60 past sessions with real expired-option prices; Monte Carlo of the next 20 trades | `odds.json` |
| 5 | `/trader-budget` | whole lots inside max loss, daily room, outlay, cash, max lots | `order.json` |
| 6 | `/trader-risk` | PASS / BLOCK: scope, lots, loss, R:R, daily limit, IST window, spread, expiry, duplicates | `risk.json` |
| 7 | `/trader-broker` | paper ticket, your yes, fill at the ask; manage stop/target/spot stop/flat-by; journal | `ledger.json` |
| any | `/trader-alerts` | spot / premium / time alerts, quotes, market open/closed | `alerts.json` |

**Your playbook (Setups A and B)** runs through the same skills.
- `/trader-scanner` shows the day's PDH / PDL (prior candle body) and whether the range is wide enough to trade (40+ points).
- `entry.py watch --setup pdh` finds Setup A (two-candle breakout) or Setup B (trap).
- `/trader-exit` puts the stop on NIFTY (at least 40 points), sets a 1.5R resting target, moves the stop to breakeven at the halfway mark, and exits at 14:00.
- `/trader-budget` trades 1 lot.
- `/trader-risk` enforces the 13:00 cutoff (12:00 on expiry day) and the win-gate: trade 1 loses, done; trade 1 wins, one more.
- The paper broker manages the NIFTY stop and the breakeven move.

The rule code is shared with `research/backtest.py`. As of 23 Oct 2026 the backtest shows no out-of-sample edge for these setups (see `research/RESULTS.md`), so paper-trade them to measure them.

All files go to `~/dayT/trader/` (override with `$NIFTY_TRADER_HOME`). Replays (`--now "2026-10-22 11:00"`) use a separate `ledger-replay.json`.

## Installation

After review and the user’s approval, merge to a `live/` branch in
`~/dayT/nifty-trader` and install there. Never run the installer from this clone.
The installer registers only the Quant workflow and backs up old installed workflows.

Credentials are read from `$DHAN_CLIENT_ID` / `$DHAN_ACCESS_TOKEN`, or from `~/.dhan/credentials.json` (chmod 600). Dhan web tokens last 24 hours.

To check when your token expires:

```bash
python3 ~/.claude/skills/trader-liquidity/niftyopt.py token
```

To extend a token that is still active:

```bash
python3 ~/.claude/skills/trader-liquidity/niftyopt.py token --renew
```

To paste a new token (hidden input):

```bash
python3 ~/.claude/skills/trader-liquidity/niftyopt.py token --set
```

Quant signal definitions and study thresholds remain those in the registered research plans.
Historical paper-rule settings remain in `config.json`; the Quant-only runner does not
use them to construct paper orders.

## The analysis skill's odds

`/trader-analysis` gives historical-analog odds at the nearest levels. They were pre-registered in `research/ANALOGS.md` and checked walk-forward with `research/analogs_validate.py`. The library came from Jul 2024 – Feb 2026, scored on 4,905 tests from Mar – Oct 2026. The analog odds beat plain base rates by +2.3% Brier skill (day-block bootstrap 95% CI +0.9% to +3.7%). That edge is real but small.

## The liquidity-sweep test

`/trader-liquidity` turns the "LIQUIDITY SWEEP" notes into mechanical rules (`skills/trader-liquidity/sweep.py`). It finds 29 of the notes' 42 dated examples at their entry candle (`research/sweep-recall.md`). The rule was frozen in `research/SWEEP-PLAN.md` before any profit numbers were run. On spot, one trade at a time, after costs, it lost 0.097R a trade out of sample (Mar 2024 – Aug 2025, t −2.2) and 0.159R in the notes' own period. So the skill maps liquidity and reports sweeps; it does not claim an edge.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The tests run offline on Linux and macOS using Python 3.10+ standard library only (no third-party packages, API credentials, or TradingView Desktop required). They replay a recorded Dhan session (Oct 22 2026) through the whole chain, from entry to a paper stop-out, and exercise the Quant Research engine with synthetic fixtures. They also check that the client refuses order paths and that no skill script contains order code. Set `$NIFTY_TRADER_HOME` to override the default state directory (`~/dayT/trader`).

## Notes

- **Retired skills.** `trader-analyst` (SEC EDGAR) and `trader-pelosi` (US Congress trades) are US-only. `trader-news` needs Dhan's news API, which requires a PREMIUM plan. The installer moves all three into `~/.claude/trader-skill-backup-*`.
- **Lot size** comes from Dhan's scrip master, checked weekly. It is 65 now.
- **Expiries** always come from Dhan's expiry list. NIFTY weeklies expire on Tuesdays, or the previous trading day around holidays.
- **NSE holidays for 2026** were checked against Dhan's daily bars. The 2027 list is provisional.
- **Charges** are estimates and editable in `config.json`: ₹20 brokerage per order, STT 0.15% on sell premium, NSE 0.03503%, SEBI, 0.003% stamp duty on buys, and 18% GST.

## Intraday Quant Research

On each completed one-minute NIFTY spot candle the sweep-day job checks sweeps, breakout acceptance, retests, reversals and the paper plan. A reclaimed sweep posts the trigger, invalidation and deadline, then posts the passed variants and stop reference if a later candle confirms. Two closes beyond a breakout level open a watch. Continuation qualifies for the paper plan through a confirming retest, and a failed breakout can qualify in the opposite direction after its own retest and confirming close. Existing setup deadlines are kept in clock minutes. The job updates research drawings on the Claude layout and attaches the chart to Telegram alerts when available.

LS-SWEEP and LP-PULLBACK watch and confirmation messages include the 1-hour bias and 15-minute market structure. Both use full candles anchored to the NSE session open. An initial close beyond a confirmed fractal range sets bias. After that, a close beyond the next confirmed impulse pivot marks BOS, and a close through the protected pullback extreme marks a market shift. A wick through a tracked boundary is recorded separately. These labels are alert context. The completed-session research review shows the final structure state.

The chart includes the prior session, prior completed calendar week and prior completed calendar month high and low. The weekly and monthly lines require complete spot coverage for the reference period.
It also marks up to two confirmed 45-minute or hourly swing references on each side of the prior close using the preceding 60 calendar days. Nearby swing prices share a line, and prior-period highs and lows take precedence when they overlap a swing.

Daily buy-side and sell-side pools come from the preceding 60 calendar days of completed Dhan sessions. A daily swing is confirmed by the sessions on either side. Every closed one-minute candle rechecks the pools against the session range and removes a pool once price penetrates it by at least one point. The chart shows up to two untaken daily pools on each side, with daily pools taking precedence over nearby 45-minute and hourly swing references.

The one-minute sweep engine checks every eligible daily swing pool, including pools beyond the chart's display limit, as well as PDH/PDL, current-session one-minute swings and untaken weekly, monthly and selected 45-minute or hourly references. Breakout and reversal watches start from the major levels known at the open: prior-day, weekly and monthly extremes, untaken daily swings and the selected 45-minute or hourly references. Major levels within 10 points share one trigger, with prior-period extremes taking precedence. The prior close determines which side of a major level the session starts on.

The default one-minute chart shows the major levels and the sources of that day's paper setups as horizontal rays. Setup prices within one point share a line. The active paper setup, or the first completed setup when there is no active one, gets the amber stop and target label.

For an on-demand review, run `python3 skills/trader-liquidity/sweepday.py research-review --day YYYY-MM-DD` from source. Add `--fetch-spot` if the one-minute session is missing from the cache, or `--interval 5` for the five-minute research model. The installed sweep-day script supports the same subcommand. See the [research implementation notes](docs/research/IMPLEMENTATION_SUMMARY.md).
