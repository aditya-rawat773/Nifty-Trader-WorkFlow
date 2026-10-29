---
name: trader-level
description: >-
  NIFTY level desk. A full technical read at ONE level the user names (a price or a
  range, e.g. "nifty is coming to 22800", "22780-22820 is resistance", "near PDH
  22753"). It never picks levels itself. First it says whether the level is real:
  major / minor / not a known level, from confluence (PDH/PDL, prior week, 20-day and
  daily swings, day high/low, opening range, VWAP bands, CPR, 15m swings, equal
  highs/lows, round numbers, OI walls) and how often price turned there in the last 20
  sessions, and checks the user's label ("you said PDH, PDH is 22,753"). Then six desks
  at that level: price action (approach, tests today, 15m/5m structure, daily context),
  smart money (order blocks, FVGs, resting liquidity, sweeps, premium/discount), flow
  (futures VWAP, OI build-up, volume, order book), options (OI and its change at the
  level's strikes, IV, straddle), momentum (RSI divergence, compression, stretch), and the
  validated analog odds (breakout holds / trap / rejection / no resolution). Ends with the
  plan: breakout, reversal and sideways triggers, stops, the levels ahead in R, and the
  CE / PE an entry would buy with its live price. Can watch a level and ring when NIFTY
  gets near it, then update each bar. Describes; never trades. Use when the user says
  "price is coming to", "approaching", "near PDH", "near PDL", "at resistance", "at
  support", "analyse this level", "is this a major level", "breakout or reversal at",
  "watch 22800", "tell me when nifty reaches", or runs /trader-level.
argument-hint: "[watch] LEVEL|LOW-HIGH [--label PDH|PDL|resistance|support|...] [--near 50] [--now 'YYYY-MM-DD HH:MM']"
---

# trader-level (NIFTY, one level at a time)

The user brings the level; this skill does the desk work on it. NIFTY 50 index only.

`${CLAUDE_SKILL_DIR}` is this skill's folder. It reuses `../trader-analysis` (same data and
definitions), so both skills must be installed.

```bash
python3 "${CLAUDE_SKILL_DIR}/level.py" 22800                            # the read now
python3 "${CLAUDE_SKILL_DIR}/level.py" 22780-22820 --label resistance   # a zone
python3 "${CLAUDE_SKILL_DIR}/level.py" 22753 --label PDH                # checks the label
python3 "${CLAUDE_SKILL_DIR}/level.py" 22800 --now "2026-10-27 12:20"   # replay (no option chain)
python3 "${CLAUDE_SKILL_DIR}/level.py" 22800 --json                     # every number (also ~/dayT/trader/level.json)
python3 "${CLAUDE_SKILL_DIR}/level.py" watch 22800 --near 50            # ring when near, then a line per bar
```

- Take the level from the user's words. Strip commas. A range is `LOW-HIGH`. If they name
  only "PDH" or "PDL" without a number, run `/trader-analysis` first (or read
  `~/dayT/trader/analysis.json`) for the value, then run this with `--label`.
- `watch` runs until 15:30 or `--until`: run it in the background, tell the user it is
  running, and relay its rings. It re-arms after price moves 2x `--near` away.
- A run takes about 5-10 seconds (the analysis data plus the chain).

## How to present it

1. **The level verdict first.** Major / minor / not a known level, the families that line
   up, how often price turned there. If not a known level, say so and give the nearest
   real levels. If the user's label is wrong, say that plainly.
   - Then the **nearest MAJOR level above and below**, with its distance. If the user's
     level is minor and a major one sits close by, say so: "the stronger level is 22,705,
     15 pts below yours".
2. **Where price is.** Distance in points and daily ATR, and the role (resistance from
   below, support from above).
3. **The six desks**, short: price action, smart money, flow, options, momentum, odds.
   Name order blocks and FVGs with their state and where they sit ("at the level",
   "beyond it", "before it").
4. **The odds** with their context: "the N most similar past tests of a <type> (from D
   sessions)", the 95% interval, the base rate beside it. "No resolution in 60 min" is
   usually the largest outcome: say so. "Pooled" means the level is none of the five
   library types.
5. **The plan**, as the script states it: each trigger, stop, cancel, the levels ahead
   with their R, and the option with its price and rupees per lot. If the first level in
   the way is under 1R, say the room is thin. Sideways: the stand-aside zone.
6. **The lean**: a tally, not a probability. "Mixed" is a real answer: no trade.
7. **One line of honesty**: only the odds are validated (Brier skill +2.3%, 95% CI +0.9 to
   +3.7%); confluence, order blocks, OI, divergence and the approach are context; paper
   trading only; not advice.
   - The triggers themselves were backtested (27 Oct 2026, research/LEVEL-PLAN.md, research/level-backtest.md). Taken mechanically, one trade at a time, on 20,572 past level tests over 2.6 years:
     - before costs they are a coin flip: −0.001R a trade;
     - after costs: −0.058R a trade, t −4.8, negative in both halves;
     - the price-only lean filter did not help: −0.057R.
   - Present the plan as a map of what confirms and cancels each case, never as an edge.

