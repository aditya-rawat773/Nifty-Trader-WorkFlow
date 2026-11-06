# Full-session liquidity retest: 6 November 2026

Recorded 7 November 2026 before calculating the new models' spot outcomes, at the
user's request to retest the full latest session with the new strategy included.
This is a retrospective descriptive audit, not independent validation. The day's
price path, original sweep outcomes and new signal inventory were already viewed.
Do not select parameters, claim an edge or promote a model from this session.

## Frozen scope

Use all 75 regular-session Dhan NIFTY five-minute bars from 6 November, with the
existing archived prior-session warm-up and verified calendar. Regenerate the
current six-candle LS screen and all four `LIQUIDITY_PATTERNS_V1` families using
the rules implemented at `9fdbf14`. Report each family, including zero-signal
families. Retain all candidates, cancellations and rejection counts in the saved
screen. This does not recreate the older installed two-candle runtime.

No new data ingestion, notifications, TradingView actions, paper ledger writes,
option selection or option-premium replay is part of this retest. Run from source
with a scratch `NIFTY_TRADER_HOME` and unavailable credential paths. Hash the data
and relevant source files and record the source commit with the output.

## Execution proxy, fixed before outcomes

- Each eligible confirmation proposes a hypothetical spot entry at the next
  contiguous five-minute candle's open. Reject missing entries, entry at or after
  15:15, or an opening price at/beyond the unchanged structure stop.
- Target is exactly 2R from that opening reference. Risk is the direction-signed
  distance between entry and the original structure stop. Do not widen stops,
  trail, move to breakeven, pyramid or re-enter a stopped attempt.
- Use the shared `sweep.outcome` stop-first OHLC logic from the entry candle on.
  Stop takes precedence when one candle touches both stop and target. Later gaps
  beyond stop/target use that candle's open under that existing price proxy.
- Exit unresolved positions at the 15:15 reference close, using the last candle
  ending at 15:15. Report stop/target times as five-minute intervals, not exact
  tick execution times. These are not executable option fills.
- Baseline results have zero price friction. Separately subtract a fixed two
  basis points of entry price per leg (four basis points round trip), divided by
  original spot risk, as a spot stress haircut. It is not a calibrated option
  fee, spread or slippage model. No rupee P&L is inferred.

## Counting and overlap

The same close may confirm several pools or families. Group execution-equivalent
observations by confirmation timestamp, direction and original stop. Keep all
pool IDs and family labels within each group; a group is one hypothetical entry,
not one trade per pool or one trade per LS variant. LS-001 through LS-005 pass
labels remain filters on one sweep observation.

Report two distinct views:

1. **Independent observation audit:** calculate each unique group's outcome even
   when another group is open. This is an overlapping event inventory, not a
   combined strategy return. Show outcomes by family without adding their sums
   together when the same group belongs to multiple families.
2. **Illustrative combined spot stream:** take one unique group at a time. At a
   confirmation, skip the group if a previous accepted group remains open. An
   exit is considered known at its candle close; a confirmation at that same
   close may proceed. Simultaneous groups prioritize LS sweep, then LP-BREAKOUT,
   LP-PULLBACK, LP-SWEPT-PULLBACK, LP-REVERSAL, then stable signal ID. A skipped
   signal cannot enter late or retry. Each accepted group has one hypothetical
   unit of spot risk. There are no option-risk gates or daily trade caps in this
   illustrative stream. This policy is not added to the active strategy.

## Outputs and interpretation

Save the complete signal screen, unique entry/outcome table, blocked/skipped
reasons, baseline and stressed spot R, counts by family and the illustrative
combined stream. Include sessions with no entries if the utility is later reused,
but do not expand this audit to other sessions without another user request.
Do not score the ongoing prospective directional-close study, examine its
filtered arm, compute advancement criteria or change its registered sample.

No statistical significance or profitability claim is possible from this one
already-inspected day. Report what happened under these assumptions, including
failures and empty families, without changing the rules after seeing outcomes.
