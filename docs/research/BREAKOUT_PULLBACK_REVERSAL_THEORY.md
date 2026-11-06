# Quant theory: breakout, pullback continuation and failed-breakout reversal

Recorded 6 November 2026 on `dev/quant-only`. Documentation only. These are
proposed research hypotheses, not implemented signals or validated strategies.
The parameter names below describe decisions a future study must register; their
values have not been selected. Numerical examples are invented illustrations.
This document is not a completed pre-registration and authorizes no backtest.

## The question at a known level

When NIFTY reaches a previously known level, it can reject it, break it and hold,
or break it and subsequently fail. A pullback is an intermediate observation:
the same return toward a broken level can become continuation or failure.
Its future outcome is unknown when the return first appears.

| Research family | Observable sequence | Bullish interpretation | Bearish interpretation |
| --- | --- | --- | --- |
| Accepted breakout | Break close, then registered evidence of holding outside | Above resistance | Below support |
| Breakout–pullback–continuation | Break close, later retest, later continuation close | Resistance may have become support | Support may have become resistance |
| Failed-breakout reversal | Break close, later loss of the level, opposite confirmation | Failed breakdown | Failed upside breakout |
| Existing liquidity sweep | Penetration and reclaim within the same candle, later opposite confirmation | Sweep of a low | Sweep of a high |

CE and PE describe the direction being researched. A spot pattern does not select
an executable option contract or create an order.

## Why these are plausible questions

