"""Club dashboard for every team in the top five European leagues 2025/26 and LaLiga 2024/25.

Views: Season Overview (KPIs, league benchmarks, weakest five-match stretch, rolling xG), Match Explorer
(stretch fixtures and context, single-fixture report with xG timeline and shot maps, aggregate shot
maps, reconciliation) and Club Comparison (any two clubs in the same competition). Player map, Similar
players and Shot projections live in player_views.py and read data/processed/players/ instead.

Local-only, no API calls. Reads the gitignored CSVs under output/<competition>/ written by
export_competition.py (league_xg, season_xg, fetch_shots and fetch_events for every team):
  league_team_xg.csv      every team's results and xG/xGA: the club list and the league benchmark
  <club>_xg.csv           results and full-match xG (/stats)
  <club>_shots.csv        shots (/shots), plus <club>_shot_audit.csv reconciliation
  <club>_goals.csv        goal events (/events), verified against the shot feed
  export_summary.csv      per-club export status for the data inventory
Missing files degrade gracefully and show the command that generates them.

Run:  .venv\\Scripts\\python.exe -m streamlit run app.py
"""

from __future__ import annotations

from pathlib import Path

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

import importlib

import club_data
import player_views

# Streamlit reruns this script on every interaction but keeps imported modules cached for the life of
# the server, so a server started before club_data.py changed would keep the stale version (ImportError
# on new names). Reloading the small, side-effect-free registry keeps a long-running server current.
importlib.reload(club_data)
importlib.reload(player_views)

from club_data import (COMPETITIONS, DEFAULT_COMPETITION, DEFAULT_PAIR_BY_COMPETITION, DEFAULT_TEAM_BY_COMPETITION,
                       DISPLAY_NAMES, ROOT, Competition, Team, audit_csv, comp_dir, export_command,
                       generation_commands, goals_csv, league_csv, league_generation_command, match_csv, shots_csv)

ROLLING_WINDOW = 5
FOR_COLOR, AGAINST_COLOR = "#2a6fdb", "#d1495b"   # neutral for now; club theming comes later

# Pitch geometry (metres). fetch_shots.py orients every shot toward the goal at x = 105.
PITCH_X, PITCH_Y = 105.0, 68.0
VIEW_X0 = 42.0                       # shown depth: x 42..105 (includes shots from just behind halfway)
BIN_X, BIN_Y = 5.25, 8.5             # fixed heatmap bins: 12 deep x 8 wide
LINE_COLOR = "#8a8f98"
HEAT_METRICS = {"Total xG": ("xg_sum", "Summed xG", "blues", ".2f"),
                "Shot count": ("shots", "Shots", "greens", "d")}
ALL_MATCHES = "__all__"
FILTER_KEYS = ("shot_side", "shot_venue", "shot_fixture", "heat_metric", "mx_stretch")
CLUB_VIEWS = ("Season Overview", "Match Explorer", "Club Comparison")
VIEWS = CLUB_VIEWS + player_views.PLAYER_VIEWS
WORST_COLOR = "#c77d1a"


# ---------- data ----------

def _mtime(path: Path) -> float | None:
    return path.stat().st_mtime if path.exists() else None


def load_matches(path: Path) -> pd.DataFrame | None:
    """Returns None when the match CSV has not been generated yet."""
    return _read_matches(path, _mtime(path)) if path.exists() else None


@st.cache_data
def _read_matches(path: Path, _mtime_key: float) -> pd.DataFrame:   # mtime in the key picks up a re-export
    df = pd.read_csv(path, parse_dates=["date"]).sort_values("date").reset_index(drop=True)
    df["result"] = df.apply(lambda r: "W" if r.gf > r.ga else ("D" if r.gf == r.ga else "L"), axis=1)
    df["matchday"] = range(1, len(df) + 1)
    df["score"] = df["gf"].astype(str) + "–" + df["ga"].astype(str)
    df["date_str"] = df["date"].dt.strftime("%Y-%m-%d")
    df["opponent_label"] = df["opponent"] + " (" + df["venue"] + ")"
    return df


def load_shots(path: Path) -> pd.DataFrame | None:
    """Returns None when the shot CSV has not been generated yet."""
    return _read_shots(path, _mtime(path)) if path.exists() else None


@st.cache_data
def _read_shots(path: Path, _mtime_key: float) -> pd.DataFrame:
    df = pd.read_csv(path)
    for col in ("is_goal", "own_goal"):
        df[col] = df[col].astype(str).str.lower() == "true"
    added = df["minute_added"].fillna(0).astype(int)
    df["minute_label"] = df["minute"].astype("Int64").astype(str) + added.map(lambda a: f"+{a}" if a else "") + "'"
    df["opponent_label"] = df["opponent"] + " (" + df["venue"] + ")"
    return df


def load_goals(path: Path) -> pd.DataFrame | None:
    return _read_goals(path, _mtime(path)) if path.exists() else None


@st.cache_data
def _read_goals(path: Path, _mtime_key: float) -> pd.DataFrame:
    df = pd.read_csv(path)
    for col in ("is_own_goal", "is_penalty"):
        df[col] = df[col].astype(str).str.lower() == "true"
    return df


def load_league(path: Path) -> pd.DataFrame | None:
    return _read_league(path, _mtime(path)) if path.exists() else None


@st.cache_data
def _read_league(path: Path, _mtime_key: float) -> pd.DataFrame:
    return pd.read_csv(path)


def competition_rank(values: pd.Series, value: float, higher_is_better: bool) -> str:
    """Rank with ties shared ("T-3"). Values are compared at 4 decimals so float noise is not a tie-breaker."""
    v, x = values.round(4), round(value, 4)
    better = (v > x).sum() if higher_is_better else (v < x).sum()
    rank = int(better) + 1
    return f"T-{rank}" if int((v == x).sum()) > 1 else str(rank)


def load_teams(comp: Competition) -> dict[str, Team] | None:
    """The competition's clubs from its league file, keyed by team ID, ordered by points (leader first)."""
    league = load_league(league_csv(comp))
    if league is None:
        return None
    order = league.sort_values(["points", "team"], ascending=[False, True]) if "points" in league else league
    return {r.team_id: Team(r.team_id, r.team, r.slug, DISPLAY_NAMES.get(r.team_id, r.team))
            for r in order.itertuples()}


def load_summary(comp: Competition) -> pd.DataFrame | None:
    path = comp_dir(comp) / "export_summary.csv"
    return _read_league(path, _mtime(path)) if path.exists() else None


def league_benchmark(league: pd.DataFrame, team_id: str, k: dict) -> dict:
    """One league average (league xG per team-match equals league xGA per team-match, since every
    match's xG is the other side's xGA) and the club's ranks for xG/match and xGA/match.

    Ranks are shown only when (a) every finished league match is covered and (b) the club's row in the
    league file matches its own match CSV exactly (matches, goals, xG and xGA totals).
    """
    covered, finished = int(league["league_matches_covered"].iloc[0]), int(league["league_matches_finished"].iloc[0])
    lg = league.assign(xg_pm=league["xg"] / league["matches"], xga_pm=league["xga"] / league["matches"])
    out = {"covered": covered, "finished": finished, "complete": covered == finished and finished > 0,
           "teams": len(lg), "avg": float(lg["xg"].sum() / lg["matches"].sum()),
           "xg_rank": None, "xga_rank": None, "consistent": None, "mismatch": ""}
    row = lg[lg["team_id"] == team_id]
    if len(row) != 1:
        out["consistent"], out["mismatch"] = False, "club not found in league file"
        return out
    r = row.iloc[0]
    club = {"matches": k["played"], "gf": k["gf"], "ga": k["ga"], "xg": round(k["xg"], 2), "xga": round(k["xga"], 2)}
    league_vals = {"matches": int(r.matches), "gf": int(r.gf), "ga": int(r.ga),
                   "xg": round(float(r.xg), 2), "xga": round(float(r.xga), 2)}
    diffs = [f"{f} {league_vals[f]} vs {club[f]}" for f in club if league_vals[f] != club[f]]
    out["consistent"], out["mismatch"] = not diffs, "; ".join(diffs)
    if out["complete"] and out["consistent"]:
        out["xg_rank"] = competition_rank(lg["xg_pm"], float(r.xg_pm), True)
        out["xga_rank"] = competition_rank(lg["xga_pm"], float(r.xga_pm), False)
    return out


