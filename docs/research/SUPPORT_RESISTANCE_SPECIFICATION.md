# Support and resistance specification

Prior-day extremes use the last complete archived session. Prior-week and prior-month extremes use the immediately preceding complete calendar bucket and appear at the new bucket's opening. A missing session interrupts the zone book, ATR and daily continuity. Weekly and monthly extrema require complete data for the preceding bucket and declared coverage through its start.

The 5-, 15- and 60-minute pivots use two closed bars on each side, with strict comparisons to the left and non-strict comparisons to the right. This resolves consecutive equal extremes to the earlier qualifying pivot. Higher frames anchor at the session open, discard incomplete buckets and reset on a gap. The second right-hand close supplies the availability timestamp.

Zones begin at a configurable fixed half-width, or the larger of that width and a configured fraction of the preceding 14-session mean true range. Clustering is incremental within the same timeframe and polarity. Merge the nearest qualifying zone by distance and ID, enforce a bounded combined width and keep all source IDs. The 5-minute zones expire after five calendar days. Other zones expire after 40. Optional round levels are based on the previous close.

An independent rejection needs a closed candle that intersects the zone and closes beyond its near edge, a preceding move away from the zone, and at least three bars since the previous reaction. Strength combines touch count, ATR-normalized rejection size, distinct overlapping timeframes, age, recency, role flips and reaction separation. Weights are configurable. The strategy calculates strength before observing a candidate sweep.

A far-edge close marks a breakdown or breakout. A later return through the opposite edge marks a failed break. A later intersection that closes on the new side marks the retest and role reversal. Each event and zone revision has a timestamp. Replay selects the latest version no later than the selected time.
