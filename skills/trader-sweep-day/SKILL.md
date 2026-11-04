---
name: trader-sweep-day
description: >-
  The NIFTY liquidity-sweep day, start to finish, as one workflow (paper only). A background
  job (launchd, weekdays 09:00 IST) checks the Dhan token and TradingView, draws the liquidity
  map on the TradingView "Claude " layout, redraws it after every 5-minute bar, notifies on
  tradeable sweeps and on each add to a working setup (+1 lot on a 5-min close across PDH /
  PDL / PDC / prior week / a round 100), and settles open paper positions; it never opens a
  trade. In Claude, this workflow takes a live sweep (or an add) through /trader-liquidity
  entry (or add) -> /trader-exit -> /trader-budget -> /trader-risk -> the paper ticket -> the
  user's yes -> /trader-broker, draws the position, and closes the day with a summary and a
  picture. Also installs, checks or removes the
  schedule. Use when the user says "start my sweep day", "sweep day", "a sweep fired", "take
  the sweep", "take this setup", "add a lot", "take the add", "pyramid", "liquidity workflow", "end of day sweep summary", "is the
  sweep job running", "install / stop the sweep schedule", or runs /trader-sweep-day.
argument-hint: "[start|take|status|end|install|uninstall]"
---

# trader-sweep-day (the liquidity-sweep workflow, paper only)

NIFTY 50 index options only. Every order is a **paper** order in the local ledger; nothing here can reach a broker. Paper orders use `/trader-liquidity` and the approved ticket chain.

`${CLAUDE_SKILL_DIR}/..` holds the trader skills. Shorthand used below:

```bash
LIQ="${CLAUDE_SKILL_DIR}/../trader-liquidity"
```

## The day at a glance

| when | stage | who |
| --- | --- | --- |
| 09:00 | 0. preflight: Dhan token, TradingView on the Claude layout | background job |
| 09:00 | 1. pre-open liquidity map drawn on TradingView | background job |
| 09:15–15:30 | 2. watch every closed 5-min bar: redraw, log pierces, alert each trade stage (PLANNING, BUY CE ABOVE / BUY PE BELOW, PLAN CANCELLED, ADD NOW, SL to breakeven, BOOK PROFIT / CLOSE TRADE). On the chart: an amber **WATCH** box while a pool is pierced (the close that would confirm, and by when), then a **Buy CE above** or **Buy PE below** line at the confirming close. The label gives the stop and exit plan. After 3 candles the label also shows the setup status (open, target, stopped, flat) | background job |
| on a ring | 3. take the setup: entry → exit → budget → risk → ticket | Claude, this workflow |
| on the user's yes | 4. paper fill, then manage to stop / target / 15:15 | Claude starts it; the job also settles exits each bar |
| on an ADD ring | 4b. add 1 lot to the open trade: add → exit → budget (1 lot) → risk → ticket → the user's yes. On the chart: a blue **▲ ADD** label at each add close and a blue dashed **NEXT ADD** line at the level the next close must cross | Claude, this workflow |
| 15:30 | 5. end of day: summary file, session picture, one notification | background job |
| weekly | 6. review: `scan --days 5` against the frozen backtest | Claude, on request |

## Stage 0–2: the background job (nothing for Claude to do unless asked)

- It runs `python3 -u $LIQ/sweepday.py run` from `~/Library/LaunchAgents/com.dayt.trader-sweepday.plist` at 09:00 on weekdays. It exits at once on NSE holidays.
- **Alerts, one per trade stage** (`stages.py`, alerts only; since 3 Nov):

  | alert | when |
  |---|---|
  | PLANNING LONG / SHORT ENTRY | a pool is pierced and its sweep could still give a setup (a WATCH box): the close that would confirm, by when, the option and the rough stop |
  | PLAN CANCELLED | that pierce ended without a setup: the break held, the sweep gave none (with the reason), or it went too far for the stop |
  | BUY CE ABOVE / BUY PE BELOW | a sweep confirmed. Use the marked NIFTY spot level for a conditional entry. Telegram includes the TradingView screenshot when capture succeeds |
  | ADD NOW · +1 lot | a level-cross add to the open setup |
  | MOVE SL TO BREAKEVEN | the setup reached +1R |
  | PLAN CHANGED | an announced setup was replaced by a stronger one |
  | BOOK PROFIT · … / CLOSE TRADE · SL hit, breakeven, 15:15 | the setup ended. If you took it on paper, the paper broker sends this alert instead, with the ₹ P&L |

  A strong pool's held break still rings unless a PLAN CANCELLED already said so. Replays (and dashboard backtests) only log these as `STAGE …` lines; they never notify.