def load_audit(path: Path) -> pd.DataFrame | None:
    return _read_audit(path, _mtime(path)) if path.exists() else None


@st.cache_data
def _read_audit(path: Path, _mtime_key: float) -> pd.DataFrame:
    return pd.read_csv(path)


def season_kpis(df: pd.DataFrame) -> dict:
    counts = df["result"].value_counts()
    w, d, l = (int(counts.get(k, 0)) for k in ("W", "D", "L"))
    return {
        "played": len(df), "w": w, "d": d, "l": l, "points": 3 * w + d,
        "gf": int(df["gf"].sum()), "ga": int(df["ga"].sum()),
        "xg": float(df["xg"].sum()), "xga": float(df["xga"].sum()),
    }


def with_rolling(df: pd.DataFrame, window: int) -> pd.DataFrame:
    """Adds rolling mean xG/xGA ending at each match; rows before the first full window are dropped."""
    out = df.copy()
    out["xg_roll"] = out["xg"].rolling(window).mean()
    out["xga_roll"] = out["xga"].rolling(window).mean()
    return out.dropna(subset=["xg_roll", "xga_roll"])


def with_cumulative(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for col in ("gf", "ga", "xg", "xga"):
        out[f"{col}_cum"] = out[col].cumsum()
    return out


def stretch_summary(df: pd.DataFrame, end_matchday: int, window: int) -> dict:
    """The `window` matches ending at end_matchday: fixtures, record, goals and mean xG."""
    rows = df[df["matchday"].between(end_matchday - window + 1, end_matchday)]
    res = rows["result"].value_counts()
    return {
        "start": int(rows["matchday"].min()), "end": int(rows["matchday"].max()),
        "match_ids": rows["match_id"].tolist(),
        "first_date": rows["date_str"].iloc[0], "last_date": rows["date_str"].iloc[-1],
        "record": "-".join(str(int(res.get(r, 0))) for r in ("W", "D", "L")),
        "gf": int(rows["gf"].sum()), "ga": int(rows["ga"].sum()),
        "xg": round(rows["xg"].mean(), 2), "xga": round(rows["xga"].mean(), 2),
        "xg_diff": round(rows["xg"].mean() - rows["xga"].mean(), 2),
    }


def season_findings(df: pd.DataFrame, k: dict, window: int) -> dict:
    """Two data-derived findings: goals vs match xG at both ends, and the best/lowest rolling stretches."""
    n = k["played"]
    roll = with_rolling(df, window)
    diff = roll["xg_roll"] - roll["xga_roll"]
    return {
        "goals_vs_xg": {
            "gf": k["gf"], "xg": round(k["xg"], 2), "gf_minus_xg": round(k["gf"] - k["xg"], 2),
            "ga": k["ga"], "xga": round(k["xga"], 2), "ga_minus_xga": round(k["ga"] - k["xga"], 2),
            "matches_scored_above_xg": int((df["gf"] > df["xg"]).sum()),
            "matches_conceded_below_xga": int((df["ga"] < df["xga"]).sum()),
            "matches": n,
        },
        "best": stretch_summary(df, int(roll.loc[diff.idxmax(), "matchday"]), window),
        "worst": stretch_summary(df, int(roll.loc[diff.idxmin(), "matchday"]), window),
    }


def filter_shots(shots: pd.DataFrame, side: str, venue: str, fixture: str | None = None,
                 match_ids: list[str] | None = None) -> pd.DataFrame:
    """side 'For'/'Against'; venue 'All'/'Home'/'Away'; fixture a match_id or None/ALL_MATCHES;
    match_ids optionally limits to a set of fixtures (e.g. a five-match stretch).
    Own goals are not shots and are excluded."""
    out = shots[(shots["side"] == side.lower()) & ~shots["own_goal"]]
    if venue != "All":
        out = out[out["venue"] == venue.lower()]
    if match_ids is not None:
        out = out[out["match_id"].isin(match_ids)]
    if fixture and fixture != ALL_MATCHES:
        out = out[out["match_id"] == fixture]
    return out


def heatmap_bins(shots: pd.DataFrame) -> pd.DataFrame:
    s = shots.dropna(subset=["x", "y"]).copy()
    s["bx"] = ((s["x"].clip(VIEW_X0, PITCH_X - 1e-6) - VIEW_X0) // BIN_X).astype(int)
    s["by"] = (s["y"].clip(0, PITCH_Y - 1e-6) // BIN_Y).astype(int)
    agg = s.groupby(["bx", "by"]).agg(shots=("xg", "size"), goals=("is_goal", "sum"),
                                      xg_sum=("xg", "sum")).reset_index()
    agg["xg_per_shot"] = agg["xg_sum"] / agg["shots"]
    agg["x0"], agg["x1"] = VIEW_X0 + agg["bx"] * BIN_X, VIEW_X0 + (agg["bx"] + 1) * BIN_X
    agg["y0"], agg["y1"] = agg["by"] * BIN_Y, (agg["by"] + 1) * BIN_Y
    agg["dist"] = (PITCH_X - agg["x1"]).round(1).astype(str) + "–" + (PITCH_X - agg["x0"]).round(1).astype(str) + " m"
    return agg


def heat_domain_max(shots: pd.DataFrame, metric_col: str) -> float:
    """Fixed colour-scale ceiling per team and metric: the largest season bin over both sides.
    Every filter (side, venue, fixture) is a subset of a full-season side, so no bin can exceed it."""
    return float(max(heatmap_bins(filter_shots(shots, side, "All"))[metric_col].max() for side in ("For", "Against")))


# ---------- charts ----------

def trend_chart(data: pd.DataFrame, series: dict[str, tuple[str, str, bool]], y_title: str,
                height: int = 320, bands: list[dict] | None = None) -> alt.Chart:
    """Line chart over matchday with a hover rule showing match, opponent, score and every series value.

    series maps column -> (legend label, color, dashed).
    bands: optional shaded matchday ranges, each {"start", "end", "label", "color"}.
    """
    labels = {col: spec[0] for col, spec in series.items()}
    long = data.melt(id_vars=["matchday"], value_vars=list(series), var_name="col", value_name="value")
    long["series"] = long["col"].map(labels)
    domain = [s[0] for s in series.values()]
    colors = [s[1] for s in series.values()]
    dashed = [s[0] for s in series.values() if s[2]]

    x = alt.X("matchday:Q", title="Match", scale=alt.Scale(domain=[1, int(data["matchday"].max())]),
              axis=alt.Axis(tickMinStep=1, format="d"))
    lines = alt.Chart(long).mark_line(strokeWidth=2.5).encode(
        x=x,
        y=alt.Y("value:Q", title=y_title),
        color=alt.Color("series:N", title=None, scale=alt.Scale(domain=domain, range=colors),
                        legend=alt.Legend(orient="top", labelFontSize=13, symbolStrokeWidth=3)),
        strokeDash=alt.condition(alt.FieldOneOfPredicate("series", dashed), alt.value([6, 4]), alt.value([1, 0])),
    )

    hover = alt.selection_point(fields=["matchday"], nearest=True, on="pointerover", empty=False,
                                clear="pointerout")
    tooltip = [alt.Tooltip("matchday:Q", title="Match"), alt.Tooltip("date_str:N", title="Date"),
               alt.Tooltip("opponent_label:N", title="Opponent"), alt.Tooltip("score:N", title="Score")]
    tooltip += [alt.Tooltip(f"{col}:Q", title=label, format=".2f") for col, label in labels.items()]
    rule = alt.Chart(data).mark_rule(color="gray", strokeWidth=1).encode(
        x=x,
        opacity=alt.condition(hover, alt.value(0.6), alt.value(0)),
        tooltip=tooltip,
    ).add_params(hover)
    points = lines.mark_point(filled=True, size=60).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0))
    ).transform_filter(hover)

    shading = []
    for b in bands or []:
        d = pd.DataFrame([{"x0": b["start"] - 0.5, "x1": b["end"] + 0.5, "label": b["label"]}])
        shading.append(alt.Chart(d).mark_rect(color=b["color"], opacity=0.12).encode(x=alt.X("x0:Q"), x2="x1:Q"))
        shading.append(alt.Chart(d).mark_text(color=b["color"], align="left", baseline="top", dx=4, dy=4,
                                              fontSize=12).encode(x="x0:Q", y=alt.value(0), text="label:N"))

    return (
        alt.layer(*shading, lines, rule, points)
        .properties(height=height)
        .configure_axis(labelFontSize=13, titleFontSize=14, titleFontWeight="normal", gridOpacity=0.4)
        .configure_view(stroke=None)
    )


