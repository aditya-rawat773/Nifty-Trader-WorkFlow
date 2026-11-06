# Liquidity pattern implementation, version 1

Implemented 7 November 2026 on `dev/liquidity-pattern-strategy`, based on the
[liquidity theory](BREAKOUT_PULLBACK_REVERSAL_THEORY.md). These are experimental
spot observations. No historical market-performance results were generated.
Defaults are engineering choices made before results, not optimized thresholds
or a complete pre-registration for a profitability study.

On 7 November the user requested a full retrospective retest of the already
inspected 6 November session. Its [fixed assumptions](../../research/LIQUIDITY-SESSION-RETEST-PLAN.md)
were committed before the new-model outcome calculations. The [session report](../../research/liquidity-session-2026-11-06.md)
includes independent observations and a separately defined illustrative combined
stream. It is descriptive spot evidence and does not validate or promote a model.

## Enable the experimental layer

From the source checkout, the existing Quant day accepts:

```bash
python3 skills/trader-liquidity/sweepday.py run --liquidity-patterns
```

This is a live observation command: it can draw on the Claude layout and send
real notifications when requested. Development verification uses synthetic tests
instead. Installation and live scheduling still require separate authorization
and deployment through the approved `live/` checkout.

A read-only completed-session review can include the new families:

```bash
python3 skills/trader-liquidity/sweepday.py research-review --day YYYY-MM-DD --liquidity-patterns
```

The plain `run` and review commands retain the LS-only behavior. The scheduled
plist does not add the flag automatically. `IntradayScreen(...,
include_patterns=True)` and `build_replay(..., pattern_rules=PatternRules())`
provide the corresponding Python interfaces. Defaults leave the registered
confirmation-quality runner and LS-001 through LS-005 signal stream unchanged.
The new families are not execution variants in the option-P&L experiment runner.

## Fixed version-1 definitions

| Parameter | Default |
| --- | ---: |
| Pool penetration | At least 1 spot point |
| Strict break / failure-close buffer | 2 points |
| Retest band half-width | 5 points |
| Acceptance | 2 consecutive closes strictly beyond the break buffer |
| First break deadline | 6 subsequent candles after first pool penetration |
| Acceptance deadline | 6 subsequent candles after the first break close |
| Pullback selection deadline | 6 subsequent candles after acceptance |
| Reversal failure deadline | 6 subsequent candles after first break close |
| Reversal retest deadline | 6 subsequent candles after failure close |
| Confirmation after selected retest | 3 subsequent candles |
| Structure-stop buffer | 1 point outside the selected anchor |
| Confirmation window | 09:30–15:00 IST, inclusive, bounded by session hours |

Deadlines count completed five-minute bars and permit a qualifying event exactly
on the deadline. No watch survives the confirmation cutoff or session end. A
confirmation before 09:30 is recorded as outside the window and cannot retry the
same family later. Different families can still form later in that episode.
All rules are serialized in the `patterns` result with `LIQUIDITY_PATTERNS_V1`.

Only existing eligible PDH/PDL and confirmed five-minute swing pools participate
under the default replay configuration. Pool availability must precede the event
bar's opening strictly. The experimental layer observes the pre-bar pool map
before the existing sweep engine consumes pools. It never adds pools to, changes
or rearms that registry. An episode stores the original pool and penetration
identity, and may later record different family observations from that episode.

## Families and stop anchors

For BSL, the original break direction is upward; for SSL, every inequality and
extreme mirrors downward. These rules generate observations, not orders.

- **LP-BREAKOUT:** observe the first strict break close, then require two
  consecutive closes beyond the buffered level. A close that does not meet the
  break condition resets the streak. The structure stop is beyond the opposite
  extreme of the *first break candle* by one point. Its displayed trigger is the
  buffered pool level, not the first break candle's high/low.
- **LP-PULLBACK:** after acceptance, select the first later candle that intersects
  the frozen band and closes strictly beyond the break buffer in the original
  direction. Before selection, an adverse wick beyond the band's far edge
  invalidates this continuation family. A later close past the selected candle's
  favorable extreme confirms. Its stop is beyond the selected retest's adverse
  extreme by one point. Never replace that retest with a later tighter anchor.
- **LP-SWEPT-PULLBACK:** require the same first qualifying retest to penetrate and
  reclaim a distinct, fresh opposite-side pool inside the frozen band. That pool
  must be eligible before the retest opens, with at least one-point penetration.
  No qualifying fresh pool on that selected retest rejects this family for the
  episode. Multiple pools use prior-day priority, then stable ID. Confirmation
  and stop use the same selected candle as the plain-pullback family.
- **LP-REVERSAL:** a later close beyond the opposite buffered side of the original
  level records failure within its fixed window, whether or not acceptance was
  reached. Select the first still-later retest intersecting the band and closing
  beyond the buffer in the reversal direction. A further close beyond that
  retest's favorable extreme confirms. Its stop is beyond that retest's adverse
  extreme by one point. A close reaccepting the original break direction cancels
  the reversal attempt. The failure candle cannot itself be the reversal retest.

A failure close cancels unconfirmed continuation families before any continuation
confirmation is considered. Retest-extreme invalidation takes precedence when a
later bar also closes past the trigger. Touching the adverse extreme exactly
keeps the watch; going strictly beyond invalidates it. Every family emits at most
one confirmation per episode. Previously confirmed observations remain in history
if another family later fails or reverses. There is no automatic re-entry.

Families and pools can produce correlated or opposite observations. Their counts
are not independent votes, probabilities or a combined position policy. No
portfolio orders, paper settlement, pyramids or position reversal are performed.

## Frozen context and outputs

At confirmation, retain original pool identity/publication, penetration time,
family and episode IDs, side, confirming close, trigger and structure-stop
reference. The reference risk is measured from that close and is not an assumed
entry fill. A separately registered next-open study must handle entry gaps.

The nearest still-eligible same-direction pool ahead is selected from the map
known before the confirmation candle, excluding pools penetrated by that candle.
Its price, publication and distance are stored, or `null` when unavailable.
Opposing-zone distance uses the pre-bar zone snapshot, or `null` when no known
opposing zone exists. Neither distance is an enabled clearance filter or target.
No future pool is substituted, no option contract is selected, and no target or
P&L is calculated here.

Screens store the new counts, confirmations, pending retest watches and closure
reasons under a separate `patterns` key. Existing LS counts retain their meaning.
The Quant recap includes an experimental-family count line. The Claude chart
shows experimental retest watches and the two most recent pattern confirmations
with their stop references. Only recorded drawing IDs are replaced.

Fresh experimental retest watches and confirmations use separate, explicitly
experimental Telegram titles. They share the existing per-bar restart checkpoint,
chart attachment fallback and stale-message suppression. Closed watches disappear
from the chart and retain their reasons in research state; they do not send
additional terminal Telegram messages. Breakout acceptance and a not-yet-retested
failure are tracked internally, without announcing an executable trigger early.

## Verification and research limits

Synthetic tests cover both directions, distinct-bar chronology, deadline equality,
invalidations, pool publication ties, fresh-pool requirements, gap rejection,
cutoff closure, incremental/batch and restart parity, chart/alert rendering and
LS-stream parity with the layer on and off. They test software behavior, not edge.

A future P&L study requires its own committed pre-registration and untouched
sample. Existing inspected history and the accumulating 40-session
confirmation-quality sample cannot be used to choose these defaults or compare
new filters. No model is promoted by this implementation.
