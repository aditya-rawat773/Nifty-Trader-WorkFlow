# Quant 2R target-hit diagnostic

Recorded 4 November 2026. The August–October replay covers 62 regular NSE sessions and 105 confirmations under the Quant rules at `20813d0`. The data comes from the Dhan five-minute NIFTY spot archive and cache. The confirmation window is 09:30–15:00 IST. The 2R target is measured from the entry reference to the original structure stop, with stop precedence on an ambiguous bar and timed exits at 15:15. Stops and timed exits count in the hit-rate denominator.

| Baseline slice | Confirmed | Hit 2R | Hit stop | Timed exit | Hit rate | 95% interval |
|---|---:|---:|---:|---:|---:|---:|
| All | 105 | 29 | 53 | 23 | 27.6% | 21.8–33.0% |
| CE | 63 | 22 | 29 | 12 | 34.9% | 27.9–42.3% |
| PE | 42 | 7 | 24 | 11 | 16.7% | 5.3–28.6% |
| 09:30–10:59 IST | 13 | 4 | 6 | 3 | 30.8% | 7.1–56.3% |
| 11:00–12:59 IST | 38 | 15 | 20 | 3 | 39.5% | 27.8–51.4% |
| 13:00–15:00 IST | 54 | 10 | 27 | 17 | 18.5% | 8.6–29.8% |

Intervals use 5,000 circular bootstrap resamples of five consecutive sessions. The seed is 20261104 and sessions with no matching signals stay in the resampling frame. These are descriptive intervals from inspected data, with no adjustment for selecting a subgroup. The five subgroup rows are two separate views of the same confirmations.

Using the next candle's opening price for each of the same 105 signals produced 28 targets, 53 stops and 24 timed exits. The hit rate was **26.7%**, with a 95% interval of **20.2–33.0%**. Three outcomes changed. One stop became a target, one target became a timed exit, and one target became a stop. The structure stops and 15:15 cut remained in force. These spot results do not measure executable option returns.

PE and afternoon confirmations account for much of the observed shortfall. The strongest time slice came in at 15 of 38, or 39.5%, with wide uncertainty. Selecting a time or direction rule from those inspected results would require fresh validation. [White, A Reality Check for Data Snooping](https://doi.org/10.1111%2F1468-0262.00152)

The prospective directional-close study now requires at least **40% observed 2R hits** before advancing to a separate option-quote study, alongside its original minimum sample, paired spot improvement, and stress criteria. The runner also reports whether the lower interval endpoint supports a 40% minimum. The operational rules have no changes from this diagnostic.
