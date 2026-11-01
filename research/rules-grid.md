# Rules grid, 2 Nov 2026 (research/rules_grid.py)

Every combination of trend filter (incl. EMA 9/21 5m / 15m, close vs EMA 21, and the session average as a no-volume
stand-in for VWAP), against-trend exception, pool strength, stop cap, exit and add rule: 13,860 configs on the live
sweep setups, May 2024 - 30 Oct 2026, NIFTY spot (not option premiums). Adds /trader-risk would block are dropped.
The pick rule and the walk-forward check are in the script's docstring, fixed before the first run.

```
611 sessions, 3242 sweeps with a setup before any rule
parity: 324 setups in the live read, 321 trades here vs 321 there, identical: True; no adds +13.8R, level cross, max 2 +56.9R (no blocking)
13860 configs
2.5-yr R across all configs: median -5.0, best +122.7, worst -400.2, 38% above 0
```
LIVE config (adds blocked as /trader-risk would)
| trend | strength | cap | exit | adds | May 24-Aug 25 R | trades | Sep 25-Oct 26 R | trades | 2.5 yrs R | worst DD R | avg lots | adds blocked |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | level cross, max 2 | +19.2 | 160 | +38.9 | 161 | +58.1 | -33.5 | 1.54 | 10 |

ONE CHANGE AT A TIME from the live config
| trend | strength | cap | exit | adds | May 24-Aug 25 R | trades | Sep 25-Oct 26 R | trades | 2.5 yrs R | worst DD R | avg lots | adds blocked |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| off | weak too, with trend | cap 40 | trail 1.5 ATR | level cross, max 2 | +36.9 | 261 | +63.8 | 264 | +100.7 | -34.8 | 1.53 | 14 |
| EMA 9/21 5m, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | level cross, max 2 | +12.1 | 143 | +35.3 | 149 | +47.4 | -38.9 | 1.54 | 10 |
| EMA 9/21 15m, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | level cross, max 2 | +21.1 | 160 | +38.6 | 174 | +59.6 | -37.8 | 1.54 | 12 |
| close vs EMA 21 5m, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | level cross, max 2 | +3.1 | 140 | +38.7 | 146 | +41.8 | -38.4 | 1.54 | 10 |
| with session avg, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | level cross, max 2 | +10.5 | 131 | +46.4 | 145 | +56.9 | -33.1 | 1.55 | 9 |
| toward session avg, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | level cross, max 2 | +30.7 | 260 | +53.5 | 263 | +84.3 | -40.9 | 1.52 | 14 |
| 15m structure, strict | weak too, with trend | cap 40 | trail 1.5 ATR | level cross, max 2 | +30.2 | 69 | +14.1 | 48 | +44.3 | -14.7 | 1.57 | 2 |
| 15m structure, against: strong ok | every pool | cap 40 | trail 1.5 ATR | level cross, max 2 | -4.1 | 185 | -11.0 | 142 | -15.1 | -55.6 | 1.48 | 6 |
| 15m structure, against: strong ok | medium/strong | cap 40 | trail 1.5 ATR | level cross, max 2 | +6.0 | 129 | +40.3 | 143 | +46.3 | -36.5 | 1.54 | 9 |
| 15m structure, against: strong ok | weak too, with trend | cap 30 | trail 1.5 ATR | level cross, max 2 | -7.5 | 82 | +12.7 | 101 | +5.2 | -40.6 | 1.45 | 0 |
| 15m structure, against: strong ok | weak too, with trend | cap 50 | trail 1.5 ATR | level cross, max 2 | +2.6 | 204 | +45.8 | 199 | +48.4 | -42.1 | 1.54 | 28 |
| 15m structure, against: strong ok | weak too, with trend | cap none | trail 1.5 ATR | level cross, max 2 | +0.9 | 259 | -2.2 | 226 | -1.3 | -39.9 | 1.48 | 125 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.0 ATR | level cross, max 2 | +1.5 | 161 | -4.7 | 161 | -3.2 | -53.6 | 1.50 | 9 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 2.0 ATR | level cross, max 2 | +14.6 | 158 | +37.8 | 159 | +52.3 | -34.5 | 1.55 | 12 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail candle 5 pts | level cross, max 2 | -13.2 | 165 | -8.5 | 161 | -21.7 | -55.0 | 1.48 | 9 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | fixed 2R | level cross, max 2 | -16.5 | 162 | -20.7 | 158 | -37.2 | -48.4 | 1.38 | 48 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | no adds | +5.3 | 160 | +8.5 | 161 | +13.8 | -21.5 | 1.00 | 0 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | reach +0.5R | +10.5 | 160 | +11.5 | 161 | +22.0 | -46.9 | 1.66 | 0 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | reach +0.5R, +1R | +21.2 | 160 | +26.5 | 161 | +47.6 | -59.6 | 2.12 | 0 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | reach +1R | +16.0 | 160 | +23.5 | 161 | +39.5 | -32.4 | 1.46 | 0 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | reach +1R, +2R | +27.1 | 160 | +39.7 | 161 | +66.8 | -42.3 | 1.64 | 1 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | reach +1.5R | +10.9 | 160 | +21.8 | 161 | +32.7 | -31.9 | 1.29 | 0 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | reach +1.5R, +3R | +8.1 | 160 | +39.2 | 161 | +47.3 | -38.3 | 1.40 | 1 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | reach +2R | +16.4 | 160 | +25.8 | 161 | +42.3 | -29.4 | 1.19 | 0 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | reach +2R, +4R | +18.0 | 160 | +31.1 | 161 | +49.2 | -32.9 | 1.26 | 0 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | level cross, max 1 | +9.9 | 160 | +18.1 | 161 | +28.0 | -32.0 | 1.39 | 0 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | level cross after +1R, max 1 | +12.2 | 160 | +24.1 | 161 | +36.3 | -25.5 | 1.23 | 0 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | level cross after +1R, max 2 | +15.4 | 160 | +39.5 | 161 | +54.9 | -28.2 | 1.33 | 1 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | 5m BOS, max 1 | +14.2 | 160 | +14.7 | 161 | +28.9 | -33.6 | 1.31 | 0 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | 5m BOS, max 2 | +16.1 | 160 | +20.0 | 161 | +36.1 | -40.1 | 1.40 | 5 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | 5m BOS after +1R, max 1 | +4.9 | 160 | +17.4 | 161 | +22.3 | -31.1 | 1.21 | 0 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | 5m BOS after +1R, max 2 | +2.8 | 160 | +22.1 | 161 | +24.9 | -34.8 | 1.26 | 0 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | level cross or BOS, max 1 | +7.3 | 160 | +15.8 | 161 | +23.1 | -35.3 | 1.46 | 0 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | level cross or BOS, max 2 | +15.1 | 160 | +29.6 | 161 | +44.7 | -42.4 | 1.66 | 16 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | level cross or BOS after +1R, max 1 | +6.5 | 160 | +24.7 | 161 | +31.2 | -32.4 | 1.29 | 0 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | level cross or BOS after +1R, max 2 | +8.1 | 160 | +37.3 | 161 | +45.4 | -39.8 | 1.43 | 1 |

