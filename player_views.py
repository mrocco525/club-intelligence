"""Player views for the dashboard: Player map, Similar players and Shot projections.

Reads the CSVs in data/processed/players/ written by the R scripts (R/run_players.R). No API calls and no
modelling here: everything shown is computed in R. Seasons, leagues, positions and roles come from the
files, so new seasons appear without code changes.
"""

from __future__ import annotations

import math
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

PLAYER_DIR = Path(__file__).parent / "data" / "processed" / "players"
PLAYER_VIEWS = ("Player map", "Similar players", "Shot projections")
BUILD_COMMAND = r'& "C:\Program Files\R\R-4.5.1\bin\Rscript.exe" R/run_players.R'

LEAGUE_NAMES = {
    "premier_league": "Premier League",
    "laliga": "LaLiga",
    "serie_a": "Serie A",
    "bundesliga": "Bundesliga",
    "ligue_1": "Ligue 1",
}
POSITION_NAMES = {
    "GK": "Goalkeepers",
    "CB": "Centre-backs",
    "FB": "Full-backs and wing-backs",
    "DM/CM": "Central midfielders",
    "AM": "Attacking midfielders",
    "W": "Wingers",
    "ST": "Strikers",
}

# Only three hues stay distinguishable in a scatter for colour-blind readers, so roles 4-6 reuse them with a
# different shape. Role number fixes the pair, so filtering never recolours a role.
ROLE_COLORS = ["#257de0", "#eb6834", "#1baf7a"] * 2
ROLE_SHAPES = ["circle", "square", "triangle-up", "diamond", "cross", "triangle-down"]
PLAYER_COLOR, OTHER_COLOR, MUTED = "#257de0", "#eb6834", "#8a8f98"

METHOD_NAMES = {
    "model": "Model",
    "model_lineup_known": "Model, start/bench known",
    "season_average": "Season average",
    "last_5_average": "Last-5 average",
}
TARGET_NAMES = {"shots": "Shots", "shots_on_target": "Shots on target"}


# ---------- data ----------


@st.cache_data
def _read(
    path: Path, _mtime_key: float
) -> pd.DataFrame:  # mtime in the key picks up a rebuild
    df = pd.read_csv(path, low_memory=False)
    for col in ("league", "similar_league"):
        if col in df:
            df[col] = df[col].map(lambda v: LEAGUE_NAMES.get(v, v))
    return df


def load(*names: str) -> list[pd.DataFrame] | None:
    """The named CSVs, or None (with the command that builds them) if any is missing."""
    paths = [PLAYER_DIR / f"{n}.csv" for n in names]
    missing = [p.name for p in paths if not p.exists()]
    if missing:
        st.info(
            f"Player data not found: {', '.join(missing)}. Build it from the cached responses (no API calls), "
            "then reload:"
        )
        st.code(BUILD_COMMAND, language="powershell")
        return None
    return [_read(p, p.stat().st_mtime) for p in paths]


def keep_valid(key: str, options: list):
    """Drop a remembered choice that the current filters no longer offer."""
    value = st.session_state.get(key)
    if isinstance(value, list):
        st.session_state[key] = [v for v in value if v in options]
    elif value is not None and value not in options:
        del st.session_state[key]


def season_select(
    container, df: pd.DataFrame, key: str, default: str | None = None
) -> str:
    """Newest season first. Opens on the default if there is one, otherwise on the newest."""
    seasons = sorted(df["season"].unique(), reverse=True)
    keep_valid(key, seasons)
    index = seasons.index(default) if default in seasons else 0
    return container.selectbox("Season", seasons, index=index, key=key)


def league_select(container, df: pd.DataFrame, key: str) -> list[str]:
    leagues = [n for n in LEAGUE_NAMES.values() if n in set(df["league"])]
    keep_valid(key, leagues)
    return container.multiselect("League", leagues, key=key, placeholder="All leagues")


def player_label(r) -> str:
    return f"{r.player_name} · {r.team} ({r.league})"


# ---------- Player map ----------


