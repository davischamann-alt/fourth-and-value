"""Health of the forward test. Both parts run in the GitHub job:

    python health.py --check   just before the job commits the logs: exits with an error if a pick log
                               is malformed, a pick disappeared, a value that's never supposed to change
                               did, or a line history lost rows, so a damaged log is never committed
    python health.py           after the site's data is built: writes site/data/health.json and prints
                               a summary (see report())

--check compares the logs on disk with the last commit (git HEAD); pass --against REF to compare with
another commit. The report separates the model's quality from when the line was caught: the forward test
logs each pick the first time its line shows up on ESPN, often after the market has already moved from
the opener, so picks are also graded at the opener, at the best number on offer and at the close."""
import argparse
import datetime as dt
import io
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from model import MAX_OPEN_MOVE
from record import PICK_COLS, PICK_LOGGED, TOTAL_COLS, TOTAL_LOGGED

ROOT = Path(__file__).parent
LIVE = ROOT / "data" / "live"
PICKS, TOTALS = LIVE / "picks.csv", LIVE / "total_picks.csv"
# logs that only ever grow: every row already committed must stay exactly as it was
APPEND_ONLY = [LIVE / "line_history.csv", LIVE / "odds_history.csv", LIVE / "qb_status_log.csv",
               LIVE / "qb_adjust_log.csv", LIVE / "nfl" / "line_history.csv", LIVE / "nfl" / "results.csv"]
OUT = ROOT / "site" / "data" / "health.json"
MODEL = ROOT / "site" / "data" / "model.json"


# ---------- --check ----------

def read_text_csv(text):
    """A CSV with every value as text, blanks as "" (so nothing is reinterpreted on the way in)."""
    return pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)


def at_ref(path, ref):
    """The file as it was at a git commit, or None if it wasn't there."""
    r = subprocess.run(["git", "show", f"{ref}:{path.relative_to(ROOT).as_posix()}"], cwd=ROOT, capture_output=True, text=True)
    return read_text_csv(r.stdout) if r.returncode == 0 else None


def canon(v):
    """A value for comparing: blank is None, a number is a float (so 3, 3.0 and 3.00 are the same), else text."""
    if v is None or v == "" or (isinstance(v, float) and math.isnan(v)):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return str(v)


def same(a, b):
    a, b = canon(a), canon(b)
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) < 1e-9
    return a == b


def check_log(name, cur, ref, cols, logged):
    """Problems with one pick log. cur, ref: the log now and at the last commit (text, see read_text_csv)."""
    out = []
    if list(cur.columns) != cols:
        out.append(f"{name}: columns are {list(cur.columns)}, expected {cols}")
        return out
    key = cur.id + "|" + cur.source
    if key.duplicated().any():
        out.append(f"{name}: {int(key.duplicated().sum())} duplicate (game, source) rows, e.g. {key[key.duplicated()].iloc[0]}")
    value, line = ("margin", "line_logged") if "margin" in cols else ("proj", "total_logged")
    for c in ("logged_at", "id", "source", value, line, "edge", "side", "tier"):
        blank = cur[c] == ""
        if blank.any():
            out.append(f"{name}: {int(blank.sum())} rows with no {c}")
    sides = {"home", "away"} if value == "margin" else {"over", "under"}
    if not cur.side.isin(sides).all():
        out.append(f"{name}: unexpected side values {sorted(set(cur.side) - sides)}")
    if not cur.tier.isin({"strong", "lean", "small"}).all():
        out.append(f"{name}: unexpected tier values {sorted(set(cur.tier) - {'strong', 'lean', 'small'})}")
    for c in ("result_logged", "result_close", "result_at_open", "result_best"):
        if c in cur and not cur[c].isin({"", "W", "L", "P"}).all():
            out.append(f"{name}: unexpected {c} values {sorted(set(cur[c]) - {'', 'W', 'L', 'P'})}")
    if ref is None:
        return out
    now = cur.set_index(key)
    then = ref.set_index(ref.id + "|" + ref.source)
    now, then = now[~now.index.duplicated()], then[~then.index.duplicated()]  # duplicates are reported above
    gone = then.index.difference(now.index)
    if len(gone):
        out.append(f"{name}: {len(gone)} logged picks disappeared, e.g. {gone[0]}")
    both = then.index.intersection(now.index)
    graded = then.loc[both, "result_logged"] != ""
    for c in cols:
        if c not in then.columns:
            continue  # a column added since the last commit: nothing to compare yet
        was, now_c = then.loc[both, c], now.loc[both, c]
        if c in logged:
            bad = [k for k in both if not same(was[k], now_c[k])]
            why = "changed after it was logged"
        else:  # grading columns: settled once the pick was graded; blanks may still be filled
            bad = [k for k in both[graded.values] if was[k] != "" and not same(was[k], now_c[k])]
            why = "changed after the pick was graded"
        if bad:
            out.append(f"{name}: {c} {why} in {len(bad)} rows, e.g. {bad[0]}: {was[bad[0]]!r} -> {now_c[bad[0]]!r}")
    return out


