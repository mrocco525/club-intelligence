"""League table and benchmark: every team's results and full-match xG/xGA for one competition.

Reuses season_xg.full_match_xg and the responses/ cache (stats_<match_id>.json), so only matches
not already cached are fetched. The CSV is written even when coverage is incomplete; each row
carries the league-wide coverage so the app can omit ranks until every match is covered. The file
is also the app's team list for the competition (team ID, name, file slug, points).

Run:  .venv\\Scripts\\python.exe league_xg.py                              # LaLiga 2025/26
      .venv\\Scripts\\python.exe league_xg.py --competition ligue-1-2025-26
Output: output/<competition>/league_team_xg.csv (gitignored)
"""

from __future__ import annotations

import argparse
import csv
import sys

from club_data import COMPETITIONS, Competition, add_competition_arg, league_csv, teams_from_fixtures
from explore_pitchapi import ApiError, get
from season_xg import ExportError, full_match_xg, load_fixtures


def run(comp: Competition) -> dict:
    fixtures = load_fixtures(comp.league_id, comp.season)
    finished = [m for m in fixtures if m.get("status") == "finished"]
    registry = teams_from_fixtures(fixtures)
    teams = {tid: {"team_id": tid, "team": t.name, "slug": t.slug, "matches": 0, "w": 0, "d": 0, "l": 0,
                   "points": 0, "gf": 0, "ga": 0, "xg": 0.0, "xga": 0.0}
             for tid, t in registry.items()}
    problems = []
    for m in finished:
        mid, home, away = m["id"], m["home_team"], m["away_team"]
        try:
            stats = get(f"/v1/matches/{mid}/stats", save_as=f"stats_{mid}", use_cache=True)
        except ApiError as e:
            problems.append((mid, f"stats request failed: {e}"))
            continue
        if ((stats.get("home_team") or {}).get("id"), (stats.get("away_team") or {}).get("id")) != (home["id"], away["id"]):
            problems.append((mid, "stats home/away teams do not match fixture"))
            continue
        xg, why = full_match_xg(stats)
        if xg is None or m.get("score_home") is None or m.get("score_away") is None:
            problems.append((mid, why or "fixture has no score"))
            continue
        for t, gf, ga, txg, oxg in ((home, m["score_home"], m["score_away"], xg[0], xg[1]),
                                    (away, m["score_away"], m["score_home"], xg[1], xg[0])):
            r = teams[t["id"]]
            r["matches"] += 1
            r["gf"] += gf
            r["ga"] += ga
            r["xg"] += txg
            r["xga"] += oxg
            r["w" if gf > ga else "d" if gf == ga else "l"] += 1
            r["points"] += 3 if gf > ga else 1 if gf == ga else 0

    covered = len(finished) - len(problems)
    print(f"{comp.label}: xG coverage {covered}/{len(finished)} finished matches, {len(teams)} teams")
    for mid, why in problems[:20]:
        print(f"  {mid}: {why}")
    if not teams:
        raise ExportError(f"No teams in {comp.label} fixtures")

    rows = [{**r, "xg": round(r["xg"], 2), "xga": round(r["xga"], 2),
             "league_matches_covered": covered, "league_matches_finished": len(finished)}
            for r in sorted(teams.values(), key=lambda r: r["team"])]
    out = league_csv(comp)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote {len(rows)} team rows to {out}")
    return {"teams": len(rows), "covered": covered, "finished": len(finished), "problems": problems}


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    add_competition_arg(p)
    args = p.parse_args()
    try:
        summary = run(COMPETITIONS[args.competition])
    except ExportError as e:
        sys.exit(str(e))
    if summary["problems"]:
        sys.exit("League coverage incomplete; ranks will be omitted in the app.")


if __name__ == "__main__":
    main()
