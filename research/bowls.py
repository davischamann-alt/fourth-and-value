"""E-002 (research/registry.md): bowl matchups between teams that rarely meet.

Rebuilds every FBS bowl and playoff projection from what was known before each game, adds the four kinds of
extra data the registry lists (conference strength from non-conference games, distance to the site, common
opponents, a coaching change before the bowl) and grades each against the registered decision rule. Then
lists the same data for this season's bowls that have both teams set. Needs the CollegeFootballData key (a
few calls the first time; everything is saved in data/cfbd/). Run from the project folder:

    python research/bowls.py

Blend is FPI + Efficiency + Success rate with the scales fit on the 2023-2024 regular season, as
research/scorecard.py does. The regular-season comparison and the neutral-site regular-season games come from
the scorecard's saved replay of the backtest."""
import datetime as dt
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "research"))
import sources  # noqa: E402
from model import HFA, MAX_OPEN_MOVE, efficiency_diff, fit_efficiency, fit_ratings, pool_fcs, project  # noqa: E402
from scorecard import CACHE, baseline, eff_scale, load_backtest  # noqa: E402

PAST = (2023, 2024, 2025)
CHOOSE, VALIDATE = (2023, 2024), (2025,)
EDGE = 1.5
INDEPENDENT = "FBS Independents"
NAMES = {"conference": "Conference strength from non-conference games", "distance": "Distance to the site",
         "common": "Common opponents", "coach": "A coaching change before the bowl"}
RNG = np.random.default_rng(2026)


# ---------- data ----------

def regular_season():
    """The backtest replay's rows (regular season, weeks 3+), from the scorecard's saved copy. A copy from an
    earlier day is fine here: only 2023-2025 are used, and those don't change."""
    saved = sorted(CACHE.glob("backtest_*.pkl"))
    return pd.read_pickle(saved[-1]) if saved else load_backtest()


def fpi_snapshots(season, current):
    """[(time taken, {team id: FPI})]: ESPN's weekly snapshots, plus today's FPI for the season being played.
    A projection uses the newest one taken before kickoff."""
    snaps = []
    for w in range(1, 17):
        try:
            if x := sources.weekly_fpi(season, w):
                snaps.append(x)
        except Exception:
            pass
    if current:
        snaps.append((pd.Timestamp.now(tz="UTC"), sources.espn_fpi(season)))
    return snaps


def fpi_before(snaps, when):
    before = [x for x in snaps if x[0] < when]
    return max(before, key=lambda x: x[0])[1] if before else {}


def book_lines(raw):
    """{game id: (closing home line, opening home line or None)}, preferring a book with an opener, as
    sources.cfbd_season does. Openers that moved MAX_OPEN_MOVE or more are look-ahead numbers and dropped."""
    out = {}
    for g in raw:
        books = {b["provider"]: b for b in g.get("lines", []) if b.get("spread") is not None}
        pick = next((books[p] for p in sources.BOOKS if p in books and books[p].get("spreadOpen") is not None),
                    next((books[p] for p in sources.BOOKS if p in books), next(iter(books.values()), None)))
        if pick:
            close, op = float(pick["spread"]), pick.get("spreadOpen")
            op = None if op is None or abs(float(op) - close) >= MAX_OPEN_MOVE else float(op)
            out[str(g["id"])] = (close, op)
    return out


def miles(a, b):
    (la1, lo1), (la2, lo2) = [(math.radians(x), math.radians(y)) for x, y in (a, b)]
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 3958.8 * math.asin(math.sqrt(h))