def check_append_only(path, cur, ref):
    """Problems with a log that only grows: every committed row must still be there, unchanged and in order."""
    name = path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.name
    if ref is None:
        return []
    if list(cur.columns) != list(ref.columns):
        return [f"{name}: columns changed from {list(ref.columns)} to {list(cur.columns)}"]
    if len(cur) < len(ref):
        return [f"{name}: lost {len(ref) - len(cur)} rows"]
    head = cur.iloc[:len(ref)].reset_index(drop=True)
    for c in ref.columns:
        diff = [i for i in range(len(ref)) if not same(ref.at[i, c], head.at[i, c])]
        if diff:
            return [f"{name}: row {diff[0] + 2} changed ({c}: {ref.at[diff[0], c]!r} -> {head.at[diff[0], c]!r})"]
    return []


def check(ref="HEAD"):
    problems = []
    for path, cols, logged in ((PICKS, PICK_COLS, PICK_LOGGED), (TOTALS, TOTAL_COLS, TOTAL_LOGGED)):
        if path.exists():
            problems += check_log(path.name, read_text_csv(path.read_text()), at_ref(path, ref), cols, logged)
    for path in APPEND_ONLY:
        if path.exists():
            problems += check_append_only(path, read_text_csv(path.read_text()), at_ref(path, ref))
    return problems


# ---------- report ----------

def record(r):
    """{w, l, pct} for a column of W/L/P results (blanks skipped)."""
    w, l = int((r == "W").sum()), int((r == "L").sum())
    return dict(w=w, l=l, pct=round(w / (w + l), 4) if w + l else None)


def mean_ci(x):
    """{n, mean, ci}: the average and its 95% margin of error."""
    x = pd.to_numeric(pd.Series(x), errors="coerce").dropna()
    if not len(x):
        return dict(n=0, mean=None, ci=None)
    ci = 1.96 * float(x.std(ddof=1)) / math.sqrt(len(x)) if len(x) > 1 else None
    return dict(n=int(len(x)), mean=round(float(x.mean()), 3), ci=None if ci is None else round(ci, 3))


def usable_open(d, opener, close):
    """Picks whose opener is a real one: present, and within MAX_OPEN_MOVE of the close (a bigger gap is a
    look-ahead number posted weeks before, as in the backtest)."""
    return d[opener].notna() & ((d[opener] - d[close]).abs() < MAX_OPEN_MOVE)


def grade_points(d, market):
    """Hit rates at the four points a pick can be graded at, and closing line value from the logged line
    and from the opener. d: graded picks of one source."""
    opener, close = ("open_line", "close_line") if market == "spread" else ("open_total", "close_total")
    ok = usable_open(d, opener, close)
    clv = pd.to_numeric(d.clv, errors="coerce")
    return dict(picks=int(len(d)), at_open=record(d.result_at_open[ok]), at_logged=record(d.result_logged),
                at_best=record(d.result_best), at_close=record(d.result_close),
                clv_logged=mean_ci(clv), clv_open=mean_ci(d.clv_from_open[ok]),
                moved=dict(toward=round(float((clv > 0).mean()), 3), none=round(float((clv == 0).mean()), 3),
                           against=round(float((clv < 0).mean()), 3)) if len(clv.dropna()) else None)


