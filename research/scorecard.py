"""The walk-forward scorecard: one command that grades the model, or a variant of it, the same way every time
(the 2027 offseason plan, sections 5 and 7). Run from the project folder:

    python research/scorecard.py                    # the baseline: every projection, spreads and totals
    python research/scorecard.py --variant hfa2.0   # a variant against the baseline, with the plan's ship checks
    python research/scorecard.py --list             # the variants defined below
    python research/scorecard.py --refresh          # rebuild the backtest (otherwise reused for the day)

The backtest is the site's walk-forward replay for 2023-2026 (sources.season_backtest): each week predicted
from what was known before it. It needs the CollegeFootballData key, as build_site.py does, takes a few
minutes the first time each day, and is cached in data/research/ (not committed).

Splits, as in research/registry.md: choose on 2023-2024, validate on 2025, hold out 2026. Every fitted number
(the Efficiency and Success rate scales, the Market-anchored weights, the cover-chance scaling) is fit on
the choose seasons only, so 2025 and 2026 are out of sample.

For each projection and split:
  opener      picks with an edge of 1.5+ at the opening line, graded there (the backtest's main test)
  CLV         the line's move toward those picks from the opener to the close, in points (primary metric)
  close       picks with an edge of 1.5+ at the closing line, graded there
  RMSE        typical miss against the final margin (or total), all games
  calibration the cover chance the site would show (scaled as model.fit_shrink does) against results at
              the close: Brier score minus 0.25 (below zero beats a coin flip), and for 1.5+ picks the
              average chance shown against how often they covered
For a variant, each difference from the baseline gets a 95% margin of error by resampling games
(bootstrap), and the plan's ship rule is checked: CLV better on 2023-2025 with a margin of error that
excludes zero, the close and RMSE not worse, and the 2026 holdout not contradicting it."""
import argparse
import datetime as dt
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import sources  # noqa: E402
from model import HFA, MAX_OPEN_MOVE, TOTAL_RATINGS_SHARE, fit_anchor, fit_shrink  # noqa: E402

SEASONS = (2023, 2024, 2025, 2026)
SPLITS = {"choose": (2023, 2024), "validate": (2025,), "holdout": (2026,)}
CACHE = ROOT / "data" / "research"
EDGE = 1.5
BOOT, SEED = 2000, 2027


# ---------- data ----------

def load_backtest(refresh=False):
    """The walk-forward backtest rows for SEASONS, cached for the day in data/research/."""
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"backtest_{dt.date.today().isoformat()}.pkl"
    if f.exists() and not refresh:
        return pd.read_pickle(f)
    print("Replaying the backtest for 2023-2026 (a few minutes the first time each day)...", flush=True)
    rows = []
    for y in SEASONS:
        start = dt.datetime.now()
        r = sources.season_backtest(y, HFA, dt.date.today().isoformat())
        r["id"] = r.id.astype(str)
        rows.append(r.assign(season=y))
        print(f"  {y}: {len(r)} games ({(dt.datetime.now() - start).seconds} s)", flush=True)
    res = pd.concat(rows, ignore_index=True)
    res = res[res.final_margin.notna()].reset_index(drop=True)
    for old in CACHE.glob("backtest_*.pkl"):
        old.unlink()
    res.to_pickle(f)
    return res


def home(res):
    return (~res.neutral.astype(bool)).astype(float)


def eff_scale(res, col, hfa):
    """Points of margin per unit of an efficiency difference, fit on the choose seasons (model.fit_eff_scale)."""
    t = res[res.season.isin(SPLITS["choose"]) & res[col].notna()]
    d, y = t[col].astype(float), t.final_margin - hfa * home(t)
    return float(np.dot(d, y) / np.dot(d, d))


