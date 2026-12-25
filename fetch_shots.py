"""Fetch PitchAPI shots for one team's audited matches; export a shot CSV and a reconciliation audit.

Match list comes from output/<competition>/<team>_xg.csv (written by season_xg.py). Shot and stats
responses are cached as responses/shots_<match_id>.json / stats_<match_id>.json and reused,
so fixtures shared between teams are fetched once.

Outputs (gitignored):
  output/<competition>/<team>_shots.csv       one row per shot, side = for/against the selected team
  output/<competition>/<team>_shot_audit.csv  per match and side: scoreline vs shot goals, /stats xG vs
                                         summed /shots xG, with both sources' values kept

Coordinate convention (checked on every run, see check_coordinates):
  metres on a 105 x 68 pitch, every shot oriented so the attacking goal is at x = 105,
  goal mouth y = 30.34..37.66, penalty box x >= 88.5 and 13.84 <= y <= 54.16.
Any (match, team, half) group whose shots sit mostly in the x < 52.5 half is mirrored
(x -> 105 - x, y -> 68 - y) so all shots point at the same goal.

Run:  .venv\\Scripts\\python.exe fetch_shots.py --team barcelona
      .venv\\Scripts\\python.exe fetch_shots.py --team real-madrid
"""

from __future__ import annotations

import csv
import sys
from collections import Counter, defaultdict

from club_data import Competition, Team, audit_csv, match_csv, parse_team_args, shots_csv
from explore_pitchapi import ApiError, get
from season_xg import ExportError, resolve_team

PITCH_X, PITCH_Y = 105.0, 68.0
BOX_X, BOX_Y0, BOX_Y1 = 88.5, 13.84, 54.16
GOAL_Y0, GOAL_Y1 = 30.34, 37.66
BOX_TOL = 0.5  # metres of slack when checking is_inside_box against the geometry

# PitchAPI shot situations grouped like the /stats xG breakdown (open play + set play + penalty).
OPEN_PLAY = {"RegularPlay", "FastBreak", "IndividualPlay"}
PENALTY = {"Penalty"}


def num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def check_coordinates(shots: list[dict]) -> list[str]:
    """Return human-readable violations of the assumed convention (oriented coordinates)."""
    issues = []
    box_checked = box_bad = 0
    for s in shots:
        x, y = s["x"], s["y"]
        if x is None or y is None:
            continue
        if not (-2 <= x <= PITCH_X + 2 and -2 <= y <= PITCH_Y + 2):
            issues.append(f"{s['match_id']} {s['shot_id']}: x={x} y={y} outside 105x68")
        if s["is_inside_box"] in (True, False):
            box_checked += 1
            geo_in = x >= BOX_X and BOX_Y0 <= y <= BOX_Y1
            near_edge = (abs(x - BOX_X) <= BOX_TOL or abs(y - BOX_Y0) <= BOX_TOL or abs(y - BOX_Y1) <= BOX_TOL)
            if geo_in != s["is_inside_box"] and not near_edge:
                box_bad += 1
    goals = [s for s in shots if s["is_goal"] and num(s["goal_crossed_y"]) is not None]
    off_mouth = [s for s in goals if not (GOAL_Y0 - 0.3 <= s["goal_crossed_y"] <= GOAL_Y1 + 0.3)]
    print(f"  is_inside_box vs 105x68 box geometry: {box_checked - box_bad}/{box_checked} consistent")
    print(f"  goals crossing inside goal mouth y={GOAL_Y0}..{GOAL_Y1}: {len(goals) - len(off_mouth)}/{len(goals)}")
    if box_bad:
        issues.append(f"{box_bad} shots disagree with box geometry")
    for s in off_mouth:
        issues.append(f"{s['match_id']} {s['shot_id']}: goal crossed at y={s['goal_crossed_y']}")
    return issues