def pitch_scales():
    return (alt.Scale(domain=[0, PITCH_Y], nice=False, zero=False),
            alt.Scale(domain=[VIEW_X0, PITCH_X], nice=False, zero=False))


def pitch_layer() -> alt.LayerChart:
    """Attacking half, goal at the top. Chart x = pitch y (0..68), chart y = pitch x (VIEW_X0..105)."""
    box_y0, box_y1, six_y0, six_y1 = 13.84, 54.16, 24.84, 43.16
    segs = [  # (y0, x0, y1, x1) in pitch coordinates
        (0, VIEW_X0, 0, PITCH_X), (PITCH_Y, VIEW_X0, PITCH_Y, PITCH_X), (0, PITCH_X, PITCH_Y, PITCH_X),
        (0, PITCH_X / 2, PITCH_Y, PITCH_X / 2),
        (box_y0, 88.5, box_y1, 88.5), (box_y0, 88.5, box_y0, PITCH_X), (box_y1, 88.5, box_y1, PITCH_X),
        (six_y0, 99.5, six_y1, 99.5), (six_y0, 99.5, six_y0, PITCH_X), (six_y1, 99.5, six_y1, PITCH_X),
    ]
    lines = pd.DataFrame(segs, columns=["y0", "x0", "y1", "x1"])
    goal = pd.DataFrame([(30.34, PITCH_X, 37.66, PITCH_X)], columns=["y0", "x0", "y1", "x1"])
    theta = np.linspace(-np.pi, np.pi, 181)
    arc = pd.DataFrame({"py": 34 + 9.15 * np.sin(theta), "px": 94 - 9.15 * np.cos(theta), "o": range(181)})
    arc = arc[arc["px"] < 88.5]
    circle = pd.DataFrame({"py": 34 + 9.15 * np.sin(theta), "px": PITCH_X / 2 + 9.15 * np.cos(theta), "o": range(181)})
    circle = circle[circle["px"] >= PITCH_X / 2]
    x, y = pitch_scales()
    rule = lambda d, w: alt.Chart(d).mark_rule(color=LINE_COLOR, strokeWidth=w).encode(
        x=alt.X("y0:Q", scale=x, axis=None), x2="y1:Q", y=alt.Y("x0:Q", scale=y, axis=None), y2="x1:Q")
    curve = lambda d: alt.Chart(d).mark_line(color=LINE_COLOR, strokeWidth=1.2).encode(
        x=alt.X("py:Q", scale=x, axis=None), y=alt.Y("px:Q", scale=y, axis=None), order="o:Q")
    spot = alt.Chart(pd.DataFrame({"py": [34.0], "px": [94.0]})).mark_point(
        filled=True, size=12, color=LINE_COLOR).encode(x=alt.X("py:Q", scale=x, axis=None),
                                                       y=alt.Y("px:Q", scale=y, axis=None))
    return alt.layer(rule(lines, 1.2), rule(goal, 4), curve(arc), curve(circle), spot)


def finish_pitch(chart) -> alt.LayerChart:
    width = 420
    return (chart.properties(width=width, height=round(width * (PITCH_X - VIEW_X0) / PITCH_Y))
            .configure_view(stroke=None)
            .configure_legend(orient="bottom", labelFontSize=12, titleFontSize=12))


SHOT_SIZE_SCALE = alt.Scale(domain=[0, 0.8], range=[12, 520], clamp=True)   # shared by every shot map


def shot_map(shots: pd.DataFrame, color: str) -> alt.LayerChart:
    x, y = pitch_scales()
    tooltip = [alt.Tooltip("opponent_label:N", title="Opponent"), alt.Tooltip("date:N", title="Date"),
               alt.Tooltip("minute_label:N", title="Minute"), alt.Tooltip("outcome:N", title="Outcome"),
               alt.Tooltip("xg:Q", title="xG", format=".2f"), alt.Tooltip("player:N", title="Player"),
               alt.Tooltip("situation:N", title="Situation")]
    base = alt.Chart(shots.dropna(subset=["x", "y"])).encode(
        x=alt.X("y:Q", scale=x, axis=None),
        y=alt.Y("x:Q", scale=y, axis=None),
        size=alt.Size("xg:Q", title="xG", scale=SHOT_SIZE_SCALE,
                      legend=alt.Legend(values=[0.05, 0.2, 0.5])),
        tooltip=tooltip,
    )
    misses = base.transform_filter("!datum.is_goal").mark_circle(color="#9aa0a8", opacity=0.45)
    goals = base.transform_filter("datum.is_goal").mark_circle(
        color=color, opacity=0.9, stroke="white", strokeWidth=1)
    return finish_pitch(alt.layer(pitch_layer(), misses, goals))


def shot_heatmap(shots: pd.DataFrame, metric: str, domain_max: float) -> alt.LayerChart:
    col, title, scheme, fmt = HEAT_METRICS[metric]
    x, y = pitch_scales()
    cells = alt.Chart(heatmap_bins(shots)).mark_rect(stroke="white", strokeWidth=0.5).encode(
        x=alt.X("y0:Q", scale=x, axis=None), x2="y1:Q",
        y=alt.Y("x0:Q", scale=y, axis=None), y2="x1:Q",
        color=alt.Color(f"{col}:Q", title=title,
                        scale=alt.Scale(scheme=scheme, domain=[0, domain_max], clamp=True),
                        legend=alt.Legend(format=fmt)),
        tooltip=[alt.Tooltip("dist:N", title="Distance from goal line"),
                 alt.Tooltip("shots:Q", title="Shots"), alt.Tooltip("goals:Q", title="Goals"),
                 alt.Tooltip("xg_sum:Q", title="Summed xG", format=".2f"),
                 alt.Tooltip("xg_per_shot:Q", title="xG per shot", format=".3f")],
    )
    return finish_pitch(alt.layer(cells, pitch_layer()))


