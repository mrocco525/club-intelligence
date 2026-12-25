"""Explore what PitchAPI returns for one completed Barcelona La Liga season.

Reads PITCH_API_KEY from the environment or the user .Renviron and sends it only to
https://api.pitchapi.dev in the X-API-KEY header. The key is never printed or
written to disk. Raw JSON responses are saved under responses/ (gitignored).

Run:  .venv\\Scripts\\python.exe explore_pitchapi.py
"""

from __future__ import annotations

import csv
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date
from pathlib import Path

BASE_URL = "https://api.pitchapi.dev"
PREFERRED_SEASON = "2025/2026"
TEAM_QUERY = "barcelona"
RESPONSES_DIR = Path(__file__).parent / "responses"


KEY_NAMES = ("PITCH_API_KEY", "PITCHAPI_API_KEY")   # the second is the old name, kept as a fallback


def user_renviron_files() -> list[Path]:
    """Where R looks for the user .Renviron. On Windows R's home is the Documents folder unless HOME
    or R_USER is set, so check those and the plain user folder."""
    folders = [os.environ.get("R_USER"), os.environ.get("HOME"), Path.home() / "Documents",
               Path(os.environ["OneDrive"]) / "Documents" if os.environ.get("OneDrive") else None, Path.home()]
    files = [os.environ.get("R_ENVIRON_USER")] + [Path(f) / ".Renviron" for f in folders if f]
    return [Path(f) for f in files if f and Path(f).is_file()]


def get_api_key() -> str | None:
    """PITCH_API_KEY, else the old PITCHAPI_API_KEY. For each name the process environment wins over
    the .Renviron file. Only these two names are read from the file."""
    from_file: dict[str, str] = {}
    for path in user_renviron_files():
        for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            name, sep, value = line.strip().partition("=")
            if sep and name.strip() in KEY_NAMES:
                from_file.setdefault(name.strip(), value.strip().strip("\"'"))
    for name in KEY_NAMES:
        key = os.environ.get(name) or from_file.get(name)
        if key:
            return key
    return None


# ---------- daily call counter ----------
# The API quota belongs to the key, so this project's R and Python code and the soccer-match-model project
# all count calls in one file (columns date, calls; local date) and stop at the same daily total.

_SHARED_RAW = Path(__file__).parent.parent / "soccer-match-model" / "data" / "raw"
CALL_COUNTER = (_SHARED_RAW if _SHARED_RAW.is_dir() else Path(__file__).parent / "data" / "raw") / "_api_calls.csv"
DAILY_CALL_CAP = 12000


class CallLimitReached(Exception):
    """No more calls today. Not an ApiError, so a loop that skips failed matches still stops."""


def read_call_log() -> dict[str, int]:
    if not CALL_COUNTER.exists():
        return {}
    with CALL_COUNTER.open(encoding="utf-8", newline="") as f:
        return {r["date"]: int(float(r["calls"])) for r in csv.DictReader(f)}


def calls_today() -> int:
    return read_call_log().get(date.today().isoformat(), 0)


def count_call():
    """Count one request before it is sent. Written to a side file first, so a crash can't lose the log."""
    log, today = read_call_log(), date.today().isoformat()
    if log.get(today, 0) >= DAILY_CALL_CAP:
        raise CallLimitReached(f"Daily cap of {DAILY_CALL_CAP:,} calls reached. Run the same command tomorrow to resume.")
    log[today] = log.get(today, 0) + 1
    CALL_COUNTER.parent.mkdir(parents=True, exist_ok=True)
    part = CALL_COUNTER.with_suffix(".part")
    part.write_text('"date","calls"\n' + "".join(f'"{d}",{n}\n' for d, n in log.items()), encoding="utf-8", newline="\n")
    part.replace(CALL_COUNTER)


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"HTTP {status} {code}: {message}")
        self.status, self.code = status, code


