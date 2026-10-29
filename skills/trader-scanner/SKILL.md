---
name: trader-scanner
description: >-
  NIFTY Market Context. The morning (or any-time) read on the NIFTY 50 index
  for an options buyer, from Dhan's data API: spot and change, gap, previous
  day high/low/close, 20-day high/low, ATR, the weekly expiry and days left,
  and the option chain for the expiry an entry would buy: ATM CE/PE premium and
  IV, the ATM straddle (priced move to expiry), PCR, max pain, call and put OI
  walls and today's biggest OI additions, and the playbook's PDH / PDL (prior
  candle body) with the 40-point trade-day check. Writes context.json. NIFTY 50 index
  options only. Use for the quick morning context: "pre-market", "morning
  briefing", "option chain", "PCR", "max pain", "what's the straddle", "is today
  expiry", "is today a trade day", or at the start of a trading day before
  /trader-entry. For a full technical read during the day (structure, VWAP,
  SMC, patterns, breakout or reversal odds) use /trader-analysis instead.
argument-hint: "[--expiry YYYY-MM-DD] [--json]"
---

# trader-scanner (NIFTY context)

One report that sets the scene for a NIFTY options buyer. It describes the day;
it does not predict it. Only the NIFTY 50 index (Dhan IDX_I 13) and its weekly
options (NSE_FNO OPTIDX). Anything else (stocks, Bank Nifty, US tickers) is out
of scope: say so plainly.

`${CLAUDE_SKILL_DIR}` is this skill's folder.

```bash
python3 "${CLAUDE_SKILL_DIR}/scan.py"                      # spot, levels, expiry, chain, OI
python3 "${CLAUDE_SKILL_DIR}/scan.py" --expiry 2026-11-03  # another expiry's chain
python3 "${CLAUDE_SKILL_DIR}/scan.py" --json
python3 "${CLAUDE_SKILL_DIR}/niftyopt.py" market           # NSE open or closed, next open, expiries
python3 "${CLAUDE_SKILL_DIR}/niftyopt.py" token            # is the Dhan token still valid
```

## What it reads and writes

| | |
| --- | --- |
| Dhan `/charts/historical`, `/charts/intraday` | daily bars (the last session is rebuilt from 5-min bars when Dhan has not posted it yet) and today's 5-min bars |
| Dhan `/marketfeed/ltp`, `/optionchain/expirylist`, `/optionchain` | spot, active expiries, the chain with Greeks, OI and best bid/ask (one chain call per 3 seconds) |
| `~/dayT/trader/context.json` | everything in the report |
| `~/dayT/trader/config.json` | `roll_on_expiry_day` (default true: on expiry day the entry buys the next weekly), `or_minutes` |

## Reading the report

- **Straddle**: ATM CE + PE premium = the move the market is pricing to expiry.
  A buyer needs NIFTY to move more than the premium's decay, and faster.
- **PCR** (put OI / call OI, within 6% of spot), **max pain** and **OI walls**
  are where option writers sit. They are context, not signals. Do not dress them
  up as a forecast.
- **Expiry day**: weekly NIFTY options expire on Tuesdays (moved to the
  previous trading day around holidays). Premiums decay fast on expiry day.

## Rules for Claude

- Read-only. It never places anything. Paper trading only in this suite.
- Never print or ask for the Dhan token. If Dhan says the token is invalid or
  expired, tell the user to make a new one on web.dhan.co and run
  `python3 "${CLAUDE_SKILL_DIR}/niftyopt.py" token --set` in their own terminal
  (or `token --renew` while the old one is still active).
- Next step: `/trader-entry` to watch the opening-range breakout.
