# Full liquidity retest — 2026-11-06

Retrospective Dhan NIFTY spot replay; next-open entries, original structure stops, 2R targets and 15:15 exit.
Stop-first candle logic. No option fills or rupee P&L. Times are IST.

| Confirmation | Family | Side | Pools | Entry | Stop | 2R target | Outcome | Exit candle | Spot R | Combined |
|---|---|---|---:|---:|---:|---:|---|---|---:|---|
| 09:55 | LP-BREAKOUT | CE | 1 | 24,662.85 | 24,562.05 | 24,864.45 | target | 14:30–14:35 | +2.00 | taken |
| 11:00 | LP-BREAKOUT | PE | 1 | 24,591.35 | 24,637.70 | 24,498.65 | stop | 12:10–12:15 | -1.00 | position_open_until_14:35 |
| 12:00 | LS-SWEEP | CE | 1 | 24,622.35 | 24,580.80 | 24,705.45 | stop | 12:00–12:05 | -1.00 | position_open_until_14:35 |
| 12:20 | LP-BREAKOUT | CE | 2 | 24,667.55 | 24,603.65 | 24,795.35 | target | 13:45–13:50 | +2.00 | position_open_until_14:35 |
| 12:25 | LP-BREAKOUT | CE | 1 | 24,676.05 | 24,647.60 | 24,732.95 | stop | 13:00–13:05 | -1.00 | position_open_until_14:35 |
| 12:55 | LS-SWEEP | PE | 1 | 24,678.45 | 24,703.05 | 24,629.25 | stop | 13:10–13:15 | -1.00 | position_open_until_14:35 |
| 13:20 | LP-BREAKOUT | CE | 3 | 24,746.55 | 24,673.20 | 24,893.25 | target | 14:55–15:00 | +2.00 | position_open_until_14:35 |
| 14:40 | LP-BREAKOUT | CE | 1 | 24,863.35 | 24,818.20 | 24,953.65 | time | 15:10–15:15 | +1.67 | taken |
| 15:00 | LP-BREAKOUT | CE | 1 | 24,873.85 | 24,867.80 | 24,885.95 | target | 15:00–15:05 | +2.00 | position_open_until_15:15 |

## Independent family inventory — may overlap

| Family | Unique groups | Outcomes | Sum spot R | Sum stress R |
|---|---:|---|---:|---:|
| LS-SWEEP | 2 | {'stop': 2} | -2.00 | -2.64 |
| LP-BREAKOUT | 7 | {'target': 4, 'stop': 2, 'time': 1} | +7.67 | +4.86 |
| LP-PULLBACK | 0 | {} | +0.00 | +0.00 |
| LP-SWEPT-PULLBACK | 0 | {} | +0.00 | +0.00 |
| LP-REVERSAL | 0 | {} | +0.00 | +0.00 |

## Illustrative combined stream — one position at a time

2 accepted groups; {'target': 1, 'time': 1}; spot +3.67R; stress +3.36R.

Stress subtracts two basis points of entry price per leg, divided by spot risk. It is a fixed spot sensitivity assumption, not actual option costs.
The inventory includes overlapping counterfactuals; its sum is not a portfolio return. The combined stream has no option risk gates or daily trade cap and is not an enabled trading policy.
One already-inspected session cannot validate an edge. No thresholds were selected from these outcomes and the prospective directional-close study was not scored.

Source: bbff451d15bc69278b5bf07164d976c4287557c8. Plan: research/LIQUIDITY-SESSION-RETEST-PLAN.md.

## Paper-rule comparison

The illustrative combined stream did not apply the paper workflow's 40-point
stop cap. Its 09:55 entry risk was 100.80 spot points and its 14:40 entry risk
was 45.15 points. Both exceed that cap. The +3.67R combined result is therefore
not a result under the current paper-rule limits. No alternative cap was fitted
or evaluated after seeing the outcomes.

## Reproduction and verification

Assumptions were committed at `ee3882f` before this retest's new-model outcomes.
The reproducible runner was committed at `bbff451`; 167 offline tests passed,
including next-open pricing, duplicate grouping, overlap, same-close re-entry
and stop-first ambiguity. The strategy rules remain those from `9fdbf14`.

Detailed JSON with data/source checksums is saved locally in the git-ignored
`research/data/quant-session-retests/2026-11-06/retest.json`. The plan and runner
are committed; data snapshots are local Dhan evidence.

Detailed JSON SHA-256: `ba3e4ec2a753cf59122915894cd1de47aa21710d30334752dfe84f9da7a42076`.