def baseline(res, hfa=HFA):
    """Every spread projection as the model makes it, with home field hfa, fitted on the choose seasons:
    {name: projected home margin per game}. The backtest's FPI and adjusted points include model.HFA."""
    h = home(res)
    fpi = res.fpi - HFA * h + hfa * h
    pts = res.points - HFA * h + hfa * h
    eff = eff_scale(res, "eff_diff", hfa) * res.eff_diff.astype(float) + hfa * h
    sr = eff_scale(res, "sr_diff", hfa) * res.sr_diff.astype(float) + hfa * h
    blend = pd.concat([fpi, eff, sr], axis=1).mean(axis=1).where(eff.notna())  # Blend needs Efficiency, as on the site
    w = fit_anchor(res[res.season.isin(SPLITS["choose"])].assign(fpi=fpi, points=pts))
    anchored = w["const"] - w["line"] * res.open_line.fillna(res.line) + w["fpi"] * fpi + w["points"] * pts
    return dict(blend=blend, fpi=fpi, efficiency=eff, success=sr, anchored=anchored, points=pts)


def baseline_totals(res):
    """The totals projections: adjusted points, and Market-anchored from the opening total (model.anchored_total)."""
    start = res.open_total.fillna(res.total)
    return dict(anchored=start + TOTAL_RATINGS_SHARE * (res.points_total - start), points=res.points_total)


# ---------- variants: add one per registered experiment (research/registry.md) ----------
# Each takes the backtest rows and returns (market, projection per game). Compare one with the baseline:
#   python research/scorecard.py --variant NAME

VARIANTS = {
    **{f"hfa{h}": (f"E-001: home field {h} instead of {HFA}", "spread", lambda res, h=h: baseline(res, hfa=h)["blend"])
       for h in (2.0, 2.5, 3.5, 4.0)},
    "blend_fpi_eff": ("Blend before November 10, 2026: FPI and Efficiency, no Success rate", "spread",
                      lambda res: (lambda b: pd.concat([b["fpi"], b["efficiency"]], axis=1).mean(axis=1).where(b["efficiency"].notna()))(baseline(res))),
}
BASE = {"spread": lambda res: baseline(res)["blend"], "total": lambda res: baseline_totals(res)["points"]}
BASE_NAME = {"spread": "Blend", "total": "Adjusted points totals"}


# ---------- grading ----------

def lines_for(res, market):
    """(opener, close, final) for a market; the opener is blank when it's a look-ahead number (model.MAX_OPEN_MOVE)."""
    if market == "spread":
        o, c, f = res.open_line, res.line, res.final_margin
    else:
        o, c, f = res.open_total, res.total, res.final_total
    return o.where((o - c).abs() < MAX_OPEN_MOVE), c, f


def game_frame(res, p, market):
    """Per game, for one projection: does it make a 1.5+ pick at the opener (and its result and CLV), a 1.5+
    pick at the close (and its result), and its squared error. Results are +1 won, -1 lost, 0 push or none."""
    o, c, f = lines_for(res, market)
    sign = 1 if market == "spread" else -1          # a spread edge is projection + line; a total edge is projection - total
    e_open, e_close = p + sign * o, p + sign * c
    so, sc = np.sign(e_open), np.sign(e_close)
    won_open = np.sign((f + sign * o) * so)
    won_close = np.sign((f + sign * c) * sc)
    clv = (o - c) * so if market == "spread" else (c - o) * so
    pick_open = (e_open.abs() >= EDGE) & o.notna() & c.notna()
    pick_close = (e_close.abs() >= EDGE) & c.notna()
    return pd.DataFrame(dict(
        pick_open=pick_open.astype(float), won_open=won_open.where(pick_open, 0).fillna(0), clv=clv.where(pick_open, 0).fillna(0),
        pick_close=pick_close.astype(float), won_close=won_close.where(pick_close, 0).fillna(0),
        has=(p.notna() & f.notna()).astype(float), sq=((p - f) ** 2).fillna(0)))