TOP 15 by 2.5-yr R (both halves > 0, >= 150 trades; 1242 of 13860 configs qualify)
| trend | strength | cap | exit | adds | May 24-Aug 25 R | trades | Sep 25-Oct 26 R | trades | 2.5 yrs R | worst DD R | avg lots | adds blocked |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EMA 9/21 15m, against: strong ok | every pool | cap 40 | trail candle 5 pts | reach +0.5R, +1R | +33.3 | 197 | +89.4 | 179 | +122.7 | -28.1 | 2.16 | 3 |
| EMA 9/21 15m, strict | weak too, with trend | cap none | trail 2.0 ATR | level cross or BOS, max 2 | +51.3 | 132 | +67.2 | 115 | +118.5 | -21.4 | 1.66 | 82 |
| EMA 9/21 15m, against: strong ok | every pool | cap 50 | trail candle 5 pts | reach +0.5R, +1R | +36.1 | 218 | +82.0 | 204 | +118.1 | -27.4 | 2.13 | 9 |
| EMA 9/21 15m, strict | weak too, with trend | cap none | trail 2.0 ATR | reach +1R, +2R | +59.9 | 132 | +55.6 | 115 | +115.5 | -20.6 | 1.64 | 5 |
| EMA 9/21 15m, against: strong ok | every pool | cap 40 | trail candle 5 pts | reach +1R, +2R | +44.4 | 197 | +70.2 | 179 | +114.5 | -15.8 | 1.70 | 5 |
| EMA 9/21 15m, strict | weak too, with trend | cap 50 | trail 2.0 ATR | level cross or BOS, max 2 | +55.5 | 95 | +57.3 | 90 | +112.7 | -20.4 | 1.75 | 23 |
| EMA 9/21 15m, strict | weak too, with trend | cap none | trail 2.0 ATR | level cross or BOS after +1R, max 2 | +50.1 | 132 | +62.4 | 115 | +112.4 | -21.8 | 1.53 | 8 |
| EMA 9/21 15m, strict | weak too, with trend | cap none | trail 2.0 ATR | reach +0.5R, +1R | +57.1 | 132 | +54.0 | 115 | +111.1 | -28.0 | 1.96 | 36 |
| EMA 9/21 15m, strict | weak too, with trend | cap none | trail 2.0 ATR | level cross after +1R, max 2 | +48.6 | 132 | +60.9 | 115 | +109.5 | -20.5 | 1.43 | 6 |
| EMA 9/21 15m, against: strong ok | every pool | cap 50 | trail candle 5 pts | reach +1R, +2R | +44.8 | 218 | +63.5 | 204 | +108.3 | -18.4 | 1.68 | 3 |
| EMA 9/21 15m, strict | weak too, with trend | cap 50 | trail 2.0 ATR | reach +0.5R, +1R | +58.0 | 95 | +49.1 | 90 | +107.1 | -30.4 | 2.12 | 7 |
| EMA 9/21 15m, strict | weak too, with trend | cap none | trail 2.0 ATR | level cross, max 2 | +42.9 | 132 | +64.2 | 115 | +107.0 | -26.1 | 1.58 | 68 |
| EMA 9/21 15m, strict | weak too, with trend | cap 50 | trail 2.0 ATR | reach +1R, +2R | +59.0 | 95 | +47.6 | 90 | +106.5 | -21.2 | 1.69 | 3 |
| EMA 9/21 15m, against: strong ok | every pool | cap 40 | trail 2.0 ATR | reach +1R, +2R | +34.4 | 195 | +69.4 | 179 | +103.7 | -63.3 | 1.73 | 8 |
| EMA 9/21 15m, against: strong ok | every pool | cap none | trail candle 5 pts | reach +0.5R, +1R | +34.8 | 250 | +68.2 | 223 | +103.1 | -26.6 | 1.99 | 61 |

