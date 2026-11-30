# Experiment registry

Every model experiment, registered before its results are seen, with the result and the decision, passes and failures alike (the 2027 offseason plan, §5). The rules:

- One change at a time.
- Choose on 2023–2024, validate on 2025, hold out 2026. The backtest's FPI history is reliable from 2023.
- Report line value (CLV) at the opener and the close, hit rate, RMSE and 95% margins of error.
- Record failures. Don't retest an idea without a new reason.
- No mid-season model changes: anything adopted goes into the 2027 model, frozen July 1, 2027.

## How to run an experiment

1. **Register it here first.** Add a row and a section with the hypothesis, the change, the primary metric and the decision rule. Commit it before running anything, so git shows the rule came first.
2. **Add the change as a variant** in `research/scorecard.py` (the `VARIANTS` list): a function that takes the backtest rows and returns its projection for each game.
3. **Run** `python research/scorecard.py --variant NAME`. It grades the variant against the baseline on every split, gives each difference a 95% margin of error (by resampling games, paired, so both are graded on the same games), and checks the plan's ship rule.
4. **Record the result and the decision here**, pass or fail.

`python research/scorecard.py` on its own prints the baseline: every projection, spreads and totals, by split. The backtest is replayed once a day (under a minute when the saved copies are fresh) and cached in `data/research/`.

## Experiments

| ID | Registered | Hypothesis | Change tested | Primary metric | Result | Decision |
| --- | --- | --- | --- | --- | --- | --- |
| E-001 | 2026-11-29 | The fixed 3.0-point home field is miscalibrated | Home field 2.0, 2.5, 3.0, 3.5, 4.0 | CLV, opener to close, of Blend's 1.5+ picks made at the opener | Home edge 2023–2025: +2.81 ±0.70 points. Picks barely move with home field; 2.0 had the most line value on 2023–2024 but was worse on both guardrails | **Keep 3.0** (failed rules 1, 2 and 4) |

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

**Result** (November 29, 2026; `python research/hfa_audit.py`):

*The home edge each season.* This is the final margin minus each projection without home field, for non-neutral games, ±95%:

| Season | FPI | Adjusted points | Efficiency | Success rate | What the closing line prices, against FPI |
| --- | --- | --- | --- | --- | --- |
| 2023 | +2.08 (±1.22) | +2.43 (±1.28) | +2.47 (±1.30) | +2.51 (±1.33) | +2.36 (±0.27) |
| 2024 | +3.15 (±1.21) | +3.48 (±1.28) | +3.64 (±1.31) | +3.56 (±1.32) | +2.13 (±0.27) |
| 2025 | +3.19 (±1.19) | +3.46 (±1.24) | +3.43 (±1.28) | +3.21 (±1.27) | +2.42 (±0.25) |
| 2026 | +3.04 (±1.18) | +3.04 (±1.26) | +3.09 (±1.25) | +3.07 (±1.28) | +2.70 (±0.25) |
| 2023–2025 | **+2.81 (±0.70)** | | | | +2.30 (±0.15) |

There's no sign of the home edge shrinking: 2023 was low and 2024–2026 sat near 3. The closing line prices about half a point less than the games produced, but that gap is inside the margin of error. The ratings fit's own home edge (4.06 in 2026, in `ratings.json`) runs higher because it includes the many games FBS teams play at home against FCS teams.

*Blend's 1.5+ picks made at the opener, by home field.* Each cell is the record at the opener and the CLV from the opener to the close:

| Home field | 2023–2024 (choose) | 2025 (validate) | 2026 (holdout) | Share of home picks, 2023–2024 |
| --- | --- | --- | --- | --- |
| 2.0 | 53.8%, +0.64 | 54.0%, +0.93 | 52.6%, +1.11 | 44% |
| 2.5 | 53.9%, +0.61 | 54.4%, +0.93 | 52.3%, +1.19 | 50% |
| **3.0 (now)** | **53.9%, +0.60** | **54.6%, +0.88** | **53.7%, +1.19** | 56% |
| 3.5 | 53.9%, +0.58 | 54.4%, +0.94 | 53.2%, +1.15 | 61% |
| 4.0 | 54.7%, +0.58 | 53.8%, +0.86 | 54.2%, +1.11 | 65% |

The CLV margin of error is about ±0.13 for 2023–2024 and ±0.21 for each later season. Hit rates are ±3–5 points. Changing home field mostly changes how often the model picks the home team (44% to 65%); results and line value stay flat within noise. RMSE is lowest at 3.0 in every split (2023–2024: 15.97, against 15.99 at 2.0 and 16.01 at 4.0).

*The home/away split.* At 3.0, the backtest's away picks did as well as its home picks: 54.7% and 53.3% in 2023–2024, 53.1% and 55.7% in 2025, 52.2% and 54.7% in 2026. The live log's weak away picks (54–76, docs/review-2026.md) aren't explained by home field.

**Against the decision rule:**
1. **Fails.** 2.0 has the best CLV on 2023–2024 (+0.64 against +0.60, inside the margin of error) but is worse on both guardrails: RMSE 15.99 against 15.97, and 50.6% against 51.3% at the close.
2. **Fails.** On 2025, 2.0 has more CLV (+0.93 against +0.88) but a lower hit rate at the opener (54.0% against 54.6%).
3. **Passes.** On 2026, 2.0 trails 3.0 by 0.08 on CLV, inside the ±0.21 margin.
4. **Fails.** The 2023–2025 home edge, +2.81 ±0.70, includes 3.0.

**Decision: keep home field at 3.0.** Don't retest without a new reason, such as a full season showing a home edge outside 2.1–3.5, or a per-conference or per-stadium model.

**Re-run on the scorecard** (November 29, `--variant hfa2.0`). Compared game by game, 2.0's CLV gain on 2023–2025 is +0.05 points (margin +0.00 to +0.09), just clear of zero. RMSE is worse (+0.03), and on 2026 CLV and hit rate are lower. The decision stands.

---

## Observations (not experiments)

Things seen while building or checking the tools. They weren't registered first, and the holdout has already been looked at, so none of them can be adopted on this evidence. Each needs its own registered test with a new reason, or new data such as the 2027 season.

- **Blend without Success rate** (November 29, 2026, `--variant blend_fpi_eff`, run as a demo of the scorecard). Blend as it was before November 10 (FPI and Efficiency) missed by less than today's Blend: RMSE −0.10 on 2023–2025 (margin −0.19 to −0.01) and −0.13 on 2026. CLV and hit rates showed no clear difference. Success rate was added on November 10 on hit rates at the opener and the close; it may be costing accuracy.