def stats_breakdown(stats: dict, is_home: bool) -> dict:
    """Full-match /stats values for one side: xG total, open play, set play, penalty, total shots."""
    found = {}
    for p in stats.get("periods", []):
        if p.get("period") != "All":
            continue
        for grp in p.get("groups", []):
            for it in grp.get("items", []):
                found.setdefault(it.get("key"), to_float(it.get("home" if is_home else "away")))
    xg, npxg = found.get("expected_goals"), found.get("expected_goals_non_penalty")
    return {
        "xg": xg,
        "open": found.get("expected_goals_open_play"),
        "set": found.get("expected_goals_set_play"),
        "pen": round(xg - npxg, 2) if xg is not None and npxg is not None else None,
        "shots": found.get("total_shots"),
    }


def audit_rows(matches: list[dict], rows: list[dict]) -> list[dict]:
    """Per match and side: scoreline (fixtures) vs shot goals (/shots); /stats xG vs summed /shots xG.

    Classification:
      goals: 'equal' | 'own goal (confirmed)' when shot goals + credited own goals = scoreline | 'unresolved'
      xG:    'equal' | 'within rounding tolerance' (each per-shot value and the total are rounded to 0.01,
             so |diff| <= 0.005 * (shots + 1)) | 'unresolved: <component> ...' naming the /stats component
             (open play, set play, penalty) whose summed shot values differ most
    """
    by_side = defaultdict(list)
    for r in rows:
        by_side[(r["match_id"], r["side"])].append(r)
    out = []
    for m in matches:
        mid, is_home = m["match_id"], m["venue"] == "home"
        stats = get(f"/v1/matches/{mid}/stats", save_as=f"stats_{mid}", use_cache=True)
        for side in ("for", "against"):
            team_home = is_home if side == "for" else not is_home
            st = stats_breakdown(stats, team_home)
            shots = [r for r in by_side[(mid, side)] if not r["own_goal"]]
            own = sum(1 for r in by_side[(mid, side)] if r["own_goal"])
            score = int(m["gf"] if side == "for" else m["ga"])
            shot_goals = sum(1 for r in shots if r["is_goal"])
            goal_status = ("equal" if shot_goals == score and not own
                           else "own goal (confirmed)" if shot_goals + own == score
                           else "unresolved")

            comp = lambda pred: round(sum(r["xg"] or 0 for r in shots if pred(r["situation"])), 2)
            shot_open = comp(lambda s: s in OPEN_PLAY)
            shot_pen = comp(lambda s: s in PENALTY)
            shot_set = comp(lambda s: s not in OPEN_PLAY and s not in PENALTY)
            shot_xg = round(sum(r["xg"] or 0 for r in shots), 2)
            match_xg = float(m["xg"] if side == "for" else m["xga"])
            diff = round(shot_xg - match_xg, 2)
            tol = round(0.005 * (len(shots) + 1), 3)
            if diff == 0:
                xg_status = "equal"
            elif abs(diff) <= tol:
                xg_status = "within rounding tolerance"
            else:
                gaps = {name: round(s_val - (st_val or 0.0), 2) for name, s_val, st_val in
                        (("open play", shot_open, st["open"]), ("set play", shot_set, st["set"]),
                         ("penalty", shot_pen, st["pen"]))}
                name = max(gaps, key=lambda k: abs(gaps[k]))
                count_note = "shot counts equal" if st["shots"] == len(shots) else \
                    f"shot counts differ ({st['shots']:.0f} vs {len(shots)})"
                xg_status = f"unresolved: {name} xG differs by {gaps[name]:+.2f}; {count_note}"
            out.append({
                "match_id": mid, "date": m["date"], "opponent": m["opponent"], "venue": m["venue"], "side": side,
                "scoreline_goals_fixtures": score, "shot_goals_shots": shot_goals, "own_goals_credited": own,
                "goal_status": goal_status,
                "match_xg_stats": match_xg, "shot_xg_shots": shot_xg, "xg_diff_shots_minus_stats": diff,
                "rounding_tolerance": tol, "shots_stats": st["shots"], "shots_shots": len(shots),
                "open_xg_stats": st["open"], "open_xg_shots": shot_open,
                "set_xg_stats": st["set"], "set_xg_shots": shot_set,
                "pen_xg_stats": st["pen"], "pen_xg_shots": shot_pen,
                "xg_status": xg_status,
            })
    return out


