"""Warm the responses/ cache for whole competitions: /stats, /shots and /events for every finished match.

Only uncached responses are requested (explore_pitchapi.get with use_cache=True), so reruns are cheap
and resume where an interrupted run stopped. Exporters then run entirely from the cache.

Shots that soccer-match-model has already downloaded are copied from its cache instead of requested again.
Every request counts towards the shared daily cap (explore_pitchapi.DAILY_CALL_CAP).

Run:  .venv\\Scripts\\python.exe prefetch.py --dry-run            # count the calls needed, make none
      .venv\\Scripts\\python.exe prefetch.py                      # every registered competition
      .venv\\Scripts\\python.exe prefetch.py --competition ligue-1-2025-26
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

from club_data import COMPETITIONS, Competition
from explore_pitchapi import DAILY_CALL_CAP, RESPONSES_DIR, ApiError, CallLimitReached, calls_today, get
from season_xg import load_fixtures

ENDPOINTS = ("stats", "shots", "events")
SHARED_RAW = Path(__file__).parent.parent / "soccer-match-model" / "data" / "raw"


def shared_shots(comp: Competition, match: dict) -> Path | None:
    """soccer-match-model's cached /shots response for a match, if it is there and for the right two teams."""
    path = SHARED_RAW / comp.name.lower().replace(" ", "_") / "shots" / f"{match['id']}.json"
    # Windows ignores case in file names but match IDs don't, so compare the real name on disk.
    if not path.is_file() or path.resolve().name != path.name:
        return None
    periods = json.loads(path.read_text(encoding="utf-8")).get("data", {}).get("periods", [])
    shooters = {s.get("team_id") for p in periods for s in p.get("shots", [])}
    return path if shooters and shooters <= {match["home_team"]["id"], match["away_team"]["id"]} else None


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--competition", choices=sorted(COMPETITIONS), action="append",
                   help="competition key; repeatable (default: all)")
    p.add_argument("--dry-run", action="store_true", help="count the calls needed without making any")
    args = p.parse_args()
    print(f"Calls used today: {calls_today():,} of {DAILY_CALL_CAP:,}")
    for key in args.competition or list(COMPETITIONS):
        c = COMPETITIONS[key]
        finished = [m for m in load_fixtures(c.league_id, c.season) if m.get("status") == "finished"]
        missing = [(ep, m) for m in finished for ep in ENDPOINTS
                   if not (RESPONSES_DIR / f"{ep}_{m['id']}.json").exists()]
        copies = {m["id"]: src for ep, m in missing if ep == "shots" and (src := shared_shots(c, m))}
        todo = [(ep, m["id"]) for ep, m in missing if not (ep == "shots" and m["id"] in copies)]
        print(f"{c.label}: {len(finished)} finished matches, {len(copies)} shot files to copy, "
              f"{len(todo)} calls needed", flush=True)
        if args.dry_run:
            continue
        for mid, src in copies.items():
            shutil.copyfile(src, RESPONSES_DIR / f"shots_{mid}.json")
        failed, t0 = [], time.time()
        for i, (ep, mid) in enumerate(todo, 1):
            try:
                get(f"/v1/matches/{mid}/{ep}", save_as=f"{ep}_{mid}", use_cache=True)
            except ApiError as e:
                failed.append((ep, mid, str(e)))
            if i % 200 == 0:
                print(f"  {i}/{len(todo)} ({time.time() - t0:.0f}s)", flush=True)
        print(f"  done: {len(todo) - len(failed)}/{len(todo)} fetched, {len(failed)} failed", flush=True)
        for ep, mid, err in failed[:10]:
            print(f"    {ep} {mid}: {err}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except CallLimitReached as e:
        sys.exit(str(e))
