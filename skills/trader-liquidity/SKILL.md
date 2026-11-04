---
name: trader-liquidity
description: >-
  NIFTY liquidity map and liquidity-sweep finder, learned from the "LIQUIDITY SWEEP"
  notes (liquidity -> sweep -> confirmation -> execution). Shows where stops rest:
  buy-side liquidity (BSL) above (PDH, prior week high, day high, equal highs, untaken
  swing highs, round numbers) and sell-side liquidity (SSL) below, as zones graded weak /
  medium / strong. Then which pools today has swept (traded beyond and closed back
  inside: a stop hunt) or taken (the break held), any sweep in progress with the close
  that would confirm it, and the trade a confirmed sweep offers (short / PE after a BSL
  sweep, long / CE after an SSL sweep, stop beyond the sweep, 2R target) with the live
  option. Also scans past sessions, draws a chart and can watch live, ringing on each
  pierce, sweep and held break. The rule's frozen backtest found no edge; it says so.
  Describes; never trades. Use when the user says "liquidity sweep", "where is the
  liquidity", "find liquidity in nifty", "stop hunt", "BSL", "SSL", "buy-side liquidity",
  "sell-side liquidity", "liquidity grab", "was PDH swept", "equal highs", "trap at the
  high", "show me the sweeps", or runs /trader-liquidity.
argument-hint: "[scan|watch] [--now 'YYYY-MM-DD HH:MM'] [--chart] [--json] [--days N]"
---

# trader-liquidity (NIFTY liquidity pools and sweeps)

NIFTY 50 index only. The script computes everything from Dhan's 5-minute bars. Your job is to present it clearly and honestly.

`${CLAUDE_SKILL_DIR}` is this skill's folder. It reuses `../trader-analysis` (the 5m history cache and its swing and ATR code), so both skills must be installed.

```bash
python3 "${CLAUDE_SKILL_DIR}/liquidity.py"                           # now, completed bars only
python3 "${CLAUDE_SKILL_DIR}/liquidity.py" --chart                   # also an HTML chart (path printed at the end)
python3 "${CLAUDE_SKILL_DIR}/liquidity.py" --now "2026-10-19 09:30"  # replay a session (cached bars; no option chain)
python3 "${CLAUDE_SKILL_DIR}/liquidity.py" --json                    # every number (also ~/dayT/trader/liquidity.json)
python3 "${CLAUDE_SKILL_DIR}/liquidity.py" scan --days 10            # every sweep of the last 10 sessions, with results
python3 "${CLAUDE_SKILL_DIR}/liquidity.py" watch [--draw]            # ring on tradeable sweeps (and redraw each bar)
python3 "${CLAUDE_SKILL_DIR}/liquidity.py" draw [--remove]           # draw the read on the TradingView Claude layout
python3 "${CLAUDE_SKILL_DIR}/liquidity.py" entry                     # a live setup -> entry.json -> /trader-exit ...
python3 "${CLAUDE_SKILL_DIR}/liquidity.py" add                       # a live add -> entry.json for +1 lot of the open trade
```

The whole day (background job, alerts, taking a setup through exit, budget, risk and the paper broker) is the
`/trader-sweep-day` workflow. Use it when the user wants to trade a sweep or asks about the daily routine.

- **Before 09:15**, or on a holiday, it maps the pools for the next session from the last close.
- A run takes under a second once the day's history is cached.
- **Replays** of a cached session need no Dhan token. Live runs need one. If the token has expired, say so and point to `python3 ~/.claude/skills/trader-scanner/niftyopt.py token --set`. Never ask for the token's value.
- `watch` runs until 15:30 or `--until`. Run it in the background, tell the user it is running, and relay its rings.
  - It rings only for a confirmed sweep with a setup, an add to a setup (below), and a held break of a strong pool. Pierces are printed, not rung.
  - So far it has run only on a simulated clock over the recorded 19 Oct bars (tests), not in a live session.
