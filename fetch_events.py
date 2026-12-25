"""Fetch PitchAPI goal events for one team's matches and verify them against the scoreline.

Match list comes from output/<competition>/<team>_xg.csv (season_xg.py). Responses are cached as
responses/events_<match_id>.json and reused, so fixtures shared between teams are fetched once.

Event convention (checked on Clásico and own-goal fixtures): each goal event's team_id is the team
credited with the goal (own goals included, flagged is_own_goal); score_home/score_away are the
score before that goal.

Verification (per match), strictest first:
  1. goal events per side equal the fixture score, and every event's team is one of the two teams;
  2. each event pairs one-to-one with a goal in output/<competition>/<team>_shots.csv (fetch_shots.py) on
     the same side, half and own-goal flag, with minute + added minute within 1 minute (the two feeds
     round the clock differently by up to a minute). Own-goal events therefore also confirm the
     location-based own-goal detection in fetch_shots.py.
events_status is 'verified' (all pairs exact), 'verified ±1 min' (some pairs one minute apart), or a
reason. Only statuses starting with 'verified' get goal markers in the app.

Run:  .venv\\Scripts\\python.exe fetch_events.py --team barcelona
Output: output/<competition>/<team>_goals.csv (gitignored), one row per goal event, plus one row per
        match with no goals so every match's verification status is recorded.
"""

from __future__ import annotations

import csv
import sys

from club_data import Competition, Team, goals_csv, match_csv, parse_team_args, shots_csv
from explore_pitchapi import ApiError, get
from season_xg import ExportError, resolve_team

TIME_TOL = 1   # minutes

FIELDS = ["match_id", "events_status", "side", "team_id", "period", "minute", "minute_added",
          "player", "is_own_goal", "is_penalty"]


def _key(period, minute, added) -> tuple[int, int]:
    """Sort/compare key: half first, then minute + stoppage (45+3 sorts before 46)."""
    return (0 if period == "FirstHalf" else 1, int(float(minute)) + int(float(added or 0)))


def match_goals_to_shots(goals: list[dict], shot_goals: list[dict]) -> tuple[str | None, int]:
    """Pair goal events with shot-feed goals. Returns (None or failure reason, number of ±1 pairs)."""
    groups = {}
    for kind, items in (("e", goals), ("s", shot_goals)):
        for it in items:
            groups.setdefault((it["side"], it["period"], it["og"]), {"e": [], "s": []})[kind].append(
                _key(it["period"], it["minute"], it["added"])[1])
    off_by_one = 0
    for (side, period, og), g in groups.items():
        e, s = sorted(g["e"]), sorted(g["s"])
        what = f"{side} {'own goals' if og else 'goals'} in {period}"
        if len(e) != len(s):
            return f"{what}: {len(e)} events vs {len(s)} shot-feed goals", off_by_one
        for a, b in zip(e, s):
            if abs(a - b) > TIME_TOL:
                return f"{what}: event at {a}' vs shot at {b}'", off_by_one
            off_by_one += a != b
    return None, off_by_one


def load_shot_goals(comp: Competition, slug: str) -> dict[str, list[dict]] | None:
    path = shots_csv(comp, slug)
    if not path.exists():
        return None
    out: dict[str, list[dict]] = {}
    with path.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["is_goal"].lower() == "true":
                out.setdefault(r["match_id"], []).append(
                    {"side": r["side"], "period": r["period"], "minute": r["minute"],
                     "added": r["minute_added"] or 0, "og": r["own_goal"].lower() == "true"})
    return out


def run(comp: Competition, team: Team) -> dict:
    """Write the team's goals CSV with a per-match verification status; returns counts."""
    src = match_csv(comp, team.slug)
    if not src.exists():
        raise ExportError(f"{src} not found. Run season_xg.py with the same arguments first.")
    with src.open(encoding="utf-8") as f:
        matches = list(csv.DictReader(f))
    shot_goals = load_shot_goals(comp, team.slug)
    if shot_goals is None:
        print(f"  {shots_csv(comp, team.slug).name} not found: timing check skipped, no match will verify. "
              f"Run fetch_shots.py first.")

    rows, status_count = [], {"verified": 0, "mismatch": 0, "unavailable": 0}
    own_goal_events = own_goal_confirmed = 0
    for m in matches:
        mid = m["match_id"]
        try:
            events = get(f"/v1/matches/{mid}/events", save_as=f"events_{mid}", use_cache=True).get("events") or []
        except ApiError as e:
            status_count["unavailable"] += 1
            rows.append({"match_id": mid, "events_status": f"unavailable: {e}"})
            print(f"  {m['date']} {mid}: events unavailable ({e})")
            continue
        goals = [e for e in events if e.get("event_type") == "goal"]
        for_n = sum(e.get("team_id") == team.team_id for e in goals)
        known = all(e.get("team_id") in (team.team_id, m["opponent_id"]) for e in goals)
        side_of = lambda e: "for" if e.get("team_id") == team.team_id else "against"
        n_og = sum(bool(e.get("is_own_goal")) for e in goals)
        own_goal_events += n_og
        if not known:
            status = "mismatch: goal event credited to a team outside the fixture"
        elif (for_n, len(goals) - for_n) != (int(m["gf"]), int(m["ga"])):
            status = f"mismatch: events {for_n}-{len(goals) - for_n} vs score {m['gf']}-{m['ga']}"
        elif shot_goals is None:
            status = "count only: shot data missing, timing not checked"
        else:
            ev = [{"side": side_of(e), "period": e.get("period"), "minute": e.get("minute"),
                   "added": e.get("minute_added") or 0, "og": bool(e.get("is_own_goal"))} for e in goals]
            why, near = match_goals_to_shots(ev, shot_goals.get(mid, []))
            status = f"mismatch: {why}" if why else ("verified ±1 min" if near else "verified")
            if not why:
                own_goal_confirmed += n_og
        ok = status.startswith("verified")
        status_count["verified" if ok else "mismatch"] += 1
        if not ok:
            print(f"  {m['date']} {mid} vs {m['opponent']}: {status}")
        if not goals:
            rows.append({"match_id": mid, "events_status": status})
        for e in goals:
            rows.append({
                "match_id": mid, "events_status": status,
                "side": side_of(e), "team_id": e.get("team_id"),
                "period": e.get("period"), "minute": e.get("minute"), "minute_added": e.get("minute_added") or 0,
                "player": (e.get("player") or {}).get("name"),
                "is_own_goal": bool(e.get("is_own_goal")), "is_penalty": bool(e.get("is_penalty")),
            })

    print(f"{team.slug} {comp.label}: goal events {status_count['verified']}/{len(matches)} matches verified "
          f"({status_count['mismatch']} not verified, {status_count['unavailable']} unavailable); "
          f"own-goal events confirmed by shot-feed own-goal detection: {own_goal_confirmed}/{own_goal_events}")
    out = goals_csv(comp, team.slug)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote {len(rows)} rows to {out}")
    return {"verified": status_count["verified"], "matches": len(matches), "not_verified": status_count["mismatch"],
            "unavailable": status_count["unavailable"], "own_goal_events": own_goal_events,
            "own_goals_confirmed": own_goal_confirmed}


def main():
    args = parse_team_args(__doc__.splitlines()[0])
    try:
        run(args.comp, resolve_team(args.comp, args.team, args.team_id))
    except ExportError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