class Season:
    """One season's games and ratings, keyed by ESPN team id (CollegeFootballData uses ESPN's ids)."""

    def __init__(self, season, scales, venues):
        self.season, self.scales, self.venues = season, scales, venues
        self.current = season == sources.season_of(dt.date.today())
        age = 24 if self.current else None
        self.reg = [g for g in sources.cfbd("/games", age, year=season, seasonType="regular")
                    if g.get("completed") and g.get("homePoints") is not None]
        self.post = [] if self.current else [
            g for g in sources.cfbd("/games", year=season, seasonType="postseason")
            if g.get("completed") and g.get("homePoints") is not None
            and g.get("homeClassification") == "fbs" and g.get("awayClassification") == "fbs"]
        self.fbs = {str(g[f"{s}Id"]) for g in self.reg for s in ("home", "away") if g.get(f"{s}Classification") == "fbs"}
        self.fbs_names = {g[f"{s}Team"] for g in self.reg for s in ("home", "away") if g.get(f"{s}Classification") == "fbs"}
        self.name = {str(g[f"{s}Id"]): g[f"{s}Team"] for g in self.reg + self.post for s in ("home", "away")}
        self.conf = {}
        for g in sorted(self.reg, key=lambda g: g["startDate"]):
            for s in ("home", "away"):
                self.conf[str(g[f"{s}Id"])] = g.get(f"{s}Conference") or INDEPENDENT
        self.snaps = fpi_snapshots(season, self.current)
        self.er = fit_efficiency(*sources.efficiency_rows(season, current=self.current))
        self.sr = fit_efficiency(*sources.success_rows(season, current=self.current))
        self.lines = {} if self.current else book_lines(sources.cfbd("/lines", year=season, seasonType="postseason"))
        self._ratings = {}
        self.stadium = self.home_stadiums()
        self.margins = self.opponent_margins()
        first_bowl = min((pd.Timestamp(g["startDate"]) for g in self.post), default=pd.Timestamp.now(tz="UTC"))
        self.strength = self.conference_strength(fpi_before(self.snaps, first_bowl))

    def blend(self, hid, aid, neutral, fpi):
        """(Blend, FPI, Efficiency, Success rate) projected home margins; Blend needs FPI and Efficiency."""
        hf = 0.0 if neutral else HFA
        f = fpi[hid] - fpi[aid] + hf if hid in fpi and aid in fpi else None
        ed, sd = efficiency_diff(hid, aid, self.er), efficiency_diff(hid, aid, self.sr)
        e = None if ed is None else self.scales["eff"] * ed + hf
        s = None if sd is None else self.scales["sr"] * sd + hf
        if f is None or e is None:
            return None, f, e, s
        parts = [x for x in (f, e, s) if x is not None]
        return sum(parts) / len(parts), f, e, s

    def points(self, home, away, neutral, start):
        """Adjusted-points home margin, fit on every game (regular and postseason) before `start`."""
        earlier = [g for g in self.reg + self.post if pd.Timestamp(g["startDate"]) < start]
        if len(earlier) not in self._ratings:
            fit = [(g["homeTeam"], g["awayTeam"], g["homePoints"], g["awayPoints"], g["neutralSite"]) for g in earlier]
            self._ratings[len(earlier)] = fit_ratings(pool_fcs(fit, self.fbs_names))[0].set_index("team")
        p = project(home, away, self._ratings[len(earlier)], neutral, HFA)
        return None if p is None else p[0] - p[1]

    def home_stadiums(self):
        """{team id: (lat, lon)} of the venue where the team played most of its home games."""
        used = defaultdict(Counter)
        for g in self.reg:
            if not g["neutralSite"] and g.get("venueId") is not None:
                used[str(g["homeId"])][g["venueId"]] += 1
        return {t: self.venues[c.most_common(1)[0][0]] for t, c in used.items() if c.most_common(1)[0][0] in self.venues}

    def opponent_margins(self):
        """{team id: {FBS opponent id: [margins]}}, each with home field taken out (3.0 off at home, on away)."""
        out = defaultdict(lambda: defaultdict(list))
        for g in self.reg:
            h, a = str(g["homeId"]), str(g["awayId"])
            if h not in self.fbs or a not in self.fbs:
                continue
            m = g["homePoints"] - g["awayPoints"] - (0 if g["neutralSite"] else HFA)
            out[h][a].append(m)
            out[a][h].append(-m)
        return out

    def conference_strength(self, fpi_end):
        """{conference: (average amount its teams beat Blend's end-of-season projection in regular-season
        games against FBS teams from other conferences, games)}."""
        got = defaultdict(list)
        for g in self.reg:
            h, a = str(g["homeId"]), str(g["awayId"])
            hc, ac = g.get("homeConference") or INDEPENDENT, g.get("awayConference") or INDEPENDENT
            if h not in self.fbs or a not in self.fbs or hc == ac:
                continue
            b = self.blend(h, a, g["neutralSite"], fpi_end)[0]
            if b is None:
                continue
            r = g["homePoints"] - g["awayPoints"] - b
            got[hc].append(r)
            got[ac].append(-r)
        return {c: (float(np.mean(v)), len(v)) for c, v in got.items()}

    def features(self, hid, aid, hconf, aconf, neutral, venue, blend):
        """The four registered features, each signed toward the home team, plus what went into them."""
        sh, sa = self.strength.get(hconf, (0.0, 0)), self.strength.get(aconf, (0.0, 0))
        out = dict(conference=sh[0] - sa[0], conf_home=sh[0], conf_away=sa[0])
        dh = da = None
        if venue in self.venues and hid in self.stadium and aid in self.stadium:
            dh, da = miles(self.stadium[hid], self.venues[venue]), miles(self.stadium[aid], self.venues[venue])
        out.update(miles_home=dh, miles_away=da,
                   distance=math.log2((da + 100) / (dh + 100)) if neutral and dh is not None else 0.0)
        common = sorted(set(self.margins[hid]) & set(self.margins[aid]) - {hid, aid})
        co = None
        if common:
            co = float(np.mean([np.mean(self.margins[hid][c]) - np.mean(self.margins[aid][c]) for c in common]))
            co += 0 if neutral else HFA
        out.update(n_common=len(common), common_names=", ".join(self.name.get(c, c) for c in common),
                   common_margin=co, common=0.0 if co is None or blend is None else co - blend)
        return out


