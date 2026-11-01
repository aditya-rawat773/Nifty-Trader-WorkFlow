# Pyramid grid, rerun 2 Nov 2026 (after b64c5e2)

`python3 research/pyramid_grid.py` with the fix that refuses a weak pool against the 15m trend (b64c5e2), the user's
live config, the cached 5m history to 30 Oct 2026. Spot, nothing fitted; the ranking rule is in the script's docstring.

Control: the same script on the pre-fix code (8bf0574) gives 548 setups, 525 trades, "level cross, max 2" +76.0R
over 2.5 yrs (295 adds), no adds +11.0R: the figures documented on 30 Oct (547 setups, 293 adds, +65.1R, +6.8R) plus
the 30 Oct session cached since. So the change below comes from the fix alone.

```
324 setups, 321 trades after the daily limits, 2024-05-13 to 2026-10-30
no adds: later +8.5R, early +5.3R, last 3 mo +5.6R, 2.5 yrs +13.8R (DD -21.5R)

```

| # | rule | later R (pick on) | t | early R (check) | t | last 3 mo R | 2.5 yrs R | extra vs no adds | worst DD R | R / DD | avg lots |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | reach +1R, +2R | +40.9 | 1.2 | +27.1 | 1.0 | +21.2 | +67.9 | +54.1 | -42.3 | 1.6 | 1.65 |
| 2 | reach +1.5R, +3R | +39.7 | 1.5 | +8.1 | 0.2 | +20.5 | +47.8 | +33.9 | -38.3 | 1.2 | 1.40 |
| 3 | level cross after +1R, max 2 | +39.7 | 1.4 | +15.4 | 0.7 | +21.7 | +55.1 | +41.3 | -28.2 | 2.0 | 1.34 |
| 4 | level cross or BOS after +1R, max 2 | +37.6 | 1.2 | +8.1 | 0.2 | +22.9 | +45.6 | +31.8 | -39.8 | 1.1 | 1.43 |
| 5 | level cross, max 2 | +37.1 | 1.0 | +19.8 | 0.7 | +14.4 | +56.9 | +43.0 | -37.8 | 1.5 | 1.57 |
| 6 | reach +2R, +4R | +31.1 | 1.2 | +18.0 | 1.1 | +16.7 | +49.2 | +35.3 | -32.9 | 1.5 | 1.26 |
| 7 | level cross or BOS, max 2 | +28.1 | 0.7 | +18.6 | 0.6 | +11.9 | +46.7 | +32.8 | -46.0 | 1.0 | 1.71 |
| 8 | reach +0.5R, +1R | +26.5 | 0.5 | +21.2 | 0.6 | +14.2 | +47.6 | +33.8 | -59.6 | 0.8 | 2.12 |
| 9 | reach +2R | +25.8 | 1.4 | +16.4 | 1.3 | +14.2 | +42.3 | +28.5 | -29.4 | 1.4 | 1.19 |
| 10 | level cross or BOS after +1R, max 1 | +24.7 | 1.2 | +6.5 | 0.1 | +14.0 | +31.2 | +17.4 | -32.4 | 1.0 | 1.29 |
| 11 | level cross after +1R, max 1 | +24.1 | 1.2 | +12.2 | 0.7 | +13.0 | +36.3 | +22.5 | -25.5 | 1.4 | 1.23 |
| 12 | reach +1R | +23.5 | 0.9 | +16.0 | 0.8 | +12.5 | +39.5 | +25.6 | -32.4 | 1.2 | 1.46 |
| 13 | 5m BOS after +1R, max 2 | +22.1 | 0.9 | +2.8 (adds lose) | -0.3 | +18.2 | +24.9 | +11.1 | -34.8 | 0.7 | 1.26 |
| 14 | reach +1.5R | +21.8 | 1.0 | +10.9 | 0.5 | +12.5 | +32.7 | +18.9 | -31.9 | 1.0 | 1.29 |
| 15 | 5m BOS, max 2 | +18.5 | 0.5 | +15.4 | 0.7 | +15.7 | +33.9 | +20.1 | -41.9 | 0.8 | 1.42 |
| 16 | level cross, max 1 | +18.1 | 0.6 | +9.9 | 0.4 | +6.2 | +28.0 | +14.2 | -32.0 | 0.9 | 1.39 |
| 17 | 5m BOS after +1R, max 1 | +17.4 | 0.8 | +4.9 (adds lose) | -0.1 | +12.3 | +22.3 | +8.5 | -31.1 | 0.7 | 1.21 |
| 18 | level cross or BOS, max 1 | +15.8 | 0.4 | +7.3 | 0.1 | +6.3 | +23.1 | +9.2 | -35.3 | 0.7 | 1.46 |
| 19 | 5m BOS, max 1 | +14.7 | 0.5 | +14.2 | 0.8 | +12.5 | +28.9 | +15.0 | -33.6 | 0.9 | 1.31 |
| 20 | reach +0.5R | +11.5 | 0.2 | +10.5 | 0.3 | +7.3 | +22.0 | +8.2 | -46.9 | 0.5 | 1.66 |

```
WINNER by the fixed rule: reach +1R, +2R
best over 2.5 yrs: reach +1R, +2R
best on min(early extra, later extra): reach +1R, +2R

winner vs the next rules, later period, paired t on daily R difference:
  vs reach +1.5R, +3R: +1.2R, t 0.1
  vs level cross after +1R, max 2: +1.2R, t 0.1
  vs level cross or BOS after +1R, max 2: +3.3R, t 0.3
  vs level cross, max 2: +3.8R, t 0.3
  vs reach +2R, +4R: +9.7R, t 0.7

no adds                          2.5y R +13.8  extra +0.0  t(extra, 2.5y) 0.00  DD -21.5
level cross, max 2               2.5y R +56.9  extra +43.0  t(extra, 2.5y) 1.25  DD -37.8
reach +1R, +2R                   2.5y R +67.9  extra +54.1  t(extra, 2.5y) 1.57  DD -42.3
level cross after +1R, max 2     2.5y R +55.1  extra +41.3  t(extra, 2.5y) 1.58  DD -28.2
5m BOS, max 2                    2.5y R +33.9  extra +20.1  t(extra, 2.5y) 0.81  DD -41.9
level cross max 2: adds over all setups 182, over taken trades 182, before +1R 91 (50%)
parity: live adds 182, setups whose live adds equal the grid's 324 of 324, live R on taken trades +56.9
stop table live row (all setups, no daily limits, no adds): 324 setups, +10.5R, avg stop 29 pts
weeks spanned 129 -> 2.5 setups a week
```
