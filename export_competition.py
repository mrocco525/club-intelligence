"""Build every output file for one or more competitions: the league table/benchmark plus, for every
team, results + match xG, shots + reconciliation audit, and verified goal events.

Runs league_xg, season_xg, fetch_shots and fetch_events in-process for each team. Responses come from
the responses/ cache (warm it first with prefetch.py; anything missing is fetched through the same
client). A problem with one team is recorded and the run continues with the next.

Per competition it writes, under output/<competition>/:
  export_summary.csv   one row per team: status and coverage counts (the app's data inventory reads it)
  export_log.txt       the full exporter output for every team

Run:  .venv\\Scripts\\python.exe export_competition.py                         # every competition
      .venv\\Scripts\\python.exe export_competition.py --competition ligue-1-2025-26
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import time

import fetch_events
import fetch_shots
import league_xg
import season_xg
from club_data import COMPETITIONS, Competition, comp_dir, teams_from_fixtures
from season_xg import ExportError, load_fixtures

SUMMARY_FIELDS = ["team_id", "team", "slug", "status", "matches", "gf", "ga", "xg", "xga", "shots", "own_goals",
                  "coordinate_issues", "unresolved_goal_sides", "unresolved_xg_sides", "missing_xy", "missing_xg",
                  "events_verified", "events_not_verified", "events_unavailable", "own_goals_confirmed",
                  "own_goal_events", "error"]


def export(comp: Competition) -> list[dict]:
    out_dir = comp_dir(comp)
    out_dir.mkdir(parents=True, exist_ok=True)
    log = io.StringIO()
    with contextlib.redirect_stdout(log):
        league = league_xg.run(comp)
    print(f"{comp.label}: league table {league['teams']} teams, xG coverage {league['covered']}/{league['finished']}")

    rows = []
    teams = teams_from_fixtures(load_fixtures(comp.league_id, comp.season))
    for team in teams.values():
        row = {"team_id": team.team_id, "team": team.name, "slug": team.slug, "status": "ok", "error": ""}
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                row |= season_xg.run(comp, team)
                s = fetch_shots.run(comp, team)
                row |= {k: (len(v) if k == "coordinate_issues" else v) for k, v in s.items()}
                e = fetch_events.run(comp, team)
                row |= {"events_verified": e["verified"], "events_not_verified": e["not_verified"],
                        "events_unavailable": e["unavailable"], "own_goals_confirmed": e["own_goals_confirmed"],
                        "own_goal_events": e["own_goal_events"]}
            flags = []
            if row["coordinate_issues"]:
                flags.append(f"{row['coordinate_issues']} coordinate issues")
            if row["unresolved_goal_sides"]:
                flags.append(f"{row['unresolved_goal_sides']} unresolved goal gaps")
            if row["events_verified"] < row["matches"]:
                flags.append(f"events verified {row['events_verified']}/{row['matches']}")
            if flags:
                row["status"] = "check: " + "; ".join(flags)
        except ExportError as err:
            row["status"], row["error"] = "failed", str(err)
        log.write(f"\n===== {team.name} ({team.team_id}) =====\n{buf.getvalue()}")
        rows.append(row)
        print(f"  {team.name:28s} {row['status']:10.10s} matches {row.get('matches', '-')}, "
              f"shots {row.get('shots', '-')}, events {row.get('events_verified', '-')}/{row.get('matches', '-')}"
              + (f"  [{row['status']}]" if row["status"].startswith("check") else "")
              + (f"  [{row['error']}]" if row["error"] else ""), flush=True)

    with (out_dir / "export_summary.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=SUMMARY_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    (out_dir / "export_log.txt").write_text(log.getvalue(), encoding="utf-8")
    ok = sum(r["status"] == "ok" for r in rows)
    print(f"  -> {ok}/{len(rows)} teams clean; summary and log in {out_dir}")
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--competition", choices=list(COMPETITIONS), action="append",
                   help="competition key; repeatable (default: all)")
    args = p.parse_args()
    t0 = time.time()
    for key in args.competition or list(COMPETITIONS):
        export(COMPETITIONS[key])
    print(f"Done in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
