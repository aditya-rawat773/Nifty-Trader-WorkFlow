# Implementation summary

The research branch adds point-in-time levels and zones, liquidity-pool lifecycles, five standalone sweep variants, an offline quote and candle simulator, a research portfolio policy, walk-forward statistics, typed specialist review and a content-addressed experiment store. This integration uses the sweep-day job's existing end-of-day summary, TradingView snapshot and Telegram delivery. It adds research context after the paper settlement pass.

Use `python3 -m unittest discover -s tests -v` to run the offline regression suite. The synthetic end-to-end test exercises the CLI, contract selection, one-lot execution, net target, repeatable artifacts and replay timestamp gating. The default 24-month CLI records the historical evidence blockers and exits 2.

During market hours, the sweep-day job warms up historical context once and processes each closed five-minute spot bar. The Claude layout shows the session counts and eight most recent research confirmations in purple. Telegram sends a separate research observation for a confirmation at the latest close within two minutes of its timestamp. A persisted timestamp prevents repeat or catch-up messages on restart. The end-of-day message and summary include the candidate, confirmation and variant counts. Data gaps or revised bars suppress the research update while the paper workflow continues.

The historical P&L and statistical validation phases remain blocked until identified historical option evidence is supplied. The specialist workflow provides deterministic reviews and a typed advisory hook, with no configured LLM backend. The fixed sensitivity, candle fills and estimated charges are model assumptions. Findings and promotion status remain provisional.

## Review a completed sweep day

From the source checkout, run `python3 skills/trader-liquidity/sweepday.py research-review --day 2026-11-03`. Omit the date to review the latest scheduled session that has closed in IST. The command puts the existing paper recap and the five research spot filter counts in one report. It reads the operational Dhan spot cache and the research archive. If the session's bars are missing, add `--fetch-spot` to read that completed session from Dhan into memory. This is useful after market close because the operational history cache refreshes through the previous day. Pass `--sessions` with an updated verified calendar after the bundled calendar ends.
