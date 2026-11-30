"""E-001, the home-field audit (research/registry.md): how big the home edge really is each season, and how
picks change with home field at 2.0, 2.5, 3.0, 3.5 and 4.0 points. Replays the backtest for 2023-2026 like
research/review_2026.py (needs the CollegeFootballData key). Run from the project folder:

    python research/hfa_audit.py

The backtest's FPI and adjusted-points projections already include model.HFA (3.0) for non-neutral games;
here it's taken out and put back at each value. The Efficiency and Success rate scales are refit for each
value on the choice seasons (2023-2024), as fit_eff_scale does with the 2027 model's seasons."""
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from review_2026 import SITE, backtest  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from model import HFA, MAX_OPEN_MOVE  # noqa: E402

VALUES = (2.0, 2.5, 3.0, 3.5, 4.0)
SPLITS = {"choose 2023-2024": (2023, 2024), "validate 2025": (2025,), "holdout 2026": (2026,)}


def wl(x):
    """(record text, hit rate) for signed results (> 0 won)."""
    w, l = int((x > 0).sum()), int((x < 0).sum())
    if not w + l:
        return "—", None
    ph = w / (w + l)
    return f"{w}-{l} {100 * ph:.1f}% (±{100 * 1.96 * math.sqrt(ph * (1 - ph) / (w + l)):.1f})", ph


def mean_ci(x):
    x = pd.Series(x).dropna()
    return float(x.mean()), 1.96 * float(x.std(ddof=1)) / math.sqrt(len(x)), len(x)


def fmt(m):
    return f"{m[0]:+.2f} (±{m[1]:.2f}, n={m[2]})"


def projections(res, h, train):
    """Each game's Blend and FPI projection with home field h (scales refit on the train seasons)."""
    nn = (~res.neutral.astype(bool)).astype(float)
    out = pd.DataFrame(index=res.index)
    out["fpi"] = res.fpi - HFA * nn + h * nn
    t = res[res.season.isin(train)]
    tnn = (~t.neutral.astype(bool)).astype(float)
    parts = [out["fpi"]]
    for col in ("eff_diff", "sr_diff"):
        d = t[col].astype(float)
        ok = d.notna() & t.final_margin.notna()
        scale = float(np.dot(d[ok], (t.final_margin - h * tnn)[ok]) / np.dot(d[ok], d[ok]))
        parts.append(scale * res[col].astype(float) + h * nn)
    out["blend"] = pd.concat(parts, axis=1).mean(axis=1)
    out["blend"] = out["blend"].where(parts[1].notna())  # Blend needs Efficiency, as on the site
    return out


def score(res, proj):
    """Picks with a 1.5+ edge at the opener (graded at the opener, CLV opener to close), picks with a 1.5+
    edge at the close (graded at the close), home share, and RMSE against results."""
    real = res.open_line.notna() & ((res.open_line - res.line).abs() < MAX_OPEN_MOVE) & proj.notna()
    e_open = (proj + res.open_line)[real]
    k = e_open.abs() >= 1.5
    s = np.sign(e_open[k])
    d = res[real][k]
    at_open = (d.final_margin + d.open_line) * s
    clv = (d.open_line - d.line) * s
    e_close = (proj + res.line)[proj.notna() & res.line.notna()]
    kc = e_close.abs() >= 1.5
    dc = res.loc[e_close.index][kc]
    at_close = (dc.final_margin + dc.line) * np.sign(e_close[kc])
    err = (proj - res.final_margin).dropna()
    home = s > 0
    return dict(open=wl(at_open), clv=mean_ci(clv), close=wl(at_close), rmse=float(np.sqrt((err ** 2).mean())),
                home_share=float(home.mean()), home=wl(at_open[home.values]), away=wl(at_open[~home.values]))


def main():
    model = requests.get(SITE + "model.json", timeout=30).json()
    res = backtest(model)
    res = res[res.final_margin.notna()].reset_index(drop=True)
    nn = ~res.neutral.astype(bool)
    print(f"Backtest 2023-2026: {len(res)} games, {int((~nn).sum())} at neutral sites")

    print("\n1) The home edge each season: average of (final margin - projection without home field), non-neutral games")
    base_fpi, base_pts = res.fpi - HFA * nn, res.points - HFA * nn
    for season, d in res.groupby("season"):
        m = nn[d.index]
        line = []
        for name, base in (("FPI", base_fpi), ("Adj. points", base_pts)):
            line.append(f"{name} {fmt(mean_ci((d.final_margin - base[d.index])[m]))}")
        # Efficiency and Success rate: home edge and scale fit together, final margin = scale x diff + h x home
        for name, col in (("Efficiency", "eff_diff"), ("Success", "sr_diff")):
            x = d[[col]].astype(float).assign(home=m.astype(float)).dropna()
            if len(x) > 50:
                X = x.to_numpy()
                y = d.loc[x.index, "final_margin"].to_numpy()
                coef, *_ = np.linalg.lstsq(X, y, rcond=None)
                r = y - X @ coef
                se = math.sqrt(np.linalg.inv(X.T @ X)[1, 1] * (r @ r) / (len(y) - 2))
                line.append(f"{name} {coef[1]:+.2f} (±{1.96 * se:.2f})")
        market = (-d.line - base_fpi[d.index])[m]
        neutral_bias = (d.final_margin - base_fpi[d.index])[~m]
        line.append(f"closing line prices {fmt(mean_ci(market))} vs FPI")
        if len(neutral_bias) > 2:
            line.append(f"neutral sites vs FPI {fmt(mean_ci(neutral_bias))}")
        print(f"  {season}: " + " | ".join(line))
    for label, seasons in (("2023-2025", (2023, 2024, 2025)), ("2023-2026", (2023, 2024, 2025, 2026))):
        d = res[res.season.isin(seasons) & nn]
        print(f"  {label}: FPI {fmt(mean_ci(d.final_margin - base_fpi[d.index]))} | closing line prices {fmt(mean_ci(-d.line - base_fpi[d.index]))}")

    print("\n2) Picks with each home field (scales refit on 2023-2024)")
    for src in ("blend", "fpi"):
        for split, seasons in SPLITS.items():
            print(f"\n  {src}, {split}:  home field | 1.5+ picks at the opener: record | CLV opener->close | home share (home | away) | at the close | RMSE")
            sub = res[res.season.isin(seasons)]
            for h in VALUES:
                proj = projections(res, h, SPLITS["choose 2023-2024"])[src].loc[sub.index]
                s = score(sub, proj)
                print(f"    {h:.1f}{' (now)' if h == HFA else '      '} {s['open'][0]:24s} {fmt(s['clv']):24s} {100 * s['home_share']:.0f}% "
                      f"({s['home'][0]} | {s['away'][0]})  close {s['close'][0]:24s} RMSE {s['rmse']:.3f}")


if __name__ == "__main__":
    main()
