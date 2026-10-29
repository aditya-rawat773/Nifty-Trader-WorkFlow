---
name: trader-analysis
description: >-
  Full NIFTY 50 market read for a manual options trader, any time during the
  day, from Dhan's live data. Covers:
  - 5m and 15m structure (swings, BOS, CHoCH, trend), EMA 9/21, RSI, ATR
  - futures VWAP with ±1/2 sd bands, futures OI build-up, CPR and pivots
  - PDH/PDL, opening range, day high/low, round numbers and OI walls, grouped by confluence
  - smart-money concepts: fair value gaps, order blocks, equal highs/lows (liquidity), sweeps, premium/discount
  - mechanical chart patterns: inside bar, NR7, compression, double top/bottom, triangles, tight range
  - the option chain: PCR, OI walls, OI change near ATM, IV, straddle
  - historical-analog odds at the nearest resistance and support (breakout holds, breakout fails / trap, rejection, no resolution, pullback first), validated walk-forward
  Draws an optional chart. Describes the market; never trades.
  Use when the user says "analyse nifty", "what's going on in the market", "is this a breakout or a reversal", "will it break the high", "pullback or breakout", "SMC", "order block", "FVG", "VWAP", "market structure", "chart analysis", "read the chart", "where is it heading", or runs /trader-analysis. For liquidity pools and sweeps on their own ("where is the liquidity", "stop hunt", "BSL / SSL"), use /trader-liquidity.
argument-hint: "[--chart] [--json] [--now \"YYYY-MM-DD HH:MM\"]"
---

# trader-analysis (NIFTY market read)

One command, one complete read of NIFTY right now. The script computes every number from Dhan data. Your job is to present it clearly and honestly. NIFTY 50 index only.

`${CLAUDE_SKILL_DIR}` is this skill's folder.

```bash
python3 "${CLAUDE_SKILL_DIR}/analyze.py"                          # the read, from completed bars only
python3 "${CLAUDE_SKILL_DIR}/analyze.py" --chart                  # also an HTML chart (path printed at the end)
python3 "${CLAUDE_SKILL_DIR}/analyze.py" --json                   # every number as JSON (also saved to ~/dayT/trader/analysis.json)
python3 "${CLAUDE_SKILL_DIR}/analyze.py" --now "2026-10-22 11:00" # replay a recent session (no option chain)
```

- **Before 09:15** it gives a pre-open read for today. PDH/PDL and CPR come from yesterday, and the odds are base rates only.
- **Speed:** a run takes 3–6 seconds and about 6 Dhan requests. The first run of a day spends about 2 seconds rebuilding the analog library.
- **Sharing the chart:** send it with SendUserFile (render).

## How to present it

1. **The situation in one or two lines.** Where price is against the nearest levels, the trend on 15m and 5m, and the VWAP side.
2. **The levels that matter**, nearest first, with their confluence labels and distance in points.
3. **Trend and momentum.** Structure, the last BOS/CHoCH, EMAs, RSI, VWAP and its bands, futures OI build-up, CPR, premium/discount.
4. **Smart-money concepts.** Open FVGs, unbroken order blocks, untaken liquidity, recent sweeps. Name each zone and its state.
5. **Patterns** the script found, with their trigger levels.
6. **Options.** PCR, the walls, OI change near ATM, the straddle's priced move.
7. **Odds at the nearest resistance and support**, always with their context:
   - Say "in the N most similar past tests (from D sessions)", give the 95% interval, and put the base rate beside it.
   - Note that "no resolution in 60 min" is usually the single largest outcome.
   - Name "pullback first" as the pullback-then-breakout case.
8. **Scenarios**, as the script states them: the breakout trigger (a 5m close above X), its next levels and what fails it, the same for a breakdown, and the room between.
9. **One line of honesty:**
   - These are historical frequencies with a small walk-forward edge over base rates (Brier skill +2.3%, 95% CI +0.9 to +3.7%).
   - CPR "trending/range day" reads are trader lore, not tested here.
   - The 23 Oct backtests found no tradeable edge in ORB or PDH/PDL setups.
   - Not advice.

**Rules:**
- Use only numbers the script printed. Never invent a probability or a level.
- If the user asks about a specific level, rerun or read `analysis.json` rather than guess.
- Completed bars only. The forming bar is shown separately; don't treat it as closed.

## Definitions (mechanical, so they are repeatable)

**Swing**
- A fractal with n = 2: a high above the 2 bars before it, and not below the 2 bars after.
- It becomes known only 2 bars later.
- 15m bars are resampled from 5m and anchored at 09:15.

**BOS / CHoCH**
- A close beyond the last confirmed, unbroken swing.
- With the trend (or before any trend), it is a BOS. Against the trend it is a CHoCH, and the trend flips.