# ---------- comparison, stretch and match report data ----------

def season_comparison_table(comp: Competition, teams: list[Team]) -> tuple[pd.DataFrame | None, list[Team]]:
    """The given clubs side by side for one competition from local files. Returns (table, clubs missing data)."""
    cols, missing = {}, []
    for t in teams:
        m, s = load_matches(match_csv(comp, t.slug)), load_shots(shots_csv(comp, t.slug))
        if m is None or s is None:
            missing.append(t)
            continue
        k, n = season_kpis(m), len(m)
        sf, sa = filter_shots(s, "For", "All"), filter_shots(s, "Against", "All")
        cols[t.short] = [
            n, k["points"], k["gf"], k["ga"],
            round(k["xg"] / n, 2), round(k["xga"] / n, 2),
            round(len(sf) / n, 2), round(len(sa) / n, 2),
            round(sf["xg"].sum() / len(sf), 3) if len(sf) else float("nan"),
            round(sa["xg"].sum() / len(sa), 3) if len(sa) else float("nan"),
        ]
    if not cols:
        return None, missing
    index = ["Matches", "Points", "Goals for", "Goals against",
             "xG per match (team stat, /stats)", "xGA per match (team stat, /stats)",
             "Shots per match (/shots)", "Shots against per match (/shots)",
             "xG per shot (shot-derived, /shots)", "xG per shot against (shot-derived, /shots)"]
    return pd.DataFrame(cols, index=index), missing


def stretch_context(df: pd.DataFrame, match_ids: list[str]) -> dict:
    """Points out of the maximum, xG difference per match vs the season average, and the fixture whose
    goal difference departs most from its xG difference (largest absolute gap)."""
    rows = df[df["match_id"].isin(match_ids)].copy()
    rows["gd"] = rows["gf"] - rows["ga"]
    rows["xgd"] = rows["xg"] - rows["xga"]
    rows["gap"] = (rows["gd"] - rows["xgd"]).round(2)
    res = rows["result"].value_counts()
    # Ties on |gap| (at 0.01) go to the earliest match: rows are in date order and idxmax takes the first.
    top = rows.loc[rows["gap"].abs().idxmax()]
    return {
        "points": int(3 * res.get("W", 0) + res.get("D", 0)), "max_points": 3 * len(rows),
        "xgd_pm": float(rows["xgd"].mean()), "season_xgd_pm": float((df["xg"] - df["xga"]).mean()),
        "gap_match_id": top.match_id, "gap": float(top.gap), "gap_label": f"{top.opponent_label} {top.score}",
        "gap_gd": int(top.gd), "gap_xgd": float(top.xgd), "rows": rows,
    }


def match_report_data(team: Team, matches: pd.DataFrame, shots: pd.DataFrame, match_id: str) -> dict:
    """One fixture as home/away, independent of which team's dataset it came from."""
    r = matches[matches["match_id"] == match_id].iloc[0]
    sides = {
        "for": {"name": team.name, "goals": int(r.gf), "match_xg": float(r.xg)},
        "against": {"name": r.opponent, "goals": int(r.ga), "match_xg": float(r.xga)},
    }
    for side, d in sides.items():
        s = filter_shots(shots, side.capitalize(), "All", match_id)
        d |= {"side": side, "shots": s, "n_shots": len(s), "shot_xg": round(float(s["xg"].sum()), 2),
              "own_goals": int((shots["own_goal"] & (shots["match_id"] == match_id) & (shots["side"] == side)).sum())}
    home, away = (sides["for"], sides["against"]) if r.venue == "home" else (sides["against"], sides["for"])
    return {"match_id": match_id, "date": r.date_str, "home": home, "away": away}


def _elapsed(period: pd.Series, minute: pd.Series, added: pd.Series, fh_extra: float) -> pd.Series:
    """Elapsed minutes including stoppage: second-half times shift by the first half's stoppage."""
    base = minute.astype(float) + added.fillna(0).astype(float)
    return base.where(period == "FirstHalf", base + fh_extra)


def timeline_data(d: dict, goals: pd.DataFrame | None) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    """Cumulative shot xG (from /shots) by elapsed minute for both teams, plus goal markers from verified
    /events. Returns (steps, goal markers, events status)."""
    teams = [d["home"], d["away"]]
    g = goals[goals["match_id"] == d["match_id"]] if goals is not None else None
    status = "not exported" if g is None else (g["events_status"].iloc[0] if len(g) else "not exported")
    verified = str(status).startswith("verified")
    g = g[g["side"].notna()] if verified else None

    stamps = [t["shots"][["period", "minute", "minute_added"]] for t in teams]
    if g is not None:
        stamps.append(g[["period", "minute", "minute_added"]])
    allt = pd.concat(stamps)
    fh = allt[allt["period"] == "FirstHalf"]
    fh_extra = float(max(0.0, (fh["minute"] + fh["minute_added"].fillna(0)).max() - 45)) if len(fh) else 0.0
    end = max(90.0 + fh_extra, float(_elapsed(allt["period"], allt["minute"], allt["minute_added"], fh_extra).max()
                                     if len(allt) else 90.0))

    steps, cum_by_side = [], {}
    for t in teams:
        s = t["shots"].copy()
        s["t"] = _elapsed(s["period"], s["minute"], s["minute_added"], fh_extra)
        # Half, then minute, then stoppage: 45+3 (first half) comes before 46 (second half).
        s = s.assign(_h=(s["period"] != "FirstHalf").astype(int), _a=s["minute_added"].fillna(0))              .sort_values(["_h", "minute", "_a"], kind="stable").drop(columns=["_h", "_a"])
        s["cum_xg"] = s["xg"].fillna(0).cumsum()
        start = pd.DataFrame([{"t": 0.0, "cum_xg": 0.0}])
        stop = pd.DataFrame([{"t": end, "cum_xg": float(s["cum_xg"].iloc[-1]) if len(s) else 0.0}])
        line = pd.concat([start, s[["t", "cum_xg", "minute_label", "player", "xg", "outcome"]], stop])
        line["team"] = t["name"]
        steps.append(line)
        cum_by_side[t["side"]] = s[["t", "cum_xg"]]

    markers = pd.DataFrame()
    if g is not None and len(g):
        m = g.copy()
        m["t"] = _elapsed(m["period"], m["minute"], m["minute_added"], fh_extra)
        name = {t["side"]: t["name"] for t in teams}
        m["team"] = m["side"].map(name)
        m["cum_xg"] = [float(cum_by_side[sd].loc[cum_by_side[sd]["t"] <= tt, "cum_xg"].max())
                       if (cum_by_side[sd]["t"] <= tt).any() else 0.0 for sd, tt in zip(m["side"], m["t"])]
        m["minute_label"] = m["minute"].astype(int).astype(str) + m["minute_added"].fillna(0).astype(int).map(
            lambda a: f"+{a}" if a else "") + "'"
        m["kind"] = np.where(m["is_own_goal"], "Own goal", np.where(m["is_penalty"], "Penalty", "Goal"))
        markers = m
    return pd.concat(steps, ignore_index=True), markers, str(status)


