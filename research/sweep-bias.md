# Liquidity-sweep rule with the 15m trend filter (SWEEP-BIAS-PLAN.md)

655 sessions of cached 5m history, 2024-03-01 to 2026-10-29. 3222 sweeps with a setup: the 15m trend was up at 1621, down at 1601, not yet set at 0. The filter keeps 961 and hides 2261. R after ₹84 per lot round trip at 0.5 delta; t on daily totals.

## 1 frozen rule, one at a time

| slice | trades | days | win | target / stop | avg R after costs | t | total R |
| --- | --- | --- | --- | --- | --- | --- | --- |
| test (out of sample) | 873 | 347 | 36% | 26% / 60% | -0.097 | -2.2 | -84.5 |
| PDF period (in sample) | 719 | 282 | 34% | 24% / 62% | -0.159 | -3.0 | -114.1 |
| both | 1592 | 629 | 35% | 25% / 61% | -0.125 | -3.7 | -198.7 |
|   BSL sweeps (short / PE) | 860 | 449 | 35% | 26% / 60% | -0.101 | -2.1 | -87.1 |
|   SSL sweeps (long / CE) | 732 | 386 | 34% | 24% / 62% | -0.152 | -3.1 | -111.6 |

**1 frozen rule, one at a time: fails** (needs avg > 0 with t >= 2 on daily totals in the test period, and avg > 0 in the PDF period).

## 2 with the 15m trend, one at a time

| slice | trades | days | win | target / stop | avg R after costs | t | total R |
| --- | --- | --- | --- | --- | --- | --- | --- |
| test (out of sample) | 374 | 273 | 38% | 27% / 59% | -0.055 | -0.8 | -20.6 |
| PDF period (in sample) | 272 | 203 | 34% | 26% / 65% | -0.141 | -1.7 | -38.3 |
| both | 646 | 476 | 36% | 26% / 61% | -0.091 | -1.8 | -58.9 |
|   BSL sweeps (short / PE) | 326 | 259 | 39% | 29% / 60% | -0.039 | -0.5 | -12.9 |
|   SSL sweeps (long / CE) | 320 | 254 | 34% | 24% / 63% | -0.144 | -2.0 | -46.0 |

**2 with the 15m trend, one at a time: fails** (needs avg > 0 with t >= 2 on daily totals in the test period, and avg > 0 in the PDF period).

## 3 only the hidden ones (against the trend), one at a time

| slice | trades | days | win | target / stop | avg R after costs | t | total R |
| --- | --- | --- | --- | --- | --- | --- | --- |
| test (out of sample) | 745 | 329 | 35% | 26% / 59% | -0.103 | -2.0 | -76.7 |
| PDF period (in sample) | 623 | 271 | 33% | 25% / 62% | -0.163 | -3.1 | -101.5 |
| both | 1368 | 600 | 34% | 25% / 61% | -0.130 | -3.6 | -178.1 |
|   BSL sweeps (short / PE) | 697 | 372 | 34% | 26% / 60% | -0.122 | -2.4 | -85.2 |
|   SSL sweeps (long / CE) | 671 | 355 | 34% | 24% / 61% | -0.139 | -2.7 | -92.9 |

## With the trend minus the frozen rule

| period | difference in avg R |
| --- | --- |
| test (out of sample) | +0.042R (t 0.5) |
| PDF period (in sample) | +0.018R (t 0.2) |

Trade-level t on overlapping samples: a rough guide, not a test.

