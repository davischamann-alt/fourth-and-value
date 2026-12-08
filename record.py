"""Forward test: records lines and the model's picks before kickoff, then grades them. Run by the
GitHub job every two hours, or by hand:

    python record.py

Writes these files:
  data/live/line_history.csv  every line change seen, with the time it was seen
  data/live/picks.csv         each game's pick from every source, logged the first time the game
                              has a line and never changed after; closing line and result are
                              filled in later
  data/live/total_picks.csv   the same for over/unders, logged the first time a game has a total
  data/live/qb_adjust_log.csv the quarterback placeholders that were part of a logged pick
  site/data/live.json         the summary the website's Track record tab shows
  site/data/game_log.json     each recent game's line history and logged picks, for the website's
                              game detail view

Because the job commits these files to git each run, the repository history proves every pick
was recorded before its game started."""
import datetime as dt
import json

import pandas as pd

import sources
from build_site import clean
from model import HFA, MODEL_VERSION, anchored_total, model_version_at, project, projections

LIVE = sources.DATA / "live"
LINES, PICKS, TOTALS = LIVE / "line_history.csv", LIVE / "picks.csv", LIVE / "total_picks.csv"
SITE_LIVE = sources.DATA.parent / "site" / "data" / "live.json"
SITE_GAMES = sources.DATA.parent / "site" / "data" / "game_log.json"
# Quarterback placeholders (model.QB_OUT_POINTS): build_props.py works out which teams get one and
# commits them here, since it runs after this script. QB_LOG keeps the ones a logged pick included,
# so a pick's margin can always be traced back to the ratings alone.
QB_ADJUST, QB_LOG = LIVE / "qb_adjust.json", LIVE / "qb_adjust_log.csv"
QB_LOG_COLS = ["logged_at", "id", "kickoff", "team", "side", "points", "why", "player"]
STRONG, LEAN = 3.0, 1.5
# Blend first: it's the site's default projection for spreads (Market-anchored was until November 10, 2026)
SOURCES = {"blend": "Blend", "fpi": "ESPN FPI", "efficiency": "Efficiency", "success": "Success rate",
           "anchored": "Market-anchored", "points": "Adjusted points"}
DEFAULT = "blend"
TOTAL_SOURCES = {"anchored": "Market-anchored", "points": "Adjusted points"}  # FPI doesn't project scoring
LINE_COLS = ["seen_at", "id", "season", "week", "kickoff", "home", "away", "line", "open_line", "total"]
# Measurement columns (added November 28, 2026), after the original ones, so the forward test can tell
# the model's quality apart from when the line was caught. model_version to best_age_min are written
# when a pick is logged and never changed, like the columns up to "tier":
#   model_version  which version of the projections made the pick (model.MODEL_VERSIONS)
#   price_logged   ESPN's price for the pick side at the logged number (-110)
#   edge_at_open   the pick side's edge at ESPN's opening number (negative: the opener was on the other side)
#   best_line, best_price, best_books, best_age_min
#                  the best number for the pick side across sportsbooks (as the picked team's line, or
#                  the total), its price, how many books were quoted, and how old those numbers were, from
#                  the last line-shopping check (odds.py runs after this script). No book is named.
# result_at_open, clv_from_open and result_best are filled in after the game, like result_logged: the
# pick graded at the opener and at the best number, and the line's move from the opener to the close.
# Picks logged before November 28, 2026 got these from what the log already had (see backfill).
MEASURE_COLS = ["model_version", "price_logged", "edge_at_open", "best_line", "best_price", "best_books", "best_age_min",
                "result_at_open", "clv_from_open", "result_best"]
# columns up to "tier" are written once when a pick is logged and never edited
PICK_COLS = ["logged_at", "id", "season", "seasontype", "week", "kickoff", "home", "away", "neutral", "source",
             "margin", "line_logged", "open_line", "edge", "side", "tier",
             "close_line", "final_margin", "result_logged", "result_close", "clv"] + MEASURE_COLS