def role_encoding(roles: pd.DataFrame) -> tuple[alt.Color, alt.Shape]:
    names = roles["role"].tolist()
    idx = [int(n) - 1 for n in roles["role_number"]]
    legend = alt.Legend(
        orient="bottom",
        columns=2,
        labelLimit=420,
        labelFontSize=13,
        symbolSize=150,
        symbolStrokeWidth=0,
        symbolOpacity=1,
    )
    return (
        alt.Color(
            "role:N",
            title=None,
            legend=legend,
            scale=alt.Scale(domain=names, range=[ROLE_COLORS[i] for i in idx]),
        ),
        alt.Shape(
            "role:N",
            title=None,
            legend=legend,
            scale=alt.Scale(domain=names, range=[ROLE_SHAPES[i] for i in idx]),
        ),
    )


def map_chart(
    shown: pd.DataFrame,
    everyone: pd.DataFrame,
    roles: pd.DataFrame,
    quality: pd.Series,
    found: str | None,
) -> alt.LayerChart:
    """everyone fixes the axis range, so points don't move when a filter changes."""

    def axis(col: str, high: str, low: str) -> dict:
        lo, hi = everyone[col].min(), everyone[col].max()
        pad = 0.05 * (hi - lo)
        return {
            "title": f"← more {low}   |   more {high} →" if low else f"more {high} →",
            "scale": alt.Scale(domain=[lo - pad, hi + pad], nice=False, zero=False),
            "axis": alt.Axis(
                labels=False,
                ticks=False,
                gridOpacity=0.3,
                titleFontWeight="normal",
                titleFontSize=12,
                titleLimit=620,
            ),
        }

    # Two stats fit on an axis title; the CSV has three.
    text = lambda v: "" if pd.isna(v) else ", ".join(str(v).split(", ")[:2])
    x = alt.X("x:Q", **axis("x", text(quality.x_high), text(quality.x_low)))
    y = alt.Y("y:Q", **axis("y", text(quality.y_high), text(quality.y_low)))
    color, shape = role_encoding(roles)
    points = (
        alt.Chart(shown)
        .mark_point(filled=True, size=95, opacity=0.8, stroke="white", strokeWidth=0.8)
        .encode(
            x=x,
            y=y,
            color=color,
            shape=shape,
            tooltip=[
                alt.Tooltip("player_name:N", title="Player"),
                alt.Tooltip("team:N", title="Team"),
                alt.Tooltip("league:N", title="League"),
                alt.Tooltip("role:N", title="Role"),
                alt.Tooltip("top_stats:N", title="Stands out for"),
                alt.Tooltip("minutes:Q", title="Minutes", format=",.0f"),
            ],
        )
    )
    layers = [points]
    if found:
        hit = shown[shown["player_id"] == found]
        layers.append(
            alt.Chart(hit)
            .mark_point(size=320, strokeWidth=2.5, color=MUTED)
            .encode(x=x, y=y)
        )
        layers.append(
            alt.Chart(hit)
            .mark_text(dy=-17, fontSize=13, fontWeight="bold", color=MUTED)
            .encode(x=x, y=y, text="player_name:N")
        )
    return (
        alt.layer(*layers)
        .properties(width=1000, height=700)
        .configure_view(stroke=None)
    )


