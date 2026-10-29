# Pre-registered: historical-analog odds at a level (trader-analysis)

Written 2026-10-23, before any validation run. These definitions are fixed. If validation fails, the skill shows base rates only and does not retune.

## Question

When NIFTY tests a level, how often did the next 60 minutes bring each of these outcomes, in comparable past situations?

- a breakout that holds
- a failed breakout
- a rejection
- no resolution

## Data

NIFTY 50 index, 5-min bars, regular session (09:15–15:30), days with at least 60 bars. History starts Mar 2024.

**dATR** is the daily ATR(14) from prior sessions only. Every threshold below is in dATR units.

## Levels

Resistance above the close and support below it, all known at the bar's close (no lookahead):

| type | resistance | support |
| --- | --- | --- |
| DH / DL | the day's high so far | the day's low so far |
| PDH / PDL | the prior session's high | the prior session's low |
| ORH / ORL | the 15-min opening range, from 09:30 | |
| SWH / SWL | the last confirmed 5-min fractal swing (n = 2) | |
| R100 / S100 | the nearest round 100 | |

- "The day's high/low so far" excludes the current bar.
- A fractal swing at bar i is known only once bar i+2 has closed.
- When types tie within 0.05 dATR, the label goes in this order: PDH > DH > ORH > SWH > R100 (and the support equivalents).

## Episode

Bar t **tests** resistance R when:
- its high ≥ R − 0.10 dATR,
- its close < R, and
- the time is 09:30–14:55.

Support tests are the mirror image.

One episode per level. It re-arms only after price closes at least 0.25 dATR away from the level, or closes through it.

## Outcome, over bars t+1 … t+12 (60 min, same day)

Let C be bar t's close, u = 0.25 dATR, b = 0.05 dATR, p = 0.12 dATR.

| outcome | definition |
| --- | --- |
| **breakout-hold** | a close above R + b (the break), then a high at least R + u before any close back below R |
| **breakout-fail** | the break, then a close back below R before reaching R + u |
| **rejection** | a low at or below C − u before any break |
| **unresolved** | none of the above within 12 bars, including a break that neither holds nor fails |

**Flag, pullback-first:** a breakout-hold or breakout-fail where a low at or below C − p (but above C − u) came before the break. "Pullback then breakout" means a breakout-hold with this flag.

Support tests are the mirror image: breakdown-hold, breakdown-fail, bounce, unresolved.

## Features

All computed at bar t's close; numeric features are z-scored on the library:

1. **trend 5m:** (C − EMA21 of 5-min closes) / dATR, signed so positive points toward the level side
2. **trend 15m:** the slope of EMA21 on completed 15-min bars over the last 3 bars / dATR, signed the same way
3. **time:** minutes since 09:15 / 375
4. **momentum:** (C − close 6 bars earlier) / dATR, signed
5. **range used:** (day high − day low so far) / dATR

Level type and side are matched exactly.

## Model

- **k-nearest analogs:** k = 150, Euclidean distance on the five z-scored features, same level type and side.
- **Base model:** the library's outcome frequencies for that level type and side.

## Validation (walk-forward)

- The library is built from P1 (Jul 2024 – Feb 2026).
- Scoring is on every P2 + P3 episode (Mar – 22 Oct 2026).
- The score is the multiclass Brier score over the 4 outcomes. Brier skill score = 1 − Brier(kNN) / Brier(base).

## Display rule (fixed now)

- If the skill score on P2 + P3 is at least +0.01, the skill shows kNN odds next to the base rate.
- Otherwise it shows base rates only, and says the situation features did not improve on them.

## Not in the odds

The following have no long history in this data, so they are context only and never feed the odds:

- VWAP and futures OI
- option-chain OI walls and IV
- order blocks and FVGs