def coaching_changes(season, post):
    """Team ids whose bowl was coached by an interim or new coach: CollegeFootballData lists a coach for the
    team that season whose games are no more than the team's postseason games."""
    n_post = Counter(str(g[f"{s}Id"]) for g in post for s in ("home", "away"))
    out = set()
    for c in sources.cfbd("/coaches", year=season):
        for s in c["seasons"]:
            t = str(s.get("teamId"))
            if s["year"] == season and t in n_post and 1 <= (s.get("games") or 0) <= n_post[t]:
                out.add(t)
    return out


def is_playoff(g):
    return bool(g.get("playoff")) or bool(re.search(r"playoff|cfp", g.get("notes") or "", re.I))


def bowl_rows(S):
    """One row per finished FBS bowl or playoff game with a line: projections made before kickoff, the line,
    the result and the four features."""
    changed = coaching_changes(S.season, S.post)
    rows = []
    for g in S.post:
        gid, hid, aid = str(g["id"]), str(g["homeId"]), str(g["awayId"])
        if gid not in S.lines:
            continue
        start = pd.Timestamp(g["startDate"])
        b, f, e, s = S.blend(hid, aid, g["neutralSite"], fpi_before(S.snaps, start))
        if b is None:
            continue
        close, op = S.lines[gid]
        row = dict(season=S.season, id=gid, game=f"{g['awayTeam']} vs {g['homeTeam']}", bowl=g.get("notes") or "",
                   playoff=is_playoff(g), neutral=bool(g["neutralSite"]), line=close, open_line=op,
                   final_margin=g["homePoints"] - g["awayPoints"], blend=b, fpi=f, efficiency=e, success=s,
                   points=S.points(g["homeTeam"], g["awayTeam"], g["neutralSite"], start),
                   coach=float(aid in changed) - float(hid in changed),
                   coach_teams=", ".join(S.name[t] for t in (hid, aid) if t in changed))
        row.update(S.features(hid, aid, g.get("homeConference") or INDEPENDENT, g.get("awayConference") or INDEPENDENT,
                              g["neutralSite"], g.get("venueId"), b))
        rows.append(row)
    return pd.DataFrame(rows)


