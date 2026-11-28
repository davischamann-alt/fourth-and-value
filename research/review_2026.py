"""Reproduces the numbers in docs/review-2026.md. Reads the committed pick logs and replays the backtest for
2023-2026 (ESPN and CollegeFootballData; needs the CFBD key, as build_site.py does). Writes nothing in the
project except the CollegeFootballData cache and data/closing_lines.csv, the same caches the site's
scripts use. Run from the project folder:

    python research/review_2026.py

"Picks made at the opener" choose each game's side against ESPN's opening line and grade it there, as the
backtest does. Market-anchored is left out of that comparison: it starts from the logged line, which already
has the market's move in it. Blend in the replay is FPI + Efficiency + Success rate throughout, with the
scales in the live site's model.json; the live log's Blend didn't include Success rate before November 10,
2026, so the two don't always pick the same side."""
import datetime as dt
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sources  # noqa: E402
from model import HFA, MAX_OPEN_MOVE  # noqa: E402

LIVE = Path(__file__).resolve().parent.parent / "data" / "live"
SITE = "https://davischamann-alt.github.io/fourth-and-value/data/"


def rec(x):
    """W-L, hit rate and its 95% margin of error, for results as signed margins (> 0 won) or W/L/P text."""
    x = x.dropna()
    numeric = pd.api.types.is_numeric_dtype(x)
    w = int((x > 0).sum() if numeric else (x == "W").sum())
    l = int((x < 0).sum() if numeric else (x == "L").sum())
    if not w + l:
        return "—"
    ph = w / (w + l)
    return f"{w}-{l} {100 * ph:.1f}% (±{100 * 1.96 * math.sqrt(ph * (1 - ph) / (w + l)):.1f})"


def mci(x):
    x = pd.to_numeric(x, errors="coerce").dropna()
    return f"{x.mean():+.2f} (±{1.96 * x.std(ddof=1) / math.sqrt(len(x)):.2f}, n={len(x)})"


def real_open(d, close="close_line"):
    return d.open_line.notna() & ((d.open_line - d[close]).abs() < MAX_OPEN_MOVE)


def opener_picks(d, proj, close, th=0.0):
    """(results, CLV opener to close, move before logging or None) for picks made at the opener."""
    d = d[real_open(d, close) & d[proj].notna()]
    e = d[proj] + d.open_line
    k = (e.abs() >= th) & (e != 0)
    s = np.sign(e)[k]
    d = d[k]
    pre = (d.open_line - d.line_logged) * s if "line_logged" in d else None
    return (d.final_margin + d.open_line) * s, (d.open_line - d[close]) * s, pre


def backtest(model):
    rows = []
    for y in (2023, 2024, 2025, 2026):
        r = sources.season_backtest(y, HFA, dt.date.today().isoformat())
        r["id"] = r.id.astype(str)
        rows.append(r.assign(season=y))
    res = pd.concat(rows, ignore_index=True)
    hf = np.where(res.neutral, 0.0, HFA)
    res["efficiency"] = model["eff_scale"] * res.eff_diff.astype(float) + hf
    res["success"] = model["sr_scale"] * res.sr_diff.astype(float) + hf
    res["blend"] = res[["fpi", "efficiency", "success"]].mean(axis=1)
    return res


