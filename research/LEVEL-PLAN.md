# Pre-registered test: do /trader-level's triggers make money?

**Status: FROZEN 2026-10-27, before any run.** Nothing below changes because of a result.

The skill's trigger rules and thresholds were written on 27 Oct, looking only at that day's bars and at the level-verdict grid. So the history before 27 Oct is out of sample for these rules.

## The tests

The episodes come from the analog library (research/ANALOGS.md, `ta.episodes`):
- every bar from 09:30 to 14:55 that came within 0.10 daily ATR of the nearest PDH/PDL, day high/low, opening-range high/low, last 5m swing or round 100;
- de-duplicated by the library's re-arm rule;
- 1 Mar 2024 – 27 Oct 2026.

## The trade, exactly as the skill states it

The level is L. The side is R (resistance) or S (support), with s = +1 for R and −1 for S. b = 0.05 × daily ATR.

**Watching window:** from the bar after the test bar, for 12 bars. The first close that meets a trigger enters, at that close:
- **Breakout:** a close beyond L + s·b. The trade goes with the break (CE at resistance, PE at support). The stop is L − s·2b.
- **Reversal:** a close beyond L − s·b, but only after some bar since the test has traded into L (high ≥ L for R, low ≤ L for S). The trade goes against the level. The stop is L + s·2b.
- **Sideways:** if neither trigger closes within the 12 bars, there's no trade.

**Exits:** the first one that happens wins:
- the stop is touched;
- the target is touched: entry + 1.5 × the stop distance (the playbook's 1.5R);
- the cancel rule, on a close: for a breakout, a close back on the wrong side of L (the trap); for a reversal, a close beyond the breakout trigger;
- 12 bars after entry, at that bar's close;
- flat by 15:15.

**Fill conventions:**
- A bar that touches both the stop and the target counts as the stop.
- Stop and target fill at the level, or at the bar's open if it gapped past.

**Measured in:** R = spot points ÷ stop distance. Friction is ₹84 per lot round trip, at 0.5 delta: R_net = R − 84 / (0.5 × distance × 65).

## Variants (two, no more)

1. **Triggers, one trade at a time.** Within a day, go through the tests in time order and skip any test while a trade is open. This is what one person can actually trade.
2. **The same, filtered by a price-only lean.** The lean from level.py is computed at the test bar using only its price inputs: approach, 15m and 5m structure trend, RSI divergence, and a fresh opposing order block at or beyond the level. VWAP, futures OI and option OI have no history here, so they're left out. A breakout is taken only if the lean says breakout; a reversal only if the lean says reversal. A mixed lean means no trade.

## Periods

- **Half A:** 1 Mar 2024 – 30 Jun 2025.
- **Half B:** 1 Jul 2025 – 27 Oct 2026.

## Pass criteria

A variant passes only if mean R_net > 0, with t ≥ 2 on daily totals, in half A **and** in half B. Daily totals are used because trades on the same day are not independent.

## Reported, not judged

- The per-test view: every test traded independently, with day-clustered t.
- Breakouts vs reversals.
- Each level type.
- Trigger rates, meaning how often the result was "sideways".

## Not available

Real option premiums. Dhan's history endpoint refused every request on 27 Oct. On real premiums, the earlier option-mode runs came out 0.05–0.15R per trade worse than the same rules on spot. A spot pass is therefore necessary, but not sufficient.

## What a pass leads to

30 forward paper trades with the rules frozen, before treating any of it as real. A fail is final for these thresholds.
