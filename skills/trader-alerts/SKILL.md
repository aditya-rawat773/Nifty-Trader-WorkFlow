---
name: trader-alerts
description: >-
  NIFTY Price Alerts. Rings once (terminal bell plus a macOS notification) when
  NIFTY spot or a CE/PE premium crosses a level, or at a time of day (IST).
  Turns an open paper position into its four alerts in one go (premium stop,
  target, NIFTY spot stop, flat-by time). Also quotes NIFTY and any strike
  (ltp, bid, ask, OI) and says whether the NSE is open, the next open and the
  weekly expiries. Prices from Dhan's market-data API. Use when the user says
  "alert me when nifty hits", "tell me if 22700 CE drops to 120", "watch my
  stop", "remind me to square off at 3:10", "nifty price", "quote 22700 CE",
  "is the market open", or right after /trader-broker fills a paper trade.
argument-hint: "[market|quote|add|list|remove|clear|check|watch]"
---

# trader-alerts (NIFTY)

`${CLAUDE_SKILL_DIR}` is this skill's folder.

```bash
python3 "${CLAUDE_SKILL_DIR}/alerts.py" market                      # open or closed, next open, expiries
python3 "${CLAUDE_SKILL_DIR}/alerts.py" quote                       # NIFTY spot
python3 "${CLAUDE_SKILL_DIR}/alerts.py" quote 22700CE 22700PE       # nearest tradable weekly
python3 "${CLAUDE_SKILL_DIR}/alerts.py" quote 23000CE --expiry 2026-11-03
python3 "${CLAUDE_SKILL_DIR}/alerts.py" add --spot-above 22800
python3 "${CLAUDE_SKILL_DIR}/alerts.py" add --spot-below 22550 --note "PE setup"
python3 "${CLAUDE_SKILL_DIR}/alerts.py" add --premium-below 120 --contract 22700CE
python3 "${CLAUDE_SKILL_DIR}/alerts.py" add --premium-above 240 --contract 22700CE
python3 "${CLAUDE_SKILL_DIR}/alerts.py" add --at 15:10 --note "square off"
python3 "${CLAUDE_SKILL_DIR}/alerts.py" add --from-position          # every open paper position
                                                                     # (playbook: NIFTY stop, halfway/breakeven, target, 14:00)
python3 "${CLAUDE_SKILL_DIR}/alerts.py" list
python3 "${CLAUDE_SKILL_DIR}/alerts.py" remove 22700CE-1
python3 "${CLAUDE_SKILL_DIR}/alerts.py" clear [--rung-only]
python3 "${CLAUDE_SKILL_DIR}/alerts.py" check                       # one pass
python3 "${CLAUDE_SKILL_DIR}/alerts.py" watch --every 60 --until 15:30   # run in the background
```

Contracts are written `22700CE` / `22700PE`; without `--expiry` they resolve to
the expiry an entry would buy today (nearest weekly, the next one on expiry day).

## How it rings

- Each alert rings once, then stays in the list as rung.
- Price alerts use the last traded price, checked only while the NSE is open;
  one Dhan request covers NIFTY and every contract (1 request per second limit).
- Time alerts ring on their day once the IST time has passed. A time already
  past today moves to the next trading day.
- Alerts only tell. To have paper positions closed at their stop or target,
  run `paper.py manage --watch` from `/trader-broker`.

## Files

| file | what |
| --- | --- |
| `~/dayT/trader/alerts.json` | the alerts and when each rang |
| `~/dayT/trader/ledger.json` | open paper positions, for `--from-position` |
| `~/dayT/trader/config.json` | `notify` (macOS notifications, default true) |

## Rules for Claude

- Read-only data; nothing here trades. NIFTY 50 index options only.
- `watch` blocks until every alert rings or `--until`: run it in the background.