# the same for over/unders: proj is the projected total, side is "over" or "under"
TOTAL_COLS = ["logged_at", "id", "season", "seasontype", "week", "kickoff", "home", "away", "neutral", "source",
              "proj", "total_logged", "open_total", "edge", "side", "tier",
              "close_total", "final_total", "result_logged", "result_close", "clv"] + MEASURE_COLS
# never changed once written (health.py --check holds every run to this)
PICK_LOGGED = PICK_COLS[:PICK_COLS.index("tier") + 1] + MEASURE_COLS[:7]
TOTAL_LOGGED = TOTAL_COLS[:TOTAL_COLS.index("tier") + 1] + MEASURE_COLS[:7]
TEXT_COLS = ("result_logged", "result_close", "result_at_open", "result_best", "model_version")
# line shopping (odds.py): its latest numbers, and a timestamped record of every change
BEST_LINES, ODDS_HISTORY = LIVE / "best_lines.json", LIVE / "odds_history.csv"
SHOP_MAX_AGE_MIN = 12 * 60   # older numbers aren't the market at pick time (the site ignores them too)
SHOP_MAX_OFF = 1.5           # odds.MAX_OFF: a best number this far from the middle of the books is a feed error


def load(path, cols):
    return pd.read_csv(path, dtype={"id": str}) if path.exists() else pd.DataFrame(columns=cols)


def load_log(path, cols):
    """A pick log with every column in order (a log from before the measurement columns gets them blank)."""
    return load(path, cols).reindex(columns=cols).astype({c: object for c in TEXT_COLS})


def shop_snapshot(now):
    """({game id: line-shopping numbers}, their age in minutes) from odds.py's best_lines.json, or ({}, None)
    when there are none or they're older than SHOP_MAX_AGE_MIN. odds.py runs after this script, so they're
    from an earlier run: within 30 minutes on Sunday afternoons, up to 8 hours otherwise."""
    try:
        st = json.loads(BEST_LINES.read_text())
        age = (pd.Timestamp(now) - pd.Timestamp(st["fetched_at"])).total_seconds() / 60
    except (OSError, ValueError, KeyError, TypeError):
        return {}, None
    return (st.get("games") or {}, round(age)) if 0 <= age <= SHOP_MAX_AGE_MIN else ({}, None)


def best_for(o, market, side):
    """(best number, its price) for the pick side from one game's line-shopping numbers: a spread as the
    picked team's own line, a total as the total. (None, None) if there isn't one, or if it's more than
    SHOP_MAX_OFF from the middle of the books, as on the site."""
    if not o:
        return None, None
    if market == "spread":
        raw, price, mid = ((o.get("home_best"), o.get("home_price")) if side == "home" else (o.get("away_best"), o.get("away_price"))) + (o.get("spread_mid"),)
    else:
        raw, price, mid = ((o.get("over_best"), o.get("over_price")) if side == "over" else (o.get("under_best"), o.get("under_price"))) + (o.get("total_mid"),)
    if raw is None or pd.isna(raw) or (mid is not None and not pd.isna(mid) and abs(raw - mid) > SHOP_MAX_OFF):
        return None, None
    line = -raw if market == "spread" and side == "away" else raw   # odds.py keeps every spread as the home line
    return float(line), (None if price is None or pd.isna(price) else int(price))


def measure(g, market, side, value, shop):
    """The logged-time measurement columns for a new pick. value: the projected home margin (spread) or
    total; shop: shop_snapshot()."""
    s = 1 if side in ("home", "over") else -1
    if market == "spread":
        price, opener = (g.home_price if side == "home" else g.away_price), g.open_line
        edge_open = None if pd.isna(opener) else round((value + opener) * s, 2)
    else:
        price, opener = (g.over_price if side == "over" else g.under_price), g.open_total
        edge_open = None if pd.isna(opener) else round((value - opener) * s, 2)
    games, age = shop
    o = games.get(str(g.id)) if games else None
    best, best_price = best_for(o, market, side)
    return dict(model_version=MODEL_VERSION, price_logged=None if price is None or pd.isna(price) else int(price),
                edge_at_open=edge_open, best_line=best, best_price=best_price,
                best_books=o.get("books") if best is not None else None, best_age_min=age if best is not None else None)