def sums(g, w):
    """Weighted totals for a game frame. w: weights per game, a vector (one sample) or a matrix (bootstrap)."""
    s = lambda v: w @ np.asarray(v, float)
    return dict(n_open=s(g.pick_open), won_open=s(g.won_open > 0), lost_open=s(g.won_open < 0), clv=s(g.clv),
                won_close=s(g.won_close > 0), lost_close=s(g.won_close < 0), n=s(g.has), sq=s(g.sq))


def stats(t):
    with np.errstate(divide="ignore", invalid="ignore"):
        return dict(open=t["won_open"] / (t["won_open"] + t["lost_open"]), clv=t["clv"] / t["n_open"],
                    close=t["won_close"] / (t["won_close"] + t["lost_close"]), rmse=np.sqrt(t["sq"] / t["n"]))


def calibration(res, p, market, train_mask, mask):
    """(Brier score minus 0.25, average chance shown for 1.5+ picks at the close, how often they covered),
    with the cover chance scaled as on the site: std dev and shrink fit on the choose seasons."""
    o, c, f = lines_for(res, market)
    sign = 1 if market == "spread" else -1
    tr = train_mask & p.notna() & c.notna()
    sigma = round(float(np.sqrt(((p - f)[tr] ** 2).mean())) * 2) / 2
    k = fit_shrink(pd.concat([(p + sign * o)[tr], (p + sign * c)[tr]]), pd.concat([(f + sign * o)[tr], (f + sign * c)[tr]]), sigma) or 0.0
    m = mask & p.notna() & c.notna() & ((f + sign * c) != 0)
    edge = (p + sign * c)[m]
    prob = 0.5 * (1 + np.vectorize(math.erf)(k * edge / sigma / math.sqrt(2)))      # chance the home side (or the over) wins
    y = ((f + sign * c)[m] > 0).astype(float)
    brier = float(((prob - y) ** 2).mean()) - 0.25
    pick = edge.abs() >= EDGE
    shown = np.where(edge > 0, prob, 1 - prob)[pick.values]
    covered = np.where(edge > 0, y, 1 - y)[pick.values]
    return brier, float(shown.mean()) if len(shown) else float("nan"), float(covered.mean()) if len(covered) else float("nan")


# ---------- reports ----------

def pct(x):
    return "—" if x is None or not np.isfinite(x) else f"{100 * x:.1f}%"


def ci(t, key, n):
    """95% margin of error for a hit rate (normal approximation) from totals t."""
    w, l = t["won_" + key], t["lost_" + key]
    p = w / (w + l) if w + l else float("nan")
    return f"{int(w)}-{int(l)} {pct(p)} (±{100 * 1.96 * math.sqrt(p * (1 - p) / (w + l)):.1f})" if w + l else "—"


def scorecard(res):
    print(f"Backtest: {len(res)} games, {', '.join(f'{s}: {int((res.season == s).sum())}' for s in SEASONS)}. "
          f"Fitted on {'-'.join(map(str, SPLITS['choose']))}.")
    train = res.season.isin(SPLITS["choose"])
    for market, projections in (("spread", baseline(res)), ("total", baseline_totals(res))):
        o, c, f = lines_for(res, market)
        print(f"\n{'SPREADS' if market == 'spread' else 'TOTALS'}: 1.5+ picks at the opener | CLV opener to close | 1.5+ picks at the close | RMSE | "
              f"calibration: Brier - 0.25, shown vs covered (1.5+ at the close)")
        for split, seasons in SPLITS.items():
            mask = res.season.isin(seasons)
            sub = res[mask]
            expected = -c if market == "spread" else c         # a home line of -7 expects home by 7
            close_rmse = float(np.sqrt(((expected - f)[mask & c.notna()] ** 2).mean()))
            print(f"  {split} {'-'.join(map(str, seasons))}  (the closing line's own RMSE: {close_rmse:.2f})")
            for name, p in projections.items():
                g = game_frame(sub, p[mask], market)
                t = sums(g, np.ones(len(g)))
                clv = g.clv[g.pick_open > 0]
                b, shown, cov = calibration(res, p, market, train, mask)
                print(f"    {name:11s} {ci(t, 'open', 0):26s} {clv.mean():+.2f} (±{1.96 * clv.std(ddof=1) / math.sqrt(len(clv)):.2f})   "
                      f"{ci(t, 'close', 0):26s} {math.sqrt(t['sq'] / t['n']):.2f}   {b:+.4f}  {pct(shown)} vs {pct(cov)}")


