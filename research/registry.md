# Experiment registry

Every model experiment, registered before its results are seen, with the result and the decision, passes and failures alike (the 2027 offseason plan, §5). The rules:

- One change at a time.
- Choose on 2023–2024, validate on 2025, hold out 2026. The backtest's FPI history is reliable from 2023.
- Report line value (CLV) at the opener and the close, hit rate, RMSE and 95% margins of error.
- Record failures. Don't retest an idea without a new reason.
- No mid-season model changes: anything adopted goes into the 2027 model, frozen July 1, 2027.

| ID | Registered | Hypothesis | Change tested | Primary metric | Result | Decision |
| --- | --- | --- | --- | --- | --- | --- |
| E-001 | 2026-11-29 | The fixed 3.0-point home field is miscalibrated | Home field 2.0, 2.5, 3.0, 3.5, 4.0 | CLV, opener to close, of Blend's 1.5+ picks made at the opener | pending | pending |

---

## E-001: Home-field advantage

**Registered November 29, 2026, before any results were computed.**

**Why.** Every projection adds a fixed 3.0 points for the home team at a non-neutral site (`model.HFA`, raised from 2.5 on October 25, 2026). The plan's checklist asks for an audit by season. The live log's away picks went 54–76 (41.5%) against 93–92 for home picks, though the backtest showed no such split (docs/review-2026.md).

**Tests.**
1. **The home edge each season.** For non-neutral games, the average of the final margin minus each projection without home field, for FPI, Efficiency, Success rate and Blend, with its 95% margin of error. Also the home edge the closing line prices in, measured the same way against FPI.
2. **Picks.** Replay Blend, and FPI alongside, with home field at 2.0, 2.5, 3.0, 3.5 and 4.0. The Efficiency and Success rate scales are refit for each value on the choice seasons. Picks are made at the opener with 1.5+ edges and graded there.

**Primary metric:** line value (CLV) from the opener to the close for Blend's 1.5+ picks made at the opener, with their hit rate at the opener alongside. **Guardrails:** RMSE against results (all games) and hit rate at the close must not get worse.

**Decision rule (set now).** Change home field for 2027 only if all four hold:
1. On 2023–2024, a value other than 3.0 has the best primary metric and isn't worse on the guardrails.
2. On 2025, that value beats 3.0 in the same direction: CLV and hit rate at the opener not worse.
3. On 2026, it doesn't contradict: not worse than 3.0 on CLV by more than the margin of error.
4. The estimated home edge across 2023–2025 differs from 3.0 by more than its margin of error.

Otherwise keep 3.0. Either way, nothing changes before the 2027 season.

**Result:** pending.