def backfill(df, market):
    """Fills the logged-time measurement columns of picks logged before they existed (the rows with no
    model_version): the model version live at the logged time, the edge at ESPN's opener, and the best
    number as of the last line-shopping change before the pick, from odds_history.csv (which keeps
    numbers, not prices or fetch times, so best_price and best_age_min stay blank). No price at the
    logged number was kept, so price_logged stays blank. Runs once: afterward every row has a version."""
    old = df.model_version.isna()
    if not old.any():
        return df
    hist = pd.read_csv(ODDS_HISTORY, dtype={"id": str}) if ODDS_HISTORY.exists() else pd.DataFrame(columns=["seen_at", "id"])
    hist["t"] = pd.to_datetime(hist.seen_at, utc=True)
    by_game = {gid: d.sort_values("t") for gid, d in hist.groupby("id")}
    for i in df.index[old]:
        p = df.loc[i]
        s = 1 if p.side in ("home", "over") else -1
        df.at[i, "model_version"] = model_version_at(p.logged_at)
        if market == "spread" and pd.notna(p.open_line):
            df.at[i, "edge_at_open"] = round((p.margin + p.open_line) * s, 2)
        elif market == "total" and pd.notna(p.open_total):
            df.at[i, "edge_at_open"] = round((p.proj - p.open_total) * s, 2)
        h = by_game.get(p.id)
        seen = None if h is None else h[h.t <= pd.Timestamp(p.logged_at)]
        if seen is not None and len(seen):
            o = seen.iloc[-1].to_dict()
            best, _ = best_for(o, market, p.side)
            if best is not None:
                df.at[i, "best_line"], df.at[i, "best_books"] = best, o.get("books")
    return df


def grade_extra(df, market):
    """Fills result_at_open, clv_from_open and result_best for finished games, including games graded
    before those columns existed. Only blanks are filled."""
    opener, close, final = ("open_line", "close_line", "final_margin") if market == "spread" else ("open_total", "close_total", "final_total")
    grade = (lambda f, line, side: ats(f, line, side)) if market == "spread" else (lambda f, line, side: over_under(f, line, side))
    for i, p in df[df[final].notna()].iterrows():
        s = 1 if p.side in ("home", "over") else -1
        if pd.isna(p.result_at_open) and pd.notna(p[opener]):
            df.at[i, "result_at_open"] = grade(p[final], p[opener], p.side)
        if pd.isna(p.clv_from_open) and pd.notna(p[opener]) and pd.notna(p[close]):
            # a spread gains when the picked side's line falls; a total when it moves the pick's way
            df.at[i, "clv_from_open"] = round(((p[opener] - p[close]) if market == "spread" else (p[close] - p[opener])) * s, 2)
        if pd.isna(p.result_best) and pd.notna(p.best_line):
            # best_line is the picked team's own line; ats() takes the home line
            line = p.best_line * s if market == "spread" else p.best_line
            df.at[i, "result_best"] = grade(p[final], line, p.side)
    return df