def player_map():
    data = load(
        "player_map", "player_roles", "player_map_quality", "player_role_stability"
    )
    if data is None:
        return
    players, roles, quality, stability = data
    main_season = quality["main_season"].iloc[0]
    c = st.columns([1, 1.6, 2, 2.4])
    season = season_select(c[0], players, "map_season", main_season)
    in_season = players[players["season"] == season]
    positions = [p for p in POSITION_NAMES if p in set(in_season["position_group"])]
    keep_valid("map_position", positions)
    position = c[1].selectbox(
        "Position",
        positions,
        index=positions.index("W") if "W" in positions else 0,
        format_func=POSITION_NAMES.get,
        key="map_position",
    )
    group = in_season[in_season["position_group"] == position]
    leagues = league_select(c[2], group, "map_league")
    group_roles = roles[roles["position_group"] == position].sort_values("role_number")
    role_names = group_roles["role"].tolist()
    keep_valid("map_role", role_names)
    chosen = c[3].multiselect(
        "Role", role_names, key="map_role", placeholder="All roles"
    )

    shown = group
    if leagues:
        shown = shown[shown["league"].isin(leagues)]
    if chosen:
        shown = shown[shown["role"].isin(chosen)]
    names = {
        r.player_id: player_label(r)
        for r in shown.sort_values("player_name").itertuples()
    }
    keep_valid("map_find", list(names))
    found = st.selectbox(
        "Find a player",
        list(names),
        index=None,
        format_func=names.get,
        key="map_find",
        placeholder="Type a name to highlight them",
    )
    if shown.empty:
        st.info("No players match these filters.")
        return

    q = quality[(quality["position_group"] == position) & quality["chosen"]].iloc[0]
    # Fixed size, so distances aren't stretched sideways on a wide screen.
    st.altair_chart(map_chart(shown, group, group_roles, q, found), width="content")
    st.caption(
        f"{len(shown)} of {len(group)} {POSITION_NAMES[position].lower()} with 900+ minutes. Close together = "
        f"similar per-90 numbers. The map shows {q.pc1_variance + q.pc2_variance:.0%} of the differences between "
        f"players, so roles can overlap. Role separation is weak (silhouette {q.silhouette:.2f}, where 1 is "
        f"perfect): treat roles as regions, not strict types. Positions are inferred from line-ups."
    )
    kept = stability[stability["position_group"] == position]
    if len(kept):
        k = kept.iloc[0]
        st.caption(
            f"Roles are defined on {main_season}; other seasons are placed on the same map. "
            f"{k.kept_role} of {k.same_position} {POSITION_NAMES[position].lower()} ({k.kept_share:.0%}) had the "
            f"same role in {k.earlier_season} and {k.main_season}, against {k.chance_kept:.0%} by chance."
        )

    st.subheader("Roles")
    counts = shown["role"].value_counts()
    st.dataframe(
        group_roles.assign(shown=group_roles["role"].map(counts).fillna(0).astype(int))[
            ["role", "shown", "defining_stats", "typical_player"]
        ],
        hide_index=True,
        width="stretch",
        column_config={
            "role": "Role",
            "shown": st.column_config.NumberColumn("Players shown", width="small"),
            "defining_stats": st.column_config.TextColumn(
                "What sets it apart", width="large"
            ),
            "typical_player": "Typical player",
        },
    )
    st.caption(
        "Numbers are standard deviations from the average player in the same position and season. Role names "
        "are written automatically from the stats, and are relative to the position."
    )
    with st.expander("Players in this view"):
        st.dataframe(
            shown.sort_values(["role_number", "player_name"])[
                ["player_name", "team", "league", "role", "top_stats", "minutes"]
            ],
            hide_index=True,
            width="stretch",
            column_config={
                "player_name": "Player",
                "team": "Team",
                "league": "League",
                "role": "Role",
                "top_stats": st.column_config.TextColumn(
                    "Stands out for", width="large"
                ),
                "minutes": st.column_config.NumberColumn("Minutes", format="%d"),
            },
        )


# ---------- Similar players ----------