- Started after the first candle (a restart, or the Mac woke late), it logs the day's earlier events as "(earlier today)" and alerts only what is still live: a pending pierce, a live setup or add, and later stages of setups already open.
- **Stop limit** (rule `sweep_max_stop`, 40): no setup if the NIFTY stop is more than 40 points from the entry. This is checked first.
- **One at a time** (rule `sweep_overlap`, "stronger"): if a setup confirms while another is still open, the one with the stronger pool stays and the other is hidden.
- **Strong setups only** (rule `sweep_strong`, on by default): a pool (weak ones too, rule `sweep_weak_pools`, but only with the 15m trend), plus a pin bar or engulfing candle at the sweep. Anything else is hidden and never rings; the log gives every reason (stop over the limit, no rejection candle, another setup open). Not tested for P&L.
- **15m trend filter** (rule `sweep_bias`, on by default): only setups with the 15m trend are drawn, rung or enterable, except a strong setup against it: a medium or strong pool with a pin bar or engulfing candle, labelled "against the 15m … trend". The trend flips only on a 15m CHoCH. The log records the trend at the start and each change. Backtested, it's less bad than the frozen rule but still negative (−0.055R out of sample); see /trader-liquidity. With today's trailing exit and adds it cost R (+58R with it, +101R off, May 2024 – Oct 2026, better off in both halves), so the user's config has it off since 2 Nov (`sweep_bias=off`).
- **Adds** (rule `sweep_pyramid`, "level"): while a setup is open, a 5-minute close across PDH / PDL / PDC / the prior week's high or low / a round 100, in the trade's direction, rings "ADD 1 lot" (at most `sweep_pyramid_max` 2 per trade, none after 15:00). Backtested (rerun 2 Nov with the weak-pool fix): +57R over 2.5 years against +14R without adds, with a bigger drawdown (−38R vs −22R); the gain is not proven (t 1.3). By the pre-set pick, "reach +1R, then +2R" (+68R) now edges it, within noise (t 0.3). See /trader-liquidity.
- **Its log** is `~/dayT/trader/logs/sweepday.log`. **The latest read** is `~/dayT/trader/liquidity.json`.
- **Problems are notified once and retried:**
  - an expired Dhan token (it keeps checking every 5 minutes, so a token set late still saves the day);
  - TradingView closed or on another layout (it skips drawing; it never switches layouts or changes indicators);
  - a failed pass.
- **It owns its drawings.** The ids are in `~/dayT/trader/tv-liquidity-drawings.json`. Each redraw removes only those, never "remove all".

## Stage 3: take a setup (when the user says "take it", or a sweep just rang)

Run these in order. Stop at the first error and show it to the user; never work around a refusal.

1. **Read now:** `python3 "$LIQ/liquidity.py"`. If there's no **SETUP NOW** block, say so: the setup has expired, or its stop or target was already hit. Stop.
2. **Entry:**
   ```bash
   python3 "$LIQ/liquidity.py" entry
   ```
   - It refuses if no setup is live, or a paper position is already open (one trade at a time, as tested).
   - It writes `entry.json`: the contract `/trader-entry` would pick, at the live ask.
   - It prints the next four commands with the exact stop. Run them as printed:
3. **Exit plan:** `exit.py --stop spot --spot-stop <stop> --target-r 2 --breakeven 0.5 --trail atr --trail-atr 1.5`. This is the trailing exit (rule `sweep_exit` "trail"; `entry` prints the exact command).
   - The stop sits on NIFTY.
   - At +1R the stop moves to the entry.
   - After each 5-minute candle it moves to the best NIFTY price since the entry minus 1.5 × ATR(5m) (CE), or plus it (PE), whenever that's further in your favour.
   - There's no resting target; the 2R level is shown for reference only.
   - Flat by 15:15.
   - With `sweep_exit` "target", the command has no `--breakeven`/`--trail` and puts a resting premium target at 2R instead.
4. **Budget:** `size.py` sizes it in whole lots inside max loss per trade, daily loss room, outlay, cash and max lots. While adds are on (`sweep_pyramid` "level") a sweep entry is **1 lot** (`sweep_pyramid_lots`), as tested: 1 lot + up to 2 adds of 1 lot, 3 lots at most.
5. **Risk:** `check.py` returns PASS or BLOCK with every reason. **Sweeps outside your entry window (`no_entries_before` to `no_entries_after`, now 09:30–15:00) are blocked.** Flat by stays at 15:15, so a 15:00 entry has at most 15 minutes. A BLOCK ends it: report the reasons.
6. **Ticket:** `paper.py ticket`. Show the ticket to the user exactly as printed: contract, lots, entry, NIFTY stop, target, ₹ at risk, R:R.
7. **Ask for a yes.** Fill only after the user says yes in this conversation. Then:
   ```bash
   python3 "${CLAUDE_SKILL_DIR}/../trader-broker/paper.py" buy --yes "<the user's exact words>"
   ```
   Without a yes, nothing is filled.
