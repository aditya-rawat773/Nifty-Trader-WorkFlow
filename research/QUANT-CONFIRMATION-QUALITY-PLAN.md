# Quant confirmation quality study

Registered 4 November 2026 against the operational Quant signal code at `20813d0`. October and every session through 4 November 2026 are development or warm-up evidence. They are excluded from the scored sample.

## Hypothesis and comparison

A reclaim that confirms with a close near the favorable end of the confirming candle produces a better spot result per session than taking all Quant confirmations. Compare exactly two arms:

- **Control** takes each eligible operational Quant confirmation.
- **Directional close** takes the same confirmations only if the confirming close is in the favorable outer quarter of its five-minute high–low range. CE requires `(close - low) / (high - low) >= 0.75`. PE requires the same fraction to be `<= 0.25`. A zero-range bar fails the filter. A rejected confirmation is consumed and cannot retry.

Both arms use the existing six-candle watch, 09:30–15:00 IST confirmation window, structure stop, and existing market context. They each allow one hypothetical open position at a time, with exits credited at candle close before evaluating signals known at that close. Order any simultaneous confirmations by their existing Trade number. Each accepted entry carries one unit of spot risk.

## Data and execution proxy

Score the first 40 verified regular 09:15–15:30 IST NSE sessions from 5 November 2026 onward. Determine the dates from the verified exchange calendar, then require all 40 sessions to have complete Dhan NIFTY five-minute candles. Keep an incomplete study unscored. Do not replace missing days, read interim results, extend the sample after seeing results, or change the rule. Earlier bars are available only for the usual signal warm-up.

Use the open of the candle immediately after the confirming close as the spot entry reference. Reject an entry that opens at or beyond its structure stop or at or after the flat time. Set the target to 2R from that opening price. Apply the existing stop-first candle outcome logic from the entry candle onward, including gap handling and the 15:15 time exit. This is a spot price proxy. It has no option fills or rupee P&L.

Run a sensitivity check by subtracting a fixed two basis points of entry price per leg from each result, divided by that trade's spot risk in points. The stress haircut is a spot proxy and has no option-pricing interpretation.

## Decision

Use the paired difference in mean spot R per session, including sessions with zero entries. Report the trade and session counts, target/stop/time-exit counts and the difference with a 95% interval from 5,000 circular moving-block bootstrap resamples of five consecutive sessions, seed 20261104. Apply the same resamples to both arms and both scenarios.

Advance to a separate option-quote validation study only if the control has at least 60 entries, the filtered arm has at least 40, the unstressed paired 95% interval is entirely above zero, and the stressed mean difference is positive. Otherwise leave the hypothesis unvalidated. A spot pass alone does not authorize a live strategy change. Any later option study needs point-in-time contract and quote evidence and its own registered cost and execution rules.

## 40% target-hit requirement

Added 4 November 2026 at the user's request, before any prospective results. Preserve the 2R target, stop, execution assumptions, cohort, and original advancement conditions. The directional-close arm must also reach 2R on at least 40% of accepted entries to advance. Stops and timed exits remain in the denominator. Report both arms' hit rates and their 95% intervals using the same session resamples as above. A lower endpoint at or above 40% supports the minimum. An observed rate above 40% with an interval extending below it is provisional.

The August–October baseline may be diagnosed descriptively by CE versus PE and by confirmation close in 09:30–10:59, 11:00–12:59, or 13:00–15:00 IST. Check sensitivity by using the next candle open for the same baseline confirmations with the same structure stop, 2R target, and 15:15 timed exit. Do not apply the directional-close filter, choose thresholds, or score a new candidate on those already inspected sessions.