def radar_chart(profiles: pd.DataFrame, order: list[str]) -> alt.LayerChart:
    """profiles: rows of who / stat / stat_order / percentile / value. Radius = percentile."""
    n = profiles["stat_order"].max()
    spoke = lambda i: (
        math.pi / 2 - 2 * math.pi * (i - 1) / n
    )  # first stat at the top, then clockwise
    pts = profiles.copy()
    pts["px"] = [
        p * math.cos(spoke(i)) for p, i in zip(pts["percentile"], pts["stat_order"])
    ]
    pts["py"] = [
        p * math.sin(spoke(i)) for p, i in zip(pts["percentile"], pts["stat_order"])
    ]
    closed = pd.concat(
        [pts, pts[pts["stat_order"] == 1].assign(stat_order=n + 1)]
    )  # join the last point to the first

    ring = pd.DataFrame(
        [
            {"r": r, "o": i, "px": r * math.cos(spoke(i)), "py": r * math.sin(spoke(i))}
            for r in (25, 50, 75, 100)
            for i in range(1, n + 2)
        ]
    )
    spokes = pd.DataFrame(
        [
            {
                "x0": 0,
                "y0": 0,
                "px": 100 * math.cos(spoke(i)),
                "py": 100 * math.sin(spoke(i)),
            }
            for i in range(1, n + 1)
        ]
    )
    names = pts.drop_duplicates("stat_order")
    labels = pd.DataFrame(
        {
            "stat": names["stat"],
            "px": [107 * math.cos(spoke(i)) for i in names["stat_order"]],
            "py": [112 * math.sin(spoke(i)) for i in names["stat_order"]],
        }
    )
    x = alt.X("px:Q", axis=None, scale=alt.Scale(domain=[-165, 165], nice=False))
    y = alt.Y("py:Q", axis=None, scale=alt.Scale(domain=[-125, 125], nice=False))
    color = alt.Color(
        "who:N",
        title=None,
        scale=alt.Scale(domain=order, range=[PLAYER_COLOR, OTHER_COLOR][: len(order)]),
        legend=alt.Legend(orient="top", labelFontSize=13, labelLimit=300),
    )
    grid = (
        alt.Chart(ring)
        .mark_line(color=MUTED, strokeWidth=0.7, opacity=0.5)
        .encode(x=x, y=y, detail="r:N", order="o:Q")
    )
    rays = (
        alt.Chart(spokes)
        .mark_rule(color=MUTED, strokeWidth=0.7, opacity=0.5)
        .encode(x=x, y=y, x2="x0:Q", y2="y0:Q")
    )
    line = (
        alt.Chart(closed)
        .mark_line(strokeWidth=2)
        .encode(x=x, y=y, color=color, order="stat_order:Q")
    )
    dots = (
        alt.Chart(pts)
        .mark_circle(size=90, stroke="white", strokeWidth=1.5, opacity=1)
        .encode(
            x=x,
            y=y,
            color=color,
            tooltip=[
                alt.Tooltip("who:N", title="Player"),
                alt.Tooltip("stat:N", title="Stat"),
                alt.Tooltip("percentile:Q", title="Percentile"),
                alt.Tooltip("value:Q", title="Value", format=".2f"),
            ],
        )
    )
    # Labels grow away from the chart, so long ones don't cover the points.
    side = labels["px"].round().map(lambda v: "center" if v == 0 else "left" if v > 0 else "right")
    text = [
        alt.Chart(labels[side == align])
        .mark_text(fontSize=12, color=MUTED, align=align)
        .encode(x=x, y=y, text="stat:N")
        for align in side.unique()
    ]
    return (
        alt.layer(grid, rays, line, dots, *text)
        .properties(width=495, height=375)
        .configure_view(stroke=None)
    )


