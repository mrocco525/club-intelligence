"""Repeatable app checks against the local datasets (no API calls, no new dependencies).

Detailed checks (LaLiga 2025/26 and 2024/25): audited Barça/Real Madrid totals, league benchmarks
(single average, ranks, ties, cross-check, coverage), weakest-stretch links (fixtures first, context,
largest-gap report), match xG timeline (verified goal markers, stoppage ordering), Clásico consistency,
club/competition switching resets, Club Comparison, data inventory and missing-file handling.

Sweep (every exported competition): every club's Season Overview renders with KPIs that match the
league table, ranks are consistent, and the leader's and last-placed club's stretch links open the
right five fixtures in Match Explorer.

Needs the output/ CSVs (export_competition.py).

Run:  .venv\\Scripts\\python.exe tests\\check_app.py                  # detailed + every competition
      .venv\\Scripts\\python.exe tests\\check_app.py --quick          # detailed LaLiga checks only
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

import pandas as pd  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402

import app  # noqa: E402
import club_data as cd  # noqa: E402

APP = str(ROOT / "app.py")
KPI = ["Points", "W-D-L", "GF / GA", "xG / xGA"]
BARCA, MADRID = cd.BARCELONA_ID, cd.REAL_MADRID_ID
LALIGA = [cd.COMPETITIONS["laliga-2025-26"], cd.COMPETITIONS["laliga-2024-25"]]
AUDITED_2526 = {
    BARCA: {"Points": "94", "W-D-L": "31-1-6", "GF / GA": "95 / 36", "xG / xGA": "86.72 / 45.30"},
    MADRID: {"Points": "86", "W-D-L": "27-5-6", "GF / GA": "77 / 35", "xG / xGA": "77.92 / 41.16"},
}
passed = 0


def ok(cond, msg):
    global passed
    if not cond:
        raise AssertionError(msg)
    passed += 1
    print("  PASS", msg)


def new_app(team_id=None, comp=None, view=None) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=180).run()
    assert not at.exception, at.exception
    if comp is not None and comp.key != cd.DEFAULT_COMPETITION:
        at.selectbox(key="competition").set_value(comp.key).run()
    if view:
        at.radio(key="view").set_value(view).run()
    if team_id and at.selectbox(key="team").value != team_id:
        at.selectbox(key="team").set_value(team_id).run()
    assert not at.exception, at.exception
    return at


def metrics(at):
    return {x.label: x.value for x in at.metric}


def captions(at):
    return [c.value for c in at.caption]


def expected_kpis(m):
    k = app.season_kpis(m)
    return {"Points": str(k["points"]), "W-D-L": f"{k['w']}-{k['d']}-{k['l']}", "GF / GA": f"{k['gf']} / {k['ga']}",
            "xG / xGA": f"{k['xg']:.2f} / {k['xga']:.2f}"}


def moved_away(path: Path):
    """Temporarily hide a file; returns a restore callable."""
    bak = path.with_suffix(path.suffix + ".bak")
    shutil.move(path, bak)
    return lambda: shutil.move(bak, path)


def league_frame(comp):
    lg = pd.read_csv(cd.league_csv(comp))
    return lg.assign(xg_pm=lg.xg / lg.matches, xga_pm=lg.xga / lg.matches)


def weakest_stretch(m):
    roll = m.xg.rolling(5).mean() - m.xga.rolling(5).mean()
    idx = int(roll.idxmin())
    return idx, m.match_id.iloc[idx - 4: idx + 1].tolist()


def unit_checks():
    print("== Unit checks")
    s = pd.Series([2.0, 1.5, 1.5, 1.0])
    ok(app.competition_rank(s, 1.5, True) == "T-2" and app.competition_rank(s, 2.0, True) == "1"
       and app.competition_rank(s, 1.0, False) == "1" and app.competition_rank(s, 1.5, False) == "T-2",
       "competition ranks: ties shared as T-n, lower-is-better supported")

    comp = LALIGA[0]
    teams = app.load_teams(comp)
    m = app.load_matches(cd.match_csv(comp, teams[BARCA].slug))
    k = app.season_kpis(m)
    lg = app.load_league(cd.league_csv(comp)).copy()
    b = app.league_benchmark(lg, BARCA, k)
    ok(b["consistent"] and b["complete"] and b["xg_rank"] and b["xga_rank"], "league file matches club CSV -> ranks shown")
    bad = lg.copy()
    bad.loc[bad.team_id == BARCA, "xg"] += 0.01
    b2 = app.league_benchmark(bad, BARCA, k)
    ok(b2["consistent"] is False and b2["xg_rank"] is None and "xg" in b2["mismatch"],
       f"cross-check: league/club mismatch hides ranks ({b2['mismatch']})")
    inc = lg.copy()
    inc["league_matches_covered"] = 372
    b3 = app.league_benchmark(inc, BARCA, k)
    ok(not b3["complete"] and b3["xg_rank"] is None and b3["xga_rank"] is None, "incomplete coverage hides ranks")

    t = pd.DataFrame({"match_id": ["a", "b", "c"], "gf": [2, 0, 1], "ga": [0, 2, 1], "xg": [1.0, 1.0, 1.0],
                      "xga": [1.0, 1.0, 1.0], "result": ["W", "L", "D"], "opponent_label": ["A", "B", "C"],
                      "score": ["2–0", "0–2", "1–1"]})
    ok(app.stretch_context(t, ["a", "b", "c"])["gap_match_id"] == "a", "largest-gap tie -> earliest match")

    shots = pd.DataFrame({"period": ["SecondHalf", "FirstHalf", "FirstHalf"], "minute": [46, 45, 10],
                          "minute_added": [0, 3, 0], "xg": [0.3, 0.2, 0.1], "minute_label": ["46'", "45+3'", "10'"],
                          "player": ["p"] * 3, "outcome": ["Miss"] * 3})
    d = {"match_id": "x", "home": {"name": "H", "side": "for", "shots": shots},
         "away": {"name": "A", "side": "against", "shots": shots.iloc[0:0]}}
    steps, markers, status = app.timeline_data(d, None)
    h = steps[(steps.team == "H") & steps.minute_label.notna()]
    ok(h.minute_label.tolist() == ["10'", "45+3'", "46'"] and h.t.is_monotonic_increasing,
       f"timeline order 10' < 45+3' < 46' (t = {h.t.round(1).tolist()})")
    ok(markers.empty and status == "not exported", "no goals file -> timeline without markers")

    big_5 = {"LaLiga", "Premier League", "Serie A", "Bundesliga", "Ligue 1"}
    ok({c.name for c in cd.COMPETITIONS.values()} == big_5 and
       {c.name for c in cd.COMPETITIONS.values() if cd.league_csv(c).exists()} == big_5,
       "exactly the Big 5 leagues are offered, and all are exported")
    dup = cd.make_teams([("t_a", "Nacional"), ("t_b", "Nacional"), ("t_c", "Club X")])
    ok(len({t.slug for t in dup.values()}) == 3, "slug clashes within a competition get a unique suffix")


def laliga_checks(comp):
    lg = league_frame(comp)
    avg = lg.xg.sum() / lg.matches.sum()
    teams = app.load_teams(comp)
    for team_id in (BARCA, MADRID):
        t = teams[team_id]
        m = app.load_matches(cd.match_csv(comp, t.slug))
        print(f"== {t.short} {comp.label}")
        at = new_app(team_id, comp)
        exp = expected_kpis(m)
        if comp.key == "laliga-2025-26":
            ok(exp == AUDITED_2526[team_id], f"2025/26 totals match the audit {exp}")
        ok(at.title[0].value == f"{t.short} · {comp.label} — Season Overview" and
           {k: metrics(at)[k] for k in KPI} == exp, f"Overview KPIs {exp}")

        n = len(m)
        r = lg[lg.team_id == team_id].iloc[0]
        xg_rank = app.competition_rank(lg.xg_pm, r.xg_pm, True)
        xga_rank = app.competition_rank(lg.xga_pm, r.xga_pm, False)
        met = {x.label: x for x in at.metric}
        caps = captions(at)
        ok(met["xG / match"].value == f"{m.xg.sum() / n:.2f}" and met["xGA / match"].value == f"{m.xga.sum() / n:.2f}"
           and met["xG / match"].delta.endswith("vs avg"), "xG/match and xGA/match against one average")
        ok(sum(f"LaLiga average: {avg:.2f} xG per team-match" in c for c in caps) == 1,
           f"single LaLiga average shown once ({avg:.2f})")
        ok(f"Rank **{xg_rank}** of 20 (higher is better)" in caps and f"Rank **{xga_rank}** of 20 (lower is better)" in caps,
           f"ranks xG {xg_rank}/20, xGA {xga_rank}/20")

        idx, ids = weakest_stretch(m)
        at.button(key="explore_stretch").click().run()
        ok(not at.exception and at.radio(key="view").value == "Match Explorer", "stretch link -> Match Explorer")
        rows = m[m.match_id.isin(ids)]
        pts = int(3 * (rows.gf > rows.ga).sum() + (rows.gf == rows.ga).sum())
        xgd = (rows.xg - rows.xga).mean()
        gap = ((rows.gf - rows.ga) - (rows.xg - rows.xga)).round(2)
        gap_id = rows.loc[gap.abs().idxmax(), "match_id"]
        ok(metrics(at)["Points earned"] == f"{pts} / 15" and metrics(at)["xG difference / match"] == f"{xgd:+.2f}",
           f"context: {pts}/15 pts, xGD/match {xgd:+.2f}")
        tbl = at.dataframe[0].value
        tbl = tbl.data if hasattr(tbl, "data") else tbl
        ok(tbl.matchday.tolist() == list(range(idx - 3, idx + 2)), f"fixtures table first: matches {idx - 3}–{idx + 1}")
        flagged = tbl[tbl.flag != ""]
        ok(len(flagged) == 1 and int(flagged.matchday.iloc[0]) == int(m.loc[m.match_id == gap_id, "matchday"].iloc[0]),
           f"largest gap highlighted: match {int(flagged.matchday.iloc[0])}")
        ok(at.selectbox(key="shot_fixture").value == app.ALL_MATCHES and len(at.selectbox(key="shot_fixture").options) == 6
           and at.expander[0].label.startswith("Aggregate shot maps"), "selector below table; aggregate maps collapsed")

        at.radio(key="shot_side").set_value("Against").run()
        at.button(key="open_gap").click().run()
        ok(not at.exception and at.selectbox(key="shot_fixture").value == gap_id, f"open-gap button -> report {gap_id}")
        tl = next(c for c in captions(at) if "Lines are shot-derived xG" in c)
        goals = load_goal_status(comp, t.slug, gap_id)
        if goals.startswith("verified"):
            total = int(rows.loc[rows.match_id == gap_id, ["gf", "ga"]].sum(axis=1).iloc[0])
            ok(f"Diamonds: {total} goal(s) from /events, verified" in tl, f"timeline with {total} verified goal markers")
        else:
            ok("Goal markers omitted" in tl, f"unverified events -> markers omitted ({goals})")

        other = next(c for c in LALIGA if c.key != comp.key)
        at.selectbox(key="competition").set_value(other.key).run()
        ok(not at.exception and "mx_stretch" not in at.session_state and at.radio(key="view").value == "Match Explorer"
           and at.selectbox(key="shot_fixture").value == app.ALL_MATCHES and at.radio(key="shot_side").value == "For",
           f"competition switch -> {other.label}: stretch, fixture and filters reset, view kept")
        at.selectbox(key="competition").set_value(comp.key).run()
        at.selectbox(key="team").set_value(team_id).run()
        at.radio(key="view").set_value("Season Overview").run()
        ok({k: metrics(at)[k] for k in KPI} == exp, "switch back: KPIs intact")

    b = app.load_matches(cd.match_csv(comp, teams[BARCA].slug))
    rm = app.load_matches(cd.match_csv(comp, teams[MADRID].slug))
    for mid in sorted(set(b.match_id) & set(rm.match_id)):
        rep = {}
        for team_id in (BARCA, MADRID):
            at = new_app(team_id, comp, "Match Explorer")
            at.selectbox(key="shot_fixture").set_value(mid).run()
            rep[team_id] = ([md.value for md in at.markdown if md.value.startswith("### ")],
                            {k: v for k, v in metrics(at).items() if k.startswith(("Barcelona ", "Real Madrid "))},
                            next(c for c in captions(at) if "Lines are shot-derived xG" in c))
        ok(rep[BARCA] == rep[MADRID], f"Clásico {mid} identical from both clubs: {rep[BARCA][0][0]}")

    at = new_app(None, comp, "Club Comparison")
    shown = at.dataframe[0].value
    tbl, _ = app.season_comparison_table(comp, [teams[BARCA], teams[MADRID]])
    ok(at.title[0].value == f"Club comparison — {comp.label}" and list(shown.columns) == ["Barça", "Real Madrid"]
       and shown.loc["Points"].tolist() == [f"{v:g}" for v in tbl.loc["Points"]],
       f"Club Comparison default Barça vs Real Madrid: Points {shown.loc['Points'].tolist()}")
    other = next(tid for tid in teams if tid not in (BARCA, MADRID))
    at.selectbox(key="cmp_b").set_value(other).run()
    ok(not at.exception and at.dataframe[0].value.columns.tolist() == ["Barça", teams[other].short],
       f"Club Comparison any pair: Barça vs {teams[other].short}")


def load_goal_status(comp, slug, match_id):
    g = pd.read_csv(cd.goals_csv(comp, slug))
    return str(g.loc[g.match_id == match_id, "events_status"].iloc[0])


def sweep(comp):
    """Every club: Overview renders and matches the league table; leader + bottom club stretch links."""
    if not cd.league_csv(comp).exists():
        print(f"== {comp.label}: not exported, skipped")
        return
    lg = league_frame(comp).set_index("team_id")
    teams = app.load_teams(comp)
    print(f"== Sweep {comp.label} ({len(teams)} clubs)")
    at = new_app(None, comp)
    ok(at.selectbox(key="team").value == (cd.DEFAULT_TEAM_BY_COMPETITION.get(comp.key) or next(iter(teams))),
       f"default club: {teams[at.selectbox(key='team').value].short}")
    bad = []
    complete = int(lg.league_matches_covered.iloc[0]) == int(lg.league_matches_finished.iloc[0])
    for team_id, t in teams.items():
        if at.selectbox(key="team").value != team_id:
            at.selectbox(key="team").set_value(team_id).run()
        if at.exception:
            bad.append(f"{t.short}: {at.exception}")
            continue
        r = lg.loc[team_id]
        exp = {"Points": str(int(r.points)), "W-D-L": f"{int(r.w)}-{int(r.d)}-{int(r.l)}",
               "GF / GA": f"{int(r.gf)} / {int(r.ga)}", "xG / xGA": f"{r.xg:.2f} / {r.xga:.2f}"}
        got = {k: metrics(at).get(k) for k in KPI}
        ranks = sum(c.startswith("Rank **") for c in captions(at))
        if got != exp or (complete and ranks != 2):
            bad.append(f"{t.short}: KPIs {got} vs table {exp}, ranks shown {ranks}")
    ok(not bad, f"all {len(teams)} clubs: Overview KPIs match the league table" +
       (", ranks shown" if complete else ", ranks hidden (coverage incomplete)") + (f" — {bad[:3]}" if bad else ""))

    for team_id in (next(iter(teams)), list(teams)[-1]):
        t = teams[team_id]
        m = app.load_matches(cd.match_csv(comp, t.slug))
        idx, ids = weakest_stretch(m)
        at = new_app(team_id, comp)
        at.button(key="explore_stretch").click().run()
        tbl = at.dataframe[0].value
        tbl = tbl.data if hasattr(tbl, "data") else tbl
        ok(not at.exception and at.radio(key="view").value == "Match Explorer"
           and tbl.matchday.tolist() == list(range(idx - 3, idx + 2)),
           f"{t.short}: stretch link opens matches {idx - 3}–{idx + 1}")
        at.button(key="open_gap").click().run()
        ok(not at.exception and any("Match xG timeline" in md.value for md in at.markdown),
           f"{t.short}: largest-gap report with timeline renders")


def degradation_checks():
    print("== Missing files degrade gracefully")
    comp = LALIGA[0]
    slug = app.load_teams(comp)[BARCA].slug
    restore = moved_away(cd.goals_csv(comp, slug))
    try:
        at = new_app(BARCA, comp, "Match Explorer")
        at.selectbox(key="shot_fixture").set_value("m_10mGKZ").run()
        ok(not at.exception and any("Goal markers omitted: goal events not exported" in c for c in captions(at)),
           "no goals file: timeline shown without markers")
        inv = pd.DataFrame(app.inventory_rows(comp, app.load_teams(comp)))
        ok("Barça" in inv.loc[inv.Dataset == "Goal events", "Missing clubs"].item(), "inventory lists the missing club")
    finally:
        restore()
    restore = moved_away(cd.match_csv(comp, slug))
    try:
        at = new_app(BARCA, comp)
        codes = " ".join(c.value for c in at.code)
        ok(not at.exception and f"season_xg.py --competition {comp.key} --team {slug}" in codes
           and f"export_competition.py --competition {comp.key}" in codes, "no match CSV: generation commands shown")
    finally:
        restore()
    restore = moved_away(cd.league_csv(comp))
    try:
        at = AppTest.from_file(APP, default_timeout=180).run()
        ok(not at.exception and f"export_competition.py --competition {comp.key}" in " ".join(c.value for c in at.code),
           "no league file: competition export command shown")
    finally:
        restore()
    inv = pd.DataFrame(app.inventory_rows(comp, app.load_teams(comp)))
    ok((inv["Missing clubs"] == "").all() and inv["Clubs with file"].iloc[1:].eq("20/20").all(),
       f"data inventory {comp.label}: every dataset present for 20/20 clubs")


if __name__ == "__main__":
    quick = "--quick" in sys.argv
    unit_checks()
    for c in LALIGA:
        laliga_checks(c)
    degradation_checks()
    if not quick:
        for c in cd.COMPETITIONS.values():
            sweep(c)
    print(f"ALL {passed} CHECKS PASSED")