def weeks_to_check():
    """The current week, plus the next one so Sunday's opening lines for it are caught. In the next-to-last
    week of the regular season the bowls week is read too: on selection Sunday the playoff's lines open
    with one more regular-season week (Army-Navy) still ahead. In 2026 the four first-round lines were up
    on Sunday, December 6, and the job first saw them Monday morning, after ESPN's week changed."""
    games, info = sources.week_scoreboard()
    out = [(info, games)]
    cal, key = info["calendar"], (info["seasontype"], info["week"])
    if key in cal:
        i = cal.index(key)
        ahead = 2 if [st for st, _ in cal[i:i + 3]] == [2, 2, 3] else 1
        seen = set(games.id)
        for st, wk in cal[i + 1:i + 1 + ahead]:
            nxt, ninfo = sources.week_scoreboard(info["season"], st, wk)
            # ESPN's "Bowls" week also lists every playoff game, and so does its "CFP" week: keep each once
            nxt = nxt[~nxt.id.isin(seen)]
            seen |= set(nxt.id)
            out.append((ninfo, nxt))
    return out


def record_lines(weeks, now):
    hist = load(LINES, LINE_COLS)
    last = hist.drop_duplicates("id", keep="last").set_index("id")
    new = []
    for info, games in weeks:
        for g in games[(games.state == "pre") & games.line.notna()].itertuples():
            prev = last.loc[g.id] if g.id in last.index else None
            if prev is not None and prev["line"] == g.line and (prev["total"] == g.total or
                                                                (pd.isna(prev["total"]) and pd.isna(g.total))):
                continue
            new.append(dict(seen_at=now, id=g.id, season=info["season"], week=info["week"], kickoff=g.kickoff,
                            home=g.home, away=g.away, line=g.line, open_line=g.open_line, total=g.total))
    if new:
        pd.concat([hist, pd.DataFrame(new, columns=LINE_COLS)], ignore_index=True).to_csv(LINES, index=False)
    return len(new)


def qb_adjustments():
    """{team id: placeholder} as build_props.qb_adjust last wrote them, or {} if there are none yet."""
    try:
        return json.loads(QB_ADJUST.read_text())
    except (OSError, ValueError):
        return {}


def qb_for(g, adjust):
    """[(side, placeholder)] for the teams in this game with a quarterback placeholder on it."""
    out = []
    for side, tid in (("home", g.home_id), ("away", g.away_id)):
        a = adjust.get(str(tid))
        if a and str(a.get("game_id")) == str(g.id) and a.get("points"):
            out.append((side, a))
    return out


def qb_shift(applied):
    """Points to add to the home margin (model.projections' qb): off the home team, onto it for the away team's."""
    return sum(a["points"] * (-1 if side == "home" else 1) for side, a in applied)


def log_picks(weeks, picks, ratings, weights, now, eff_scale=None, sr_scale=None, adjust=None, shop=({}, None)):
    """Logs every source's pick for games seen with a line for the first time. adjust: the quarterback
    placeholders in force (qb_adjustments), which are part of the projection being logged. Returns
    (picks, games logged, the placeholders used as QB_LOG rows)."""
    have = set(picks["id"])
    new, used = [], []
    for info, games in weeks:
        for g in games[(games.state == "pre") & games.line.notna()].itertuples():
            if g.id in have:
                continue
            applied = qb_for(g, adjust or {})
            proj = projections(g.home, g.away, ratings, g.neutral, HFA, g.line, weights, eff_scale, sr_scale, qb=qb_shift(applied))
            used += [dict(logged_at=now, id=g.id, kickoff=g.kickoff, team=a.get("team") or getattr(g, side), side=side,
                          points=a["points"], why=a.get("why"), player=a.get("player")) for side, a in applied]
            for src, m in proj.items():
                if m is None:
                    continue
                edge = m + g.line
                side = "home" if edge >= 0 else "away"
                new.append(dict(logged_at=now, id=g.id, season=info["season"], seasontype=info["seasontype"],
                                week=info["week"], kickoff=g.kickoff, home=g.home, away=g.away, neutral=g.neutral,
                                source=src, margin=round(m, 2), line_logged=g.line, open_line=g.open_line,
                                edge=round(abs(edge), 2), side=side, tier=tier_of(abs(edge)),
                                **measure(g, "spread", side, m, shop)))
    return pd.concat([picks, pd.DataFrame(new, columns=PICK_COLS)], ignore_index=True), len({p["id"] for p in new}), used