def similar_players():
    data = load("player_similarity", "player_profiles", "player_similarity_check")
    if data is None:
        return
    similar, profiles, check = data
    c = st.columns([1, 4])
    season = season_select(c[0], similar, "sim_season")
    similar = similar[similar["season"] == season]
    who = similar.drop_duplicates(["player_id", "league"]).sort_values("player_name")
    names = {f"{r.player_id}|{r.league}": player_label(r) for r in who.itertuples()}
    keep_valid("sim_player", list(names))
    key = c[1].selectbox(
        "Search for a player",
        list(names),
        format_func=names.get,
        key="sim_player",
        index=None,
        placeholder="Type a name (players with 900+ minutes)",
    )
    if key is None:
        st.info(
            "Pick a player to see the ten most similar in the same position, across all five leagues."
        )
        return
    player_id, league = key.split("|", 1)
    rows = similar[
        (similar["player_id"] == player_id) & (similar["league"] == league)
    ].sort_values("rank")
    me = rows.iloc[0]

    st.subheader(f"Most similar to {me.player_name}")
    st.dataframe(
        rows[
            [
                "rank",
                "similar_player",
                "similar_team",
                "similar_league",
                "similarity",
                "drivers",
                "similar_minutes",
            ]
        ],
        hide_index=True,
        width="stretch",
        column_config={
            "rank": st.column_config.NumberColumn("#", width="small"),
            "similar_player": "Player",
            "similar_team": "Team",
            "similar_league": "League",
            "similarity": st.column_config.NumberColumn(
                "Similarity",
                format="%.2f",
                width="small",
                help="1 = same shape of profile, 0 = unrelated",
            ),
            "drivers": st.column_config.TextColumn("Why they match", width="large"),
            "similar_minutes": st.column_config.NumberColumn(
                "Minutes", format="%d", width="small"
            ),
        },
    )
    st.caption(
        "**Not adjusted for league strength:** the same numbers can be harder to reach in one league than another. "
        "Similarity compares style, not quality, so a star can match a squad player."
    )

    options = {
        f"{r.similar_player_id}|{r.similar_league}": f"{r.similar_player} · {r.similar_team}"
        for r in rows.itertuples()
    }
    keep_valid("sim_compare", list(options))
    other = st.selectbox(
        "Compare with", list(options), format_func=options.get, key="sim_compare"
    )
    profiles = profiles[profiles["season"] == season]
    picked = []
    for k, name in ((key, me.player_name), (other, options[other].split(" · ")[0])):
        pid, lg = k.split("|", 1)
        picked.append(
            profiles[
                (profiles["player_id"] == pid) & (profiles["league"] == lg)
            ].assign(who=name)
        )
    order = [me.player_name, picked[1]["who"].iloc[0]]
    if order[0] == order[1]:  # two players with the same name would share one colour
        order[1] = f"{order[1]} ({picked[1]['team'].iloc[0]})"
        picked[1]["who"] = order[1]
    both = pd.concat(picked)
    a, b = st.columns([1.2, 1])
    a.altair_chart(radar_chart(both, order), width="content")
    table = both.pivot(index="stat", columns="who", values="percentile").reindex(
        picked[0].sort_values("stat_order")["stat"]
    )[order]
    b.markdown("**Percentile within position** (50 = middle of the group, 100 = highest)")
    b.dataframe(table, width="stretch", column_config={"stat": "Stat"})

    row = check[
        (check["season"] == season) & (check["position_group"] == me.position_group)
    ]
    if len(row):
        r = row.iloc[0]
        st.caption(
            f"How reliable is this? Splitting the season in two, a {me.position_group} player's own other half "
            f"ranked in their top 10 for {r.top_10:.0%} of players, against {r.chance_top_10:.0%} by chance."
        )


# ---------- Shot projections ----------


def accuracy_table(accuracy: pd.DataFrame, target: str) -> pd.DataFrame:
    a = accuracy[accuracy["target"] == target].copy()
    a["method"] = a["method"].map(METHOD_NAMES)
    return a[["method", "mae", "count_log_loss", "any_log_loss"]]


def bucket_table(buckets: pd.DataFrame) -> pd.DataFrame:
    """How often chances near 50%, 70% and 90% happened, before (Poisson) and after (negative binomial)."""
    wide = buckets.pivot(
        index="bucket", columns="distribution", values=["actual", "projections"]
    )
    out = pd.DataFrame({"Projected": [f"about {b:.0%}" for b in wide.index]})
    for title, dist in (("Happened (old)", "poisson"), ("Happened (now)", "neg_binomial")):
        has = ("actual", dist) in wide
        out[title] = [
            f"{wide.loc[b, ('actual', dist)]:.0%} of {wide.loc[b, ('projections', dist)]:,.0f}"
            if has and pd.notna(wide.loc[b, ("actual", dist)])
            else "none"
            for b in wide.index
        ]
    return out