```
PICK: EMA 9/21 15m, against: strong ok | every pool | cap 40 | trail candle 5 pts | reach +0.5R, +1R
  +122.7R over 2.5 yrs vs the live +58.1R

WALK-FORWARD: picked on May 24-Aug 25 alone: 15m structure, against: strong ok | every pool | cap none | trail 2.0 ATR | reach +1R, +2R
  May 24-Aug 25 +76.9R, then Sep 25-Oct 26 +13.8R (rank 2721 of 13860 there) vs the live config's +38.9R
  the pick's own Sep 25-Oct 26: +89.4R (rank 2)
```

## After the run (looked at after the pick, not used for it)

The pick's neighbours, one setting moved at a time: it falls apart, so it is a lucky combination, not a robust rule.

| trend | strength | cap | exit | adds | May 24-Aug 25 R | trades | Sep 25-Oct 26 R | trades | 2.5 yrs R | worst DD R | avg lots | adds blocked |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EMA 9/21 15m, against: strong ok | every pool | cap 40 | trail candle 5 pts | reach +0.5R, +1R | +33.3 | 197 | +89.4 | 179 | +122.7 | -28.1 | 2.16 | 3 |
| 15m structure, against: strong ok | every pool | cap 40 | trail candle 5 pts | reach +0.5R, +1R | -28.4 | 191 | +4.4 | 142 | -24.0 | -69.3 | 2.13 | 2 |
| off | every pool | cap 40 | trail candle 5 pts | reach +0.5R, +1R | -173.7 | 594 | -78.7 | 555 | -252.4 | -302.1 | 2.14 | 5 |
| EMA 9/21 5m, against: strong ok | every pool | cap 40 | trail candle 5 pts | reach +0.5R, +1R | -7.6 | 100 | +7.2 | 60 | -0.4 | -39.2 | 2.19 | 2 |
| EMA 9/21 15m, against: strong ok | medium/strong | cap 40 | trail candle 5 pts | reach +0.5R, +1R | -16.1 | 131 | -26.2 | 143 | -42.3 | -80.6 | 2.14 | 2 |
| EMA 9/21 15m, against: strong ok | weak too, with trend | cap 40 | trail candle 5 pts | reach +0.5R, +1R | -36.3 | 162 | -17.5 | 174 | -53.7 | -92.6 | 2.12 | 2 |
| EMA 9/21 15m, against: strong ok | every pool | cap 30 | trail candle 5 pts | reach +0.5R, +1R | -2.1 | 139 | +18.1 | 127 | +16.0 | -34.1 | 2.15 | 2 |
| EMA 9/21 15m, against: strong ok | every pool | cap 50 | trail candle 5 pts | reach +0.5R, +1R | +36.1 | 218 | +82.0 | 204 | +118.1 | -27.4 | 2.13 | 9 |
| EMA 9/21 15m, against: strong ok | every pool | cap 40 | trail 1.5 ATR | reach +0.5R, +1R | -0.8 | 195 | +92.3 | 179 | +91.5 | -73.3 | 2.16 | 0 |
| EMA 9/21 15m, against: strong ok | every pool | cap 40 | trail 2.0 ATR | reach +0.5R, +1R | +14.4 | 195 | +73.1 | 179 | +87.4 | -88.7 | 2.16 | 2 |
| EMA 9/21 15m, against: strong ok | every pool | cap 40 | trail candle 5 pts | reach +1R, +2R | +44.4 | 197 | +70.2 | 179 | +114.5 | -15.8 | 1.70 | 5 |
| EMA 9/21 15m, against: strong ok | every pool | cap 40 | trail candle 5 pts | level cross, max 2 | +23.9 | 197 | +64.3 | 179 | +88.3 | -16.4 | 1.51 | 8 |
| EMA 9/21 15m, against: strong ok | every pool | cap 40 | trail candle 5 pts | no adds | +20.9 | 197 | +28.5 | 179 | +49.4 | -12.4 | 1.00 | 0 |

Combining the one-at-a-time changes that beat the live config in both halves:

| trend | strength | cap | exit | adds | May 24-Aug 25 R | trades | Sep 25-Oct 26 R | trades | 2.5 yrs R | worst DD R | avg lots | adds blocked |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | level cross, max 2 | +19.2 | 160 | +38.9 | 161 | +58.1 | -33.5 | 1.54 | 10 |
| off | weak too, with trend | cap 40 | trail 1.5 ATR | reach +1R, +2R | +35.5 | 261 | +46.5 | 264 | +82.1 | -38.4 | 1.66 | 2 |
| toward session avg, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | reach +1R, +2R | +32.0 | 260 | +41.6 | 263 | +73.6 | -42.8 | 1.66 | 2 |
| 15m structure, against: strong ok | weak too, with trend | cap 40 | trail 1.5 ATR | reach +1R, +2R | +27.1 | 160 | +39.7 | 161 | +66.8 | -42.3 | 1.64 | 1 |
| off | weak too, with trend | cap 40 | trail 1.5 ATR | level cross, max 2 | +36.9 | 261 | +63.8 | 264 | +100.7 | -34.8 | 1.53 | 14 |