- `draw` works only on the TradingView **Claude** layout (NSE:NIFTY), through `tvbridge.mjs` and `~/tradingview-mcp`:
  - it checks the layout before every shape;
  - it removes only the shapes it drew itself (ids in `~/dayT/trader/tv-liquidity-drawings.json`);
  - it never changes indicators, symbol or timeframe.
  - **Live cues**, redrawn every bar:
    - **WATCH** (amber dashed box): a pool has been pierced and the sweep is not confirmed yet. Its label gives the exact trigger, e.g. "SHORT (PE) if a 5m candle closes below 23,150 by 09:45". It disappears when the sweep confirms or the break holds.
    - **ADD** (blue, rule `sweep_pyramid`): a "▲ ADD +1 lot (1 of 2) at 23,027: closed above PDC 22,997, round 23,000" label at each candle close that was an add, on taken and not-taken setups alike. While the trade is open and has room for another add, a blue dashed **NEXT ADD** line sits at the level the next close must cross, labelled e.g. "NEXT ADD: +1 lot on a 5m close above 23,056 (PDH 23,056), add 2 of 2, by 15:00".
    - **SETUP** (amber label + long/short box): a sweep just confirmed. The entry is the confirming candle's close; the box shows the stop and the 2R target. The amber label stays for up to 3 candles while neither is hit (that is how long `entry` will still take it), and says so when the time is outside the user's entry window. After that the box stays on the chart with a result label. The box runs from the entry to the candle that hits the stop or target (to the latest candle while neither has, growing each bar; to 15:15 if neither did). The label reads "not taken ... -> open", "target hit in the 12:15 candle", "stop hit in the 09:25 candle" or "flat 15:15" (green, red or grey). Every setup of the day is drawn, including two on the same candle. A filled paper trade replaces its setup with the trade's own box.
- `add` is live only. It refuses without a live add (one fired within the last 3 candles of a setup still open), without an open paper position for that setup, or when that add or the most adds are already in. It writes `entry.json` for 1 lot of the position's own contract at the live ask, with the trade's NIFTY stop now as its stop and `add_to` the position, and prints the same chain with `size.py --lots 1`.
- `entry` is live only. It refuses without a live setup, or while a paper position is open. It writes `entry.json` (setup `sweep`, the contract at the live ask) and prints the exact `/trader-exit`, `/trader-budget`, `/trader-risk` and ticket commands.
- **Sharing the chart:** send it with SendUserFile (render).

## How to present it

1. **Where price sits between the pools, in one or two lines.** For example: "NIFTY 22,937, 25 pts under the PDH buy-side pool, 3 pts over a weak swing low".
2. **The pools, nearest first on each side.** Give the zone, its grade and its distance. Name what makes it up (PDH, equal highs x2, round 23,000...).
3. **Today's sweeps and breaks, in order.** A sweep is "traded N pts beyond, closed back below / above X". For each one, give the plan the script printed and its result so far.
   - Say plainly when a sweep is tiny: a 1-point poke counts under this rule.
   - Say plainly when a pool was taken and the break held. That is the opposite of a sweep.
4. **In progress.** If a pool has been pierced but not resolved, give the exact close that would confirm the sweep and the bar it must come by.
5. **Setup now**, only if the script prints one:
   - direction and option (PE after a buy-side sweep, CE after a sell-side sweep);
   - entry, stop and target;
   - the contract with its ask and delta, and the rupee risk per lot;
   - whether it falls outside the user's entry window.
   **Add now**, only if the script prints "ADD NOW": +1 lot of the open trade, which add (1 of 2), the close and the level it crossed, and the trade's stop now. It goes through the same chain (`add`, exit, `size.py --lots 1`, risk, ticket, the user's yes).
