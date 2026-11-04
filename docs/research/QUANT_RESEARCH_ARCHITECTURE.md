# Quant research architecture

The research package extends this repository in offline mode. `data.py` checks the Dhan archives and exchange-session manifest. `levels.py` reuses the repository's pivot implementation. `strategy.py` turns closed spot candles into signals. `execution.py` uses identified options evidence, the shared charge formula and the existing paper risk checker. `statistics.py` scores the resulting trade and session streams. The runner records the dataset, source and configuration checksums and calls the specialist review workflow. The existing dashboard reads the saved records and replay frames.

Dataset evidence is local JSON. No trading endpoint, scheduler, background agent, network ingestion job or paper ledger participates in a research run. The only shared code change adds an optional archived session to the pure risk function for replay orders.

## Run a comparison

```bash
python3 -m quant_research.experiments.runner \
  --strategy LIQUIDITY_SWEEP_SR_V1 --period-months 24 --target-r 2 --mode walk_forward \
  --spot /path/to/nifty5m.json --sessions /path/to/nse-sessions.json \
  --options /path/to/dhan-option-archive.json --replay-day 2026-11-03
```

The requested command also runs without explicit paths. It looks for the repository's research spot cache or the existing main clone's spot archive, plus the recent Dhan spot cache when present. It uses the checked-in NSE calendar by default. Exit 2 means the run wrote a record with blocking evidence gaps. Exit 1 means input or artifact processing failed. Results default to the ignored directory `research/data/quant-experiments`. Pass `--output` to use a separate store. The records are write-once through the application and hash-checked on reads. Local filesystem owners retain normal access, so this is not external tamper-proof storage.

`--execution candles`, `--stop-model FIXED_PREMIUM_STOP`, `--zone-pools`, and `--role-flip` produce separate experiment IDs. `--screen-spot` reports signal counts without implying option P&L. `--sensitivity` records all six predefined one-at-a-time perturbations. It does not select parameters.

## Input contract

- Spot accepts the existing `[[timestamp, open, high, low, close], …]` Dhan rows or the operational cache's `{"bars": [...]}` wrapper. Multiple `--spot` paths can supply adjacent coverage. Exact duplicate values across files are accepted. Conflicts are flagged.
- Calendar is an explicit exchange-sourced JSON manifest with `source`, `coverage_start`, `coverage_end` and `sessions`, whose explicit rows are `[date, opens, closes]`. The bundled manifest uses weekday hours plus sourced closures and overrides. Include warm-up sessions and extend through candidate expiries. A missing row cannot be independently distinguished from a holiday, so the calendar must be sourced and reviewed.
- Options is a normalized Dhan v2 archive with `source: "Dhan v2"`, `contracts`, `quotes` and optional `candles`. Contract rows contain `security_id`, `side`, `strike`, `expiry`, `lot`, `known_at`, `valid_until` and optional `tick`, `underlying`, `segment`, `instrument`. A Dhan manifest also declares `master_coverage: [start, end]` for dates with complete listed-strike and expiry snapshots. A contract version must cover the decision and fill times. Quotes contain `security_id`, `event_at`, `available_at`, `bid`, `ask`, `bid_qty`, `ask_qty`. Option candle rows are `[security_id, start, open, high, low, close, volume]`. `source: "synthetic"` explicitly labels fixtures.
- ISO timestamps without offsets represent IST. Offset timestamps are converted to IST. Spot bars are treated as available at their five-minute close because the compact archive has no separate availability field.