def timeline_chart(steps: pd.DataFrame, markers: pd.DataFrame, home: dict, away: dict) -> alt.LayerChart:
    colors = alt.Scale(domain=[home["name"], away["name"]], range=[FOR_COLOR if home["side"] == "for" else AGAINST_COLOR,
                                                                   FOR_COLOR if away["side"] == "for" else AGAINST_COLOR])
    x = alt.X("t:Q", title="Elapsed minutes (incl. stoppage)", scale=alt.Scale(domain=[0, float(steps["t"].max())], nice=False))
    y = alt.Y("cum_xg:Q", title="Cumulative shot xG (/shots)")
    color = alt.Color("team:N", title=None, scale=colors, legend=alt.Legend(orient="top", labelFontSize=13))
    lines = alt.Chart(steps).mark_line(interpolate="step-after", strokeWidth=2.5).encode(x=x, y=y, color=color)
    shots = alt.Chart(steps.dropna(subset=["minute_label"])).mark_circle(size=40, opacity=0.6).encode(
        x=x, y=y, color=color,
        tooltip=[alt.Tooltip("team:N", title="Team"), alt.Tooltip("minute_label:N", title="Minute"),
                 alt.Tooltip("player:N", title="Player"), alt.Tooltip("outcome:N", title="Outcome"),
                 alt.Tooltip("xg:Q", title="Shot xG", format=".2f"),
                 alt.Tooltip("cum_xg:Q", title="Cumulative shot xG", format=".2f")])
    layers = [lines, shots]
    if len(markers):
        layers.append(alt.Chart(markers).mark_point(shape="diamond", size=170, filled=True, stroke="white",
                                                    strokeWidth=1.2).encode(
            x=x, y=y, color=color,
            tooltip=[alt.Tooltip("team:N", title="Credited to"), alt.Tooltip("minute_label:N", title="Minute"),
                     alt.Tooltip("player:N", title="Scorer"), alt.Tooltip("kind:N", title="Type")]))
    return (alt.layer(*layers).properties(height=280)
            .configure_axis(labelFontSize=12, titleFontSize=13, titleFontWeight="normal", gridOpacity=0.4)
            .configure_view(stroke=None))


# ---------- navigation state ----------

def reset_filters():
    """Called when the club changes: every Match Explorer filter returns to its default
    (stale stretches and fixtures from the previous selection are dropped; the view is kept)."""
    for k in FILTER_KEYS:
        st.session_state.pop(k, None)


def change_competition():
    """Competition switch: reset filters and drop club choices that belong to the previous competition."""
    reset_filters()
    for k in ("team", "cmp_a", "cmp_b"):
        st.session_state.pop(k, None)


def open_in_explorer(label: str, match_ids: list[str]):
    """Button callback: jump to Match Explorer scoped to the given fixtures."""
    for k in FILTER_KEYS:
        st.session_state.pop(k, None)
    st.session_state["mx_stretch"] = {"label": label, "match_ids": list(match_ids)}
    st.session_state["view"] = "Match Explorer"


def open_fixture(match_id: str):
    st.session_state["shot_venue"] = "All"
    st.session_state["shot_fixture"] = match_id


def clear_stretch():
    st.session_state.pop("mx_stretch", None)
    st.session_state.pop("shot_fixture", None)


def missing_data_hint(what: str, path: Path, team: Team, comp: Competition):
    cmds = "\n".join(generation_commands(comp, team.slug))
    st.info(f"{what} for {team.short} ({comp.label}) not found at `{path.relative_to(ROOT).as_posix()}`. "
            f"Generate it (needs `PITCH_API_KEY`; cached responses are reused), then reload this page. "
            f"For this club:")
    st.code(cmds, language="powershell")
    st.caption("Or every club in the competition at once:")
    st.code(export_command(comp), language="powershell")


# ---------- Season Overview ----------

def kpi_row(team: Team, k: dict, comp: Competition):
    n = k["played"]
    xg_pm, xga_pm = k["xg"] / n, k["xga"] / n
    league = load_league(league_csv(comp))
    bench = league_benchmark(league, team.team_id, k) if league is not None else None

    c = st.columns(6)
    c[0].metric("Points", k["points"], help=f"{n} matches")
    c[1].metric("W-D-L", f"{k['w']}-{k['d']}-{k['l']}")
    c[2].metric("GF / GA", f"{k['gf']} / {k['ga']}", help=f"Goal difference {k['gf'] - k['ga']:+d}")
    c[3].metric("xG / xGA", f"{k['xg']:.2f} / {k['xga']:.2f}",
                help=f"Match xG from /stats. xG difference {k['xg'] - k['xga']:+.2f}")
    if bench is not None and not bench["complete"]:
        omitted = f"Rank omitted: coverage {bench['covered']}/{bench['finished']}"
    elif bench is not None and not bench["consistent"]:
        omitted = "Rank omitted: league file disagrees with club data"
    else:
        omitted = ""
    for col, label, val, rank_key, better in ((c[4], "xG / match", xg_pm, "xg_rank", "higher"),
                                              (c[5], "xGA / match", xga_pm, "xga_rank", "lower")):
        if bench is None:
            col.metric(label, f"{val:.2f}")
            continue
        col.metric(label, f"{val:.2f}", delta=f"{val - bench['avg']:+.2f} vs avg",
                   delta_color="normal" if better == "higher" else "inverse",
                   help=f"Club value from /stats vs the single {comp.name} average below; {better} is better.")
        col.caption(f"Rank **{bench[rank_key]}** of {bench['teams']} ({better} is better)" if bench[rank_key]
                    else omitted)

    if bench is None:
        st.caption(f"{comp.name} benchmark not generated yet. Generate it (needs `PITCH_API_KEY`), then reload:")
        st.code(league_generation_command(comp), language="powershell")
        return
    note = (f"**{comp.name} average: {bench['avg']:.2f} xG per team-match** — the same number is the average xGA, "
            f"since every match's xG is the opponent's xGA. Coverage: {bench['covered']}/{bench['finished']} "
            f"finished matches with full-match xG (/stats), {bench['teams']} teams. 'T-' marks a shared rank.")
    if not bench["complete"]:
        note += " Ranks are hidden until coverage is complete; the average uses covered matches only."
    if bench["consistent"] is False:
        note += f" Ranks hidden: league file vs club match CSV differ ({bench['mismatch']})."
    st.caption(note)


def stretch_text(s: dict) -> str:
    return (f"Matches {s['start']}–{s['end']} ({s['first_date']} to {s['last_date']}): "
            f"{s['xg_diff']:+.2f} xG difference per match (xG {s['xg']:.2f}, xGA {s['xga']:.2f}), "
            f"record {s['record']}, goals {s['gf']}–{s['ga']}.")


def stretch_label(kind: str, s: dict) -> str:
    return f"{kind} {ROLLING_WINDOW}-match stretch: matches {s['start']}–{s['end']}"