def run(comp: Competition, team: Team) -> dict:
    """Write the team's shot CSV and audit CSV. Raises ExportError when shot coverage is incomplete;
    returns a summary with coordinate issues and unresolved goal gaps (files are still written)."""
    src = match_csv(comp, team.slug)
    if not src.exists():
        raise ExportError(f"{src} not found. Run season_xg.py with the same arguments first.")
    with src.open(encoding="utf-8") as f:
        matches = list(csv.DictReader(f))
    print(f"{team.slug} ({team.team_id}) {comp.label}: {len(matches)} matches in {src.name}")

    rows, failures = [], []
    for m in matches:
        mid = m["match_id"]
        try:
            d = get(f"/v1/matches/{mid}/shots", save_as=f"shots_{mid}", use_cache=True)
        except ApiError as e:
            failures.append((mid, str(e)))
            continue
        for p in d.get("periods", []):
            for s in p.get("shots", []):
                shooter = s.get("team_id")
                rows.append({
                    "match_id": mid, "date": m["date"], "opponent": m["opponent"], "venue": m["venue"],
                    "side": "for" if shooter == team.team_id else "against", "team_id": shooter,
                    "shot_id": s.get("id"), "period": p.get("period"),
                    "minute": num(s.get("minute")), "minute_added": num(s.get("minute_added")),
                    "x": num(s.get("x")), "y": num(s.get("y")),
                    "xg": num(s.get("expected_goals")), "xgot": num(s.get("expected_goals_on_target")),
                    "outcome": s.get("event_type"), "is_goal": s.get("event_type") == "Goal",
                    "situation": s.get("situation"), "shot_type": s.get("shot_type"),
                    "is_inside_box": s.get("is_inside_box"),
                    # PitchAPI also flags blocked shots as on target; the standard definition doesn't.
                    "is_on_target": bool(s.get("is_on_target")) and not s.get("is_blocked"),
                    "player": (s.get("player") or {}).get("name"),
                    "goal_crossed_y": num(s.get("goal_crossed_y")),
                    "_raw_keys": set(s),
                })
    print(f"Shot responses: {len(matches) - len(failures)}/{len(matches)}  shots: {len(rows)}")
    for mid, err in failures:
        print(f"  FAILED {mid}: {err}")
    if failures:
        raise ExportError(f"{team.name}: shot coverage {len(matches) - len(failures)}/{len(matches)}; CSV not written")

    unknown_teams = {(r["match_id"], r["team_id"]) for r in rows if r["side"] == "against"} - \
        {(m["match_id"], m["opponent_id"]) for m in matches}
    if unknown_teams:
        raise ExportError(f"Shots by teams outside the fixture: {sorted(unknown_teams)[:5]}")

    # Own goals: PitchAPI lists them as a "Goal" by the conceding team's player, located in that team's
    # own half (x < 52.5) with xG exactly 0. Credit them to the other side and mirror them into that
    # side's attacking frame. Checked against /events own-goal flags (player + minute) on LaLiga 2024/25
    # and 2025/26 and the Premier League 2025/26: 89/89 own goals found. The is_inside_box flag is not
    # required (2 own goals are recorded outside the box), and xG == 0 keeps real goals scored from the
    # shooter's own half (e.g. xG 0.01) out.
    own_goals = [r for r in rows if r["is_goal"] and r["x"] is not None and r["x"] < PITCH_X / 2
                 and r["xg"] == 0]
    for r in own_goals:
        r["side"] = "against" if r["side"] == "for" else "for"
        r["outcome"] = "OwnGoal"
        r["x"], r["y"] = PITCH_X - r["x"], PITCH_Y - r["y"]
    for r in rows:
        r["own_goal"] = r in own_goals
    print(f"\nOwn goals detected: {len(own_goals)}")
    for r in own_goals:
        print(f"  {r['date']} {r['match_id']} vs {r['opponent']} {r['minute']}' {r['player']} -> credited '{r['side']}'")

    # Orientation: mirror any (match, team, half) group attacking the x < 52.5 end.
    groups = defaultdict(list)
    for r in rows:
        if r["x"] is not None and not r["own_goal"]:
            groups[(r["match_id"], r["team_id"], r["period"])].append(r)
    mirrored = 0
    for g in groups.values():
        xs = sorted(r["x"] for r in g)
        if xs[len(xs) // 2] < PITCH_X / 2:
            mirrored += 1
            for r in g:
                r["x"] = PITCH_X - r["x"]
                r["y"] = PITCH_Y - r["y"] if r["y"] is not None else None
    print(f"\nCoordinates  ({len(groups)} match/team/half groups, {mirrored} mirrored)")
    issues = check_coordinates(rows)
    own_half = sum(1 for r in rows if r["x"] is not None and r["x"] < PITCH_X / 2)
    print(f"  shots from own half after orientation: {own_half}")
    for i in issues[:10]:
        print(f"  ISSUE {i}")

    print("\nMissing vs zero (missing = key absent or null)")
    for field, raw in (("x", "x"), ("y", "y"), ("xg", "expected_goals")):
        absent = sum(1 for r in rows if raw not in r["_raw_keys"])
        null_or_bad = sum(1 for r in rows if raw in r["_raw_keys"] and r[field] is None)
        zero = sum(1 for r in rows if r[field] == 0)
        print(f"  {field:3s} absent {absent}  null/non-numeric {null_or_bad}  zero {zero}  of {len(rows)}")
    print(f"  outcomes: {dict(Counter(r['outcome'] for r in rows))}")

    audit = audit_rows(matches, rows)
    print("\nAudit: scoreline (fixtures) vs shot goals (/shots); match xG (/stats) vs summed shot xG (/shots)")
    for side in ("for", "against"):
        a = [r for r in audit if r["side"] == side]
        print(f"  {side:7s} goals: scoreline {sum(r['scoreline_goals_fixtures'] for r in a)}, "
              f"shot goals {sum(r['shot_goals_shots'] for r in a)}, own goals credited {sum(r['own_goals_credited'] for r in a)} | "
              f"xG: stats {sum(r['match_xg_stats'] for r in a):.2f}, shots {sum(r['shot_xg_shots'] for r in a):.2f}, "
              f"diff {sum(r['xg_diff_shots_minus_stats'] for r in a):+.2f}")
        print(f"          goal status {dict(Counter(r['goal_status'] for r in a))}")
        print(f"          xG status {dict(Counter(r['xg_status'].split(':')[0] for r in a))}")
    for r in audit:
        if r["goal_status"] != "equal" or r["xg_status"].startswith("unresolved"):
            print(f"  {r['date']} {r['match_id']} vs {r['opponent']} ({r['venue']}) {r['side']}: "
                  f"goals {r['scoreline_goals_fixtures']}/{r['shot_goals_shots']}+{r['own_goals_credited']}og "
                  f"[{r['goal_status']}]; xG {r['match_xg_stats']:.2f}/{r['shot_xg_shots']:.2f} [{r['xg_status']}]")

    fields = [k for k in rows[0] if not k.startswith("_")]
    out = shots_csv(comp, team.slug)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    with audit_csv(comp, team.slug).open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(audit[0]))
        w.writeheader()
        w.writerows(audit)
    print(f"\nWrote {len(rows)} shots to {out}")
    print(f"Wrote {len(audit)} audit rows to {audit_csv(comp, team.slug)}")
    return {"shots": len(rows), "own_goals": len(own_goals), "coordinate_issues": issues,
            "unresolved_goal_sides": sum(r["goal_status"] == "unresolved" for r in audit),
            "unresolved_xg_sides": sum(r["xg_status"].startswith("unresolved") for r in audit),
            "missing_xy": sum(1 for r in rows if r["x"] is None or r["y"] is None),
            "missing_xg": sum(1 for r in rows if r["xg"] is None)}


def main():
    args = parse_team_args(__doc__.splitlines()[0])
    try:
        summary = run(args.comp, resolve_team(args.comp, args.team, args.team_id))
    except ExportError as e:
        sys.exit(str(e))
    if summary["coordinate_issues"] or summary["unresolved_goal_sides"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