6. **One line of honesty, always:**
   - The rule was frozen and tested on 30 Oct 2026, before any profit numbers were run.
     - Out of sample (Mar 2024 – Aug 2025): −0.097R a trade after costs, t −2.2, 873 trades.
     - In the PDF's own period: −0.159R.
     - Daily-level sweeps only: −0.117R.
   - The PDF's examples are hand-picked winners. As this rule trades them, 18 hit the target and 6 the stop, but taken as a whole the setup lost money.
   - So the output is a map of where stops rest and what price did there, not a signal. Paper only; not advice.

**Rules:**
- Use only numbers the script printed. Never invent a pool, a sweep or a price.
- Completed bars only. A sweep is confirmed only on a closed 5m bar.
- Never say a pool "will" be swept or that a sweep "will" reverse.
- A plan is not an order. To paper-trade one, the next steps are `/trader-exit`, `/trader-budget`, `/trader-risk` and `/trader-broker`.
- For a full market read use `/trader-analysis`. For one level the user names, use `/trader-level`.

## Definitions (mechanical, in sweep.py; frozen 30 Oct 2026)

ATR is the daily ATR(14) from prior sessions. tol = max(5 pts, 0.04 ATR).

**Pools.** Levels known before the bar being judged and still **untaken**: no bar has traded beyond them since they formed. Once taken, a level is gone for the session.
- PDH, PDL, PDC.
- Prior week high / low, unless taken earlier this week.
- The day's high / low, once it is 6 bars (30 min) old.
- 5m fractal swing highs / lows (n = 2) from today and the 2 prior sessions.
- Round 100s within 2 ATR. 500s count double.