**Displacement:** a bar whose range is at least 1.2 × ATR(14) and whose body is at least 60% of that range.

**Order block**
- The last opposite-colour candle within 12 bars before a BOS/CHoCH, provided the leg to that break contains a displacement candle.
- The zone is that candle's range.
- *Mitigated* once price trades back into it; *broken* on a close through its far side.

**FVG (fair value gap)**
- Bullish: low[i] > high[i−2]. Bearish: high[i] < low[i−2]. The gap must be at least 0.1 × ATR(14).
- *Touched* once price trades into it; *filled* once price trades through its far edge.

**Liquidity**
- Equal highs/lows: confirmed swings within 0.04% of each other that price has not yet traded through.
- A sweep: a bar trades beyond a swing (or PDH/PDL) and closes back inside, with the prior close inside.

**Premium / discount:** position inside the last 15m swing low → swing high. Above 50% is premium.

**Patterns**
- Inside bar; NR7 (narrowest of 7).
- Compression: ATR(5)/ATR(20) < 0.7.
- Double top/bottom: two confirmed swings within 0.12%, at least 4 bars apart, with a swing between them that sets the neckline. *Confirmed* only on a close through the neckline.
- Triangles: the last 3 swing highs and lows (falling highs and rising lows = symmetrical; one side flat = ascending or descending).
- Tight range: 12 bars within 3 × ATR(14).
- Head and shoulders, wedges and flags are left out on purpose: no reliable mechanical rule.

**VWAP**
- From the near-month NIFTY future's volume, because the index has none. On and after its expiry day, the next month is used.
- Shown in futures terms, and translated to spot by the current basis.
- It is cross-checked against the exchange's average traded price (ATP).

**Futures OI build-up**
- Price up + OI up = long build-up. Price down + OI up = short build-up.
- Price up + OI down = short covering. Price down + OI down = long unwinding.
- Read over the session (versus yesterday's close) and the last 30 minutes.

**Leaning:** a tally of VWAP side, futures OI, 5m/15m EMAs, 5m/15m structure, 15m RSI and the CPR side. It is a count, not a probability. "Mixed" means within one vote.

## The odds (pre-registered in research/ANALOGS.md, validated in research/analogs-validation.json)

**Episode.** A bar tests the nearest level when it comes within 0.10 daily ATR of it without closing through. Level types are:
- day high/low
- PDH/PDL
- opening range
- the last 5m swing
- round 100s

**Outcomes over the next 12 bars (60 min):**

| outcome | definition |
| --- | --- |
| breakout holds | a close beyond the level + 0.05 ATR, then 0.25 ATR beyond it before a close back inside |
| breakout fails (trap) | the break, then a close back inside first |
| rejection | 0.25 ATR the other way before any break |
| no resolution | none of the above within 60 minutes |
| pullback first | a 0.12 ATR dip came before the break |

**Analogs.** The 150 nearest past episodes of the same level type and side, matched on five features:
- trend versus EMA21 (5m)
- 15m EMA21 slope
- time of day
- 30-minute momentum
- range already used today

The library runs from Mar 2024 to yesterday. Confidence intervals use the number of distinct sessions, not episodes, because episodes within a session overlap.

**Validation.**
- Library from Jul 2024 – Feb 2026; scored on 4,905 tests (158 sessions) from Mar – Oct 2026.
- Brier skill +2.3% over plain base rates. The bar to show analog odds was +1%.
- A day-block bootstrap gives a 95% interval of +0.9% to +3.7%, with all 1,000 resamples above zero.
- One level type, the opening-range low (ORL), scored −1.5%.
- So the analogs beat base rates by a real but small margin: say so.

**Approximations in the live query:**
- It is the same as a library episode: the levels come from the bars before the last one, and the features are identical. A parity test checks this.
- The library's re-arm rule is not applied live. A fifth bar sitting at the same level gets odds built from first tests.
- When both sides show "being tested now", price is sitting between two levels within 0.10 ATR. Present it that way.

**Not in the odds:** VWAP, OI, IV, order blocks and FVGs have no long history in this data, so they are context only.

## Files

| file | what |
| --- | --- |
| `~/dayT/trader/analysis.json` | the last read, every number |
| `~/dayT/trader/charts/analysis-*.html` | charts from `--chart` |
| `~/dayT/trader/cache/history-5m.json` | NIFTY 5m history since Mar 2024, topped up daily |
| `~/dayT/trader/cache/analog-library.json` | level-test episodes, rebuilt once a day |
| `~/dayT/trader/cache/instruments.json` | lot size and NIFTY futures IDs from Dhan's scrip master (weekly) |
