"""Full-match xG for every finished league match of one team, exported to CSV.

Uses explore_pitchapi.get() (fixed host, X-API-KEY, User-Agent) and reuses cached
responses/ by match ID, so fixtures shared between teams are fetched once. The CSV is
written only when every finished match has exactly one numeric full-match xG per side.

Run:  .venv\\Scripts\\python.exe season_xg.py --team barcelona
      .venv\\Scripts\\python.exe season_xg.py --competition premier-league-2025-26 --team arsenal
      .venv\\Scripts\\python.exe season_xg.py --competition ligue-1-2025-26 --team-id t_xxx
Output: output/<competition>/<team>_xg.csv (gitignored)
"""

from __future__ import annotations

import csv
import sys

from club_data import Competition, Team, fixtures_cache_name, match_csv, parse_team_args, teams_from_fixtures
from explore_pitchapi import ApiError, get


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def full_match_xg(stats: dict) -> tuple[tuple[float, float] | None, str]:
    """Return ((home_xg, away_xg), '') or (None, reason). Uses the 'All' period only."""
    periods = [p for p in stats.get("periods", []) if p.get("period") == "All"]
    if len(periods) != 1:
        return None, f"{len(periods)} 'All' periods"
    raw = [(it.get("home"), it.get("away"))
           for grp in periods[0].get("groups", [])
           for it in grp.get("items", [])
           if it.get("key") == "expected_goals"]
    if not raw:
        return None, "no expected_goals item in full-match stats"
    values = {(to_float(h), to_float(a)) for h, a in raw}   # dedupe identical entries
    if any(h is None or a is None for h, a in values):
        return None, f"non-numeric xG: {sorted(set(raw))}"
    if len(values) > 1:
        return None, f"conflicting xG entries: {sorted(values)}"
    return values.pop(), ""


def load_fixtures(league_id: str, season: str) -> list[dict]:
    data = get(f"/v1/leagues/{league_id}/matches", {"season": season, "status": "all"},
               save_as=fixtures_cache_name(league_id, season), use_cache=True)
    lg = data.get("league", {})
    if (lg.get("id"), lg.get("season")) != (league_id, season):
        sys.exit(f"Fixture response is for {lg.get('id')} {lg.get('season')}, expected {league_id} {season}")
    return data["matches"]


class ExportError(Exception):
    """Coverage or consistency problem: the output file is not written."""


def finished_fixtures(comp: Competition) -> list[dict]:
    return [m for m in load_fixtures(comp.league_id, comp.season) if m.get("status") == "finished"]


def resolve_team(comp: Competition, slug: str | None = None, team_id: str | None = None) -> Team:
    teams = teams_from_fixtures(load_fixtures(comp.league_id, comp.season))
    found = teams.get(team_id) if team_id else next((t for t in teams.values() if t.slug == slug), None)
    if not found:
        sys.exit(f"No team {slug or team_id} in {comp.label}. Teams: {', '.join(t.slug for t in teams.values())}")
    return found


def run(comp: Competition, team: Team, verbose: bool = True) -> dict:
    """Write output/<competition>/<team>_xg.csv. Returns a summary; raises ExportError if incomplete."""
    say = print if verbose else (lambda *a, **k: None)
    mine = sorted((m for m in finished_fixtures(comp) if team.team_id in (m["home_team"]["id"], m["away_team"]["id"])),
                  key=lambda m: m.get("time_utc") or m["date"])
    if not mine:
        raise ExportError(f"No finished matches for {team.name} in {comp.label}")
    say(f"{team.name} ({team.team_id}), {comp.label}: {len(mine)} finished matches")

    rows, problems = [], []
    for m in mine:
        mid = m["id"]
        is_home = m["home_team"]["id"] == team.team_id
        try:
            stats = get(f"/v1/matches/{mid}/stats", save_as=f"stats_{mid}", use_cache=True)
        except ApiError as e:
            problems.append((mid, m["date"], f"stats request failed: {e}"))
            continue
        # The stats payload must describe the same fixture with the same home/away orientation.
        s_home, s_away = (stats.get("home_team") or {}).get("id"), (stats.get("away_team") or {}).get("id")
        if (s_home, s_away) != (m["home_team"]["id"], m["away_team"]["id"]):
            problems.append((mid, m["date"], f"stats home/away teams {s_home}/{s_away} do not match fixture"))
            continue
        if m.get("score_home") is None or m.get("score_away") is None:
            problems.append((mid, m["date"], "fixture has no score"))
            continue
        xg, reason = full_match_xg(stats)
        if xg is None:
            problems.append((mid, m["date"], reason))
            continue
        home_xg, away_xg = xg
        opp = m["away_team" if is_home else "home_team"]
        rows.append({
            "match_id": mid,
            "date": m["date"],
            "opponent": opp["name"],
            "venue": "home" if is_home else "away",
            "gf": m["score_home"] if is_home else m["score_away"],
            "ga": m["score_away"] if is_home else m["score_home"],
            "xg": home_xg if is_home else away_xg,
            "xga": away_xg if is_home else home_xg,
            "opponent_id": opp["id"],
        })

    say(f"xG coverage: {len(rows)}/{len(mine)}")
    if problems:
        for mid, date, why in problems:
            say(f"  {date} {mid}: {why}")
        raise ExportError(f"{team.name}: xG coverage {len(rows)}/{len(mine)}; CSV not written")

    venues = {v: sum(r["venue"] == v for r in rows) for v in ("home", "away")}
    gf, ga = sum(r["gf"] for r in rows), sum(r["ga"] for r in rows)
    xg, xga = sum(r["xg"] for r in rows), sum(r["xga"] for r in rows)
    say(f"Venues {venues} | GF {gf} GA {ga} | xG {xg:.2f} xGA {xga:.2f}")

    out = match_csv(comp, team.slug)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    say(f"Wrote {len(rows)} rows to {out}")
    return {"matches": len(rows), "gf": gf, "ga": ga, "xg": round(xg, 2), "xga": round(xga, 2)}


def main():
    args = parse_team_args(__doc__.splitlines()[0])
    try:
        run(args.comp, resolve_team(args.comp, args.team, args.team_id))
    except ExportError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
