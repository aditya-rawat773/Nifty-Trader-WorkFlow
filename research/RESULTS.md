# Results: does the playbook improve the NIFTY ORB rule?

Run 2026-10-23 against [PLAN.md](PLAN.md). Code: [backtest.py](backtest.py).

## Spot test, out of sample

Samples:
- P1: Jul 2024 – Feb 2026
- P3: 5 Sep – 22 Oct 2026

R = spot points ÷ stop distance. "After ₹84" takes off the playbook's friction per round trip. Spot does not include theta; see the calibration section.

| # | variant | trades | win % (95% CI) | target hit % | avg R after ₹84 | t | worst streak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | ORB baseline | 436 | 38 (33-42) | 25 | −0.04 | −0.6 | 11 |
| 2 | ORB + playbook exits | 429 | 31 (27-36) | 22 | −0.09 | −1.9 | 14 |
| 3 | ORB + narrow range & gap agreement | 99 | 36 (28-46) | 27 | +0.05 | +0.5 | 12 |
| 4 | Setup A (PDH/PDL breakout) | 157 | 31 (24-38) | 27 | −0.08 | −1.0 | 11 |
| 5 | Setup B (trap) | 54 | 35 (24-49) | 31 | +0.06 | +0.4 | 9 |
| 6 | A/B tree + daily discipline | 189 | 33 (27-40) | 29 | −0.04 | −0.6 | 12 |

- **Deviation from the plan:** the hit-rate pass rule (95% CI vs 42.6%) assumed trades end only at +1.5R or −1R. Breakeven and 14:00 exits break that assumption, so the verdicts below use t on mean R, the plan's other criterion.
- **Verdict:** no variant is distinguishable from zero (|t| < 2). Variant 2 is close to significantly negative.
- **The playbook's predictions don't hold:**
  - Setup A was predicted at 42–48%. It measured 31% wins (CI 24–38) and 27% target hits.
  - Setup B was predicted at 50–60%. It measured 35% wins (CI 24–49) and fires about once every 8 sessions.
- **Wick levels** (sensitivity only): A +0.07R, B +0.07R, tree +0.08R (t 1.0). Still noise.
- **In sample (P2, Mar – 4 Sep 2026)**, for reference: every variant is negative, from −0.05 to −0.23R.

## Real option premiums, 28 Jul – 21 Oct 2026 (59 sessions)

ATM strike held fixed, Dhan expired-options data, slippage 0.3% a side, full charges. ₹ figures are per 65-qty lot.

| # | trades | win % (CI) | avg ₹/lot | total ₹/lot | t |
| --- | --- | --- | --- | --- | --- |
| 1 | 58 | 31 (21-44) | +₹51 | +₹2,930 | +0.1 |
| 2 | 53 | 38 (26-51) | −₹152 | −₹8,048 | −0.5 |
| 3 | 9 | 44 (19-73) | +₹34 | +₹306 | 0.0 |
| 4 | 15 | 33 (15-58) | −₹426 | −₹6,397 | −0.7 |
| 5 | 6 | 67 (30-90) | +₹730 | +₹4,377 | +1.2 |
| 6 | 19 | 42 (23-64) | −₹149 | −₹2,838 | −0.3 |

Too few trades to judge anything. This run's job is the calibration below.

**Calibration** (same signals, spot vs option):

| variant | win/loss agrees | exit reason agrees | mean R, spot → option |
| --- | --- | --- | --- |
| 2 | 91% | 85% | −0.04 → −0.08 |
| 4 | 100% | 100% | −0.17 → −0.27 |
| 6 | 100% | 100% | +0.04 → −0.11 |

The spot screen is a credible stand-in for the long sample. Real options run about 0.05–0.15R worse per trade (theta and spread).

## Exploratory, not pre-registered: do not select rules from this

**Ablation of variant 2's exits** (P1+P3, avg R after friction):

| change from variant 2 | avg R | t |
| --- | --- | --- |
| none (variant 2 as tested) | −0.09 | −1.9 |
| no breakeven | −0.08 | |
| no 40-pt minimum stop | −0.13 | −2.7 |
| 2R instead of 1.5R | −0.04 | |
| flat 15:15 instead of 14:00 | −0.08 | |
| baseline + breakeven only | −0.03 | |

Exit changes reshuffle a zero-mean rule; none of them creates an edge.

**Setup A's large-candle exception** fired on 122 of 157 trades: the 20-day average 5-min range (~15–20 pts) is half the size of typical opening bars.
- Large-candle entries: −0.13R.
- True two-candle entries: +0.11R, but only 35 trades.

So Setup A as literally specified is mostly "first close beyond PDH/PDL in the first hour". A cleaner test would match the average range to time of day (or drop the exception), pre-registered on new data.

## Limits

- Expiry days assume the Thursday → Tuesday switch on 1 Sep 2025.
- Lot size is held at 65 throughout.
- The spot test ignores theta; the calibration says that understates costs.
- P3 has only about 30 sessions.
- Detecting an edge of +0.05R with t = 2 needs roughly 1,900 trades. The small edges these filters hint at cannot be confirmed with any realistic sample.