def neutral_regular(res, seasons):
    """The backtest's neutral-site regular-season games with their Blend and distance feature."""
    blend = baseline(res)["blend"]
    out = []
    for y in PAST:
        S = seasons[y]
        info = {str(g["id"]): g for g in S.reg}
        d = res[(res.season == y) & res.neutral.astype(bool) & blend.notna()]
        for i, r in d.iterrows():
            g = info.get(str(r.id))
            if g is None:
                continue
            hid, aid = str(g["homeId"]), str(g["awayId"])
            f = S.features(hid, aid, S.conf.get(hid), S.conf.get(aid), True, g.get("venueId"), blend[i])
            out.append(dict(season=y, id=str(r.id), game=r.game, line=r.line, open_line=r.open_line,
                            final_margin=r.final_margin, blend=blend[i], distance=f["distance"],
                            miles_home=f["miles_home"], miles_away=f["miles_away"]))
    return pd.DataFrame(out)


# ---------- grading ----------

def record(won):
    w, l = int((won > 0).sum()), int((won < 0).sum())
    if not w + l:
        return "—"
    p = w / (w + l)
    return f"{w}-{l} {100 * p:.1f}% (±{100 * 1.96 * math.sqrt(p * (1 - p) / (w + l)):.1f})"


def picks(d, p):
    """Per game: 1.5+ pick made at the opener (0/1), its result there (+1/-1/0) and CLV to the close."""
    real = d.open_line.notna()
    e = p + d.open_line
    s = np.sign(e).where(real & (e.abs() >= EDGE), 0).fillna(0)
    won = np.sign((d.final_margin + d.open_line) * s).fillna(0)
    clv = ((d.open_line - d.line) * s).fillna(0)
    return (s != 0).astype(float).to_numpy(), won.to_numpy(), clv.to_numpy()


def rmse(x):
    x = pd.Series(x).dropna()
    return float(np.sqrt((x ** 2).mean())) if len(x) else float("nan")


def diagnostics(name, d, cols=("blend", "fpi", "efficiency", "success", "points")):
    d = d[d.blend.notna() & d.line.notna()]
    o = d[d.open_line.notna()]
    acc = " ".join(f"{c} {rmse(d[c] - d.final_margin):.2f}" for c in cols if c in d)
    pk, won, clv = picks(d, d.blend)
    print(f"  {name:24s} games {len(d):4d} | RMSE {acc} | close {rmse(-d.line - d.final_margin):.2f}, "
          f"opener {rmse(-o.open_line - o.final_margin):.2f} (n={len(o)})")
    print(f"  {'':24s} Blend 1.5+ picks made at the opener: {record(won[pk > 0])}, CLV to the close "
          f"{clv[pk > 0].mean():+.2f} | line move opener to close: average {(o.open_line - o.line).abs().mean():.2f} points")


def boot(fn, n, reps=4000):
    """95% interval of fn(index sample) by resampling games."""
    vals = np.array([fn(RNG.integers(0, n, n)) for _ in range(reps)])
    vals = vals[np.isfinite(vals)]
    return np.percentile(vals, 2.5), np.percentile(vals, 97.5)


def fit_k(x, r):
    """Least squares without a constant: k, its 95% margin of error, and how many games have x != 0."""
    x, r = np.asarray(x, float), np.asarray(r, float)
    sxx = float(x @ x)
    if not sxx:
        return float("nan"), float("nan"), 0
    k = float(x @ r) / sxx
    s2 = float(((r - k * x) ** 2).sum()) / (len(x) - 1)
    return k, 1.96 * math.sqrt(s2 / sxx), int((x != 0).sum())


def compare(d, x, k):
    """Blend against Blend + k*x on the games in d: RMSE against results (and the change's 95% interval),
    RMSE against the closing line, and 1.5+ picks made at the opener (record, CLV and the CLV change)."""
    p0, p1 = d.blend, d.blend + k * x
    e0, e1 = (p0 - d.final_margin).to_numpy(), (p1 - d.final_margin).to_numpy()
    lo, hi = boot(lambda i: math.sqrt((e1[i] ** 2).mean()) - math.sqrt((e0[i] ** 2).mean()), len(d))
    a0, w0, c0 = picks(d, p0)
    a1, w1, c1 = picks(d, p1)
    ratio = lambda c, a, i: c[i].sum() / a[i].sum() if a[i].sum() else np.nan
    dclv = ratio(c1, a1, slice(None)) - ratio(c0, a0, slice(None))
    clo, chi = boot(lambda i: ratio(c1, a1, i) - ratio(c0, a0, i), len(d))
    return dict(rmse0=rmse(e0), rmse1=rmse(e1), drmse=rmse(e1) - rmse(e0), drmse_ci=(lo, hi),
                close0=rmse(p0 + d.line), close1=rmse(p1 + d.line),
                rec0=record(w0[a0 > 0]), rec1=record(w1[a1 > 0]), clv0=c0[a0 > 0].mean(), clv1=c1[a1 > 0].mean(),
                dclv=dclv, dclv_moe=(chi - clo) / 2, n=len(d))