def tier_of(edge):
    return "strong" if edge >= STRONG else "lean" if edge >= LEAN else "small"


def log_totals(weeks, totals, ratings, weights, now, shop=({}, None)):
    """Logs every totals source's over/under pick for games seen with a total for the first time."""
    have = set(totals["id"])
    new = []
    for info, games in weeks:
        for g in games[(games.state == "pre") & games.total.notna()].itertuples():
            if g.id in have or (p := project(g.home, g.away, ratings, g.neutral, HFA)) is None:
                continue
            pts = p[0] + p[1]
            proj = {"points": pts, "anchored": anchored_total(weights, g.total, pts) if weights else None}
            for src, t in proj.items():
                if t is None:
                    continue
                edge = t - g.total
                side = "over" if edge >= 0 else "under"
                new.append(dict(logged_at=now, id=g.id, season=info["season"], seasontype=info["seasontype"],
                                week=info["week"], kickoff=g.kickoff, home=g.home, away=g.away, neutral=g.neutral,
                                source=src, proj=round(t, 2), total_logged=g.total, open_total=g.open_total,
                                edge=round(abs(edge), 2), side=side, tier=tier_of(abs(edge)),
                                **measure(g, "total", side, t, shop)))
    return pd.concat([totals, pd.DataFrame(new, columns=TOTAL_COLS)], ignore_index=True), len({p["id"] for p in new})


def ats(margin, line, side):
    x = (margin + line) * (1 if side == "home" else -1)
    return "W" if x > 0 else "L" if x < 0 else "P"


def final_scores(weeks, *logs):
    """{id: (home score, away score)} for finished games: this week's and next week's, plus earlier
    weeks with games in the logs that aren't graded yet."""
    finals = {}
    for _, games in weeks:
        finals.update({g.id: (g.home_score, g.away_score) for g in games[games.state == "post"].itertuples()})
    todo = pd.concat([d[d.result_logged.isna() & ~d.id.isin(finals)] for d in logs])
    todo = todo[pd.to_datetime(todo.kickoff, utc=True) < pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=3)]
    for (season, st, wk), _ in todo.groupby(["season", "seasontype", "week"]):
        games, _ = sources.week_scoreboard(int(season), int(st), int(wk))
        finals.update({g.id: (g.home_score, g.away_score) for g in games[games.state == "post"].itertuples()})
    return finals


def update_picks(picks, scores):
    """Closing line (last line seen before kickoff) and results for finished games."""
    lines = load(LINES, LINE_COLS).drop_duplicates("id", keep="last").set_index("id")["line"]
    finals = {k: h - a for k, (h, a) in scores.items()}
    for i, p in picks.iterrows():
        if pd.isna(p.result_logged) and p.id in lines.index:
            picks.at[i, "close_line"] = lines[p.id]
        if pd.isna(p.result_logged) and p.id in finals:
            fm, close = finals[p.id], picks.at[i, "close_line"]
            picks.at[i, "final_margin"] = fm
            picks.at[i, "result_logged"] = ats(fm, p.line_logged, p.side)
            if pd.notna(close):
                picks.at[i, "result_close"] = ats(fm, close, p.side)
                picks.at[i, "clv"] = (p.line_logged - close) * (1 if p.side == "home" else -1)
    return picks


def over_under(final, total, side):
    x = (final - total) * (1 if side == "over" else -1)
    return "W" if x > 0 else "L" if x < 0 else "P"


