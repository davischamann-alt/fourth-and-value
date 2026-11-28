# 2026 Review: what the forward test says

**Date:** November 28, 2026 (games through November 27) · **Item 2 of the 2027 offseason plan's first-two-weeks checklist**

**Data:** the forward test from October 22 (week 8) to November 28: 376 games logged, 319 graded. Plus a replay of the backtest for 2023–2026 (2026: weeks 3–13, 611 games). Numbers come from `python research/review_2026.py` and `python health.py`. ± is the 95% margin of error.

**Picks made at the opener** pick each game's side against ESPN's opening line and grade it there, the way the backtest does. Grading the *logged* pick at the opener is not the same thing: its side was chosen after the line moved, which drops the games where the line moved past the model's number.

## The four findings

1. **The forward test matches the backtest on the same games.** On the 319 graded games, Blend's picks made at the opener went **150–160 (48.4%)** live and **149–162 (47.9%)** in the backtest replay. The live pipeline isn't losing an edge the backtest had; the model had a bad stretch. On 1.5+ edges the live picks did worse, 43.8% against 49.1%, inside the margin of error. The two aren't identical: their Blend projections differ by 1.75 points on average, partly because live Blend didn't include Success rate before November 10.
2. **2026 was strong early and poor late, unlike 2023–2025.** Backtest, Blend 1.5+ picks made at the opener: weeks 3–7 **128–98 (56.6%)**, weeks 8–10 **64–55 (53.8%)**, weeks 11+ **45–57 (44.1%)**, the worst stretch in four seasons. Across 2023–2026 the later weeks were as good as the early ones (weeks 3–7: 53.5%, 8–10: 55.1%, 11+: 54.6%). The forward test started in week 8, so it caught only the bad part.
3. **The market still agreed with the model.** In 2026 weeks 11+ the line moved **+1.50 points** toward those picks between the opener and the close, the biggest move of any stretch in four seasons. At the backtest's rate of about 3% of hit rate per point, that suggests about 54.5%. They went 44.1%, about 2 standard errors short. Line value, the steadier measure, says the picks were good; the results went the other way.
4. **Catching the opener is worth something but isn't the fix.** 51% of games were first seen at ESPN's opener (64% within half a point). The line moved **+0.53** toward Blend's picks made at the opener by the close, and **+0.41** of that happened before the job first saw the line. That's worth roughly a point of hit rate per pick. It would not have turned 2026 into a winning season.

## Forward test, Blend (319 graded games)

| Graded at | Record | Line value (CLV) |
| --- | --- | --- |
| ESPN's opener, pick made there | 150–160 (48.4% ±5.6) | +0.53 (±0.26) opener to close |
| Logged line (the logged pick) | 147–168 (46.7% ±5.5) | +0.28 (±0.24) logged line to close |
| Close | 145–165 (46.8% ±5.6) | — |

**By projection** (logged line, CLV from the logged line): Market-anchored 47.9%, +0.21 · Blend 46.7%, +0.28 · Efficiency 46.4%, +0.28 (198 picks) · ESPN FPI 43.5%, +0.25 · Adjusted points 42.2%, +0.06 · Success rate 50.6%, +0.12 (82 picks).

## Other findings

- **Away picks:** 54–76 (41.5%), CLV −0.04, against 93–92 (50.3%), +0.50 for home picks. The backtest shows no split (2023–2025 1.5+ picks: away 54.6%, home 54.5%; 2026: 52.0% and 53.7%), so this is most likely noise in 133 picks. The home-field audit (checklist item 4) will check it properly.
- **Cover chances run high:** shown chances averaged 51.1%; picks covered 46.7%, and every band covered less often than shown. The scaling is refit every run and has already dropped from 0.20 to 0.18 as 2026 games came in.
- **Accuracy is close to the market:** Blend's typical miss is 15.67 points, against 15.16 for the closing line and 15.30 for the opener.
- **Model versions:** since November 10 (Success rate, then the QB adjustment) Blend went 42–39 (51.9%), CLV +0.74 (±0.45, 82 picks), against 105–129 (44.9%), +0.12 before. That's too few picks to credit the changes, and late-season line value was high for every version in the replay.
- **Totals:** Adjusted points 138–125 (52.5%), Market-anchored 132–131 (50.2%). Unders did far better than overs for both (Adjusted points: unders 59–40, overs 79–85). That pattern was found after the fact, so it's a question for Workstream C, not a result.

## What this means for the plan

- **The diagnosis needs updating.** The plan says the live log looks like the closing-line backtest. It actually looks like the opening-line backtest on the same weeks. The gap to the 55.9% backtest headline is which weeks were tested, not the pipeline.
- **The plan's 2026 backtest numbers were out of date.** §2.1's 55.1% at the opener and 49.5% at the close came from the copy of `track_record.json` saved in git on November 10. The live site rebuilds it every run; through week 13 it's **51.9% and 48.2%**. Checklist item 3 (rerun the backtest) is already happening on every run.
- **Workstream B (opener capture):** still worth doing for about 0.4 points of line per pick, with modest expectations.
- **Workstream D (preseason priors):** weeks 3–7 show no extra edge across four seasons. Weeks 1–2, where priors would matter most, aren't in the backtest at all (it starts in week 3), so that's where to look.
- **Kill switch and the 2027 default (open decision 4):** Blend's live CLV from the logged line is **+0.28 after 319 picks**, just under the plan's +0.3 threshold for pausing Go for it, with a margin of error of ±0.24. Measured from the opener it's **+0.53**. Decide which CLV the switch uses before applying it. By live CLV, Blend and Efficiency lead (+0.28 each); Market-anchored is +0.21.
- **Caution on comparing line value:** live CLV is measured to the job's last reading before kickoff, and the backtest's to ESPN's final pregame line, so compare CLV within each, not across them.
