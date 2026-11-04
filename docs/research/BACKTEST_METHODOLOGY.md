# Backtest methodology

Spot candles establish signals and spot-stop triggers only after their closes. At confirmation the simulator selects the earliest archived expiry with at least the next standard-length trading session remaining, then the closest available strike for the signal side. Equal ATM distances favor the lower strike and ties use security ID. Contract eligibility comes from point-in-time archived master rows.

The entry window ends one bar after confirmation. Quote entries require a strictly later market event, a quote available within the window, at most two seconds of age, a maximum 2% bid/ask spread and one full lot displayed on the ask. The simulator uses ask on entry and bid on exit, plus scenario slippage and impact rounded adversely to the contract tick. A spot stop exit waits for a quote observed strictly after the stop. A quote timestamp tied with the spot stop cannot realize a target. At 15:15 the force exit can use a quote observed at or after the cutoff through the remaining session. Short sessions send the instruction one bar before close. An unsupported exit is recorded as unresolved and suspends later entries.

Planned risk uses the spot distance from confirmation to the structure stop multiplied by an assumed 0.50 premium-point sensitivity, capped at the premium less one tick, plus estimated round-trip fees. This is a risk estimate with realized loss recorded separately. The net target is the lowest valid sell tick with estimated net profit at least twice planned risk. The fixed-premium stop is a separate experiment.

The candle path uses a later open with completed prior-bar volume evidence and estimated spread. A target requires a whole completed candle above the modeled net limit. If a stop has precedence, use the next eligible modeled open. This produces estimated candle fills, with no claim of historical quote executability.

The fee model uses the NSE combined transaction and IPFT charge of 0.03553% per side, a change in premium-sale STT from 0.10% to 0.15% on 1 April 2026, ₹20 per executed leg, ₹10 per crore SEBI turnover charge, 0.003% buy stamp and 18% GST on the applicable components. Fees are approximate because the shared formula rounds the aggregate, and brokerage assumptions are not reconciled against historical contract notes. [NSE transaction and IPFT schedule](https://nsearchives.nseindia.com/content/circulars/FA73061.pdf) · [NSE STT schedule](https://www.nseindia.in/static/products-services/equity-derivatives-securities-transaction-tax) · [Dhan pricing](https://dhan.co/pricing/)

| Scenario | Slippage per leg | Impact per leg | Candle half-spread |
| --- | ---: | ---: | ---: |
| Optimistic | 0 bps | 0 bps | 25 bps |
| Realistic | 5 bps | 5 bps | 50 bps |
| Stressed | 15 bps | 10 bps | 100 bps |
| Adverse | 30 bps | 20 bps | 150 bps |

Only realistic and stressed evidence is eligible to inform a later promotion review. Scenario penalties are fixed assumptions.