def compare(res, name):
    desc, market, fn = VARIANTS[name]
    base, var = BASE[market](res), fn(res)
    print(f"Variant {name}: {desc}\nAgainst the baseline: {BASE_NAME[market]}. Differences are variant minus baseline, ±95% by resampling games ({BOOT} times).")
    rng = np.random.default_rng(SEED)
    keys = ("open", "clv", "close", "rmse")
    labels = {"open": "hit at the opener", "clv": "CLV opener to close", "close": "hit at the close", "rmse": "RMSE"}
    out = {}
    for split, seasons in {**SPLITS, "choose+validate": SPLITS["choose"] + SPLITS["validate"]}.items():
        mask = res.season.isin(seasons)
        sub = res[mask]
        gb, gv = game_frame(sub, base[mask], market), game_frame(sub, var[mask], market)
        n = len(sub)
        W = rng.multinomial(n, np.full(n, 1 / n), size=BOOT).astype(float)
        sb, sv = stats(sums(gb, np.ones(n))), stats(sums(gv, np.ones(n)))
        bb, bv = stats(sums(gb, W)), stats(sums(gv, W))
        out[split] = {}
        print(f"\n  {split} {'-'.join(map(str, seasons))}:")
        for k in keys:
            d = bv[k] - bb[k]
            lo, hi = np.nanpercentile(d, [2.5, 97.5])
            out[split][k] = (sv[k] - sb[k], lo, hi)
            scale = 100 if k in ("open", "close") else 1
            unit = " points" if k in ("open", "close") else ""
            print(f"    {labels[k]:20s} baseline {sb[k] * scale:7.2f}  variant {sv[k] * scale:7.2f}  difference {(sv[k] - sb[k]) * scale:+.2f}{unit} "
                  f"[{lo * scale:+.2f}, {hi * scale:+.2f}]")
        print(f"    picks at the opener: baseline {int(gb.pick_open.sum())}, variant {int(gv.pick_open.sum())}")
    cv, ho = out["choose+validate"], out["holdout"]
    checks = [
        ("CLV better on 2023-2025, margin of error above zero", cv["clv"][1] > 0),
        ("hit rate at the close not worse on 2023-2025", cv["close"][2] >= 0),
        ("RMSE not worse on 2023-2025 (within 0.01)", cv["rmse"][0] <= 0.01),
        ("2026 holdout doesn't contradict (CLV not clearly worse)", ho["clv"][2] >= 0),
    ]
    print("\nThe plan's ship rule (section 7):")
    for label, ok in checks:
        print(f"  {'pass' if ok else 'FAIL'}  {label}")
    print("  ----  the live forward test agrees: check after adopting it")
    print("Meets the rule on the backtest." if all(ok for _, ok in checks) else "Doesn't meet the rule: keep the baseline.")


def main():
    ap = argparse.ArgumentParser(description="The walk-forward scorecard (research/scorecard.py).")
    ap.add_argument("--variant", help="compare a variant with the baseline")
    ap.add_argument("--list", action="store_true", help="list the variants")
    ap.add_argument("--refresh", action="store_true", help="rebuild the cached backtest")
    a = ap.parse_args()
    if a.list:
        for k, (desc, market, _) in VARIANTS.items():
            print(f"  {k:15s} {market:7s} {desc}")
        return
    if a.variant and a.variant not in VARIANTS:
        sys.exit(f"No variant {a.variant!r}; see --list")
    res = load_backtest(a.refresh)
    compare(res, a.variant) if a.variant else scorecard(res)


if __name__ == "__main__":
    main()
