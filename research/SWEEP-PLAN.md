# Pre-registered test: does the liquidity-sweep rule make money on NIFTY?

**Status: FROZEN 2026-10-30, before any run on the test period.** Nothing below changes because of a result.

## Where the rule came from

The "LIQUIDITY SWEEP" notes (Booming Bulls Academy, 25 pages) teach liquidity → sweep → confirmation → execution. They show 42 dated NIFTY trades from 24 Sep 2025 to 19 Oct 2026.

`skills/trader-liquidity/sweep.py` turns them into mechanical rules. The thresholds were set by looking only at those examples (research/sweep_recall.py, research/sweep-recall.md):
- The rule finds 29 of 42 at the PDF's entry candle, and 4 more 20–45 minutes earlier. (First written as 30 + 3 comparing bar end times; corrected the same day to bar start times, as TradingView labels candles. The rule did not change.)
- 5 of the 9 misses are 3-minute charts; the data here is 5-minute.
- One change was made after the first recall run (24 of 42): a zone is pierced when price trades beyond its near edge, not its far edge.
- Also tried, and not adopted: 8 confirmation bars instead of 6 (+1 example), and a day-high age of 3 bars instead of 6 (no change).
- On the PDF's own examples the rule hits the target 18 times and the stop 6 times (20 and 6 before the timing fix). Those examples are hand-picked winners, so this says nothing.

So everything from 24 Sep 2025 on is in-sample, and the clean test period is before the PDF's first example.

## The rule (sweep.py as frozen, sha256 edf083c4de0f1390…)

ATR is the daily ATR(14) from prior sessions. tol = max(5, 0.04 ATR).

**Pools** (known before the bar being judged, untaken: no bar has traded beyond them since they formed; once taken, gone for the session):
- PDH, PDL, PDC; prior week high / low (if not taken earlier this week);
- the day's high / low once 6 bars old;
- 5m fractal swings (n = 2) from today and the 2 prior sessions;
- round 100s within 2 ATR.

Levels within 2 × tol of the nearest one form a zone. BSL above the last close, SSL below.

**Pierce:** a bar trades beyond the zone's near edge (high above its bottom for BSL; a gap open counts), the zone being one that existed before that bar.

**Sweep:** within 6 bars of the pierce (the pierce bar included), a bar closes back beyond the near edge (below the zone's bottom for BSL). Otherwise the pierce is "accepted" (a breakout).

**Trade:** one per confirmed sweep with a setup:
- BSL sweep → short (a PE); SSL sweep → long (a CE).
- Entry at the confirming bar's close.
- Stop at the sweep's extreme ± 0.05 ATR, widened to at least max(20 pts, 0.10 ATR) from the entry.
- No trade if the stop is over 0.60 ATR away, or the confirming bar closes after 14:30.
- Target 2R.

**Exits:** the stop is touched (it wins when a bar touches both); the target is touched; else the close of the 15:10 bar (flat by 15:15). Stops and targets fill at the level, or at the bar's open when it gaps past.

**Sweeps per bar:** one per bar and side, the strongest zone, then the outermost.

## Measured in

R = spot points ÷ stop distance. Friction is ₹84 per lot round trip at 0.5 delta, 65 per lot: R_net = R − 84 / (0.5 × risk × 65). The same as LEVEL-PLAN.md, so the numbers compare with the /trader-level reversal trigger (−0.074R per trade).

## Variants (two, no more)

1. **All sweeps, one trade at a time.** Within a session, a sweep confirmed while a trade is open (at or before its exit bar) is skipped.
2. **Daily-level sweeps only, one at a time.** Only zones that contain PDH, PDL, PDC, prior week high or prior week low. The notes list these first among liquidity areas.

## Periods

- **Test (out of sample):** the first session with 15 prior sessions (Mar 2024) – 31 Aug 2025.
- **PDF period (in sample):** 1 Sep 2025 – 26 Oct 2026 (the last cached session).

## Pass criteria

A variant passes only if mean R_net > 0 with t ≥ 2 on daily totals in the test period, **and** mean R_net > 0 in the PDF period. Daily totals because trades on the same day are not independent. A fail is final for these thresholds.

## Reported, not judged

- BSL vs SSL sweeps.
- Zone tier (weak / medium / strong) and each member type (PDH, PDL, PDC, PWH, PWL, DH, DL, SWH, SWL, round).
- Time of day of the entry: before 10:30, 10:30–12:30, after 12:30.
- Targets of 1R, 1.5R and 3R instead of 2R.
- The first sweep of the day only.
- Every sweep traded independently (overlapping trades; t clustered by day).
- How often the stop was widened to the floor, and how often no setup was offered (too wide, too late).
- The 42 PDF examples as the rule trades them.

## Not available

Real option premiums. Earlier option-mode runs came out 0.05–0.15R per trade worse than the same rules on spot. A spot pass is therefore necessary, not sufficient.

## What a pass leads to

30 forward paper trades with the rules frozen, through /trader-risk and /trader-broker, before treating any of it as real.