def season_overview(team: Team, df: pd.DataFrame, k: dict, comp: Competition):
    kpi_row(team, k, comp)
    f = season_findings(df, k, ROLLING_WINDOW)
    g, best, worst = f["goals_vs_xg"], f["best"], f["worst"]

    with st.container(border=True):
        st.markdown(
            f"**Weakest {ROLLING_WINDOW}-match stretch:** matches {worst['start']}–{worst['end']} "
            f"({worst['first_date']} to {worst['last_date']}), xG {worst['xg']:.2f} vs xGA {worst['xga']:.2f} "
            f"per match ({worst['xg_diff']:+.2f}), record {worst['record']}, goals {worst['gf']}–{worst['ga']}."
        )
        st.button("Explore this stretch", key="explore_stretch", type="primary", icon=":material/open_in_new:",
                  on_click=open_in_explorer, args=(stretch_label("Weakest", worst), worst["match_ids"]))

    st.subheader(f"{ROLLING_WINDOW}-match rolling xG and xGA")
    bands = [{"start": worst["start"], "end": worst["end"], "label": "Weakest", "color": WORST_COLOR}]
    st.altair_chart(
        trend_chart(with_rolling(df, ROLLING_WINDOW),
                    {"xg_roll": ("xG (5-match avg)", FOR_COLOR, False),
                     "xga_roll": ("xGA (5-match avg)", AGAINST_COLOR, False)},
                    "xG per match", bands=bands),
        width="stretch",
    )
    st.caption(f"Each point is the mean of the {ROLLING_WINDOW} matches ending at that match, so the line starts at "
               f"match {ROLLING_WINDOW}. Shaded: the weakest stretch. Hover for details.")

    with st.expander("More season detail"):
        a, b = st.columns(2)
        with a.container(border=True):
            st.markdown("**Goals compared with match xG**")
            st.markdown(
                f"Scored **{g['gf']}** from **{g['xg']:.2f}** xG (**{g['gf_minus_xg']:+.2f}**); "
                f"conceded **{g['ga']}** from **{g['xga']:.2f}** xGA (**{g['ga_minus_xga']:+.2f}**)."
            )
            st.caption(f"Evidence: scored more than match xG in {g['matches_scored_above_xg']} of {g['matches']} "
                       f"matches; conceded fewer than match xGA in {g['matches_conceded_below_xga']} of "
                       f"{g['matches']}. xG is the team stat from /stats.")
        with b.container(border=True):
            st.markdown(f"**{ROLLING_WINDOW}-match xG difference ranged from {worst['xg_diff']:+.2f} "
                        f"to {best['xg_diff']:+.2f} per match**")
            st.markdown(f"Best: {stretch_text(best)}")
            st.button(f"Open matches {best['start']}–{best['end']}", key="open_best", icon=":material/open_in_new:",
                      on_click=open_in_explorer, args=(stretch_label("Best", best), best["match_ids"]))

        st.markdown("**Goals vs expected goals (cumulative)**")
        cum = with_cumulative(df)
        a, b = st.columns(2)
        with a:
            st.altair_chart(trend_chart(cum, {"gf_cum": ("Goals scored", FOR_COLOR, False),
                                              "xg_cum": ("xG", FOR_COLOR, True)}, "Cumulative total"),
                            width="stretch")
        with b:
            st.altair_chart(trend_chart(cum, {"ga_cum": ("Goals conceded", AGAINST_COLOR, False),
                                              "xga_cum": ("xGA", AGAINST_COLOR, True)}, "Cumulative total"),
                            width="stretch")


# ---------- Match Explorer ----------

def explorer_scope(matches: pd.DataFrame, venue: str, stretch: dict | None) -> pd.DataFrame:
    m = matches if venue == "All" else matches[matches["venue"] == venue.lower()]
    return m[m["match_id"].isin(stretch["match_ids"])] if stretch else m


def fixture_options(scope: pd.DataFrame, stretch: dict | None) -> tuple[list[str], dict[str, str]]:
    labels = {ALL_MATCHES: f"All {len(scope)} matches in stretch" if stretch else "All matches"}
    labels |= {r.match_id: f"{r.matchday}. {r.date_str} · {r.opponent_label} {r.score}" for r in scope.itertuples()}
    return list(labels), labels


def match_report(team: Team, matches: pd.DataFrame, shots: pd.DataFrame, match_id: str, comp: Competition):
    d = match_report_data(team, matches, shots, match_id)
    h, a = d["home"], d["away"]
    with st.container(border=True):
        st.markdown(f"#### Match report · {d['date']}")
        st.markdown(f"### {h['name']} {h['goals']}–{a['goals']} {a['name']}")
        cols = st.columns(2)
        for col, t in zip(cols, (h, a)):
            with col:
                st.markdown(f"**{t['name']}** ({'home' if t is h else 'away'})")
                m = st.columns(3)
                m[0].metric(f"{t['name']} xG (team stat, /stats)", f"{t['match_xg']:.2f}")
                m[1].metric(f"{t['name']} shot xG (/shots)", f"{t['shot_xg']:.2f}")
                m[2].metric(f"{t['name']} shots", t["n_shots"])

        st.markdown("**Match xG timeline** — cumulative shot-derived xG (/shots) by minute")
        goals = load_goals(goals_csv(comp, team.slug))
        steps, markers, status = timeline_data(d, goals)
        st.altair_chart(timeline_chart(steps, markers, h, a), width="stretch")
        if status.startswith("verified"):
            timing = " (event and shot clocks within 1 minute)" if "±1" in status else ""
            ev = (f"Diamonds: {len(markers)} goal(s) from /events, verified against the scoreline and paired with "
                  f"shot-feed goals{timing}.")
        elif status == "not exported":
            ev = "Goal markers omitted: goal events not exported (run fetch_events.py)."
        else:
            ev = f"Goal markers omitted: goal events not verified ({status})."
        st.caption(f"{ev} Lines are shot-derived xG; the team-stat xG from /stats is {h['name']} "
                   f"{h['match_xg']:.2f}, {a['name']} {a['match_xg']:.2f}. Second-half minutes are shifted by "
                   f"first-half stoppage time; hover for the official minute.")

        cols = st.columns(2)
        for col, t in zip(cols, (h, a)):
            with col:
                st.altair_chart(shot_map(t["shots"], FOR_COLOR if t["side"] == "for" else AGAINST_COLOR),
                                width="content")
                if t["own_goals"]:
                    st.caption(f"Includes {t['own_goals']} own goal(s) credited to {t['name']}, not shown as shots.")
        st.caption("Both shot maps use the same dot-size scale (xG 0–0.8, larger values capped) and attack the top goal.")


def audit_expander(team: Team, comp: Competition):
    audit = load_audit(audit_csv(comp, team.slug))
    if audit is None:
        return
    with st.expander("Data reconciliation: scoreline vs shot goals, match xG vs shot xG"):
        rows = []
        for side, label in (("for", "For"), ("against", "Against")):
            a = audit[audit["side"] == side]
            unresolved = a[a["xg_status"].str.startswith("unresolved")]
            rows.append({
                "Side": label,
                "Scoreline goals (fixtures)": int(a["scoreline_goals_fixtures"].sum()),
                "Shot goals (/shots)": int(a["shot_goals_shots"].sum()),
                "Own goals credited": int(a["own_goals_credited"].sum()),
                "Match xG (/stats)": round(a["match_xg_stats"].sum(), 2),
                "Shot xG (sum of /shots)": round(a["shot_xg_shots"].sum(), 2),
                "Diff, rounding-sized": round(a.loc[~a.index.isin(unresolved.index), "xg_diff_shots_minus_stats"].sum(), 2),
                "Diff, unresolved": round(unresolved["xg_diff_shots_minus_stats"].sum(), 2),
                "Unresolved match-sides": len(unresolved),
            })
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.caption(
            "Confirmed: goal gaps from own goals (credited to the scoring side, not counted as shots). "
            "Rounding-sized: |shot xG − match xG| ≤ 0.005 × (shots + 1), since each per-shot value and the "
            "match total are rounded to 0.01. Unresolved: larger gaps with equal shot counts, localised to the "
            "/stats component (open play, set play, penalty) that differs. Season KPIs use match xG (/stats); "
            "shot views use per-shot xG (/shots). Both values are kept as provided."
        )
        detail = audit[(audit["goal_status"] != "equal") | audit["xg_status"].str.startswith("unresolved")]
        st.dataframe(
            detail[["date", "opponent", "venue", "side", "scoreline_goals_fixtures", "shot_goals_shots",
                    "own_goals_credited", "goal_status", "match_xg_stats", "shot_xg_shots",
                    "xg_diff_shots_minus_stats", "rounding_tolerance", "xg_status"]],
            hide_index=True, width="stretch",
            column_config={
                "date": "Date", "opponent": "Opponent", "venue": "Venue", "side": "Side",
                "scoreline_goals_fixtures": "Scoreline goals (fixtures)", "shot_goals_shots": "Shot goals (/shots)",
                "own_goals_credited": "Own goals", "goal_status": "Goal status",
                "match_xg_stats": st.column_config.NumberColumn("Match xG (/stats)", format="%.2f"),
                "shot_xg_shots": st.column_config.NumberColumn("Shot xG (/shots)", format="%.2f"),
                "xg_diff_shots_minus_stats": st.column_config.NumberColumn("Diff", format="%+.2f"),
                "rounding_tolerance": st.column_config.NumberColumn("Rounding tolerance", format="%.3f"),
                "xg_status": "xG status",
            },
        )


