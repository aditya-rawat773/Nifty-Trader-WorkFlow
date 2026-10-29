# Liquidity-sweep rule vs the PDF's examples (research/sweep_recall.py)

Run 2026-10-30, before SWEEP-PLAN.md was frozen (rerun the same day after a timing fix: hits now compare the confirming bar's start time with the PDF's entry candle, as TradingView labels candles; the rule did not change). The rule's result column is in-sample: these days taught the thresholds.

| date | PDF entry | side | chart | page | detector | plan | rule's result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-10-19 | 09:20 | BSL | 5m | 4 | HIT 09:20 (PDH, prior week high, swing high Fri 10:35, 2 bars) | entry 23106.55 stop 23190.61 | target +2.00R |
| 2026-10-16 | 09:40 | SSL | 5m | 4 | HIT 09:35 (swing low Thu 15:10, 1 bars) | entry 22938.00 stop 22898.77 | target +2.00R |
| 2026-10-05 | 09:55 | BSL | 5m | 5 | HIT 09:55 (equal highs x2, PDH, swing high 09:30, 3 bars) | entry 22566.90 stop 22634.01 | target +2.00R |
| 2026-09-30 | 13:40 | BSL | 5m | 5 | miss: accepted 13:00 day high 10:20 |  |  |
| 2026-09-23 | 09:20 | BSL | 5m | 6 | HIT 09:20 (equal highs x2, round 23,400, swing high Tue 14:20, 2 bars) | entry 23390.25 stop 23424.27 | stop -1.00R |
| 2026-09-22 | 14:09 | SSL | 3m | 6 | HIT 14:10 (equal lows x2, PDL, day low 13:00, 5 bars) | entry 23382.60 stop 23276.08 | time -0.31R |
| 2026-10-07 | 09:40 | SSL | 5m | 7 | HIT 09:40 (swing low 09:15, round 22,600, 2 bars) | entry 22617.10 stop 22573.82 | target +2.00R |
| 2026-09-16 | 09:48 | SSL | 3m | 7 | HIT 09:45 (PDL, PDC, swing low Tue 15:25, 1 bars) | entry 23152.20 stop 23106.21 | target +2.00R |
| 2026-09-11 | 13:48 | SSL | 3m | 8 | miss: no pool event within 45 min |  |  |
| 2026-09-01 | 12:51 | BSL | 3m | 8 | miss: no pool event within 45 min |  |  |
| 2026-09-01 | 10:15 | SSL | 5m | 9 | early: pierce 09:40 equal lows x2,swing low 09:15; sweep 09:40 equal lows x2,swing low 09:15; pierce 09:45 swing low Mon 14:30 |  |  |
| 2026-08-20 | 10:15 | BSL | 3m | 9 | HIT 10:15 (equal highs x2, day high 09:15, swing high Tue 15:00, 1 bars) | entry 24219.60 stop 24239.60 | stop -1.00R |
| 2026-08-14 | 09:30 | SSL | 5m | 10 | HIT 09:30 (PDL, swing low Thu 10:30, round 24,300, 2 bars) | entry 24325.75 stop 24294.97 | target +2.00R |
| 2026-08-10 | 12:18 | BSL | 3m | 10 | miss: no pool event within 45 min |  |  |
| 2026-07-20 | 12:50 | SSL | 5m | 11 | HIT 12:50 (day low 09:15, 2 bars) | entry 24164.85 stop 24124.20 | target +2.00R |
| 2026-07-17 | 12:50 | BSL | 5m | 11 | HIT 12:50 (day high 10:30, round 24,300, 2 bars) | entry 24273.90 stop 24308.83 | stop -1.00R |
| 2026-07-16 | 11:10 | BSL | 5m | 12 | HIT 11:10 (day high 09:15, 4 bars) | entry 24157.90 stop 24198.23 | target +2.00R |
| 2026-07-06 | 10:10 | BSL | 5m | 12 | HIT 10:00 (swing high 09:45, round 24,400, 1 bars) | entry 24382.75 stop 24406.85 | stop -1.00R |
| 2026-07-02 | 11:40 | SSL | 5m | 13 | miss: no pool event within 45 min |  |  |
| 2026-06-30 | 15:15 | SSL | 5m | 13 | HIT 15:10 (day low 09:50, 3 bars) | entry 23864.80 stop 23816.90 | no setup: confirmed after 14:30 |
| 2026-06-18 | 10:36 | BSL | 3m | 14 | miss: no pool event within 45 min |  |  |
| 2026-06-12 | 13:25 | SSL | 5m | 14 | early: pierce 12:40 day low 10:20; sweep 12:50 day low 10:20 |  |  |
| 2026-06-08 | 13:15 | BSL | 5m | 15 | miss: no pool event within 45 min |  |  |
| 2026-05-21 | 11:25 | SSL | 5m | 15 | HIT 11:20 (PDH, round 23,700, 3 bars) | entry 23713.60 stop 23624.61 | stop -1.00R |
| 2026-05-19 | 11:00 | BSL | 5m | 16 | HIT 10:45 (day high 09:30, swing high Fri 13:20, 1 bars) | entry 23757.05 stop 23790.23 | target +2.00R |
| 2026-05-15 | 11:36 | SSL | 3m | 16 | miss: no pool event within 45 min |  |  |
| 2026-05-13 | 13:15 | BSL | 3m | 17 | HIT 13:15 (equal highs x2, swing high Tue 13:50, swing high Tue 13:30, 5 bars) | entry 23505.10 stop 23597.72 | time +0.86R |
| 2026-05-11 | 14:10 | BSL | 5m | 17 | HIT 13:55 (round 24,000, swing high 13:35, 2 bars) | entry 23966.45 stop 24011.00 | target +2.00R |
| 2026-05-07 | 12:50 | BSL | 5m | 18 | HIT 12:50 (day high 09:15, 4 bars) | entry 24409.15 stop 24496.24 | time +1.22R |
| 2026-05-05 | 12:10 | SSL | 5m | 18 | HIT 12:05 (equal lows x2, day low 11:00, swing low Thu 13:05, 5 bars) | entry 23919.60 stop 23866.63 | target +2.00R |
| 2026-03-20 | 11:30 | BSL | 5m | 19 | HIT 11:25 (day high 09:35, 2 bars) | entry 23317.30 stop 23368.45 | target +2.00R |
| 2026-02-25 | 10:40 | BSL | 5m | 19 | early: pierce 09:55 day high 09:25,round 25,600; pierce 10:15 PDH; sweep 10:15 PDH |  |  |
| 2026-02-18 | 10:15 | SSL | 5m | 20 | HIT 10:15 (equal lows x2, swing low 10:00, swing low Tue 10:45, 1 bars) | entry 25671.35 stop 25627.89 | target +2.00R |
| 2026-02-17 | 10:40 | BSL | 5m | 20 | HIT 10:40 (PDH, PDC, swing high Mon 15:10, 6 bars) | entry 25661.30 stop 25748.44 | stop -1.00R |
| 2026-02-01 | 11:10 | BSL | 5m | 21 | HIT 11:15 (day high 10:35, round 25,400, 3 bars) | entry 25383.75 stop 25455.01 | target +2.00R |
| 2026-01-27 | 09:35 | SSL | 5m | 21 | HIT 09:35 (PDL, swing low Fri 15:15, 5 bars) | entry 25091.50 stop 24919.47 | no setup: stop 172 pts away, over 0.60 ATR |
| 2026-01-06 | 10:15 | BSL | 5m | 22 | HIT 10:15 (day high 09:15, PDC, 5 bars) | entry 26231.50 stop 26281.98 | target +2.00R |
| 2025-09-24 | 09:55 | SSL | 5m | 22 | miss: pierce 09:15 round 25,100; pierce 09:20 equal lows x2,PDL; accepted 09:40 round 25,100 |  |  |
| 2025-12-11 | 09:45 | SSL | 5m | 23 | HIT 09:45 (swing low 09:15, 3 bars) | entry 25737.80 stop 25683.12 | target +2.00R |
| 2025-12-10 | 10:39 | BSL | 3m | 23 | HIT 10:25 (PDH, swing high Tue 12:25, 3 bars) | entry 25918.90 stop 25957.71 | target +2.00R |
| 2025-11-21 | 10:55 | SSL | 5m | 24 | early: pierce 10:20 PDL,swing low Thu 09:40; sweep 10:20 PDL,swing low Thu 09:40 |  |  |
| 2025-11-19 | 09:20 | SSL | 5m | 24 | HIT 09:20 (PDL, 2 bars) | entry 25900.65 stop 25846.53 | target +2.00R |

29 of 42 found at the PDF's entry time, 4 more 20-45 min before it
