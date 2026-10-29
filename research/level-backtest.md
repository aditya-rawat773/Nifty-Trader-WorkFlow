# /trader-level triggers, spot backtest (LEVEL-PLAN.md)

Run 2026-10-27. 648 sessions, 20572 level tests (09:30-14:55); 16378 triggered within 12 bars (80%), the rest sideways. R after ₹84 per lot round trip at 0.5 delta. t on daily totals unless marked.

## 1 triggers, one at a time

| slice | trades | days | win | target / stop | avg R after costs | t | total R |
| --- | --- | --- | --- | --- | --- | --- | --- |
| half A | 2163 | 321 | 41% | 14% / 15% | -0.060 | -3.4 | -128.9 |
| half B | 2221 | 327 | 41% | 14% / 13% | -0.057 | -3.4 | -127.4 |
| both | 4384 | 648 | 41% | 14% / 14% | -0.058 | -4.8 | -256.3 |
|   breakout trades | 1832 | 620 | 40% | 15% / 9% | -0.037 | -2.0 | -68.4 |
|   reversal trades | 2552 | 647 | 42% | 14% / 17% | -0.074 | -4.3 | -187.9 |

**1 triggers, one at a time: fails** (needs avg > 0 with t >= 2 on daily totals in half A and in half B).

## 2 + price-only lean filter

| slice | trades | days | win | target / stop | avg R after costs | t | total R |
| --- | --- | --- | --- | --- | --- | --- | --- |
| half A | 1099 | 315 | 43% | 15% / 18% | -0.044 | -1.8 | -48.0 |
| half B | 1069 | 322 | 41% | 13% / 14% | -0.070 | -2.7 | -75.2 |
| both | 2168 | 637 | 42% | 14% / 16% | -0.057 | -3.2 | -123.2 |
|   breakout trades | 650 | 396 | 36% | 15% / 10% | -0.077 | -2.5 | -50.3 |
|   reversal trades | 1518 | 613 | 44% | 14% / 19% | -0.048 | -2.2 | -72.9 |

**2 + price-only lean filter: fails** (needs avg > 0 with t >= 2 on daily totals in half A and in half B).

## Reported, not judged

Every test traded independently (overlapping trades; t clustered by day):

| slice | trades | days | win | target / stop | avg R after costs | t | total R |
| --- | --- | --- | --- | --- | --- | --- | --- |
| half A | 8113 | 321 | 40% | 15% / 17% | -0.083 | -6.3 | -670.3 |
| half B | 8265 | 327 | 42% | 15% / 13% | -0.052 | -4.0 | -426.4 |
|   breakout | 6503 | 646 | 38% | 15% / 9% | -0.061 | -4.4 | -399.0 |
|   reversal | 9875 | 648 | 42% | 15% / 19% | -0.071 | -7.1 | -697.7 |

Variant 1 by level type:

| slice | trades | days | win | target / stop | avg R after costs | t | total R |
| --- | --- | --- | --- | --- | --- | --- | --- |
| PDH | 185 | 128 | 45% | 14% / 9% | +0.008 | +0.1 | +1.5 |
| PDL | 146 | 105 | 43% | 8% / 20% | -0.147 | -2.2 | -21.4 |
| DH | 487 | 294 | 41% | 14% / 10% | -0.067 | -1.8 | -32.6 |
| DL | 514 | 300 | 39% | 13% / 18% | -0.110 | -2.9 | -56.4 |
| ORH | 148 | 112 | 43% | 14% / 10% | -0.027 | -0.4 | -4.1 |
| ORL | 175 | 124 | 38% | 13% / 13% | -0.098 | -1.6 | -17.1 |
| SWH | 860 | 456 | 44% | 18% / 11% | +0.019 | +0.6 | +16.2 |
| SWL | 800 | 448 | 40% | 12% / 13% | -0.078 | -2.8 | -62.7 |
| R100 | 540 | 339 | 40% | 16% / 16% | -0.061 | -1.7 | -32.9 |
| S100 | 529 | 331 | 41% | 14% / 16% | -0.089 | -2.4 | -46.9 |

Price-only lean at the test bar, over triggered tests: breakout 3575, reversal 4355, mixed 8448.
How often the lean agreed with the trigger that fired: 4201 of 16378.

