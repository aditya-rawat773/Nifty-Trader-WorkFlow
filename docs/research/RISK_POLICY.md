# Research risk policy

Each variant and execution scenario receives its own ₹150,000 reference portfolio for a like-for-like comparison. The same deterministic policy applies to all of its entries. Only one NIFTY option lot and one simultaneous position are allowed. Orders requiring a partial fill are rejected. There is no sizing up or scaling into positions.

| Gate | Limit |
| --- | ---: |
| Estimated net loss per trade | ₹750 |
| Daily realized losses plus proposed risk | ₹3,000 |
| Concurrent planned risk | ₹1,500 |
| Entries per session | 3 |
| Consecutive losing trades in the session | 2 |

The existing pure risk checker also verifies scope, lot size, premium outlay, cash, time and duplicate orders using an in-memory replay ledger. The dated session override applies to replay orders only. The deterministic research layer adds gross realized-loss budgeting, the concurrency rule and suspension. Emergency suspension blocks new entries at the specified timestamp and sends an exit instruction for any open position. Realized loss can exceed the estimate because the option may gap or lack depth.

The research portfolios are independent counterfactuals. The runner does not trade all five variants together as one combined strategy. The existing paper workflow still uses its user-approved ticket chain.