def match_table(scope: pd.DataFrame, total: int):
    st.dataframe(
        scope[["matchday", "opponent", "score", "xg", "xga", "result", "venue", "date"]],
        hide_index=True, width="stretch",
        column_config={
            "matchday": st.column_config.NumberColumn("Match", width="small", pinned=True),
            "opponent": st.column_config.TextColumn("Opponent", pinned=True),
            "score": st.column_config.TextColumn("Score", width="small", pinned=True),
            "xg": st.column_config.NumberColumn("xG", format="%.2f", width="small", pinned=True),
            "xga": st.column_config.NumberColumn("xGA", format="%.2f", width="small", pinned=True),
            "result": st.column_config.TextColumn("Result", width="small"),
            "venue": st.column_config.TextColumn("Venue", width="small"),
            "date": st.column_config.DateColumn("Date", format="YYYY-MM-DD"),
        },
    )
    st.caption(f"{len(scope)} of {total} matches shown. Season KPIs (Season Overview) always cover all {total}.")


def stretch_panel(matches: pd.DataFrame, stretch: dict):
    """Fixtures first: stretch context, then the stretch fixtures with the largest-gap fixture highlighted."""
    ctx = stretch_context(matches, stretch["match_ids"])
    c = st.columns(3)
    c[0].metric("Points earned", f"{ctx['points']} / {ctx['max_points']}")
    c[1].metric("xG difference / match", f"{ctx['xgd_pm']:+.2f}",
                delta=f"{ctx['xgd_pm'] - ctx['season_xgd_pm']:+.2f} vs season avg {ctx['season_xgd_pm']:+.2f}",
                help="Team-stat xG minus xGA (/stats), mean over the stretch vs the full season.")
    c[2].metric("Largest goal vs xG gap", f"{ctx['gap']:+.2f}",
                help="Goal difference minus xG difference, the fixture with the largest absolute value.")
    rows = ctx["rows"]
    table = rows[["matchday", "opponent", "venue", "score", "xg", "xga", "gap", "match_id"]].copy()
    table["flag"] = np.where(table["match_id"] == ctx["gap_match_id"], "◀ largest gap", "")
    styled = table.drop(columns="match_id").style.apply(
        lambda r: ["background-color: rgba(199,125,26,0.22)" if r["flag"] else "" for _ in r], axis=1)
    st.dataframe(
        styled, hide_index=True, width="stretch",
        column_config={
            "matchday": st.column_config.NumberColumn("Match", width="small"),
            "opponent": "Opponent", "venue": st.column_config.TextColumn("Venue", width="small"),
            "score": st.column_config.TextColumn("Score", width="small"),
            "xg": st.column_config.NumberColumn("xG", format="%.2f", width="small"),
            "xga": st.column_config.NumberColumn("xGA", format="%.2f", width="small"),
            "gap": st.column_config.NumberColumn("GD − xGD", format="%+.2f", width="small"),
            "flag": st.column_config.TextColumn("", width="small"),
        },
    )
    st.button(f"Open report: {ctx['gap_label']} (largest gap, GD {ctx['gap_gd']:+d} vs xGD {ctx['gap_xgd']:+.2f})",
              key="open_gap", icon=":material/open_in_new:", on_click=open_fixture, args=(ctx["gap_match_id"],))


def match_explorer(team: Team, matches: pd.DataFrame, comp: Competition):
    stretch = st.session_state.get("mx_stretch")
    if stretch:
        s1, s2 = st.columns([4, 1])
        s1.info(f"{stretch['label']} — {len(stretch['match_ids'])} fixtures from Season Overview.")
        s2.button("Show all matches", key="clear_stretch", on_click=clear_stretch, icon=":material/close:")
        stretch_panel(matches, stretch)

    f1, f2 = st.columns([1, 3])
    venue = f1.radio("Venue", ["All", "Home", "Away"], horizontal=True, key="shot_venue")
    scope = explorer_scope(matches, venue, stretch)
    options, labels = fixture_options(scope, stretch)
    if st.session_state.get("shot_fixture") not in options:   # venue/stretch/club changed under a fixture
        st.session_state["shot_fixture"] = ALL_MATCHES
    fixture = f2.selectbox("Fixture", options, format_func=labels.get, key="shot_fixture")
    scope_ids = scope["match_id"].tolist()

    shots = load_shots(shots_csv(comp, team.slug))
    if fixture != ALL_MATCHES:
        if shots is not None:
            match_report(team, matches, shots, fixture, comp)
        else:
            r = matches[matches["match_id"] == fixture].iloc[0]
            st.markdown(f"### {r.opponent_label}: {r.score} · xG {r.xg:.2f}–{r.xga:.2f}")

    if shots is None:
        missing_data_hint("Shot data", shots_csv(comp, team.slug), team, comp)
    else:
        with st.expander("Aggregate shot maps" + (" (selected fixture)" if fixture != ALL_MATCHES else
                                                  " (all matches in scope)")):
            side = st.radio("Shots", ["For", "Against"], horizontal=True, key="shot_side",
                            help=f"For = {team.short} shots; Against = opponents' shots")
            view = filter_shots(shots, side, venue, fixture, scope_ids)
            color = FOR_COLOR if side == "For" else AGAINST_COLOR
            n, goals, xg = len(view), int(view["is_goal"].sum()), float(view["xg"].sum())
            c = st.columns(4)
            c[0].metric("Shots", n)
            c[1].metric("Goals from shots", goals)
            c[2].metric("Shot xG (/shots)", f"{xg:.2f}")
            c[3].metric("xG per shot", f"{xg / n:.3f}" if n else "–")

            a, b = st.columns(2)
            with a:
                st.markdown("**Shot map** — dot size = xG, coloured dots = goals")
                st.altair_chart(shot_map(view, color), width="content")
            with b:
                metric = st.radio("Heatmap colour", list(HEAT_METRICS), horizontal=True, key="heat_metric")
                st.markdown(f"**Heatmap** — fixed {BIN_X:g} m × {BIN_Y:g} m zones; colour scale fixed across filters")
                st.altair_chart(shot_heatmap(view, metric, heat_domain_max(shots, HEAT_METRICS[metric][0])),
                                width="content")
            own = shots[shots["own_goal"] & (shots["side"] == side.lower())].assign(own_goal=False)
            own = filter_shots(own, side, venue, fixture, scope_ids)
            st.caption(
                f"All shots attack the top goal. Own goals credited to this side in this view: {len(own)} (not shots, "
                f"so excluded). Missing coordinates: {int(view[['x', 'y']].isna().any(axis=1).sum())}; missing xG: "
                f"{int(view['xg'].isna().sum())}. Shot xG is per-shot from /shots; KPIs use match xG from /stats."
            )
        audit_expander(team, comp)

    if not stretch or fixture != ALL_MATCHES:
        st.subheader("Matches")
        match_table(scope if fixture == ALL_MATCHES else scope[scope["match_id"] == fixture], len(matches))