def calibration_chart(cal: pd.DataFrame) -> alt.LayerChart:
    scale = alt.Scale(domain=[0, 1])
    line = (
        alt.Chart(pd.DataFrame({"v": [0, 1]}))
        .mark_line(color=MUTED, strokeDash=[5, 4], strokeWidth=1.5)
        .encode(x=alt.X("v:Q", scale=scale), y=alt.Y("v:Q", scale=scale))
    )
    base = alt.Chart(cal).encode(
        x=alt.X(
            "projected:Q",
            title="Projected chance",
            scale=scale,
            axis=alt.Axis(format="%", titleFontWeight="normal"),
        ),
        y=alt.Y(
            "actual:Q",
            title="How often it happened",
            scale=scale,
            axis=alt.Axis(format="%", titleFontWeight="normal"),
        ),
        tooltip=[
            alt.Tooltip("projected:Q", title="Projected", format=".0%"),
            alt.Tooltip("actual:Q", title="Happened", format=".0%"),
            alt.Tooltip("projections:Q", title="Player-matches", format=","),
        ],
    )
    return (
        alt.layer(
            line,
            base.mark_line(color=PLAYER_COLOR, strokeWidth=2),
            base.mark_circle(
                color=PLAYER_COLOR, size=80, opacity=1, stroke="white", strokeWidth=1.5
            ),
        )
        .properties(height=300)
        .configure_axis(gridOpacity=0.3)
        .configure_view(stroke=None)
    )


