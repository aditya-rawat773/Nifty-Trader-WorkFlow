# Test: does the 15m trend filter help the liquidity-sweep rule?

**Status: written 2026-10-30 before the run. NOT a clean pre-registration.** The filter was chosen by the user on 30 Oct 2026 after watching one live session (30 Oct, which is not in the cached data). The definition came from the user's choice ("15m CHoCH") and the ICT notes. It was not tuned on these data, and nothing below changes because of a result.

## The filter (skills/trader-liquidity/bias.py)

- **Trend:** the direction of the last 15m break of structure (trader-analysis `ta.structure`). A 15m candle closes beyond the last confirmed, unbroken fractal swing (n = 2). With the trend, that's a BOS; against it, a CHoCH, and only a CHoCH flips the trend.
- **Data:** the 6 prior sessions plus today's 5m bars up to the sweep's confirming bar, complete 15m candles only. Each setup's trend is fixed when it confirms.
- **Rule:** an uptrend keeps only SSL sweeps (longs); a downtrend keeps only BSL sweeps (shorts); no break yet keeps both.
- **Unchanged:** the sweep rule itself (sweep.py, sha256 edf083c4…).

## Measured in

As SWEEP-PLAN.md: spot NIFTY, R_net = R − 84 / (0.5 × risk × 65), cached 5m history, the same periods:
- **test** (out of sample for the sweep rule): Mar 2024 – 31 Aug 2025;
- **PDF period:** 1 Sep 2025 – 26 Oct 2026.

## Compared

1. **Frozen rule, one trade at a time.** This is sweep-backtest.md variant 1, rerun here.
2. **With the 15m trend, one trade at a time.** The filter is applied before one-at-a-time, so a hidden setup never blocks a later one.
3. **Only the hidden ones** (against the trend), one at a time. Reported, not judged.

## Pass

As SWEEP-PLAN.md: mean R_net > 0 with t ≥ 2 on daily totals in the test period, **and** mean R_net > 0 in the PDF period.

**Is it better than the frozen rule?** That is reported as the difference in mean R_net and its t, on trade-level values (the two samples overlap, so treat it as a rough guide).

Not tuned afterwards: no other timeframe, lookback or swing size is tried here. Trying them would mean a new plan.
