# Pre-registered search for an option-buyer edge on NIFTY

**Status: FROZEN 2026-10-27**, on the user's go-ahead, before running any test below. Nothing here changes because of a result.

## Why a new search, and what is excluded

ORB, the playbook's Setups A and B (PDH/PDL breakout and trap, at bodies and at wicks), and the ICT checklist's sweep idea are already covered (PLAN.md, RESULTS.md). None of them is distinguishable from zero after costs. This search tests only ideas that have a stated reason to work *for an option buyer*:

- **A buyer pays for implied volatility.** Index options usually price more movement than is realised, so buying them costs money on average before any direction call. An edge has to beat that, theta, the spread and charges.
- **Hypotheses are capped at three variants.** About ten variants have been tried so far, so the pass bar below is stricter than PLAN.md's.

## Data

- NIFTY index 5-min bars: `data/nifty5m.json`, 1 Mar 2024 – 22 Oct 2026 (654 sessions).
- Real option premiums: Dhan rolling ATM weekly bars with IV (`niftyopt.rolling`). Cached so far for 21 Jul – 22 Oct 2026 only. Backfill to Mar 2024 is needed for H1 and for a fair option test of H2. Whether Dhan's history goes back that far is not yet checked (token expired 24 Oct).

## Periods

The ideas below were not built on any of this data, so the split is in halves by time, not around a playbook date.

| half | dates | sessions |
| --- | --- | --- |
| A | 1 Mar 2024 – 30 Jun 2025 | ~330 |
| B | 1 Jul 2025 – 22 Oct 2026 | ~324 |

Regime notes, reported but not used as filters: SEBI's weekly-expiry and lot-size changes (Nov 2024), and the Tuesday expiry (from 1 Sep 2025).

## H1. Volatility timing: are long options ever cheap?

**Idea.** On days when implied vol is low against recently realised vol, the market may underprice the day's move, so holding options costs less or even pays. If so, those are the only days a buyer should trade, whatever the direction method.

**Measurement (not a trade).** Each session:

- **Entry, 09:30.** At the close of the 09:25 bar, buy the ATM CE and the ATM PE: nearest weekly, or the next weekly on expiry day. Each fills at the bar close + 0.3%.
- **Exit, 15:15.** Sell both at the 15:10 bar's close − 0.3%.
- **Long-option carry** = (CE P&L + PE P&L) / 2 per 65-qty lot, after ₹84 per leg round trip. This is what simply holding options costs that day.

**Cheapness ratio** = ATM IV at 09:30 (the mean of the CE and PE `iv`) ÷ RV.

- **RV** is the annualised realised vol of the prior 10 sessions' 5-min close-to-close returns. Overnight gaps are excluded.
- **Terciles** come from that session's ratio against all prior sessions' ratios, with at least 60 prior sessions. There is no lookahead.

**Prediction.** Carry in the cheapest tercile > 0, and > carry in the dearest tercile.

**Pass.**

- Cheapest-tercile mean carry > 0 with t ≥ 2 in half A *and* in half B, separately.
- The cheap-minus-dear difference is > 0 in both halves.

**Needs** option backfill. Without it, H1 cannot be tested and is reported as such.

## H2. Intraday momentum into the close

**Idea.** The first half-hour's return, including the overnight gap, predicts the last half-hour's direction. This is documented for US index ETFs: Gao, Han, Li & Zhou, "Market Intraday Momentum", *Journal of Financial Economics*, 2018. The usual explanation is late-day hedging and rebalancing flows.

**Rule.**

- r1 = (NIFTY at 09:45 − previous session close) / previous close, using the 09:40 bar's close.
- At 15:00 (the 14:55 bar's close), buy the ATM CE if r1 > 0 and the ATM PE if r1 < 0. Use the nearest weekly, or the next weekly on expiry day.
- Exit at the 15:25 bar's close. No stop, no target, one trade a day.
- **H2b** (the only variant): as H2, but only when |r1| is above the median of the prior 60 sessions' |r1|.

**Spot mode.** The signed NIFTY move 15:00 → 15:30 in index points, with t on the mean.

**Option mode.** Real premiums, + 0.3% in and − 0.3% out, ₹84 per round trip, ₹ per lot.

**Pass.**

- Spot mean > 0 with t ≥ 2 in half A *and* in half B, separately.
- Option-mode mean ₹/lot after charges > 0, with t ≥ 2 if the premium window covers at least 12 months. A shorter window is reported with its dates and cannot pass.

**Expected size, written before testing.** A US-sized effect would be a few NIFTY points. At 0.5 delta that is about ₹100–150 per lot, against roughly ₹84 in charges plus ~₹60 of spread. So it may be real in spot and still lose in options. The option test decides.

**Practical note.** It needs entries at 15:00 and an exit at 15:25, which is outside the current rules (entry window, flat 15:15). Config is not changed unless H2 passes.

## H3. Analog odds as an entry filter (forward only)

`/trader-analysis`'s analog odds are the only signal with validated skill: Brier +2.3%, CI +0.9 to +3.7%. Their validation already used Mar–Oct 2026, so there is no clean historical period left to test them as a trade filter. If run, H3 is a forward paper test only: log the odds at every paper entry for 40 trades, then compare outcomes when the odds favour the direction against when they don't. Lower priority than H1 and H2.

## Amendment 1 (2026-10-27, before any full H1 run)

This was found from index data alone, with no option outcome seen. Dhan serves only ATM ±10 strikes. On 5 sessions NIFTY moved 10–13 strikes from the 09:30 ATM by 15:15: 4 and 5 Jun 2024, 17 Apr 2025, 15 May 2025 and 2 Apr 2026. Skipping those days would drop exactly the sessions where long options pay most, which biases H1 against the buyer.

- **Pricing rule.** A leg whose 15:15 bar is missing because its strike is beyond Dhan's ATM ±10 is priced at intrinsic, from the NIFTY 15:10 bar's close, if it is in the money. If it is out of the money it is priced at 0.05. Either way, less 0.3% and the ₹84.
- **Reporting.** Those days are listed by date, and the verdict is given with them and without them. H1 passes only if both versions pass.
- **Context breakdown.** Carry by days to expiry is also reported. It is not judged, but a "cheap" tercile could otherwise just be one expiry day in disguise.

## What a pass leads to

A pass is not "it works". It means 30 forward paper trades with the rule frozen, judged against the backtest's mean and CI. Only after that is it treated as real.

A fail is final for that idea: no retuning of thresholds, times or strikes.
