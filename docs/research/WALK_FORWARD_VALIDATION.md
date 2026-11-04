# Walk-forward validation

The configured 24-month study has three chronological nine-month context windows followed by three-month validation windows. Each step advances three months. The final six months run separately. Portfolio cash and limits reset at every evaluation boundary. Signals can use earlier observable market history for warm-up, and completed intraday trades cannot cross a boundary. This version evaluates pre-registered parameters and does not fit them in the context windows.

| Context | Evaluation |
| --- | --- |
| 4 Nov 2024 to 3 Aug 2025 | 4 Aug to 3 Nov 2025 |
| 4 Feb to 3 Nov 2025 | 4 Nov 2025 to 3 Feb 2026 |
| 4 May 2025 to 3 Feb 2026 | 4 Feb to 3 May 2026 |
| Final retrospective slice | 4 May to 3 Nov 2026 |

The repository's prior sweep studies and selection overlap the requested period. The final slice is therefore marked retrospective and independent promotion requires future untouched evidence.

The primary paired comparison resamples five-session circular blocks of net INR per session, including sessions without trades. Four simultaneous baseline comparisons use a Bonferroni adjustment. Trade expectancy in R uses a separate block bootstrap interval. The drawdown simulation preserves within-block trade order and reports the 95th percentile. The adequacy flag requires at least 100 completed trades and 30 active sessions. Sensitivity runs perturb one of zone width, confluence distance or spot-premium sensitivity and preserve every result. Regime labels use only previous bars and prior-session range.
