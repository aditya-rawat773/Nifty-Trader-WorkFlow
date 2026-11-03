# Experimental structure zones

Implemented on `dev/levels` in `skills/trader-liquidity/levelzones.py` and used by the source versions of `liquidity.py` and `sweepday.py`. It uses Dhan NIFTY 5-minute candles. Nothing is installed into the live trial.

The old engine grouped prior-day/week levels, swings and standalone round hundreds with a broad ATR tolerance. The intermediate static reference model used prior-session wick/body zones and exact equal-price pivots; it missed the intraday opening-low zone in the 7 October PDF example. The new model adds confirmed intraday structure and limits zone width.

## Rules

- Use the previous five sessions and today's completed candles. Daily ATR(14) comes only from prior sessions and stays fixed throughout today.
- Candidate sources: PDH, PDL, PDC; wick and body pivots with two bars on either side; confirmed hourly pivots from prior sessions; today's opening high/low after two confirming bars.
- A pivot needs a departure of at least `max(3 × tolerance, 0.05 × daily ATR)` within its two confirmation bars. Opening levels use the same departure requirement. A body pivot breached during confirmation is excluded.
- `tolerance = max(1, min(5, 0.01 × daily ATR))` points. Group same-side candidates no more than two tolerances from the first member. Zone edges are the lowest/highest member price minus/plus one tolerance, so width is at most four tolerances (4–20 points before rounding).
- Two distinct turns separated by at least three 5-minute bars form an equal-high/low shelf. An hourly extreme and its underlying 5-minute extreme count as one touch.
- Round hundreds are confluence labels only when inside an existing zone. They do not create zones by themselves.
- A candidate is consumed by its first subsequent outer-edge breach. PDC is consumed on the first breach in either direction. A new confirmed pivot may establish a fresh candidate later.
- Sweep detection requires an outer-edge breach, followed by a close through the opposite edge within the existing six-bar window. Overlapping changes to a pending shelf do not create another pending sweep.
- Prior-day extremes, hourly pivots and opening levels have weight 2; other candidates have weight 1. Each additional independent turn adds 1, capped at 2 extra. Strength is a structural label, not a win-probability estimate.

These numeric rules are an explicit mechanical interpretation of the references, not rules quoted verbatim from the video or PDF. Exact discretionary zone boundaries are not reproduced on every example.

## Integration and drawings

Structure mode defaults to `sweep_entry_model: "retest"`. After reclaim, the next three completed 5-minute candles can trigger an entry. The triggering candle must intersect the zone, close beyond its reclaimed edge, move in the trade direction, and show a fresh pin-bar or engulfing rejection. Touching or breaking the original sweep extreme, or closing through the zone's opposite edge, cancels the candidate. The third candle is the final opportunity. Entry uses the retest candle's close and timestamp, with the existing stop rules applied to the original sweep extreme. The entry window and stop cap still apply. A retest entry is actionable only on its confirming bar. Set `sweep_entry_model: "reclaim"` to use the original immediate-entry behavior. These entry rules require validation through replay.

The source CLI and `sweepday.py` default to `sweep_level_model: "structure"`. Set the scratch config to `"legacy"` or `"reference"` to compare the original or static algorithms. An explicit model takes precedence over the older `sweep_reference_zones` flag. Existing direct `read()` callers without a model retain legacy behavior. The historical `liquidity.py scan` command remains the frozen legacy scan.

TradingView receives only zone rectangles and labels in structure/reference mode. Structure zones begin when all their members are confirmed, never before; they end at that session's close. The chart keeps up to 12 nearest active or already-swept zones. A swept zone is retained for visual review, but is unavailable for new detection. Adding a member can change a zone's boundaries and confirmation start; past sweep events retain the original zone.

Only this tool's recorded drawing IDs are replaced, so retest drawings from the previous day are removed while manual drawings remain. Installed live code, alert schedules and indicators are untouched.

## Verification

The experimental `sweep_retest_confirmation: "break"` setting waits for a completed close beyond the rejection candle's high for CE or low for PE. The next two candles are eligible. It cancels if the sweep extreme is reached or a candle closes through the zone's far edge. The entry timestamp, price, stop distance and entry-window checks use the continuation candle. `"rejection"` retains entry at the retest rejection close. A lower `sweep_max_stop` rejects entries requiring wider stops rather than moving their stops inside the invalidation level. See `ENTRY-QUALITY-PLAN.md` for the fixed comparison criteria.

`python3 -m unittest discover -s tests` covers prefix invariance of levels/events, opening-low confirmation, bounded widths, round confluence, consumed PDC, body shelves already breached during confirmation, hourly/5-minute duplicate touches, pending overlap, model selection, and day-bounded drawings.

`NIFTY_TRADER_HOME=<scratch> python3 research/levelzones_recall.py` compares all three models against the PDF example timings using the cached Dhan data. It does not calculate trade outcomes. The examples were used during development; timing recall is neither exact zone accuracy nor independent evidence of an edge.
