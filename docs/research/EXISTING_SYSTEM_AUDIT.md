# Existing system audit

Audited source baseline `700448e` on 4 November 2026. Dashboard source was inspected separately at `da5a6e9` in the local `dev/dashboard` worktree.

| Area | Existing implementation | Research decision |
| --- | --- | --- |
| Python | Standard-library scripts under `skills/trader-*` with shared `lib/niftyopt.py` | Add a research-only package in this repository. |
| Dhan | Allowlisted market-data client, intraday/daily OHLC, current chain, expiry list, LTP and quotes, instrument master and rolling options cache | Keep historical replay offline. Normalize explicit archives and retain source provenance. |
| Spot | Compact five-minute Dhan rows, grouped by session in `research/backtest.py`. Main archive spans 1 Mar 2024 to 22 Oct 2026. The newer operational cache overlaps it. | Use stricter checks against a separately sourced exchange session calendar. Never infer holidays from missing rows. |
| Historical options | `niftyopt.rolling`, `rolling_strike_bars` and `timemachine.py` use rolling strike candles. Local operational cache has 2,013 files, 1,792 day files. | Verify identity, historical listing, lot and expiry independently. Candle volume, IV, OI and strike fields cannot establish historical executable bid/ask or order-book depth. |
| Current options | Chain includes volume, OI, IV, Greeks and top-of-book; marketfeed quotes can expose depth. Current snapshots and master cache are for operational use. | A recent snapshot cannot reconstruct a historical chain. |
| S/R and liquidity | `ta.py` and `analyze.py` produce swings and confluence. `sweep.py` maps pools, zones and sweeps. `mtf.py` supports higher-timeframe levels. `level.py` handles a named level. | Keep their frozen semantics separate. Research needs a bar-by-bar availability timeline, separate pool identity and time-versioned zones. |
| Strategy and backtests | ORB, playbook, frozen sweep, recall, bias, grid, level and option studies. Existing spot and candle execution paths use strategy-specific assumptions. | Reuse the shared cost calculation. A new chronological replay loop is needed to coordinate timestamped spot, contract and execution events. |
| Risk and execution | `trader-risk/check.py` exposes a pure paper order checker and its CLI records verdicts. `paper.py` manages the user-approved paper ledger. | Reuse the deterministic checker with a research-only in-memory ledger and explicit historical-session override. Add portfolio and evidence gates. |
| Storage and transport | Local JSON files, filesystem caches, subprocesses and scheduled jobs. No research database, message bus or experiment registry. | Store content-addressed local experiment records. |
| Agent orchestration | Skill instructions guide operational agents. No typed research workflow or independent experiment review registry. | Add specialist roles with explicit capabilities and an independent review boundary. |
| Dashboard | Plain HTML/JavaScript and local Python HTTP server on `dev/dashboard`. This checkout has no dashboard files. | Integrate into that source without touching the installed LaunchAgent or dashboard. |
| Tests and CI | Offline unittest suite with recorded Dhan responses, no CI configuration in this checkout. | Extend offline tests and use synthetic execution cases. |

The machine paths and dashboard branch in the project instructions refer to multiple local clones. This checkout is separate from the installed workflow. Existing research and grid selection overlap the proposed evaluation period, including most of the nominal holdout.