def show(label, c):
    print(f"    {label:22s} RMSE vs results {c['rmse0']:.3f} -> {c['rmse1']:.3f} ({c['drmse']:+.3f}, "
          f"95% {c['drmse_ci'][0]:+.3f} to {c['drmse_ci'][1]:+.3f}) | vs the close {c['close0']:.2f} -> {c['close1']:.2f}"
          f" | picks at the opener {c['rec0']} -> {c['rec1']}, CLV {c['clv0']:+.2f} -> {c['clv1']:+.2f} "
          f"(change {c['dclv']:+.2f} ±{c['dclv_moe']:.2f}) | {c['n']} games")


def test(feature, bowls, extra=None):
    """Fit k on the 2023-2024 games, then grade on each split against the registered rule."""
    fit = bowls[bowls.season.isin(CHOOSE)]
    if extra is not None:
        fit = pd.concat([fit, extra[extra.season.isin(CHOOSE)]], ignore_index=True)
    k, moe, nz = fit_k(fit[feature], fit.final_margin - fit.blend)
    print(f"\n  {NAMES[feature]}: k = {k:+.3f} (±{moe:.3f}) from {len(fit)} games, {nz} with the feature")
    out = {}
    for label, seasons in (("2023-2024 (choose)", CHOOSE), ("2025 (validate)", VALIDATE)):
        d = bowls[bowls.season.isin(seasons)].reset_index(drop=True)
        out[label] = c = compare(d, d[feature], k)
        show(label + ", bowls", c)
        if extra is not None:
            e = pd.concat([d, extra[extra.season.isin(seasons)]], ignore_index=True)
            show(label + ", + neutral reg.", compare(e, e[feature], k))
    r1 = k > 0 and k - moe > 0
    v = out["2025 (validate)"]
    r2 = v["drmse"] < 0 and v["dclv"] >= -v["dclv_moe"]
    print(f"    Rule 1 (2023-2024: k positive, margin excludes zero): {'passes' if r1 else 'fails'}. "
          f"Rule 2 (2025: RMSE lower, CLV not lower by more than its margin): {'passes' if r2 else 'fails'}. "
          + ("Rule 3: grade the 2026 bowls once they're played." if r1 and r2 else "Rule 3 doesn't come up."))


# ---------- this season ----------

def upcoming(S, by_name, by_city):
    """The extra data for this season's bowls that have both teams set (ESPN's postseason listing). ESPN's
    venues are matched to CollegeFootballData's by name, or else by city."""
    events = sources.espn_events(dates=S.season, seasontype=3, week=1)
    print(f"\n{S.season} bowls with both teams set ({len(events)} postseason games listed):")
    shown = 0
    for e in sorted(events, key=lambda e: e["date"]):
        c = e["competitions"][0]
        t = {x["homeAway"]: x["team"] for x in c["competitors"]}
        hid, aid = str(t["home"].get("id")), str(t["away"].get("id"))
        if hid not in S.fbs or aid not in S.fbs:
            continue
        v = c.get("venue") or {}
        venue = by_name.get((v.get("fullName") or "").lower()) or by_city.get(
            ((v.get("address") or {}).get("city"), (v.get("address") or {}).get("state")))
        neutral = bool(c.get("neutralSite"))
        b = S.blend(hid, aid, neutral, fpi_before(S.snaps, pd.Timestamp(e["date"])))[0]
        f = S.features(hid, aid, S.conf.get(hid), S.conf.get(aid), neutral, venue, b)
        note = (c.get("notes") or [{}])[0].get("headline") or ""
        h, a = S.name.get(hid, hid), S.name.get(aid, aid)
        print(f"  {e['date'][:10]} {a} vs {h} ({note}{'' if neutral else ', on campus'})")
        print(f"      conference figure: {S.conf.get(aid)} {f['conf_away']:+.1f}, {S.conf.get(hid)} {f['conf_home']:+.1f}"
              + (f" | miles to the site: {a} {f['miles_away']:.0f}, {h} {f['miles_home']:.0f}" if f["miles_home"] is not None else "")
              + (f" | common opponents ({f['n_common']}): {f['common_names']}; margin {f['common_margin']:+.1f} for {h}"
                 if f["n_common"] else " | no common opponents")
              + (f" | Blend {b:+.1f} for {h}" if b is not None else ""))
        shown += 1
    if not shown:
        print("  None yet.")