**Rules:**
- Use only numbers the script printed. Never invent a level, a probability or a price.
- Never say a level will "certainly" hold or break. Give the conditional triggers.
- Completed bars only; the forming bar is not used.
- A plan is not an order. Next: `/trader-exit`, `/trader-budget`, `/trader-risk`,
  `/trader-broker` (paper).

## Definitions

**The level and its tolerance**
- tol = max(10 pts, 0.05 x daily ATR).
- A known level "lines up" when it sits inside the user's zone ± tol.

**Families** (the verdict counts these)
- **daily:** PDH/PDL (wick and body), PDC, prior week high/low, 20-day high/low, daily swing points (last 60 sessions).
- **intraday:** day high/low, opening range, VWAP and its bands, CPR and pivots.
- **structure:** 15m swing points from today and the prior session, equal highs/lows.
- **round:** 100s; 500s are marked.
- **options:** top 3 call and put OI walls, max pain.
- **history:** 15m swing points inside the zone over the last 20 sessions, on at least 2 sessions, and at least 3 and at least 2x what a zone that wide catches at a typical price of that range. Swings are dense, so a plain count would fire everywhere.

**Verdict**
- **major:** 3 or more families, at least one of them daily, options or history.
- **minor:** any other match.
- **not a known level:** nothing matches.
- On a 10-point grid around the 27 Oct close this gave 22% major, 49% minor and 30% not a level (22 Oct: 12 / 60 / 28).
- It describes the level; it does not say it will hold.

**Nearest major levels**
- Single prices are checked every 5 points outward from the zone's edges, up to 1.5 daily ATR away.
- Each is judged by the same verdict rules.
- Consecutive major prices form one zone, reported with its distance from your zone.
- This only points you to nearby stronger levels. It never replaces the level you gave.

**Role:** price below the zone means resistance; above means support. Inside the zone, the role comes from where the last 6 bars came from.

**Approach** (the last 6 completed 5m bars)
- **impulsive:** net move toward the level of at least 0.15 ATR, at least 4 bars toward it, and an average body of at least 50%.
- **moving away:** net move of −0.05 ATR or worse.
- **grinding:** overlap of at least 60% with bodies under 50%.
- **mixed:** anything else.

**Smart money**
- The `/trader-analysis` definitions, searched within 0.30 daily ATR of the level.
- Sweeps include sweeps of the user's level itself.

**Divergence:** the last two confirmed 5m swing highs (for resistance) or lows (for support), compared with RSI(14) at those bars.

**Odds**
- The library type the level matches (PDH/PDL, DH/DL, ORH/ORL, SWH/SWL, round 100), by the same priority as `/trader-analysis`. Otherwise all types are pooled for that side.
- Features are those of the last completed bar.
- The 150 nearest neighbours are used between 09:30 and 14:55; outside those hours, base rates only.

**Plan** (b = 0.05 daily ATR)
- **Breakout:** trigger a close beyond the far edge + b. The stop sits beyond the near edge (zone), or 2b back (single level). It is cancelled by a close back inside.
- **Reversal:** trigger a close back beyond the near edge − b. The stop is the far edge + 2b. It is cancelled by the breakout trigger.
- **Levels ahead:** the first known level in the way, then the first at 1R or more and at 2R or more. VWAP is added on the reversal side.
- **Option:** the strike `/trader-entry` would pick at the trigger price (your `strike` rule), the expiry `/trader-entry` would pick, and its live ask, IV and delta. Rupees = |delta| x points x lot size.
- **Sideways:** the band from near edge − 0.25 ATR to the breakout trigger. Stand aside if neither trigger closes within 12 bars of the first touch.

**Watch rings**
- **Plan moments,** once each per arming, on closed bars: the breakout trigger; the breakout failing, when a close comes back inside (a trap); the reversal trigger, once price has traded into the level.
- **The test's state,** by the odds' outcome rules: testing (n of 12 bars), breakout/breakdown holds, trap, rejection/bounce, no resolution in 60 min. A resolved test ends, and the next touch starts a new one.
- **Re-arming:** a new full read once price has moved 2x `--near` away and comes back.

**Lean**
- **Votes for the break:** an impulsive approach, a 15m/5m trend toward the break, VWAP side, futures OI (long build-up or short covering), option writers leaving the level.
- **Votes for the turn:** a grinding approach, an RSI divergence, a fresh opposing order block at or beyond the level, writers adding at the level, a level 2 sd or more from VWAP.
- A net of +2 or more = breakout, −2 or less = reversal, otherwise mixed.

## Files

| file | what |
| --- | --- |
| `~/dayT/trader/level.json` | the last read, every number |
| `../trader-analysis/analyze.py`, `ta.py` | the data and the definitions it builds on |
