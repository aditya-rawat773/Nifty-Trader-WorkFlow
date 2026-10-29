# Liquidity-sweep rule, spot backtest (SWEEP-PLAN.md)

Run 2026-10-30 on 637 sessions (cached 5m history). 4546 pierces of a pool; 3642 confirmed sweeps, 1187 accepted (the break held). Of the sweeps, 35 had no setup because the stop was over 0.60 ATR and 385 because they confirmed after 14:30. R after ₹84 per lot round trip at 0.5 delta. t on daily totals unless marked.

## 1 all sweeps, one at a time

| slice | trades | days | win | target / stop | avg R after costs | t | total R |
| --- | --- | --- | --- | --- | --- | --- | --- |
| test (out of sample) | 873 | 347 | 36% | 26% / 60% | -0.097 | -2.2 | -84.5 |
| PDF period (in sample) | 719 | 282 | 34% | 24% / 62% | -0.159 | -3.0 | -114.1 |
| both | 1592 | 629 | 35% | 25% / 61% | -0.125 | -3.7 | -198.7 |
|   BSL sweeps (short / PE) | 860 | 449 | 35% | 26% / 60% | -0.101 | -2.1 | -87.1 |
|   SSL sweeps (long / CE) | 732 | 386 | 34% | 24% / 62% | -0.152 | -3.1 | -111.6 |

**1 all sweeps, one at a time: fails** (needs avg > 0 with t >= 2 on daily totals in the test period, and avg > 0 in the PDF period).

## 2 daily-level sweeps only, one at a time

| slice | trades | days | win | target / stop | avg R after costs | t | total R |
| --- | --- | --- | --- | --- | --- | --- | --- |
| test (out of sample) | 299 | 242 | 38% | 21% / 59% | -0.117 | -1.6 | -35.0 |
| PDF period (in sample) | 226 | 184 | 37% | 25% / 59% | -0.092 | -1.0 | -20.7 |
| both | 525 | 426 | 38% | 23% / 59% | -0.106 | -1.9 | -55.7 |
|   BSL sweeps (short / PE) | 258 | 228 | 36% | 25% / 62% | -0.122 | -1.5 | -31.5 |
|   SSL sweeps (long / CE) | 267 | 238 | 39% | 21% / 57% | -0.091 | -1.2 | -24.3 |

**2 daily-level sweeps only, one at a time: fails** (needs avg > 0 with t >= 2 on daily totals in the test period, and avg > 0 in the PDF period).

## Reported, not judged

Variant 1, test period, by zone tier and member type (a zone with several types counts in each):

| slice | trades | days | win | target / stop | avg R after costs | t | total R |
| --- | --- | --- | --- | --- | --- | --- | --- |
| tier weak | 428 | 247 | 34% | 27% / 62% | -0.114 | -1.8 | -48.9 |
| tier medium | 330 | 225 | 35% | 26% / 60% | -0.098 | -1.4 | -32.2 |
| tier strong | 115 | 104 | 44% | 20% / 53% | -0.030 | -0.3 | -3.4 |
| PDH | 87 | 85 | 39% | 24% / 57% | -0.072 | -0.5 | -6.3 |
| PDL | 48 | 47 | 44% | 15% / 52% | -0.068 | -0.4 | -3.3 |
| PDC | 32 | 30 | 34% | 25% / 62% | -0.153 | -0.7 | -4.9 |
| PWH | 22 | 22 | 45% | 23% / 55% | +0.050 | +0.2 | +1.1 |
| PWL | 13 | 13 | 15% | 0% / 77% | -0.594 | -2.2 | -7.7 |
| DH | 89 | 73 | 31% | 22% / 63% | -0.223 | -1.6 | -19.9 |
| DL | 91 | 75 | 41% | 26% / 54% | +0.013 | +0.1 | +1.2 |
| SWH | 287 | 204 | 38% | 29% / 58% | -0.021 | -0.3 | -6.1 |
| SWL | 209 | 138 | 39% | 25% / 57% | -0.037 | -0.4 | -7.6 |
| R100 | 319 | 231 | 31% | 22% / 64% | -0.198 | -2.9 | -63.2 |
| R500 | 86 | 81 | 41% | 23% / 52% | -0.009 | -0.1 | -0.8 |

Variant 1, test period, by entry time:

| slice | trades | days | win | target / stop | avg R after costs | t | total R |
| --- | --- | --- | --- | --- | --- | --- | --- |
| before 10:30 | 445 | 332 | 40% | 28% / 56% | +0.004 | +0.1 | +1.7 |
| 10:30-12:30 | 233 | 175 | 31% | 24% / 67% | -0.223 | -2.5 | -51.9 |
| after 12:30 | 195 | 147 | 32% | 23% / 61% | -0.176 | -2.0 | -34.3 |

Variant 1 with other targets (test period / PDF period):

| slice | trades | days | win | target / stop | avg R after costs | t | total R |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1R, test | 1047 | 347 | 50% | 47% / 48% | -0.073 | -2.5 | -76.9 |
| 1R, PDF period | 846 | 282 | 46% | 44% / 52% | -0.150 | -4.4 | -126.8 |
| 1.5R, test | 938 | 347 | 41% | 35% / 55% | -0.081 | -2.1 | -75.5 |
| 1.5R, PDF period | 768 | 282 | 38% | 33% / 58% | -0.139 | -3.2 | -106.5 |
| 3R, test | 800 | 347 | 30% | 15% / 64% | -0.122 | -2.3 | -97.5 |
| 3R, PDF period | 654 | 282 | 30% | 15% / 65% | -0.151 | -2.4 | -98.5 |

First sweep of the day only, and every sweep on its own (overlapping; t clustered by day):

| slice | trades | days | win | target / stop | avg R after costs | t | total R |
| --- | --- | --- | --- | --- | --- | --- | --- |
| first of day, test (out of sample) | 347 | 347 | 39% | 25% / 57% | -0.042 | -0.6 | -14.4 |
| first of day, PDF period (in sample) | 282 | 282 | 32% | 23% / 65% | -0.188 | -2.4 | -53.0 |
| every sweep, test (out of sample) | 1820 | 347 | 36% | 25% / 60% | -0.103 | -3.2 | -187.8 |
| every sweep, PDF period (in sample) | 1402 | 282 | 35% | 27% / 61% | -0.100 | -2.5 | -139.8 |

Stops widened to the floor (max(20, 0.10 ATR)): 377 of 1592 variant-1 trades (24%). Average stop: 45.4 pts.

