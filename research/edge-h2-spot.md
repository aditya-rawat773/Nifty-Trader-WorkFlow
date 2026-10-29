# H2 intraday momentum, spot (EDGE-PLAN.md)

Run 2026-10-27. NIFTY 5-min bars 2024-03-01 to 2026-10-22. Entry 15:00 (14:55 bar close), exit 15:30 (15:25 bar close), side = sign of the previous close -> 09:45 return. Skipped: none.

## H2

| slice | trades | mean pts | sd | t | 15:00 move with r1 % (95% CI) | mean abs move |
| --- | --- | --- | --- | --- | --- | --- |
| half A | 325 | -1.49 | 40.9 | -0.66 | 50 (44-55) | 29.0 |
| half B | 324 | -1.41 | 45.4 | -0.56 | 48 (42-53) | 32.8 |
| both | 649 | -1.45 | 43.2 | -0.86 | 49 (45-53) | 30.9 |

Breakdowns (reported, not used to judge):

| slice | trades | mean pts | sd | t | 15:00 move with r1 % (95% CI) | mean abs move |
| --- | --- | --- | --- | --- | --- | --- |
| to 19 Nov 2024 | 174 | -3.46 | 40.4 | -1.13 | 49 (42-56) | 29.3 |
| 20 Nov 2024 - 31 Aug 2025 | 193 | +1.69 | 39.8 | +0.59 | 50 (43-57) | 27.7 |
| from 1 Sep 2025 (Tue expiry) | 282 | -2.36 | 47.0 | -0.84 | 48 (42-53) | 34.1 |
| expiry days | 138 | -3.26 | 49.5 | -0.77 | 43 (35-52) | 35.6 |
| other days | 511 | -0.96 | 41.4 | -0.53 | 50 (46-54) | 29.6 |

**H2 fails the spot bar** (needs mean > 0 with t >= 2 in half A and in half B).

## H2b (|r1| above the prior 60-session median)

| slice | trades | mean pts | sd | t | 15:00 move with r1 % (95% CI) | mean abs move |
| --- | --- | --- | --- | --- | --- | --- |
| half A | 134 | -3.39 | 38.7 | -1.01 | 49 (41-58) | 29.0 |
| half B | 163 | +2.87 | 46.9 | +0.78 | 52 (45-60) | 34.0 |
| both | 297 | +0.05 | 43.4 | +0.02 | 51 (45-56) | 31.8 |

Breakdowns (reported, not used to judge):

| slice | trades | mean pts | sd | t | 15:00 move with r1 % (95% CI) | mean abs move |
| --- | --- | --- | --- | --- | --- | --- |
| to 19 Nov 2024 | 58 | -5.37 | 38.3 | -1.07 | 45 (33-58) | 30.0 |
| 20 Nov 2024 - 31 Aug 2025 | 91 | -0.67 | 39.8 | -0.16 | 53 (43-63) | 29.1 |
| from 1 Sep 2025 (Tue expiry) | 148 | +2.61 | 47.3 | +0.67 | 52 (44-60) | 34.1 |
| expiry days | 61 | -1.38 | 44.0 | -0.24 | 44 (33-57) | 32.7 |
| other days | 236 | +0.42 | 43.4 | +0.15 | 53 (46-59) | 31.5 |

**H2b fails the spot bar** (needs mean > 0 with t >= 2 in half A and in half B).

