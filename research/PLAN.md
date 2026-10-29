# Pre-registered test: does the playbook improve the NIFTY ORB rule?

Written 2026-10-23, before running any of the tests below. The variants, rules and pass criteria are fixed here and will not be tuned after seeing results.

Sources:
- *Nifty Options Trading Playbook* (4 Sep 2026)
- *Chart Pattern Handbook* (24 Sep 2026)

The baseline is the time-machine result of 23 Oct 2026: 58 trades, 34% hit rate, +0.05R, t = 0.3.

## Variants (six, no more)

| # | name | entry | exits |
| --- | --- | --- | --- |
| 1 | ORB baseline | first 5-min close beyond the 15-min opening range, 09:30-14:30 | spot stop at the OR midpoint, target 2R, flat 15:15 (option mode: the current skill rule, 30% premium stop) |
| 2 | ORB + playbook exits | same entry, no entries after 13:00 (12:00 on expiry day) | spot stop at the OR midpoint, widened to at least 40 pts; target 1.5R; stop to breakeven once 50% of the target distance is touched; flat 14:00 |
| 3 | ORB + handbook confirmation | variant 2, and both of: the OR width / ATR(14) is below its trailing 60-session median ("narrow"), and the break agrees with the gap (CE only if open > previous close, PE only if open < previous close) | as variant 2 |
| 4 | Setup A (PDH/PDL breakout) | playbook section 5, mechanics below | playbook: structure stop, min 40 pts, 1.5R, breakeven at 50%, flat 14:00 |
| 5 | Setup B (trap) | playbook section 6 | as 4 |
| 6 | A/B decision tree + daily discipline | either A or B, whichever candle 2-4 decides; trade 1 loses = day over, trade 1 wins = one more, max 2 | as 4 |

Variants 4 and 5 use the same daily discipline as variant 6, restricted to their own setup.

## Mechanics (no lookahead, conservative fills)

**Levels**
- PDH and PDL are the prior session's candle bodies: max and min of its open and close, built from its 5-min bars.
- Wicks are run once, as a sensitivity check only.
- No-trade day if PDH − PDL < 40 pts.

**Candle 1** is a crossing close beyond a level: the previous close (or the day's open, for the first bar) was inside, and this close is beyond. A wick through does not count. A gap open beyond a level gives no setup until price closes back inside and crosses again.

**Candle quality (60/20)**
- The body is at least 60% of the bar's range.
- The wrong-side wick is at most 20% of the range: the top wick for a long, the bottom wick for a short.
- The candle colour matches the direction.

**Setup A**
- Entry at candle 2's (or candle 3's) close, if it closes further beyond than every close since candle 1, has the same colour, and passes 60/20.
- Large-candle exception: if candle 1's range is at least 2× the average 5-min range of the prior 20 sessions, enter at candle 1's close with the stop at candle 1's midpoint.
- Stop: candle 1's low (long) or high (short), minus or plus 10% of candle 1's range. The stop distance is widened to at least 40 pts.

**Setup B**
- The first close back inside the range comes on candle 2, 3 or 4 after candle 1, and passes 60/20 in the new direction.
- Entry at that close, opposite to the attempted break.
- Stop: beyond the extreme of the failed break, plus 10% of that candle's range, with a minimum of 40 pts.
- If the first close back inside fails 60/20, the attempt ends with no trade.

**Per-level limits**
- At most 2 attempts (candle 1s) per level per day.
- An attempt with no resolution by candle 3 (A) or candle 4 (B) is skipped.

**Targets and time**
- Target is 1.5 × the stop distance.
- No entries after 13:00, or 12:00 on expiry day. Flat at 14:00.

**Exits in spot mode**
- Stop and target trigger when a 5-min bar's high or low touches them.
- A bar touching both counts as the stop.
- The breakeven stop applies from the bar after the 50% touch.
- A time exit uses the close of the bar ending at flat-by.
- R = spot points ÷ stop distance.

**Exits in option mode** (real Dhan premiums, ATM strike, the next weekly on expiry day)
- Entry is at the signal bar's option close + 0.3%.
- The target is a resting limit at the entry premium + 0.5 × the target in spot points.
- A spot-stop touch fills at that option bar's low − 0.3%.
- A time exit uses the option bar's close − 0.3%.
- Charges are as in the skill. ₹ figures are per 65-qty lot.

**Daily discipline**: on multi-trade days, the next signal is looked for only after the previous trade has exited.

**Expiry days** are Thursdays before 1 Sep 2025 and Tuesdays from then on, moved back to the previous day that has bars.

**Calendar**: the days that have bars, not the holiday list.

## Periods

| period | dates | role |
| --- | --- | --- |
| P1 | 1 Jul 2024 – 28 Feb 2026 | out of sample (before the trader records the playbook was built on) |
| P2 | 1 Mar – 4 Sep 2026 | in sample for the playbook: reported, not used to judge |
| P3 | 5 Sep – 22 Oct 2026 | out of sample (after the playbook) |

The headline is P1 + P3. Option-mode checks run on whatever real-premium window can be fetched, reported with its dates.

## Pass criteria

- **Break-even hit rate at 1.5R is 42.6%** (playbook). A setup is better than break-even only if the lower end of its 95% Wilson interval on hit rate is above 42.6%, or its mean R has t ≥ 2. Otherwise it is "not distinguishable from break-even".
- **A setup is ruled out** if the upper end of its 95% interval is below 42.6%, or t ≤ −2.
- **Playbook predictions to check**: A lands at 42-48%, B at 50-60%, and B beats A.
- **Day of week** is reported as a breakdown, never used as a filter.