def opener_picks(d):
    """Picks made at the opener, for one source's graded picks, by edge at the opener (see report())."""
    d = d[usable_open(d, "open_line", "close_line") & d.close_line.notna()]
    e = d.margin + d.open_line                      # the home side's edge at the opener
    s = np.sign(e)
    d, e, s = d[s != 0], e[s != 0], s[s != 0]
    res = (d.final_margin + d.open_line) * s        # > 0: the opener pick covered the opener
    clv = (d.open_line - d.close_line) * s          # the line's move toward it, opener to close
    pre = (d.open_line - d.line_logged) * s         # ... before the job first saw the line
    wl = lambda x: dict(w=int((x > 0).sum()), l=int((x < 0).sum()), pct=round(float((x > 0).sum() / max(int((x != 0).sum()), 1)), 4) if (x != 0).any() else None)
    return {f"{th}+": dict(at_open=wl(res[e.abs() >= th]), clv_open=mean_ci(clv[e.abs() >= th]), before_logging=mean_ci(pre[e.abs() >= th]))
            for th in (0, 1.5, 3)}


def normcdf(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def report():
    # a log from before the measurement columns gets them blank
    picks = (pd.read_csv(PICKS, dtype={"id": str}) if PICKS.exists() else pd.DataFrame()).reindex(columns=PICK_COLS)
    totals = (pd.read_csv(TOTALS, dtype={"id": str}) if TOTALS.exists() else pd.DataFrame()).reindex(columns=TOTAL_COLS)
    model = json.loads(MODEL.read_text()) if MODEL.exists() else {}
    for d in (picks, totals):
        for c in ("result_logged", "result_close", "result_at_open", "result_best"):
            d[c] = d[c].fillna("")
    done = picks[picks.result_logged != ""]
    out = dict(updated=dt.datetime.now(dt.timezone.utc).isoformat(), since=picks.logged_at.min() if len(picks) else None,
               spreads={}, totals={})

    # spreads, by source
    out["spreads"]["by_source"] = {src: grade_points(d, "spread") for src, d in done.groupby("source")}
    b = picks[picks.source == "blend"]
    bd = b[b.result_logged != ""]

    # capture: how often a game was first seen (and logged) at ESPN's opening number
    g = b.copy()
    real = g.open_line.notna() & ((g.open_line - g.close_line.fillna(g.line_logged)).abs() < MAX_OPEN_MOVE)
    out["spreads"]["capture"] = dict(
        games=int(len(g)), at_opener=round(float((g.line_logged == g.open_line).mean()), 3) if len(g) else None,
        within_half=round(float(((g.line_logged - g.open_line).abs() <= 0.5).mean()), 3) if len(g) else None,
        lookahead_openers=int((~real & g.open_line.notna()).sum()),
        by_week=[dict(season=int(se), week=int(w), games=int(len(d)), at_opener=round(float((d.line_logged == d.open_line).mean()), 3))
                 for (se, st, w), d in g.groupby(["season", "seasontype", "week"])])

    # The fair comparison with the backtest: each game's pick made AT THE OPENER (the side the projection
    # favored against the opening line), graded at the opener, as the backtest does. The logged pick's
    # side is chosen after the line has moved, so grading it at the opener leaves out exactly the games
    # where the line moved past the projection (often opener winners). before_logging: how much of the
    # line's move toward the opener pick happened before the job first saw the line.
    out["spreads"]["opener_picks"] = {src: opener_picks(d) for src, d in done.groupby("source")}
    out["spreads"]["blend_by_side"] = {side: grade_points(d, "spread") for side, d in bd.groupby("side")}
    out["spreads"]["blend_by_version"] = {v: grade_points(d, "spread") for v, d in bd.groupby("model_version")}
    out["spreads"]["blend_by_week"] = [dict(season=int(se), week=int(w), picks=int(len(d)), at_logged=record(d.result_logged),
                                            clv=mean_ci(d.clv)) for (se, st, w), d in bd.groupby(["season", "seasontype", "week"])]

    # calibration: the cover chance the site shows now (shrink and std dev from model.json) against how often
    # those picks covered at the logged line. Approximate for picks logged before November 10, 2026, when
    # the chances weren't scaled yet.
    k, sig = (model.get("shrink") or {}).get("spread", {}).get("blend"), (model.get("sigma") or {}).get("blend")
    if k is not None and sig and len(bd):
        p = bd.edge.astype(float).map(lambda e: normcdf(k * e / sig))
        bins = [(0.5, 0.51), (0.51, 0.52), (0.52, 0.53), (0.53, 0.55), (0.55, 1.01)]
        out["spreads"]["blend_calibration"] = [dict(shown=f"{lo:.0%}-{min(hi, 1):.0%}", picks=int(((p >= lo) & (p < hi)).sum()),
                                                    avg_shown=round(float(p[(p >= lo) & (p < hi)].mean()), 4) if ((p >= lo) & (p < hi)).any() else None,
                                                    covered=record(bd.result_logged[(p >= lo) & (p < hi)]))
                                               for lo, hi in bins]

    # line shopping: how much better the best number was than the logged one, for the pick side
    shop = b[b.best_line.notna()]
    pick_line = np.where(shop.side == "home", shop.line_logged, -shop.line_logged)
    out["spreads"]["blend_shopping"] = dict(picks=int(len(shop)), better_by=mean_ci(shop.best_line - pick_line),
                                            share_better=round(float((shop.best_line > pick_line).mean()), 3) if len(shop) else None)

    td = totals[totals.result_logged != ""]
    out["totals"]["by_source"] = {src: grade_points(d, "total") for src, d in td.groupby("source")}
    return out


def pct(r):
    return "—" if r["pct"] is None else f"{r['w']}-{r['l']} {100 * r['pct']:.1f}%"


def ci(m):
    return "—" if m["mean"] is None else f"{m['mean']:+.2f} (±{m['ci'] or 0:.2f}, {m['n']})"


def print_summary(r):
    print(f"Forward-test health, picks since {r['since']}")
    c = r["spreads"]["capture"]
    print(f"  capture: {c['games']} games, {100 * c['at_opener']:.0f}% logged at ESPN's opener ({100 * c['within_half']:.0f}% within half a point); "
          f"{c['lookahead_openers']} look-ahead openers")
    print("  spreads (graded at the opener | logged line | best number | close; CLV from the logged line | from the opener):")
    for src, x in r["spreads"]["by_source"].items():
        print(f"    {src:11s} {pct(x['at_open']):>17s} | {pct(x['at_logged']):>17s} | {pct(x['at_best']):>15s} | {pct(x['at_close']):>17s}; "
              f"CLV {ci(x['clv_logged'])} | {ci(x['clv_open'])}")
    print("  picks made at the opener and graded there, as the backtest does (record | CLV opener to close | of which before the job saw the line):")
    for src, x in r["spreads"]["opener_picks"].items():
        print(f"    {src:11s} " + " || ".join(f"{th}: {pct(y['at_open'])} | {ci(y['clv_open'])} | {ci(y['before_logging'])}" for th, y in x.items()))
    for side, x in r["spreads"]["blend_by_side"].items():
        print(f"  Blend {side} picks: logged {pct(x['at_logged'])}, CLV {ci(x['clv_logged'])}")
    for v, x in r["spreads"]["blend_by_version"].items():
        print(f"  Blend, model {v}: logged {pct(x['at_logged'])}, opener {pct(x['at_open'])}, CLV {ci(x['clv_logged'])}")
    for row in r["spreads"].get("blend_calibration", []):
        print(f"  shown {row['shown']}: {row['picks']} picks, average shown {row['avg_shown']}, covered {pct(row['covered'])}")
    sh = r["spreads"]["blend_shopping"]
    print(f"  line shopping: {sh['picks']} Blend picks with a best number, better than the logged line by {ci(sh['better_by'])}")
    print("  totals (opener | logged | best | close):")
    for src, x in r["totals"]["by_source"].items():
        print(f"    {src:11s} {pct(x['at_open']):>17s} | {pct(x['at_logged']):>17s} | {pct(x['at_best']):>15s} | {pct(x['at_close']):>17s}; CLV {ci(x['clv_logged'])} | {ci(x['clv_open'])}")


def clean(x):
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, list):
        return [clean(v) for v in x]
    if isinstance(x, (np.floating, float)):
        return None if math.isnan(x) else float(x)
    if isinstance(x, np.integer):
        return int(x)
    return x


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="check the logs against the last commit and exit")
    ap.add_argument("--against", default="HEAD", help="the commit to compare with (default: HEAD)")
    a = ap.parse_args()
    if a.check:
        problems = check(a.against)
        if problems:
            print(f"The pick logs failed {len(problems)} checks against {a.against}:")
            print("\n".join("  " + p for p in problems[:25]))
            sys.exit(1)
        print(f"The pick logs pass every check against {a.against}")
        return
    r = report()
    OUT.write_text(json.dumps(clean(r), indent=1))
    print_summary(r)
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
