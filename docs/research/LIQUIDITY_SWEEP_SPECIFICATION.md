# Liquidity sweep specification

Baseline pools are prior-day highs and lows and confirmed intraday five-minute pivots. Pools are separate from zones, session-scoped and eligible only when their availability precedes the sweep candle's opening. An exact timestamp tie is ineligible. A one-point penetration consumes a pool whether price reclaims it or breaks through. A reclaim at the same close creates a CE candidate below a low or a PE candidate above a high.

Confirmation requires a strict close past the sweep's opposite extreme within two subsequent candles. Invalidation through the sweep extreme takes precedence over confirmation in the same candle. Opposing unresolved candidates are rejected. Multiple confirmations in one candle produce a single signal, prioritizing a prior-day pool, then stable ID. Stops sit one point outside the sweep extreme.

| Variant | Independent filter |
| --- | --- |
| LS-001 | Baseline |
| LS-002 | Independently sourced same-side zone within five points of the pool and near the sweep range |
| LS-003 | Same confluence with a 15- or 60-minute zone |
| LS-004 | Same confluence with a pre-sweep strength score of at least three |
| LS-005 | Pre-sweep opposing-zone clearance measured from confirmation close is at least 2× the spot stop distance |

A zone sourced only from the swept level cannot supply independent confluence. LS-005 uses spot distance as a clearance screen. Its exit is still set in option-premium terms. The optional role-flip run requires a matching zone reversal between the sweep and confirmation. The separate opt-in zone-pool rule requires an active zone with two independent reactions and publishes its far boundary.

## Proposed extensions around the same liquidity map

The [liquidity-led breakout, pullback and reversal theory](BREAKOUT_PULLBACK_REVERSAL_THEORY.md)
describes additional research paths from a known BSL or SSL pool: accepted breaks,
held retests, a fresh opposite-side sweep during a retest, and later failed-break
reversals. A consumed pool remains consumed; later observations refer to its
episode record rather than publishing it again as fresh liquidity. These are
experimental hypotheses with an [opt-in version-1 implementation](LIQUIDITY_PATTERN_IMPLEMENTATION.md).
The LS engine, filters and signal rules above are unchanged; these families have
their own LP names, rules and observation records.