# ---------- Club Comparison ----------

def default_pair(comp: Competition, teams: dict[str, Team]) -> tuple[str, str]:
    pair = DEFAULT_PAIR_BY_COMPETITION.get(comp.key)
    if pair and all(t in teams for t in pair):
        return pair
    ids = list(teams)          # ordered by points
    return ids[0], ids[1]


def club_comparison(comp: Competition, teams: dict[str, Team]):
    ids = list(teams)
    a_default, b_default = default_pair(comp, teams)
    c1, c2 = st.columns(2)
    label = lambda tid: teams[tid].short
    a = c1.selectbox("Club A", ids, index=ids.index(a_default), format_func=label, key="cmp_a")
    b = c2.selectbox("Club B", ids, index=ids.index(b_default), format_func=label, key="cmp_b")
    if a == b:
        st.warning("Pick two different clubs.")
        return
    table, missing = season_comparison_table(comp, [teams[a], teams[b]])
    if table is not None:
        fmt = lambda v: "–" if pd.isna(v) else (f"{v:g}" if float(v).is_integer() else
                                                 (f"{v:.3f}" if abs(v) < 1 else f"{v:.2f}"))
        st.dataframe(table.map(fmt), width="content")
        st.caption("Team-stat xG is PitchAPI's full-match value from /stats (the same values as the season KPIs). "
                   "Shot-derived values sum per-shot xG from /shots, own goals excluded; the two sources differ "
                   "slightly (see the reconciliation in Match Explorer).")
    for t in missing:
        missing_data_hint("Match or shot data", shots_csv(comp, t.slug), t, comp)


# ---------- data inventory ----------

def inventory_rows(comp: Competition, teams: dict[str, Team] | None) -> list[dict]:
    """Per dataset: how many clubs have the file and their combined coverage. Reads files only."""
    lg = load_league(league_csv(comp))
    rows = [{"Dataset": "League table + benchmark", "File": league_csv(comp).relative_to(ROOT).as_posix(),
             "Clubs with file": f"{len(lg)}/{len(lg)}" if lg is not None else "missing",
             "Coverage": (f"{int(lg['league_matches_covered'].iloc[0])}/{int(lg['league_matches_finished'].iloc[0])} "
                          f"matches with full-match xG") if lg is not None else "", "Missing clubs": ""}]
    if not teams:
        return rows
    pattern = comp_dir(comp).relative_to(ROOT).as_posix() + "/<club>"
    specs = [("Results + match xG", match_csv, "_xg.csv"), ("Shots", shots_csv, "_shots.csv"),
             ("Shot reconciliation", audit_csv, "_shot_audit.csv"), ("Goal events", goals_csv, "_goals.csv")]
    for name, path_fn, suffix in specs:
        present = [t for t in teams.values() if path_fn(comp, t.slug).exists()]
        missing = [t.short for t in teams.values() if t not in present]
        cov = ""
        if name == "Results + match xG" and present:
            cov = f"{sum(len(load_matches(match_csv(comp, t.slug))) for t in present)} club-matches"
        elif name == "Shots" and present:
            cov = f"{sum(len(load_shots(shots_csv(comp, t.slug))) for t in present):,} shot rows"
        elif name == "Shot reconciliation" and present:
            unresolved = sum(int(load_audit(audit_csv(comp, t.slug))["goal_status"].eq("unresolved").sum())
                             for t in present)
            cov = f"{unresolved} unresolved goal-count match-sides"
        elif name == "Goal events" and present:
            st_ = pd.concat([load_goals(goals_csv(comp, t.slug)).drop_duplicates("match_id") for t in present])
            cov = f"{int(st_['events_status'].astype(str).str.startswith('verified').sum())}/{len(st_)} club-matches verified"
        rows.append({"Dataset": name, "File": pattern + suffix, "Clubs with file": f"{len(present)}/{len(teams)}",
                     "Coverage": cov, "Missing clubs": ", ".join(missing)})
    return rows


def data_inventory(comp: Competition, teams: dict[str, Team] | None):
    rows = inventory_rows(comp, teams)
    incomplete = [r for r in rows if r["Clubs with file"] == "missing" or r["Missing clubs"]]
    with st.expander(f"Data inventory — {comp.label}" + (f" ({len(incomplete)} incomplete)" if incomplete else "")):
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        summary = load_summary(comp)
        if summary is not None:
            flagged = summary[summary["status"] != "ok"]
            if len(flagged):
                st.caption(f"Export checks flagged {len(flagged)} club(s); their unverified matches show no goal "
                           f"markers and reconciliation lists the gaps:")
                st.dataframe(flagged[["team", "status", "error"]], hide_index=True, width="stretch")
        if incomplete:
            st.caption("Generate missing files (needs `PITCH_API_KEY`); cached responses are reused:")
            st.code(export_command(comp), language="powershell")


# ---------- page ----------

def main():
    st.set_page_config(page_title="Club intelligence", layout="wide")
    keys = list(COMPETITIONS)
    # The view picker is on its own row: six views don't fit beside the club selectors.
    view = st.radio("View", VIEWS, horizontal=True, key="view")
    if view in player_views.PLAYER_VIEWS:   # these have their own season and league filters
        # Streamlit forgets widgets that aren't drawn. Re-setting these keeps the chosen club for later.
        for k in ("competition", "team"):
            if k in st.session_state:
                st.session_state[k] = st.session_state[k]
        player_views.render(view)
        return
    t1, t2 = st.columns(2)
    comp = COMPETITIONS[t1.selectbox("Competition", keys, index=keys.index(DEFAULT_COMPETITION),
                                     format_func=lambda k: COMPETITIONS[k].label, key="competition",
                                     on_change=change_competition)]
    teams = load_teams(comp)
    if teams is None:
        st.title(f"{comp.label}")
        st.info(f"No local data for {comp.label} yet. Generate it (needs `PITCH_API_KEY`), then reload:")
        st.code(export_command(comp), language="powershell")
        data_inventory(comp, None)
        st.stop()

    ids = list(teams)
    default = DEFAULT_TEAM_BY_COMPETITION.get(comp.key)
    team_id = t2.selectbox("Club", ids, index=ids.index(default) if default in teams else 0,
                           format_func=lambda tid: teams[tid].short, key="team", on_change=reset_filters,
                           help="Type to search. Ordered by points.", disabled=view == "Club Comparison")
    team = teams[team_id]

    if view == "Club Comparison":
        st.title(f"Club comparison — {comp.label}")
        st.caption("Data source: PitchAPI (api.pitchapi.dev), read locally from output/. Both clubs, same competition.")
        club_comparison(comp, teams)
        data_inventory(comp, teams)
        return

    st.title(f"{team.short} · {comp.label} — {view}")
    path = match_csv(comp, team.slug)
    df = load_matches(path)
    if df is None:
        missing_data_hint("Match data", path, team, comp)
        data_inventory(comp, teams)
        st.stop()
    st.caption(
        f"Data source: PitchAPI (api.pitchapi.dev) — results from league fixtures, full-match expected goals (xG) "
        f"from /v1/matches/{{id}}/stats, shots from /v1/matches/{{id}}/shots, goal events from "
        f"/v1/matches/{{id}}/events; read locally from `{path.relative_to(ROOT).as_posix()}`."
    )
    k = season_kpis(df)  # always the full season, independent of every filter
    if view == "Season Overview":
        season_overview(team, df, k, comp)
    else:
        match_explorer(team, df, comp)
    data_inventory(comp, teams)


if __name__ == "__main__":
    main()