def main():
    model = requests.get(SITE + "model.json", timeout=30).json()
    track = requests.get(SITE + "track_record.json", timeout=30).json()
    p = pd.read_csv(LIVE / "picks.csv", dtype={"id": str})
    t = pd.read_csv(LIVE / "total_picks.csv", dtype={"id": str})
    g = p[p.result_logged.notna()]
    b = g[g.source == "blend"]
    print(f"Forward test: logged {p.logged_at.min()} to {p.logged_at.max()}, {p.id.nunique()} games, {b.id.nunique()} graded")
    o = {r["season"]: r for r in track["by_season"]}[2026]
    c = {r["season"]: r for r in track["by_season_close"]}[2026]
    print(f"Site's 2026 backtest (all games, {o['games']}): Blend {o['Blend']:.3f} at the opener, {c['Blend']:.3f} at the close")

    print("\nLive, Blend: graded at the opener (logged pick) | logged line | close | CLV logged | CLV opener")
    for src, d in g.groupby("source"):
        print(f"  {src:10s} {rec(d.result_at_open[real_open(d)])} | {rec(d.result_logged)} | {rec(d.result_close)} | {mci(d.clv)} | {mci(d.clv_from_open[real_open(d)])}")
    print("\nLive, picks made at the opener (record | CLV opener to close | of which before the job saw the line):")
    for src in ("blend", "fpi", "efficiency", "success", "points"):
        out = []
        for th in (0, 1.5, 3):
            res_, clv, pre = opener_picks(g[g.source == src], "margin", "close_line", th)
            out.append(f"{th}+: {rec(res_)} | {mci(clv)} | {mci(pre)}")
        print(f"  {src:10s} " + " || ".join(out))
    gg = p[p.source == "blend"]
    print(f"\nCapture: {(gg.line_logged == gg.open_line).mean():.1%} of games first seen at ESPN's opener, "
          f"{((gg.line_logged - gg.open_line).abs() <= 0.5).mean():.1%} within half a point")

    res = backtest(model)
    ids = set(b.id)
    print("\nBlend picks made at the opener: backtest replay vs the live log")
    for th in (0, 1.5, 3):
        r26 = res[res.season == 2026]
        print(f"  {th}+: replay all 2026 {rec(opener_picks(r26, 'blend', 'line', th)[0])}, weeks 3-7 {rec(opener_picks(r26[r26.week < 8], 'blend', 'line', th)[0])}, "
              f"same games as the live log {rec(opener_picks(r26[r26.id.isin(ids)], 'blend', 'line', th)[0])}; live {rec(opener_picks(b, 'margin', 'close_line', th)[0])}")
    j = b.merge(res[["id", "blend"]], on="id")
    print(f"  live and replay Blend differ by {(j.margin - j.blend).abs().mean():.2f} points on average; "
          f"same side at the opener in {(np.sign(j.margin + j.open_line) == np.sign(j.blend + j.open_line)).mean():.0%} of games")

    d = res[real_open(res, "line") & res.blend.notna()].copy()
    e = d.blend + d.open_line
    d = d[e.abs() >= 1.5]
    s = np.sign(e[e.abs() >= 1.5])
    d["w"], d["clv"] = (d.final_margin + d.open_line) * s, (d.open_line - d.line) * s
    d["pick"] = np.where(s > 0, "home", "away")
    d["part"] = pd.cut(d.week, [0, 7, 10, 20], labels=["weeks 3-7", "weeks 8-10", "weeks 11+"])
    print("\nBacktest replay, Blend 1.5+ picks made at the opener, by part of the season (opener | CLV):")
    for (season, part), x in d.groupby(["season", "part"], observed=True):
        print(f"  {season} {part:10s} {rec(x.w)} | {x.clv.mean():+.2f}")
    for part, x in d.groupby("part", observed=True):
        print(f"  all  {part:10s} {rec(x.w)} | {x.clv.mean():+.2f}")
    for label, x in (("2023-2025", d[d.season < 2026]), ("2026", d[d.season == 2026])):
        for side, y in x.groupby("pick"):
            print(f"  {label} {side}: {rec(y.w)} | {y.clv.mean():+.2f}")

    print("\nLive, by side and model version (Blend, logged line | CLV):")
    for side, x in b.groupby("side"):
        print(f"  {side}: {rec(x.result_logged)} | {mci(x.clv)}")
    early = b.model_version < "2026-11-10"
    print(f"  before Nov 10: {rec(b.result_logged[early])} | {mci(b.clv[early])}; from Nov 10: {rec(b.result_logged[~early])} | {mci(b.clv[~early])}")
    k, sig = model["shrink"]["spread"]["blend"], model["sigma"]["blend"]
    shown = b.edge.map(lambda x: 0.5 * (1 + math.erf(k * x / sig / math.sqrt(2))))
    print(f"\nCover chances: average shown {shown.mean():.3f} (shrink {k}, std dev {sig}); covered {rec(b.result_logged)}")
    rmse = lambda x, y: float(np.sqrt(((x - y) ** 2).mean()))
    print(f"Typical miss (RMSE): Blend {rmse(b.margin, b.final_margin):.2f}, closing line {rmse(-b.close_line, b.final_margin):.2f}, "
          f"opener {rmse(-b.open_line[real_open(b)], b.final_margin[real_open(b)]):.2f}")
    tg = t[t.result_logged.notna()]
    print("\nTotals (logged line | CLV), and by side:")
    for src, x in tg.groupby("source"):
        print(f"  {src:9s} {rec(x.result_logged)} | {mci(x.clv)}; " + "; ".join(f"{side} {rec(y.result_logged)}" for side, y in x.groupby("side")))


if __name__ == "__main__":
    main()