def get(path: str, params: dict | None = None, save_as: str | None = None,
        use_cache: bool = False) -> dict:
    """GET a /v1 path on the fixed PitchAPI host and return the `data` payload.

    With use_cache=True and save_as set, a previously saved responses/<save_as>.json
    is returned instead of calling the API.
    """
    cached = RESPONSES_DIR / f"{save_as}.json" if save_as else None
    if use_cache and cached and cached.exists():
        return json.loads(cached.read_text(encoding="utf-8"))["data"]
    key = get_api_key()
    if not key:
        sys.exit("PITCH_API_KEY is not set in the environment or the user .Renviron.")
    url = BASE_URL + path + ("?" + urllib.parse.urlencode(params) if params else "")
    # The URL is always built from BASE_URL, so the key only ever goes to that host.
    # Cloudflare in front of the API rejects urllib's default "Python-urllib/x.y"
    # User-Agent with 403 / error 1010, so send an explicit one.
    req = urllib.request.Request(url, headers={"X-API-KEY": key, "Accept": "application/json",
                                               "User-Agent": "club-intelligence/0.1"})
    attempts = 6   # rate limits and transient 5xx: back off and retry before giving up on this request
    for attempt in range(attempts):
        count_call()   # retries count towards the quota too
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < attempts - 1:
                try:
                    retry_after = int(e.headers.get("Retry-After") or 0)
                except ValueError:
                    retry_after = 0
                if e.code == 429 and retry_after > 120:   # a long wait means the daily quota is gone
                    raise CallLimitReached("PitchAPI says the daily quota is used up.") from None
                wait = max(retry_after, 2 ** (attempt + 1))
                print(f"  HTTP {e.code} on {path}, retry {attempt + 1}/{attempts - 1} in {wait}s")
                time.sleep(wait)
                continue
            try:
                err = json.loads(e.read().decode("utf-8")).get("error", {})
            except Exception:
                err = {}
            raise ApiError(e.code, err.get("code", "?"), err.get("message", e.reason)) from None
    if save_as:
        RESPONSES_DIR.mkdir(exist_ok=True)
        (RESPONSES_DIR / f"{save_as}.json").write_text(json.dumps(body, indent=2), encoding="utf-8")
    return body["data"]


# ---------- field inspection helpers ----------

