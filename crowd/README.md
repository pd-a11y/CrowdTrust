# crowd/ — Reputation engine, dynamic entropy, crowd simulator (F6, F7, F12)

Owner: Crowd and Reputation Lead. Milestones 006 and 011.

- **Trust Index.** TI = (1 − w)·M + w·crowd, with w = g(n_eff)·(1 − e²) and g = n_eff / (n_eff + k). The simulation sets k. When g jumps from 0 to 1 at 50 votes and every vote weighs the same, this reduces to QTrust's formula.
- **Reputation.** (r + 1) / (r + s + 2), updated when a fact-check is published, counting only votes cast before it.
- **Simulator.** Virtual voters under three attacks: coordinated vote brigading, building reputation before attacking, and mass new accounts.