Levels within 2 × tol of the nearest one form a **zone**:
- Two or more swings in a zone = equal highs / lows.
- Above the last close a zone is **BSL** (shorts' stops, breakout buy orders); below it, **SSL**.

**Grade.** The sum of the zone's weights:
- 2 each: PDH, PDL, prior week high / low, a round 500;
- 1 each: PDC, day high / low, each swing, a round 100.
- 4+ = strong, 2–3 = medium, 1 = weak.

**Higher-timeframe labels** (rule `sweep_htf_labels`, on; `mtf.py`). Each pool also names the higher-timeframe levels inside it (within ± tol), e.g. "+ 45m swing high Wed 09:15" or "+ daily swing high 19 Oct". The candidates are:
- 15m swings (last 5 sessions), 45m swings (10), daily swings (40);
- this week's high / low; the prior month's high / low.

Only levels known at today's open count, and none that price has already traded beyond today.

These are **labels only**: the grade, the pools and the setups don't change. Adding their weights to the grade was tested on May 2024 – Oct 2026 and did not help: strong pools are swept back least often either way (65–68%, against 79% for weak ones), and the hour after a sweep moves about the same for every grade. So the grade marks where stops pile up, not where price is most likely to turn.

**Pierce.** A bar trades beyond the zone's near edge (a gap open counts).

**Sweep.** Within 6 bars of the pierce (the pierce bar included), a bar closes back beyond that edge (below a BSL zone's bottom, above an SSL zone's top). This is the "rejection / reclaim" confirmation in the notes.

**Accepted.** 6 bars pass without that close: the liquidity was taken and the break held.

**Setup**
- BSL sweep → short (a PE). SSL sweep → long (a CE).
- Entry at the confirming close.
- Stop beyond the sweep's extreme + 0.05 ATR, at least max(20 pts, 0.10 ATR) from the entry. Live, the minimum is max(15 pts, 0.07 ATR) (rules `sweep_stop_floor`, `sweep_stop_floor_pts`; below).
- No setup if the stop is over 0.60 ATR away, or the sweep confirms after 14:30. Live, the end of your entry window (`no_entries_after`, now 15:00) replaces the 14:30 cutoff. Everything tested used 14:30.
- Target 2R. Flat by 15:15.
- The result shown uses the stop first when a bar touches both.

**One per bar.** One event per bar and side: the strongest zone, then the outermost.

**How it matches the notes** (research/sweep-recall.md)
- It finds 29 of the PDF's 42 dated examples at the PDF's entry candle, and 4 more 20–45 minutes earlier.
- 5 of the 9 misses are 3-minute charts.
- The notes also allow a "structure" confirmation and reuse bands that were wicked earlier. This rule does neither.

## The test (research/SWEEP-PLAN.md, research/sweep-backtest.md)

Pre-registered and frozen before the run. Spot NIFTY, one trade at a time, ₹84 a lot round trip at 0.5 delta.

| slice | trades | avg R after costs | t (daily) |
| --- | --- | --- | --- |
| all sweeps, out of sample (Mar 2024 – Aug 2025) | 873 | −0.097 | −2.2 |
| all sweeps, PDF period (Sep 2025 – Oct 2026) | 719 | −0.159 | −3.0 |
| daily-level sweeps, out of sample | 299 | −0.117 | −1.6 |
| daily-level sweeps, PDF period | 226 | −0.092 | −1.0 |

- Both variants fail.
- 1R, 1.5R and 3R targets were also negative in both periods.
- The best-looking slices were not judged and are not edges. Don't present them as setups:
  - entries before 10:30: +0.004R;
  - strong zones: −0.030R.
- Real option premiums usually run 0.05–0.15R a trade worse than spot.

## The trailing exit (rule `sweep_exit`: "trail" by default, "target" = the frozen fixed 2R; `trail.py`)

The stop starts beyond the sweep, as above. Then:
1. When NIFTY reaches **+1R**, the stop moves to the **entry**.
2. From then on, after every closed 5-minute candle, the stop moves to **the best price since the entry − 1.5 × ATR(14) of the 5-minute candles** (long; + for a short), if that's further in the trade's favour. It never moves back. This is the rule `sweep_trail_style` "atr" with `sweep_trail_atr` 1.5; on a normal day that's about 25–35 points of room.
3. There's **no target**. The trade ends when a candle touches the stop (named "stop", "breakeven" or "trail") or at the last close before 15:15.

`sweep_trail_style` "candle" is the earlier trail: the previous candle's low − `sweep_trail_buffer` (5 points).

**Why ATR:** nine exits were compared on May 2024 – Oct 2026 (spot, the live rules, through `liquidity.read`).

| exit | early period (not tuned on) | 2.5 years total |
| --- | --- | --- |
| **ATR trail** | **−0.015R** | **+4.5R** |
| candle trail | −0.073R | −18.3R |
| fixed 2R target | −0.105R | −30.3R |

The ATR trail also had the smallest drawdown (−25R). It is still about zero (t 0.1), not a proven edge.

**On the chart:**
- The position box's green zone is the +1R breakeven trigger.
- An amber dashed line shows where the stop has trailed to, or where it went out.
- The label reads e.g. "breakeven at 22,963 (+1R), then trail 1.5 ATR(5m) behind the best price -> trailing stop hit in the 12:10 candle (+4.3R)".

**Paper trades:**
- `/trader-exit --breakeven 0.5 --trail atr --trail-atr 1.5` plans it.
- The broker moves the NIFTY stop the same way, bar by bar, with ATR(14) of the day's 5-minute NIFTY candles, and never sells at the 2R reference.

**Example:** 28 Oct, 10:20 long. The candle trail went out at +0.66R on a 10-point dip; the ATR trail rode the rally to +6.52R.

## Adding lots (rule `sweep_pyramid`: "level" by default, "off" = never; `pyramid.py`)

While a setup is open, a 5-minute candle that **closes across a key level in the trade's direction** (the close before it on the other side) is an add: **+1 lot**, bought at that close.
- The key levels: PDH, PDL, PDC, the prior week's high / low (while not taken this week), and every round 100.
- Not on the entry candle, not on the candle that hits the stop, none closing after `no_entries_after` (15:00).
- At most `sweep_pyramid_max` (2) adds. `sweep_pyramid_after_r` (0) > 0 waits until the trade has gone that many R; 1 = only once the stop is at breakeven.
- Every lot rides the trade's own NIFTY stop (breakeven at +1R, then the trail) and goes out with it. The broker keeps one position: the average premium, the first fill's risk for the R, and each add listed.

**The test** (research/pyramid_grid.py, May 2024 – 30 Oct 2026, spot, the live rules, 321 trades after max 3 a day / done after 2 stops; 1 lot + at most 2 adds of 1 lot, each filled at its trigger close; R after ₹84 a lot on the 1-lot risk). Twenty add rules; the pick was fixed before the run: most R in Sep 2025 – Oct 2026 among rules whose adds also made money in May 2024 – Aug 2025. Rerun on 2 Nov after the weak-pool fix (research/pyramid-grid.md), with the 15m trend filter on; with it off (the user's config since 2 Nov) the live add rule makes +100.7R, see the trend filter section.

| add rule | Sep 25–Oct 26 | May 24–Aug 25 | 2.5 yrs | worst drawdown |
| --- | --- | --- | --- | --- |
| reach +1R, then +2R (the pick) | +40.9R | +27.1R | +67.9R | −42.3R |
| level cross after +1R, max 2 | +39.7R | +15.4R | +55.1R | −28.2R |
| **level cross, max 2 (live)** | **+37.1R** | **+19.8R** | **+56.9R** | −37.8R |
| 5m break of structure, max 2 | +18.5R | +15.4R | +33.9R | −41.9R |
| no adds | +8.5R | +5.3R | +13.8R | −21.5R |

By the fixed pick, "reach +1R, then +2R" now wins; the live rule is fifth of twenty, 3.8R behind (paired t 0.3). Before the fix, when weak pools against the 15m trend still gave setups (548 instead of 324), the live rule won with +65.1R.

Say these with it, always:
- The top five rules are within noise of each other (paired t 0.1–0.3); the extra R from the live rule's adds has t 1.3 over 2.5 years (the pick's 1.6).
- Adding only leans into trend days. The setup itself is still about breakeven, so adds magnify what is there; they can't make an edge. The drawdown is bigger (−38R vs −22R).
- About half the adds come before +1R, while the stop is still the original one. `sweep_pyramid_after_r=1` is the after-breakeven version.
- Sized as tested: while adds are on, `/trader-budget` makes a sweep entry and each add `sweep_pyramid_lots` (1) lot, so a trade is 3 lots at most, and `/trader-risk` blocks a bigger one.
- `/trader-risk` checks an add as part of its trade: the whole position's loss at the stop now must fit `max_loss_per_trade`.

The live `liquidity.read` reproduces the test exactly (same 324 setups, 182 adds, +56.9R).

## Stop limit (rule `sweep_max_stop`: 40 points by default, 0 = none)

This is checked first. A sweep whose NIFTY stop (the extreme ± 0.05 ATR, widened to the floor) is more than 40 points from the entry is no setup.
- It's hidden like the others: no alert, nothing drawn, and `entry` refuses it. The text read and the log give every reason, e.g. "stop 57 pts away, over the 40-pt limit; no rejection candle (pin bar or engulfing)".
- A WATCH box is dropped once the pierce has already gone too far for the stop to fit.
- **Minimum stop:** max(**15 points**, **0.07 × daily ATR**), which is 23 points at an ATR of 330. The frozen rule's minimum was max(20, 0.10 ATR), 33 points; it pushed every small-wick sweep out to 33. Setups now exist with stops of about 23–40 points, and none if the ATR is over about 570.
- **Tested, May 2024 – Oct 2026**, spot, the live rules:

| stop rule | trades | 2.5-yr total | avg stop |
| --- | --- | --- | --- |
| **40-pt cap, minimum 15 / 0.07 ATR (live)** | 547 | **+6.1R** | 29 pts |
| 40-pt cap, minimum 20 / 0.10 ATR | 539 | +4.5R | 29 pts |
| 50-pt cap | 669 | −18.1R | 33 pts |
| no cap | 785 | −42.6R | |
| fixed 40-pt stop | 803 | −49.5R | |
| stop right at the wick | 768 | −73.7R | |

  Tightening the 0.05 ATR space beyond the wick was much worse: price often re-tests the wick.

  These rows were measured before the 2 Nov fix, when weak pools against the 15m trend still gave setups. With the fix the live row is 324 setups, +10.5R, average stop 29 pts (to 30 Oct 2026); the other rows weren't rerun.

## One setup at a time: the stronger stays (rule `sweep_overlap`: "stronger" by default, "all" keeps both)

A setup can confirm while an earlier one is still open, i.e. before its stop, target or 15:15. Then the stronger of the two stays:
1. the higher pool score (the sum of its levels' weights: PDH / PDL / prior week 2, PDC / swing / day high / round 1);
2. on a tie, the one with the 15m trend;
3. if still tied, the earlier one.

The other is hidden (not drawn, no alert), with the reason: "the 12:55 setup (pool 5) was still open", or "replaced by the stronger 13:00 setup (pool 6)". A paper trade you already took is never touched, and `entry` still refuses a second position.

## Strong setups only (on by default: rule `sweep_strong`; `size.py rules sweep_strong=false` shows every setup)

The sweep notes ask for a level many traders can see and a visible rejection there (`strength.py`). A setup counts only when both hold:

- **Pool:** any graded pool. A weak pool (one swing, one round number) counts too, under rule `sweep_weak_pools`, on since 30 Oct. Weak pools are the ones swept back most often (79%, May 2024 – Oct 2026). With `sweep_weak_pools=false`, only medium or strong pools count, and a weak pool gets no WATCH box. A weak pool counts only with the 15m trend: against it, it's "no setup: against the 15m … trend: the swept pool is weak", with no WATCH box (since 2 Nov; before that a weak pool with a rejection candle slipped through against the trend).
- **Rejection candle**, between the candle that pierced the pool and the one that closed back:
  - **pin bar:** the wick on the swept side is at least half the candle's range;
  - **engulfing:** the confirming candle closes in the trade direction and its body covers the body of the candle before it, which went the other way.

**Kept:** the entry is unchanged, at the confirming candle's close. Labels and alerts name the reason, e.g. "[strong: medium pool, pin bar (10:15 candle)]".

**Hidden:** anything else is hidden like counter-trend setups: no marker, box, label or alert, and `entry` refuses it. The text read says "not strong: …".

**How often:** with the other default rules, about 2.5 setups a week with the 15m trend filter and about 4 with it off (May 2024 – Oct 2026). Not tested for P&L.

## The 15m trend filter (on by default: rule `sweep_bias`, "15m" or "off"; `size.py rules sweep_bias=off` turns it off)

The notes have no trend step: every pool is judged on its own, so a range day gives a short at its top and a long at its bottom, back to back. The filter keeps only setups with the 15m trend (`bias.py`):

- **Trend:** the direction of the last 15m break of structure, the trader-analysis definition. A 15m candle closes beyond the last confirmed, unbroken fractal swing: with the trend that's a BOS, against it a CHoCH. Only a CHoCH flips it, as the ICT notes define it.
- **Rule:** an uptrend allows longs (sell-side sweeps), a downtrend shorts (buy-side sweeps). With strong setups on (below), a sweep against the trend is allowed when it's a strong setup: a medium or strong pool with a pin bar or engulfing candle, the same bar as with the trend. The trend then only labels it, e.g. "[strong: strong pool, pin bar (12:55 candle), against the 15m downtrend (…)]". The reason it's hidden otherwise is shown, e.g. "against the 15m uptrend (…): no rejection candle".
- **Data:** 6 prior sessions plus today up to the confirming candle, complete 15m candles only. A setup's verdict never changes later.
- **Hidden completely:** a sweep against the trend is not drawn (no box, label, marker or WATCH) and not alerted, and `entry` refuses it. The text read still lists it as "no setup: against the 15m uptrend (…)", and the job logs each trend change.
- **On the chart:** one label above the session, e.g. "15m uptrend (BOS, Thu 13:45 candle): shorts are against it" ("longs only" when strong setups are off).

**Tested** (research/SWEEP-BIAS-PLAN.md, research/sweep-bias.md). This was chosen after one live day, so it isn't a clean pre-registration.

| slice | trades | avg R after costs | t (daily) |
| --- | --- | --- | --- |
| with the trend, out of sample | 374 | −0.055 | −0.8 |
| with the trend, PDF period | 272 | −0.141 | −1.7 |
| against (the hidden ones), out of sample | 745 | −0.103 | −2.0 |

It fails the same pass bar. It keeps 30% of setups. The gain over the frozen rule (+0.04R out of sample, t 0.5) is within noise. Say so whenever the filter comes up, and don't tune it on these numbers.

**Rules grid, 2 Nov** (research/rules_grid.py, research/rules-grid.md): with today's live rules (strong setups, 40-pt cap, the 1.5 ATR trail, level-cross adds) the filter cost R. Off, the same rules made **+100.7R** against +58.1R with it (May 2024 – Oct 2026, spot), better in both halves (+36.9R vs +19.2R, +63.8R vs +38.9R) with the same drawdown (−35R vs −34R), on 525 trades against 321. The EMA 9/21 (5m, 15m), close-vs-EMA 21 and session-average (no volume, a VWAP stand-in) trend rules did no better than off. The user's config has had `sweep_bias=off` since 2 Nov. The grid's own top config (EMA 9/21 15m, every pool, candle trail, adds at +0.5R / +1R, +122.7R) was fragile and failed its walk-forward check, so it was not used.

## Files

| file | what |
| --- | --- |
| `~/dayT/trader/liquidity.json` | the last read, every number |
| `~/dayT/trader/charts/liquidity-*.html` | charts from `--chart` |
| `~/dayT/trader/cache/history-5m.json` | the shared 5m history (trader-analysis) |
| `sweep.py` | the rule: pools, zones, pierce, sweep, setup, outcome |
| `trail.py`, `pyramid.py` | the trailing exit, and where to add a lot to a working setup |
| `tvdraw.py`, `tvbridge.mjs` | TradingView drawing (Claude layout only) and session pictures |
| `sweepday.py` | the background day for `/trader-sweep-day` (launchd, weekdays 09:00) |
| `~/dayT/trader/tv-liquidity-drawings.json` | the ids of the drawings this skill owns |
| `~/dayT/trader/sweepday/<date>.md`, `logs/sweepday.log` | end-of-day summaries and the job's log |


## Manual entry levels

Set `sweep_manual_levels=true` in the chosen trader home's config to mark NIFTY spot thresholds
following a liquidity pierce. A buy-side pierce marks **Buy PE below** the pool's lower edge.
A sell-side pierce marks **Buy CE above** its upper edge. The user decides whether to enter.
Live reads include the forming Dhan 5-minute bar and refresh at the configured polling interval.
Historical reads use completed bars, so their marks become available at the end of each bar.
No candle pattern or closing-price confirmation is required in this mode.

The entry window, weak-pool setting, trend setting, ATR stop floor and stop cap apply. A mark expires
after six bars or at the entry cutoff, whichever comes first. The stop follows the observed sweep
extreme while the mark is valid. A stop beyond the cap withdraws the mark. Marking or crossing a
level does not create a position. Stops, breakeven and adds for a manually selected position require
its own paper ticket and the user's recorded approval. The confirmed-candle backtest results do not
evaluate this manual entry mode.