def walk(obj, prefix=""):
    """Yield (path, value) for every leaf; list items collapse to [] in the path."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk(v, f"{prefix}.{k}" if prefix else k)
    elif isinstance(obj, list):
        if not obj:
            yield prefix + "[]", obj
        for item in obj:
            yield from walk(item, prefix + "[]")
    else:
        yield prefix, obj


def null_and_zero_report(obj) -> tuple[Counter, Counter, Counter]:
    nulls, zeros, empties = Counter(), Counter(), Counter()
    for path, v in walk(obj):
        if v is None:
            nulls[path] += 1
        elif isinstance(v, list) and not v:
            empties[path] += 1
        elif isinstance(v, (int, float)) and not isinstance(v, bool) and v == 0:
            zeros[path] += 1
    return nulls, zeros, empties


def print_counter(label: str, c: Counter, limit: int = 25):
    if not c:
        print(f"    {label}: none")
        return
    print(f"    {label} ({len(c)} paths):")
    for path, n in sorted(c.items())[:limit]:
        print(f"      {path}  x{n}")
    if len(c) > limit:
        print(f"      ... {len(c) - limit} more")


def fmt(v):
    return "MISSING" if v is _MISSING else ("null" if v is None else v)


_MISSING = object()


# ---------- steps ----------

def find_la_liga(leagues: list[dict]) -> dict:
    def is_top_flight(lg):
        name = lg.get("name", "").lower()
        words = name.replace("-", " ").split()
        if any(w in name for w in ("segunda", "hypermotion", "women", "femenin")) or "f" in words or "2" in words:
            return False
        return "laliga" in name.replace(" ", "") or "primera" in name
    spanish = [lg for lg in leagues if lg.get("country_code") == "ESP"]
    candidates = [lg for lg in spanish if is_top_flight(lg)] or [
        lg for lg in leagues if "liga" in lg.get("name", "").lower()
    ]
    print(f"  Spanish leagues listed: {[lg['name'] for lg in spanish]}")
    if not candidates:
        sys.exit("Could not find La Liga in /v1/leagues.")
    if len(candidates) > 1:
        print(f"  Multiple candidates, using the first: {[c['name'] for c in candidates]}")
    return candidates[0]


def pick_samples(matches: list[dict], team_id: str) -> list[dict]:
    """Early, middle, late in the season, guaranteeing at least one home and one away."""
    ms = sorted(matches, key=lambda m: m.get("time_utc") or m["date"])
    idx = [0, len(ms) // 2, len(ms) - 1]
    picks = [ms[i] for i in idx]
    sides = {("home" if m["home_team"]["id"] == team_id else "away") for m in picks}
    for need in ("home", "away"):
        if need not in sides:
            # swap the middle pick for the nearest match on the missing side
            mid = idx[1]
            for off in range(1, len(ms)):
                for j in (mid - off, mid + off):
                    if 0 <= j < len(ms) and j not in idx:
                        is_home = ms[j]["home_team"]["id"] == team_id
                        if (need == "home") == is_home:
                            picks[1] = ms[j]
                            break
                else:
                    continue
                break
            sides.add(need)
    return picks


def inspect_detail(mid: str):
    d = get(f"/v1/matches/{mid}", save_as=f"match_{mid}")
    expected = ["league", "home_team", "away_team", "date", "time_utc", "status", "score_home",
                "score_away", "round_name", "has_playoff", "referee", "stadium"]
    print(f"  [detail] keys: {sorted(d.keys())}")
    missing = [k for k in expected if k not in d]
    print(f"    documented keys missing: {missing or 'none'}")
    print(f"    round={fmt(d.get('round_name', _MISSING))}  referee={fmt(d.get('referee', _MISSING))}  "
          f"stadium={fmt(d.get('stadium', _MISSING))}")
    print(f"    contains xG: {'yes' if any('expected' in p or 'xg' in p.lower() for p, _ in walk(d)) else 'no'}")
    nulls, zeros, empties = null_and_zero_report(d)
    print_counter("null values", nulls)
    print_counter("zero values", zeros)
    return d


def inspect_shots(mid: str, home_id: str, away_id: str):
    try:
        d = get(f"/v1/matches/{mid}/shots", save_as=f"shots_{mid}")
    except ApiError as e:
        print(f"  [shots] unavailable: {e}")
        return None
    shots = [s | {"_period": p.get("period")} for p in d.get("periods", []) for s in p.get("shots", [])]
    print(f"  [shots] periods: {[p.get('period') for p in d.get('periods', [])]}  total shots: {len(shots)}")
    if shots:
        print(f"    shot keys seen: {sorted(set().union(*(s.keys() for s in shots)) - {'_period'})}")

    xg = {home_id: 0.0, away_id: 0.0}
    count = Counter()
    fields = ["x", "y", "expected_goals", "expected_goals_on_target", "goal_crossed_y",
              "goal_crossed_z", "minute", "player", "keeper"]
    missing, nulls, zeros = Counter(), Counter(), Counter()
    for s in shots:
        count[s.get("team_id")] += 1
        if isinstance(s.get("expected_goals"), (int, float)):
            xg[s.get("team_id")] = xg.get(s.get("team_id"), 0.0) + s["expected_goals"]
        for f in fields:
            if f not in s:
                missing[f] += 1
            elif s[f] is None:
                nulls[f] += 1
            elif isinstance(s[f], (int, float)) and not isinstance(s[f], bool) and s[f] == 0:
                zeros[f] += 1
    other_teams = set(count) - {home_id, away_id}
    print(f"    shots home/away: {count[home_id]}/{count[away_id]}"
          + (f"  (unexpected team_ids: {other_teams})" if other_teams else ""))
    print(f"    xG from shots home/away: {xg[home_id]:.2f}/{xg[away_id]:.2f}  "
          f"-> xG for both teams: {'yes' if count[home_id] and count[away_id] else 'only one side has shots'}")
    with_xy = sum(1 for s in shots if isinstance(s.get("x"), (int, float)) and isinstance(s.get("y"), (int, float)))
    print(f"    shots with numeric x,y coordinates: {with_xy}/{len(shots)}")
    print(f"    events: {dict(Counter(s.get('event_type') for s in shots))}")
    print(f"    situations: {dict(Counter(s.get('situation') for s in shots))}")
    print("    per-field  missing | null | zero  (of %d shots)" % len(shots))
    for f in fields:
        print(f"      {f:26s} {missing[f]:4d} | {nulls[f]:4d} | {zeros[f]:4d}")
    return {"home_xg": xg[home_id], "away_xg": xg[away_id], "shots": len(shots), "with_xy": with_xy}


def inspect_advanced(mid: str):
    try:
        d = get(f"/v1/matches/{mid}/advanced", save_as=f"advanced_{mid}")
    except ApiError as e:
        print(f"  [advanced] unavailable: {e}")
        return None
    teams = d.get("teams", [])
    print(f"  [advanced] team objects: {len(teams)}  "
          f"({', '.join(t.get('team', {}).get('name', '?') for t in teams)})")
    if teams:
        print(f"    sections: {sorted(k for k in teams[0] if k != 'team')}")
    xg_paths = sorted({p for p, _ in walk(d) if "xg" in p.lower() or "expected" in p.lower()})
    print(f"    xG-like fields: {xg_paths or 'none'}  (team xG total is not documented here; xag = expected assisted goals)")
    for t in teams:
        name = t.get("team", {}).get("name", "?")
        g = lambda *ks: _dig(t, ks)
        print(f"    {name}: possession={fmt(g('territory', 'possession_pct'))} field_tilt={fmt(g('territory', 'field_tilt'))} "
              f"ppda={fmt(g('defending', 'ppda'))} xag={fmt(g('creation', 'xag'))} "
              f"xt={fmt(g('possession_value', 'xt_total'))} passes={fmt(g('passing', 'passes'))}")
    nulls, zeros, empties = null_and_zero_report(d)
    print_counter("null values", nulls)
    print_counter("zero values", zeros)
    print_counter("empty lists", empties)
    return d


def inspect_stats_xg(mid: str):
    """Extra: the docs say team xG totals live in /stats ("Expected goals")."""
    try:
        d = get(f"/v1/matches/{mid}/stats", save_as=f"stats_{mid}")
    except ApiError as e:
        print(f"  [stats] unavailable: {e}")
        return None
    hits = []
    for p in d.get("periods", []):
        for grp in p.get("groups", []):
            for it in grp.get("items", []):
                label = f"{it.get('title', '')} {it.get('key', '')}".lower()
                if "expected" in label or "xg" in label:
                    hits.append((p.get("period"), it.get("title"), it.get("key"),
                                 fmt(it.get("home", _MISSING)), fmt(it.get("away", _MISSING))))
    print(f"  [stats] periods: {[p.get('period') for p in d.get('periods', [])]}")
    if not hits:
        print("    no expected-goals items found")
    for h in hits:
        print(f"    {h[0]:10s} {h[1]} ({h[2]}): home={h[3]!r} away={h[4]!r}")
    return hits


def _dig(obj, keys):
    for k in keys:
        if not isinstance(obj, dict) or k not in obj:
            return _MISSING
        obj = obj[k]
    return obj


def main():
    print("1. Leagues")
    leagues = get("/v1/leagues", save_as="leagues")["leagues"]
    print(f"  {len(leagues)} leagues listed")
    liga = find_la_liga(leagues)
    seasons = liga.get("seasons", [])
    print(f"  La Liga: {liga['name']} ({liga['id']}), seasons: {seasons}")
    season = PREFERRED_SEASON if PREFERRED_SEASON in seasons else (seasons[1] if len(seasons) > 1 else seasons[0])
    if season != PREFERRED_SEASON:
        print(f"  {PREFERRED_SEASON} not listed; falling back to {season}")
    print(f"  Using season {season}")

    print("\n2. Season matches")
    data = get(f"/v1/leagues/{liga['id']}/matches", {"season": season, "status": "all"},
               save_as=f"league_matches_{liga['id']}_{season.replace('/', '-')}", use_cache=True)
    matches = data["matches"]
    print(f"  {len(matches)} matches returned, statuses: {dict(Counter(m.get('status') for m in matches))}")
    teams = {}
    for m in matches:
        for side in ("home_team", "away_team"):
            teams[m[side]["id"]] = m[side]["name"]
    print(f"  {len(teams)} teams")
    barca = [(tid, n) for tid, n in teams.items() if TEAM_QUERY in n.lower()]
    if len(barca) != 1:
        sys.exit(f"Expected one team matching '{TEAM_QUERY}', found {barca}")
    team_id, team_name = barca[0]
    print(f"  Team: {team_name}  id={team_id}")

    mine = [m for m in matches if team_id in (m["home_team"]["id"], m["away_team"]["id"])]
    finished = [m for m in mine if m.get("status") == "finished"]
    home = [m for m in finished if m["home_team"]["id"] == team_id]
    away = [m for m in finished if m["away_team"]["id"] == team_id]
    null_scores = [m["id"] for m in finished if m.get("score_home") is None or m.get("score_away") is None]
    gf = sum(m["score_home"] or 0 for m in home) + sum(m["score_away"] or 0 for m in away)
    ga = sum(m["score_away"] or 0 for m in home) + sum(m["score_home"] or 0 for m in away)
    w = sum(1 for m in home if (m["score_home"] or 0) > (m["score_away"] or 0)) + \
        sum(1 for m in away if (m["score_away"] or 0) > (m["score_home"] or 0))
    dr = sum(1 for m in finished if m["score_home"] == m["score_away"])
    print(f"  {team_name} matches in response: {len(mine)}, finished: {len(finished)} "
          f"(home {len(home)}, away {len(away)})")
    print(f"  Goals for {gf}, against {ga}  |  W{w} D{dr} L{len(finished) - w - dr}  |  points {3 * w + dr}")
    print(f"  Finished matches with null score: {null_scores or 'none'}")

    print("\n3. Sample matches")
    samples = pick_samples(finished, team_id)
    results = []
    for m in samples:
        side = "home" if m["home_team"]["id"] == team_id else "away"
        print(f"\n--- {m['date']}  {m['home_team']['name']} {m['score_home']}-{m['score_away']} "
              f"{m['away_team']['name']}  ({side}, {m['id']})")
        inspect_detail(m["id"])
        shots = inspect_shots(m["id"], m["home_team"]["id"], m["away_team"]["id"])
        adv = inspect_advanced(m["id"])
        stats = inspect_stats_xg(m["id"])
        results.append((m, side, shots, adv, stats))

    print("\nSummary of samples")
    print(f"  {'match':45s} {'side':5s} {'shots(xy)':10s} {'shot xG H-A':12s} {'advanced':9s} stats xG")
    for m, side, shots, adv, stats in results:
        label = f"{m['date']} {m['home_team']['name']} v {m['away_team']['name']}"[:45]
        sh = f"{shots['shots']}({shots['with_xy']})" if shots else "n/a"
        xg = f"{shots['home_xg']:.2f}-{shots['away_xg']:.2f}" if shots else "n/a"
        st = next((f"{h[3]}-{h[4]}" for h in (stats or []) if h[0] == "All"), "none") if stats is not None else "n/a"
        print(f"  {label:45s} {side:5s} {sh:10s} {xg:12s} {'yes' if adv else 'no':9s} {st}")
    print(f"\nRaw responses saved to {RESPONSES_DIR}")


if __name__ == "__main__":
    try:
        main()
    except ApiError as e:
        sys.exit(f"API error: {e}")
    except urllib.error.URLError as e:
        sys.exit(f"Network error: {e.reason}")