def update_totals(totals, scores):
    """Closing total (last total seen before kickoff) and results for finished games."""
    hist = load(LINES, LINE_COLS).dropna(subset=["total"])
    close = hist.drop_duplicates("id", keep="last").set_index("id")["total"]
    for i, p in totals.iterrows():
        if pd.notna(p.result_logged):
            continue
        if p.id in close.index:
            totals.at[i, "close_total"] = close[p.id]
        if p.id in scores:
            final, c = sum(scores[p.id]), totals.at[i, "close_total"]
            totals.at[i, "final_total"] = final
            totals.at[i, "result_logged"] = over_under(final, p.total_logged, p.side)
            if pd.notna(c):
                totals.at[i, "result_close"] = over_under(final, c, p.side)
                totals.at[i, "clv"] = (c - p.total_logged) * (1 if p.side == "over" else -1)
    return totals


def summary_rows(picks, names):
    """Record and line movement per source and edge tier. clv_sd and clv_n give the site the
    margin of error on the average line move."""
    def record(d, col):
        w, l, pu = (d[col] == "W").sum(), (d[col] == "L").sum(), (d[col] == "P").sum()
        return dict(wins=int(w), losses=int(l), pushes=int(pu), hit_rate=float(w / (w + l)) if w + l else None)

    rows = []
    for src, name in names.items():
        for tier, label in (("all", "Every game"), ("lean", "Edge 1.5+"), ("strong", "Edge 3+")):
            d = picks[picks.source == src]
            if tier == "lean":
                d = d[d.tier.isin(["lean", "strong"])]
            elif tier == "strong":
                d = d[d.tier == "strong"]
            done = d[d.result_logged.notna()]
            moved = done.clv.dropna()
            moved = moved[moved != 0]
            clv = done.clv.dropna()
            rows.append(dict(source=name, key=src, tier=tier, label=label, picks=len(d), pending=int(len(d) - len(done)),
                             at_logged=record(done, "result_logged"), at_close=record(done, "result_close"),
                             avg_clv=float(clv.mean()) if len(clv) else None,
                             clv_sd=float(clv.std()) if len(clv) > 1 else None, clv_n=len(clv), moved_n=len(moved),
                             clv_beat_rate=float((moved > 0).mean()) if len(moved) else None))
    return rows


def summary(picks, totals, now):
    rows = summary_rows(picks, SOURCES)
    lead = picks[(picks.source == DEFAULT) & picks.tier.isin(["lean", "strong"])].sort_values("kickoff", ascending=False)
    recent = [dict(id=p.id, kickoff=p.kickoff, game=f"{p.away} @ {p.home}", side=p.side, team=p.home if p.side == "home" else p.away,
                   line=p.line_logged if p.side == "home" else -p.line_logged, edge=p.edge, tier=p.tier,
                   logged_at=p.logged_at, result=None if pd.isna(p.result_logged) else p.result_logged,
                   clv=None if pd.isna(p.clv) else float(p.clv))
              for p in lead.head(60).itertuples()]
    t = totals[(totals.source == "anchored") & totals.tier.isin(["lean", "strong"])].sort_values("kickoff", ascending=False)
    recent_totals = [dict(id=p.id, kickoff=p.kickoff, game=f"{p.away} @ {p.home}", side=p.side, line=p.total_logged,
                          proj=p.proj, edge=p.edge, tier=p.tier, logged_at=p.logged_at,
                          result=None if pd.isna(p.result_logged) else p.result_logged,
                          clv=None if pd.isna(p.clv) else float(p.clv))
                     for p in t.head(60).itertuples()]
    return dict(updated=now, since=picks.logged_at.min() if len(picks) else None, games=int(picks.id.nunique()),
                summary=rows, recent=recent,
                totals=dict(since=totals.logged_at.min() if len(totals) else None, games=int(totals.id.nunique()),
                            summary=summary_rows(totals, TOTAL_SOURCES), recent=recent_totals))


