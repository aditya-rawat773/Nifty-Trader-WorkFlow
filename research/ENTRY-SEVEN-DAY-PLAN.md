# Seven-session entry and stop review

Registered before this comparison on 3 November 2026. Use the seven completed NIFTY sessions ending 3 November, Dhan 5-minute OHLC, and structure levels. These sessions include previously inspected examples and are development data.

Compare immediate reclaim entries, the current three-candle retest entry, and one proposed retest stop change. The proposal replaces the daily-ATR sweep buffer with 0.25 times completed 5-minute ATR(14), bounded to 2–8 points. Keep the sweep extreme as invalidation, the existing minimum risk of max(15 points, 0.07 daily ATR), and the 40-point maximum stop. No parameter grid.

Evaluate each completed prefix through liquidity.read. Take at most three entries per session, one position at a time, in 09:30–15:00. Disable pyramiding for this entry/initial-stop comparison. Keep the existing +1R breakeven, 1.5 ATR trailing exit and 15:15 flatten. Evaluate stop before moving it on each bar. Report gross spot R, spot points, stop distances, full-stop exits and each trade. Costs, option fills and rupee daily-loss limits are outside this spot-only diagnostic.

Choose a default change only if the evidence supports it without simply selecting the highest seven-day return. Otherwise retain the original default and expose the alternative for further validation. Confirm prefix invariance, stop constraints and actual entry timestamps with offline tests. Any improvement observed here requires fresh-session validation.