def main():
    venues_raw = sources.cfbd("/venues")
    venues = {v["id"]: (v["latitude"], v["longitude"]) for v in venues_raw if v.get("latitude") is not None}
    by_name, by_city = {}, {}
    for v in sorted(venues_raw, key=lambda v: v.get("capacity") or 0):  # the biggest venue wins a shared name or city
        if v["id"] in venues:
            by_name[v["name"].lower()] = v["id"]
            by_city[(v.get("city"), v.get("state"))] = v["id"]

    res = regular_season()
    scales = dict(eff=eff_scale(res, "eff_diff", HFA), sr=eff_scale(res, "sr_diff", HFA))
    print(f"Scales fit on the 2023-2024 regular season: Efficiency {scales['eff']:.2f}, Success rate {scales['sr']:.2f}")
    seasons = {y: Season(y, scales, venues) for y in PAST}
    bowls = pd.concat([bowl_rows(seasons[y]) for y in PAST], ignore_index=True)
    print(f"Bowls and playoff games rebuilt: {len(bowls)} "
          f"({', '.join(f'{y}: {(bowls.season == y).sum()}' for y in PAST)}); "
          f"{int(bowls.playoff.sum())} playoff games; {int(bowls.open_line.notna().sum())} with a real opener")

    print("\nDiagnostics, 2023-2025:")
    reg = res[res.season.isin(PAST)].copy()
    b = baseline(res)
    for c in ("blend", "fpi", "efficiency", "success", "points"):
        reg[c] = b[c][reg.index]
    diagnostics("regular season, wk 3+", reg)
    diagnostics("bowls outside the playoff", bowls[~bowls.playoff])
    diagnostics("playoff games", bowls[bowls.playoff])

    extra = neutral_regular(res, seasons)
    print(f"\nTests (k fit on 2023-2024; each row: Blend -> Blend + k x feature). "
          f"Neutral-site regular-season games for the distance test: {len(extra)}")
    print(f"  Coverage: conference figure {int((bowls.conference != 0).sum())} of {len(bowls)} bowls; "
          f"distance {int((bowls.distance != 0).sum())}; common opponents {int((bowls.n_common > 0).sum())} "
          f"(1: {int((bowls.n_common == 1).sum())}, 2+: {int((bowls.n_common > 1).sum())}); "
          f"coaching change {int((bowls.coach != 0).sum())} ({'; '.join(bowls.coach_teams[bowls.coach != 0])})")
    for feat in ("conference", "distance", "common", "coach"):
        test(feat, bowls, extra if feat == "distance" else None)

    print("\nConference figures (average points the conference's teams beat Blend's end-of-season projection "
          "in non-conference games against FBS teams):")
    for y in PAST:
        s = sorted(seasons[y].strength.items(), key=lambda x: -x[1][0])
        print(f"  {y}: " + "; ".join(f"{c} {m:+.1f} ({n})" for c, (m, n) in s))

    out = CACHE / "bowls.csv"
    bowls.to_csv(out, index=False)
    print(f"\nPer-game rows saved to {out.relative_to(ROOT)}")

    now = sources.season_of(dt.date.today())
    if now not in PAST:
        S = Season(now, scales, venues)
        print(f"\n{now} conference figures: " + "; ".join(
            f"{c} {m:+.1f} ({n})" for c, (m, n) in sorted(S.strength.items(), key=lambda x: -x[1][0])))
        upcoming(S, by_name, by_city)


if __name__ == "__main__":
    main()