def game_log(picks, totals, days=21):
    """{game id: line history and logged picks} for games from the last few weeks and upcoming ones.
    A logged pick that included a quarterback placeholder says so ("qb": [{team, points}])."""
    cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=days)
    qb = load(QB_LOG, QB_LOG_COLS)
    qb = {gid: [dict(team=r.team, points=r.points) for r in d.itertuples()] for gid, d in qb.groupby("id")}
    hist = load(LINES, LINE_COLS)
    hist = hist[pd.to_datetime(hist.kickoff, utc=True) >= cutoff]
    out = {gid: {"lines": [[r.seen_at, r.line, None if pd.isna(r.total) else r.total] for r in g.itertuples()]}
           for gid, g in hist.groupby("id")}
    recent = picks[pd.to_datetime(picks.kickoff, utc=True) >= cutoff]
    for gid, g in recent.groupby("id"):
        first = g.iloc[0]
        out.setdefault(gid, {"lines": []})["logged"] = dict(
            at=first.logged_at, line=first.line_logged, close=None if pd.isna(first.close_line) else first.close_line,
            final_margin=None if pd.isna(first.final_margin) else first.final_margin,
            picks={p.source: dict(margin=p.margin, edge=p.edge, side=p.side, tier=p.tier,
                                  result=None if pd.isna(p.result_logged) else p.result_logged,
                                  clv=None if pd.isna(p.clv) else p.clv) for p in g.itertuples()})
        if gid in qb:
            out[gid]["logged"]["qb"] = qb[gid]
    for gid, g in totals[pd.to_datetime(totals.kickoff, utc=True) >= cutoff].groupby("id"):
        first = g.iloc[0]
        out.setdefault(gid, {"lines": []})["totals"] = dict(
            at=first.logged_at, total=first.total_logged, close=None if pd.isna(first.close_total) else first.close_total,
            final=None if pd.isna(first.final_total) else first.final_total,
            picks={p.source: dict(proj=p.proj, edge=p.edge, side=p.side, tier=p.tier,
                                  result=None if pd.isna(p.result_logged) else p.result_logged,
                                  clv=None if pd.isna(p.clv) else p.clv) for p in g.itertuples()})
    return out


def main():
    LIVE.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    weeks = weeks_to_check()
    n_lines = record_lines(weeks, now)

    picks = backfill(load_log(PICKS, PICK_COLS), "spread")
    shop = shop_snapshot(now)
    ratings, _, _ = sources.season_ratings(weeks[0][0]["season"])
    ratings = ratings.set_index("team")
    anchor = json.loads(sources.ANCHOR.read_text()) if sources.ANCHOR.exists() else {}
    picks, n_new, used = log_picks(weeks, picks, ratings, anchor.get("weights"), now, anchor.get("eff_scale"),
                                   anchor.get("sr_scale"), qb_adjustments(), shop)
    totals = backfill(load_log(TOTALS, TOTAL_COLS), "total")
    totals, n_tot = log_totals(weeks, totals, ratings, anchor.get("total_weights"), now, shop)
    scores = final_scores(weeks, picks, totals)
    picks = grade_extra(update_picks(picks, scores), "spread")
    totals = grade_extra(update_totals(totals, scores), "total")
    picks.to_csv(PICKS, index=False)
    totals.to_csv(TOTALS, index=False)
    if used:  # saved right after the picks they're part of; a rerun after a crash can't add them twice
        (pd.concat([load(QB_LOG, QB_LOG_COLS), pd.DataFrame(used, columns=QB_LOG_COLS)], ignore_index=True)
         .drop_duplicates(["id", "side"]).to_csv(QB_LOG, index=False))

    SITE_LIVE.write_text(json.dumps(clean(summary(picks, totals, now)), indent=1))
    SITE_GAMES.write_text(json.dumps(clean(game_log(picks, totals)), separators=(",", ":")))
    graded = picks.drop_duplicates("id").result_logged.notna().sum()
    print(f"{n_lines} line changes, {n_new} new games logged ({len({u['id'] for u in used})} with a quarterback placeholder), "
          f"{graded} of {picks.id.nunique()} games graded; "
          f"totals: {n_tot} new games logged, {totals.drop_duplicates('id').result_logged.notna().sum()} graded")


if __name__ == "__main__":
    main()
