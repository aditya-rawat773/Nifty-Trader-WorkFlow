# Implementation summary

## Quant-only branch, effective 6 November 2026

`dev/quant-only` enables only the Quant Research runtime and skill. The existing
`sweepday.py run` entry point consumes Dhan spot bars without calling the legacy
liquidity rule engine, trade stages, paper ledger or settlement. Chart sync emits
only Quant annotations and removes only IDs already owned by the drawing tool.
The job saves `quant-research.json` and `quant-research/YYYY-MM-DD.md` in the trader
home. An incomplete session is labeled provisional. `research-review` no longer
reads or displays a paper recap. The legacy paper `replay` CLI is disabled; source
helpers and older reports remain for regression and historical comparison.

The installer registers only `trader-sweep-day`. Analysis, liquidity and risk
modules remain as dependencies without their former `SKILL.md` registrations.
No live installation or schedule change is part of preparing this branch.
The confirmation-quality study and all signal definitions remain unchanged.

## Additional theory, recorded 6 November 2026

[Liquidity-led breakout, pullback and reversal theory](BREAKOUT_PULLBACK_REVERSAL_THEORY.md)
documents three proposed research families around the existing BSL/SSL pool map.
It distinguishes rejection, acceptance, held retests, optional fresh opposite-side
sweeps during pullbacks, and failed-break reversals. It preserves consumed-pool
history and defines timing, hypothetical examples, destination clearance and
requirements for a later pre-registered study. This is documentation only; there
are no additional implemented signals or experimental alerts.

## Experimental liquidity patterns, implemented 7 November 2026

On `dev/liquidity-pattern-strategy`, `--liquidity-patterns` enables four separate
closed-bar observation families: accepted breakout, pullback continuation,
fresh-sweep pullback continuation and failed-breakout reversal. The new engine
observes the existing pool map without changing its consumed-pool lifecycle.
The flag reaches the live Quant screen and the completed-session review. Pending
retest watches and confirmations have experimental chart/Telegram labels; counts
are included in the research recap. Default LS behavior and the registered
confirmation-quality comparison remain unchanged.

See [the implementation specification](LIQUIDITY_PATTERN_IMPLEMENTATION.md) for
exact defaults, timing, stop anchors, expiry and output rules. Verification uses
offline synthetic data. No historical P&L or strategy promotion is included.

## Original combined integration (historical)

The research branch adds point-in-time levels and zones, liquidity-pool lifecycles, five standalone sweep variants, an offline quote and candle simulator, a research portfolio policy, walk-forward statistics, typed specialist review and a content-addressed experiment store. This integration uses the sweep-day job's existing end-of-day summary, TradingView snapshot and Telegram delivery. It adds research context after the paper settlement pass.

Use `python3 -m unittest discover -s tests -v` to run the offline regression suite. The synthetic end-to-end test exercises the CLI, contract selection, one-lot execution, net target, repeatable artifacts and replay timestamp gating. The default 24-month CLI records the historical evidence blockers and exits 2.

During market hours, the sweep-day job warms up historical context once and processes each closed five-minute spot bar. The Claude layout shows an amber watch box from the trigger to the invalidation level, labeled with the required close and deadline. A confirmed setup shows a green CE or red PE trigger line and a dashed purple structure-stop reference. The chart also shows the session counts and eight latest confirmations. A sweep that reclaims a known level starts the planning stage. Telegram sends the required close above the sweep high for CE, or below the sweep low for PE, the sweep invalidation and the deadline. The first qualifying close within the next six candles sends confirmation and the variants it passed when that close falls between 09:30 and 15:00 IST, inclusive. An earlier trigger cross closes its watch without confirmation. Watches expire by 15:00 IST or an earlier session close. Quant watches are numbered in order from Trade 1 each session, with the same number on the chart and every alert for that watch. Invalidated, expired or superseded watches leave the planning overlay and get a short text update. Planning and confirmation alerts can include the Claude chart, with text delivery if the snapshot fails. A persisted timestamp prevents duplicate or catch-up messages on restart. The end-of-day message and summary include the candidate, confirmation and variant counts. Data gaps or revised bars suppress the research update while the paper workflow continues.

The historical P&L and statistical validation phases remain blocked until identified historical option evidence is supplied. The specialist workflow provides deterministic reviews and a typed advisory hook, with no configured LLM backend. The fixed sensitivity, candle fills and estimated charges are model assumptions. Findings and promotion status remain provisional.

## Review a completed sweep day

From the source checkout, run `python3 skills/trader-liquidity/sweepday.py research-review --day 2026-11-03`. Omit the date to review the latest scheduled session that has closed in IST. On the Quant-only branch, the command reports the five research spot filter counts and rejections without reading paper state. It reads the operational Dhan spot cache and the research archive. If the session's bars are missing, add `--fetch-spot` to read that completed session from Dhan into memory. This is useful after market close because the operational history cache refreshes through the previous day. Pass `--sessions` with an updated verified calendar after the bundled calendar ends.