def shot_projections():
    data = load(
        "shot_projections",
        "shot_projection_history",
        "shot_accuracy",
        "shot_calibration",
        "shot_buckets",
    )
    if data is None:
        return
    proj, history, accuracy, calibration, buckets = data
    # The files also hold the old Poisson version, for comparison.
    accuracy = accuracy[accuracy["distribution"] == "neg_binomial"]
    calibration = calibration[calibration["distribution"] == "neg_binomial"]
    c = st.columns([1, 2, 1.6, 2])
    season = season_select(c[0], proj, "shot_season")
    proj = proj[proj["season"] == season]
    leagues = league_select(c[1], proj, "shot_league")
    positions = [p for p in POSITION_NAMES if p in set(proj["position_group"])]
    keep_valid("shot_position", positions)
    position = c[2].multiselect(
        "Position",
        positions,
        format_func=POSITION_NAMES.get,
        key="shot_position",
        placeholder="All positions",
    )
    shown = proj
    if leagues:
        shown = shown[shown["league"].isin(leagues)]
    if position:
        shown = shown[shown["position_group"].isin(position)]
    teams = sorted(shown["team"].unique())
    keep_valid("shot_team", teams)
    team = c[3].multiselect("Team", teams, key="shot_team", placeholder="All teams")
    if team:
        shown = shown[shown["team"].isin(team)]

    st.subheader("Next-match projection")
    pct = lambda name: st.column_config.NumberColumn(name, format="percent")
    st.dataframe(
        shown[
            [
                "player_name",
                "team",
                "position_group",
                "expected_minutes",
                "projected_shots",
                "projected_on_target",
                "chance_1_shot",
                "chance_2_shots",
                "chance_1_on_target",
                "projected_shots_if_start",
                "projected_on_target_if_start",
                "shots_per_90",
                "appearances",
                "last_match",
            ]
        ].round({"chance_1_shot": 2, "chance_2_shots": 2, "chance_1_on_target": 2}),
        hide_index=True,
        width="stretch",
        height=420,
        column_config={
            "player_name": st.column_config.TextColumn("Player", pinned=True),
            "team": "Team",
            "position_group": "Position",
            "expected_minutes": st.column_config.NumberColumn(
                "Exp. minutes",
                format="%d",
                help="Average of the last 5 appearances, stoppage time included",
            ),
            "projected_shots": st.column_config.NumberColumn("Shots", format="%.2f"),
            "projected_on_target": st.column_config.NumberColumn(
                "On target", format="%.2f"
            ),
            "chance_1_shot": pct("1+ shot"),
            "chance_2_shots": pct("2+ shots"),
            "chance_1_on_target": pct("1+ on target"),
            "projected_shots_if_start": st.column_config.NumberColumn(
                "Shots if starting", format="%.2f"
            ),
            "projected_on_target_if_start": st.column_config.NumberColumn(
                "On target if starting", format="%.2f"
            ),
            "shots_per_90": st.column_config.NumberColumn("Shots / 90", format="%.2f"),
            "appearances": st.column_config.NumberColumn("Apps", format="%d"),
            "last_match": "Last match",
        },
    )
    st.caption(
        f"{len(shown):,} outfield players with 5+ appearances, projected from their matches up to 'Last match', if "
        "they play. Shots per 90 × expected minutes, with the chances from a negative binomial distribution. Opponent, "
        "venue and injuries are not included. On target leaves out blocked shots. **No bookmaker odds are used "
        "or compared, so this is not betting advice.**"
    )

    st.subheader("Accuracy against simple baselines")
    acc = accuracy[accuracy["season"] == season]
    if acc.empty:
        st.info("Not enough matches this season to test yet.")
        return
    for col, target in zip(st.columns(2), TARGET_NAMES):
        col.markdown(f"**{TARGET_NAMES[target]}**")
        num = lambda name, tip: st.column_config.NumberColumn(
            name, format="%.3f", help=tip
        )
        col.dataframe(
            accuracy_table(acc, target),
            hide_index=True,
            width="stretch",
            column_config={
                "method": "Method",
                "mae": num("MAE", "Average miss, in shots"),
                "count_log_loss": num(
                    "Log loss (count)",
                    "How well the full range of outcomes was predicted",
                ),
                "any_log_loss": num(
                    "Log loss (1+)", "How well the chance of at least one was predicted"
                ),
            },
        )
    st.caption(
        f"Lower is better. {int(acc['projections'].iloc[0]):,} player-matches, each projected only from earlier "
        "matches that season. 'Start/bench known' uses the confirmed line-up, about an hour before kick-off."
    )

    with st.expander("Are the chances realistic?"):
        cal = calibration[
            (calibration["season"] == season)
            & (calibration["method"] == "model")
            & (calibration["at_least"] == 1)
        ]
        for col, target in zip(st.columns(2), TARGET_NAMES):
            col.markdown(f"**1+ {TARGET_NAMES[target].lower()}**")
            col.altair_chart(
                calibration_chart(cal[cal["target"] == target]), width="stretch"
            )
            near = buckets[
                (buckets["season"] == season)
                & (buckets["method"] == "model")
                & (buckets["at_least"] == 1)
                & (buckets["target"] == target)
            ]
            if len(near):
                col.dataframe(bucket_table(near), hide_index=True, width="stretch")
        st.caption(
            "Dots on the dashed line would be perfect. Below it, the model was too confident. The table counts "
            "chances within 5 points of each figure. 'Old' is the earlier Poisson version, which had too little spread."
        )

    with st.expander("One player's projections, match by match"):
        history = history[history["season"] == season]
        names = {
            r.player_id: f"{r.player_name} · {r.team}"
            for r in shown.sort_values("player_name").itertuples()
        }
        keep_valid("shot_player", list(names))
        pid = st.selectbox(
            "Player",
            list(names),
            index=None,
            format_func=names.get,
            key="shot_player",
            placeholder="Type a name",
        )
        if pid:
            log = history[history["player_id"] == pid].sort_values(
                "date", ascending=False
            )
            st.dataframe(
                log[
                    [
                        "date",
                        "opponent",
                        "role",
                        "expected_minutes",
                        "minutes",
                        "projected_shots",
                        "shots",
                        "projected_on_target",
                        "shots_on_target",
                    ]
                ],
                hide_index=True,
                width="stretch",
                column_config={
                    "date": "Date",
                    "opponent": "Opponent",
                    "role": "Role",
                    "expected_minutes": st.column_config.NumberColumn(
                        "Exp. minutes", format="%d"
                    ),
                    "minutes": st.column_config.NumberColumn("Minutes", format="%d"),
                    "projected_shots": st.column_config.NumberColumn(
                        "Projected shots", format="%.2f"
                    ),
                    "shots": st.column_config.NumberColumn("Shots", format="%d"),
                    "projected_on_target": st.column_config.NumberColumn(
                        "Projected on target", format="%.2f"
                    ),
                    "shots_on_target": st.column_config.NumberColumn(
                        "On target", format="%d"
                    ),
                },
            )


def render(view: str):
    st.title(view)
    st.caption(
        "Big 5 leagues. Data source: PitchAPI, read locally from data/processed/players/."
    )
    {
        "Player map": player_map,
        "Similar players": similar_players,
        "Shot projections": shot_projections,
    }[view]()