One possible mechanism is that orders around visible levels help price reject
the level or accelerate after crossing it. Evidence from a foreign-exchange bank
linked order clustering with these two behaviors. That is motivation to formulate
a hypothesis, not evidence that a NIFTY breakout or retest will be profitable.
[Osler, Currency Orders and Exchange-Rate Dynamics](https://www.newyorkfed.org/research/staff_reports/sr125.html).

Treat descriptions such as acceptance, defense and trapped breakout traders as
interpretations. Five-minute index OHLC cannot identify participants, resting
stops, actual absorption or transaction order within a candle. No spot-index
volume, futures positioning or option-chain confirmation is assumed here.

The quantitative contribution is to replace a visual story with reproducible
definitions and compare future outcomes with an appropriate baseline. Research
on automated pattern recognition illustrates this distinction between defining a
pattern and evaluating its information content. It does not validate these NIFTY
rules. [Lo, Mamaysky and Wang](https://www.nber.org/papers/w7613).

## Shared definitions and timing

Use Dhan NIFTY five-minute spot candles and a verified NSE session calendar.
For an upward case, let `L` be resistance fixed before the event. A single study
must freeze which sources it accepts: for example PDH/PDL and confirmed five-minute
swings. Prior-week/month and higher-timeframe levels are separate candidate
extensions, not extra sources to add after inspecting results.

| Symbol | Meaning to register before evaluation |
| --- | --- |
| `b` | Strict breakout/reclaim buffer in spot points |
| `w` | Half-width of the retest band `[L-w, L+w]` |
| `a` | Number and definition of completed candles required for acceptance |
| `n` | Maximum completed candles allowed for a retest |
| `m` | Maximum completed candles allowed for continuation or reversal confirmation |
| `f` | Boundary and price condition that invalidates an unconfirmed attempt |
| `s` | Outward buffer for the chosen structure-stop reference |

Use one fixed point or volatility-normalized definition for each parameter.
If normalization is used, its volatility input must be known before the event.
The code's existing five-point zones are not an empirically optimal retest width.

A level must be known strictly before the event candle opens, following the
existing pool timing convention. A 2+2 swing cannot be used before both right-hand
candles have closed. Freeze the level and zone version used by each attempt.
Do not move its boundary to accommodate later price behavior.

Every observation is timestamped at the candle close. For a possible later spot
study, use the next candle open as the entry reference, never an assumed fill at
the already-observed trigger. A gap through the stop or a missing next candle is
an explicit rejection or unresolved case, not a favorable substitute fill.

## 1. Accepted breakout

The hypothesis is that persistence outside a known level supplies information
beyond a single wick through it. For an upward event:

1. A completed candle closes strictly above `L+b`.
2. The registered acceptance rule is satisfied using subsequent completed bars.
   One possible definition is `a` consecutive closes above `L+b`, including the
   first break close. The study must choose its definition in advance.
3. The first bar completing acceptance supplies the signal timestamp. A later
   close back below the registered boundary is a subsequent failure observation.

A downward event mirrors the inequalities around support. It is researched as
a PE direction. Price may run without a retest; that is a valid accepted-breakout
observation and a missed opportunity for a pullback-only model.

An implementation must register its structure stop, such as the breakout candle's
opposite extreme plus `s`. A large breakout candle can create a large risk
distance. A later retest does not retroactively improve the initial entry or stop.

Illustration only: with resistance at 25,000, `b=2` and `a=2`, closes of 25,008
and then 25,014 complete acceptance on the second close. They do not establish
that the next candle will rise.

## 2. Breakout–pullback–continuation

The hypothesis is that a later test of the broken area supplies additional
evidence of continuation. For an upward event:

1. Observe the registered upward break or accepted break. Freeze that choice.
2. On a later candle within `n` bars, price intersects the band `[L-w, L+w]`.
3. The retest meets the registered hold rule, such as closing above `L+b`, and
   does not cross the separately registered candidate-invalidation boundary `f`.
4. A still later candle closes strictly above the chosen retest candle's high
   within `m` bars. This is continuation confirmation, with CE direction.

The break, retest and continuation are distinct closed-bar events. A single
candle that touches the level and closes above a trigger cannot establish their
intrabar order. If several retest candles qualify, select the first eligible one
or another deterministic rule registered before results. Do not choose whichever
later gives the tightest stop. Define whether another test cancels the attempt.

A proposed structure-stop reference is below the selected retest low by `s`.
That might produce a different entry and risk distance than a direct breakout,
but it is not inherently superior: the model can miss moves, enter later or
confirm just before failure. Compare both coverage and outcomes.

Illustration only: resistance is 25,000. Price closes above it at 25,016. A later
retest has low 25,001, high 25,012 and close 25,009. A subsequent close at 25,015
crosses the retest high. With `s=1`, the illustrative stop reference is 25,000;
an actual study would calculate risk from its next-open entry reference.

For a downward break, retest former support from below, require the registered
hold below it, then a close below the retest low. The structure stop is above the
selected retest high.

## 3. Failed-breakout reversal

The hypothesis is that losing a level after a completed break supplies different
information from merely testing it. For an upward break that may reverse:

1. A completed candle first closes above `L+b`.
2. A later candle closes below `L-b` within a registered failure window.
3. Await a separately defined bearish confirmation. A candidate definition is
   an attempted retest from below followed by a close below that retest's low.
4. Expire or invalidate the reversal watch if the level is reclaimed in the
   original direction, or its registered confirmation deadline is missed.

This proposes PE direction after a failed upside breakout. A failed downward
break followed by opposite confirmation proposes CE direction.

The first loss of the level is a watch, not an automatic reversal order. Select
one confirmation definition and one stop anchor before evaluation. Possible
anchors such as the failed attempt's high and the later retest high describe
different rules; they cannot be switched trade by trade after seeing the path.

Illustration only: 25,000 resistance breaks with a 25,016 close. A later close
at 24,994 loses it. A subsequent retest reaches 25,001 but closes at 24,996;
its low is 24,992. A still later close at 24,990 supplies the proposed bearish
confirmation. An initial short immediately at 24,994 is a different model.

This differs from the existing LS sweep. A sweep above resistance reclaims the
level in the same candle; the failed-breakout family requires a prior completed
close outside and a later loss of the level. Do not silently pool their results.

## State transitions and competing explanations

```mermaid
flowchart TD
    K[Previously known level] --> T[Level tested]
    T --> S[Same candle penetrates and reclaims]
    S --> W[Existing sweep watch]
    T --> B[Completed break close]
    B --> A[Acceptance rule completes]
    A --> D[Accepted-breakout observation]
    A --> P[Later pullback reaches frozen band]
    P --> H[Hold rule passes]
    H --> C[Later continuation close]
    B --> F[Later close loses broken level]
    P --> F
    F --> R[Reversal watch]
    R --> Q[Later opposite confirmation]
```

The chart shows possible paths, not exhaustive implementation logic. Each watch
also needs expiry, cancellation and data-quality exits. Acceptance can occur and
later fail. An earlier accepted-breakout observation remains in the record even
if a later reversal is observed; it must not be relabeled as an event that never
qualified. A continuation entry can itself later stop out.

An event can satisfy more than one research family over time. Give each family
an independent hypothetical record, retain their common level/attempt ID, and
register a separate conflict policy before any combined portfolio experiment.
Do not treat correlated family labels as independent votes or probabilities.

## Measurements worth recording

These are candidate explanatory variables, not enabled filters or validated
confidence scores. Register a small selection before testing; computing all
combinations and selecting the best would repeat the earlier rules-grid problem.

| Measurement available at decision time | Question it could test |
| --- | --- |
| Distance of break close beyond the frozen level | Does distance add information beyond merely crossing? |
| Consecutive closes outside; time since break | Does persistence distinguish acceptance from a quick failure? |
| Pullback depth relative to the preceding impulse | Do shallow and deep returns have different subsequent distributions? |
| Retest candle range and continuation delay | Does a particular observable retest structure add information? |
| Prior confirmed structure and session range used | Does the same event behave differently in different known contexts? |
| Independently sourced zone strength and reaction count | Does prior interaction improve forecasts beyond the baseline? |
| Distance to an opposing zone divided by initial spot risk | Is there sufficient modeled clearance toward the target? |

Calculate impulse endpoints from information available at that timestamp. Do
not use a future session high, a future swing or the eventual winning leg to
measure pullback depth. Price excursion after confirmation is an outcome, not
an entry feature. Wick length and close location are descriptions, not proof
of absorption or future follow-through.

## What a future quantitative study must establish

Before running any P&L backtest, write and commit a separate `research/*PLAN.md`.
It must freeze level sources, thresholds, clocks, stop anchors, entry references,
target and time-exit logic, ambiguity precedence, duplicates and overlap policy,
missing-data handling, cost assumptions, hypotheses and the evaluation sample.
The user must request the backtest separately. Historical examples can illustrate
the logic but cannot establish an independent edge after inspection.

Continuation and reversal are different predictions. A fair study might compare
direct accepted-breakout entries with a retest-waiting alternative on a common
predefined opportunity set. It should evaluate reversal entries against a
separately registered reversal baseline. Preserve episodes where waiting produces
no entry, and report performance per eligible session as well as per trade.
Define whether an episode is indexed at the first break or at acceptance before
selecting its outcomes; excluding early failures would change the question.

Report counts, zero-entry sessions, stop/target/time exits, mean spot R, uncertainty,
drawdown and fixed cost stress. Use session-block comparisons where appropriate
and account for multiple tested hypotheses. No fixed hit-rate target proves
profitability when timed exits and costs exist. A tighter stop can change the
target distance, stop frequency and cost in R at the same time.

For five-minute OHLC ambiguity, register conservative precedence when a candle
touches both stop and target. Distinguish a later directional move from a move
that reached its target before invalidation. Register a fresh attempt and entry
rule before treating a recovery after a stop as a new opportunity. Do not widen
the old stop retrospectively.

Spot results remain a price proxy. An option study requires point-in-time
contract identity and executable quote evidence, or a clearly provisional candle
model. The fixed 0.50 sensitivity in the existing option simulator is a model
assumption, not a constant delta or proof of executable option returns.

## Relationship to existing work

The existing LS-001 through LS-005 engine remains the same-candle sweep model.
Its zone role-flip events can inform a later implementation, but they do not
already constitute the full breakout–pullback–continuation model described here.
The old level-trigger research is relevant prior evidence and did not establish
a profitable rule; these new descriptions do not erase that result.

All inspected history, including the 6 November examples and the 2018–February
2024 archive, remains development evidence for new hypotheses. The 40-session
confirmation-quality study beginning 5 November is already reserved for its
registered comparison. Do not use its accumulating data to select, tune or
informally score these new models. A separate study needs untouched evidence
after the new definitions and plan are frozen.

No LS thresholds, alert conditions, chart annotations, installed skills, paper
rules or confirmation-quality advancement criteria change with this document.

Related material: [sweep specification](LIQUIDITY_SWEEP_SPECIFICATION.md),
[support/resistance specification](SUPPORT_RESISTANCE_SPECIFICATION.md),
[backtest methodology](BACKTEST_METHODOLOGY.md), and
[registered confirmation-quality study](../../research/QUANT-CONFIRMATION-QUALITY-PLAN.md).
