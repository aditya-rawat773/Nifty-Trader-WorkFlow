# Three-month retest review

Registered before running the review. Examine completed Dhan NIFTY 5-minute sessions from 3 August through 3 November 2026 inclusive. Use `sweep_level_model=structure`, `sweep_entry_model=retest`, and the existing daily ATR sweep-extreme stop (`sweep_retest_stop=daily`). Do not tune parameters on this interval.

Read each prefix as it would have been available at the time. Take at most three entries per day, one position at a time, with the configured 09:30–15:00 window and 40-point maximum initial stop. Disable pyramiding to isolate entry and initial stop. Use the current +1R breakeven, 1.5 times 5-minute ATR trail, and 15:15 flat rule. Check the stop first on each future bar. Report trade count, gross spot R and points, initial-stop exits, monthly totals, and every entry/SL. Exclude option fills, transaction costs, and rupee daily-loss constraints; this is a spot diagnostic rather than an executable P&L result.

These months contain previously inspected examples and the seven development sessions. Results are in-sample for this model. Do not treat favorable results as validation of an edge or change the default based on this review alone.