8. **Manage:** start `paper.py manage --watch` in the background and relay its exits. The background job also settles exits each bar, so the position closes on plan even if Claude is closed.
9. **Draw:** `python3 "$LIQ/liquidity.py" draw` puts the position on the chart (the job also redraws on the next bar).

## Stage 4b: add a lot (when an ADD rang, or the user says "add the lot")

Same discipline: in order, stop at the first error, never work around a refusal.

1. **Read now:** `python3 "$LIQ/liquidity.py"`. If there's no **ADD NOW** block, say so (the add was more than 3 candles ago, or the trade is out). Stop.
2. **Add:** `python3 "$LIQ/liquidity.py" add`.
   - It refuses without an open paper position for that setup, when this add is already in, or when the trade has its most adds.
   - It writes `entry.json` for 1 lot of the position's own contract at the live ask, with the trade's NIFTY stop now as the stop, and prints the next commands. Run them as printed:
3. **Exit plan:** `exit.py --stop spot --spot-stop <the stop now> ...` (the premium the lot would be sold at, for sizing; the lot keeps no exit of its own).
4. **Budget:** `size.py --lots 1`.
5. **Risk:** `check.py`. For an add it checks the **whole position's** loss if NIFTY touches the stop now against `max_loss_per_trade`, does not count it as a new entry, and blocks a third add (`sweep_pyramid_max`).
6. **Ticket:** `paper.py ticket` shows "PAPER ADD … joins P…". Show it exactly as printed.
7. **Ask for a yes.** Only after it: `paper.py buy --yes "<the user's exact words>"`. The lot joins the position: one position, average premium, all lots on its NIFTY stop, out together.
8. **Draw:** `python3 "$LIQ/liquidity.py" draw`.

## Stage 5: end of day ("how did today go")

- Read `~/dayT/trader/sweepday/<date>.md`, the summary the job wrote. It holds the map, every sweep and break, the paper trades and the session picture path.
- If it's missing (the job didn't run), produce the same from: `python3 "$LIQ/liquidity.py" scan --days 1` and `paper.py journal --day <date>`.
- Send the picture with SendUserFile if the user wants to see it.
- Quant Research draws the required candle close and invalidation on the Claude TradingView layout after a fresh sweep. Telegram sends a planning message, then a separate confirmation if a later closed candle qualifies. Each can include the chart. The end-of-day recap includes the five filter totals. For an on-demand check, run `python3 "$LIQ/sweepday.py" research-review --day YYYY-MM-DD`.


## Stage 6: weekly review (on request)

- `python3 "$LIQ/liquidity.py" scan --days 5` lists the rule's sweeps and results.
- Compare them with the frozen test, not with hope. Out of sample the rule lost −0.097R a trade. The last three months were −0.04R overall but −0.18R inside the 09:30–14:30 window. One good week is noise.

## Schedule commands

```bash
python3 "$LIQ/sweepday.py" preflight           # Dhan, TradingView and a test notification, once
python3 "$LIQ/sweepday.py" schedule-status
python3 "$LIQ/sweepday.py" install-schedule    # weekdays 09:00 (the Mac's clock is IST)
python3 "$LIQ/sweepday.py" uninstall-schedule
python3 "$LIQ/liquidity.py" draw --remove      # take this tool's drawings off the chart
```

**Requirements for a run:**
- the Mac is awake (launchd runs a missed 09:00 job when it wakes);
- TradingView Desktop is open with remote debugging on port 9222 and the **Claude** layout showing NSE:NIFTY;
- a valid Dhan token (24 hours). Set it with `python3 "$LIQ/niftyopt.py" token --set`, which the user types themselves; never ask for the value.

## Rules

- Paper only. Never call an order endpoint, never fill without the user's yes, never pass words they didn't say to `--yes`.
- TradingView: the Claude layout only, drawing only. Never switch layouts, change the symbol or timeframe, or touch indicators. Remove only this tool's drawings.
- Use only numbers the scripts printed.
- **Honesty, once per session:** this is a map-and-alert routine with no proven edge.
  - Frozen backtest, out of sample: −0.097R a trade after costs.
  - Its best recent week was an outlier.
  - Real option premiums usually come out a bit worse than the spot results.
  - Not advice.
