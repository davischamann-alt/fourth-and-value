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
| E-002 | 2026-12-06 | Extra data on bowl matchups between teams that rarely meet improves the projection | Blend + k × each of: conference strength from non-conference games, distance to the site, common opponents, a coaching change before the bowl | RMSE against results in bowls | No feature had a reliable effect on 2023–2024, and none helped on 2025. The miss in bowls is information the market has: Blend misses bowls outside the playoff by 17.25 points, the closing line by 15.65 | **Keep bowl projections as they are** (all four failed rules 1 and 2) |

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

## E-002: Bowl matchups between teams that rarely meet

**Registered December 6, 2026, before any of these tests were run.** Checked beforehand: which data exist (CollegeFootballData's bowl games, lines, venues and coaching records), not any results with them. Already known since October, and the reason bowls outside the playoff are labeled Check the news: in 2023–2025, picks in those bowls made at the opener went 42% for FPI and 47% for Blend (109 games), while playoff games went 60–68%.

**Why.** Bowls match teams that rarely or never meet, usually from different conferences (Iowa against Auburn, say), at sites called neutral. The ratings put every team on one scale, but the links between conferences are a few non-conference games each fall. The question: is there extra data on such matchups that makes the projection better?

**Data.** The 134 FBS bowl and playoff games of 2023–2025 from CollegeFootballData, with their opening and closing lines. Each projection uses only what was known before the game: adjusted points fit on every earlier game, ESPN FPI from the newest snapshot taken before kickoff, and Efficiency and Success rate from the regular season with the scales fit on 2023–2024 (as `research/scorecard.py` does). Blend is their average, as on the site. Neutral sites get no home field; playoff games on a campus get 3.0. Choose on the 2023–2024 bowls, validate on 2025's, and hold out 2026's, graded once they're played in January 2027.

**First, diagnostics (no decision attached).** For bowls outside the playoff and playoff games separately, against the regular season (weeks 3 and later, 2023–2025): RMSE of each projection and of the opening and closing lines; Blend's 1.5+ picks made at the opener (record there, CLV to the close); and how far the line moves from the opener to the close.

**Tests.** Four kinds of extra data. Each becomes a variant, Blend + k × feature, with k fit by least squares without a constant on the 2023–2024 bowls (the designated home team at a neutral site is paperwork, so there's no home edge to fit). Each feature is signed toward the home team.

1. **Conference strength from non-conference games.** For each conference, the average amount its teams beat Blend's end-of-regular-season projection in that season's regular-season games against FBS teams from other conferences. Independents count as one group. Feature: the home team's conference figure minus the away team's. Expected sign: positive.
2. **Distance to the site.** Great-circle miles from each team's home stadium (where it played most of its home games that season) to the venue. Feature: log2((away miles + 100) / (home miles + 100)), positive when the site is nearer the home team. Expected sign: positive (more fans in the stands). Neutral sites only; fit on the bowls plus the backtest's neutral-site regular-season games (conference championships and the like) from 2023–2024, the same question with more games.
3. **Common opponents.** For bowls whose teams both played the same FBS team in the regular season: the average, over those opponents, of team A's margin against the opponent minus team B's, with 3.0 points taken off each home margin and added to each road margin. Variant: Blend + k × (common-opponent margin − Blend); games without a common opponent are unchanged. Coverage is reported.
4. **A coaching change before the bowl.** A team counts as changed when CollegeFootballData's coaching records list a coach for it that season whose games are no more than the team's postseason games (an interim or new coach named after the regular season). Feature: +1 when the away team changed, −1 when the home team did. Expected sign: positive. About 4–8 bowl teams a season, so only a large effect can show.

**Not tested.** *Head-to-head history:* teams that rarely meet last played years or decades earlier, with different players and coaches, so there's no reason to expect it to predict anything. *Opt-outs and transfers:* there's no historical record of who sat out to test with. The market prices them, which is why the label exists.

**Primary metric:** RMSE against results in bowls, compared game by game. **Also reported:** RMSE against the closing line (does the market already price the feature?), and Blend's 1.5+ picks made at the opener (record there and CLV to the close).

**Decision rule (set now).** A feature goes into bowl projections only if all three hold:
1. On 2023–2024, k has the expected sign and its 95% margin of error excludes zero.
2. On 2025, the 2023–2024 k lowers RMSE against results, and CLV of picks made at the opener isn't lower by more than its margin of error.
3. On the 2026 bowls, once played, RMSE against results isn't higher.

Four features are tested at once, so one may pass rule 1 by chance about one time in five; rules 2 and 3 are the check. Under the no-mid-season-changes rule nothing changes for the 2026 bowls: a feature that passes goes into the 2027 model. Showing any of this data on game pages as context doesn't change projections and doesn't depend on the result.

**Result** (December 6, 2026; `python research/bowls.py`). All 134 games were rebuilt (42 in 2023, 46 in 2024, 46 in 2025; 25 playoff games; 125 with a real opener).

*Diagnostics, 2023–2025.* RMSE against results; picks are Blend's 1.5+ picks made at the opener, graded there:

| Games | Blend | Closing line | Opener | Picks at the opener | CLV to the close | Line move, opener to close |
| --- | --- | --- | --- | --- | --- | --- |
| Regular season, weeks 3+ (1,979) | 15.88 | 15.28 | 15.37 | 763–646 (54.2% ±2.6) | +0.69 | 1.56 points |
| Bowls outside the playoff (109) | **17.25** | 15.65 | 15.69 | 34–38 (47.2% ±11.5) | +0.43 | 1.98 points |
| Playoff games (25) | 13.51 | 13.98 | 14.01 | 15–6 (71.4% ±19.3) | +0.43 | 1.14 points |

In bowls outside the playoff every projection misses by 17.4–17.8 points (FPI 17.38, Efficiency 17.79, Success rate 17.40, adjusted points 17.56), against 15.65 for the closing line. That gap, 1.6 points, is 0.6 in the regular season. The opener (15.69) is nearly as close as the closing line, so the market knows most of what the model doesn't when bowl lines first come out: opt-outs, coaching changes, motivation. Playoff games show no gap, in 25 games.

*Tests.* k is fit on 2023–2024; each RMSE is Blend → Blend + k × feature:

| Test | Games with the feature | k, 2023–2024 | RMSE 2023–2024 | RMSE 2025 | Picks' CLV 2025 | Rule 1 | Rule 2 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1. Conference strength | 128 of 134 | +0.64 (±0.85) | 17.25 → 17.04 | 15.31 → 15.36 | +0.47 → +0.10 (−0.37 ±0.72) | Fails | Fails |
| 2. Distance to the site | 120, plus 60 neutral-site regular-season games | −0.97 (±2.13), the wrong sign | 17.25 → 17.35 | 15.31 → 15.41 | +0.47 → +0.58 | Fails | Fails |
| 3. Common opponents | 67 (43 with only one) | −0.08 (±0.31), the wrong sign | 17.25 → 17.22 | 15.31 → 15.54 | +0.47 → +0.48 | Fails | Fails |
| 4. Coaching change | 22 team-games, only 7 in 2023–2024 | +12.2 (±12.6) | 17.25 → 16.91 | 15.31 → 16.10 | +0.47 → +0.71 | Fails | Fails |

- **Conference strength.** The figures are large: SEC teams beat Blend's end-of-season numbers by 4.0–7.2 points a game against other conferences in 2023–2025 (2026 so far: +11.1), and Mid-American teams fell short by 5.4–6.9 (2026: −8.0). Most of that is Blend understating big margins (Observations, below): power-conference teams are usually heavy favorites in those games. Bowls are mostly close matchups, and it didn't carry over.
- **Distance.** The nearer team did no better than projected; if anything a little worse.
- **Common opponents.** Half the bowls had at least one, mostly just one. Comparing scores against them added nothing to ratings that already include those games.
- **Coaching changes.** Too few in 2023–2024 to fit (the 2023–2024 k made 2025 worse). Across all three seasons, outside the registered test: the 22 teams with an interim or new coach did 5.9 points worse than Blend projected (±5.5), but the closing line already had them 3.1 points lower (±2.4), and against the closing line they were within noise (−2.8 ±5.0). Most of that was in the opener; by the close the line moved 0.8 points more against them (±1.2). The market prices coaching changes.

**Decision: keep bowl projections as they are**, and keep the Check the news label on bowls outside the playoff. Rule 3 doesn't come up. Don't retest distance or common opponents without a new idea. Coaching changes are worth another look once the 2026 and 2027 bowls double the cases.

`python research/bowls.py` also lists this season's bowls with all four kinds of data as each matchup is set: context only, not a projection change.

---

## Observations (not experiments)

Things seen while building or checking the tools. They weren't registered first, and the holdout has already been looked at, so none of them can be adopted on this evidence. Each needs its own registered test with a new reason, or new data such as the 2027 season.

- **Blend understates margins** (December 6, 2026, found while checking E-002's conference figures). Each part is calibrated on its own: regressing final margins on FPI, Efficiency or Success rate gives a slope of about 1.0 in every split, as it does for the closing line. On Blend, their average, the slope is 1.14 (±0.08) on 2023–2024, 1.21 (±0.12) on 2025 and 1.09 (±0.12) on 2026. Each part is scaled to fit on its own; their average is less noisy than any of them, so it should be stretched, and isn't. In the regular season, favorites projected to win by 21+ beat Blend by 4.1 points on average, and power-conference teams (ACC, Big 12, Big Ten, SEC, and the 2023 Pac-12) beat it by 6.1 (±2.7) against FBS teams outside the power conferences, independents included, in weeks 3 and later (11.0 ±3.7 when projected to win by 14+). It would matter most for edges and cover chances on big spreads. This belongs with Workstream E7 (Blend weights): register a test before changing anything.
- **Blend without Success rate** (November 29, 2026, `--variant blend_fpi_eff`, run as a demo of the scorecard). Blend as it was before November 10 (FPI and Efficiency) missed by less than today's Blend: RMSE −0.10 on 2023–2025 (margin −0.19 to −0.01) and −0.13 on 2026. CLV and hit rates showed no clear difference. Success rate was added on November 10 on hit rates at the opener and the close; it may be costing accuracy.
