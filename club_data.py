"""Competition and team registry, CLI parsing and local data paths for the exporters and the app.

Layout: output/<competition>/league_team_xg.csv (all teams) and output/<competition>/<team>_xg.csv,
_shots.csv, _shot_audit.csv, _goals.csv per team.

No network access here; explore_pitchapi.get() is the only API client.
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).parent
OUTPUT_DIR = ROOT / "output"

LALIGA_ID = "l_0ErfuF"


@dataclass(frozen=True)
class Competition:
    key: str          # output folder and CLI name, e.g. "laliga-2025-26"
    name: str         # league name for display
    league_id: str    # PitchAPI league ID
    season: str       # PitchAPI season string, e.g. "2025/2026"

    @property
    def label(self) -> str:
        return f"{self.name} {season_label(self.season)}"


def _comp(name: str, league_id: str, season: str) -> Competition:
    return Competition(f"{slugify(name)}-{season_slug(season)}", name, league_id, season)


def season_slug(season: str) -> str:
    """'2025/2026' -> '2025-26'."""
    a, b = season.split("/")
    return f"{a}-{b[-2:]}"


def season_label(season: str) -> str:
    """'2025/2026' -> '2025/26'."""
    a, b = season.split("/")
    return f"{a}/{b[-2:]}"


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


# Top five European leagues 2025/26 and LaLiga 2024/25. First is the default.
COMPETITIONS = {c.key: c for c in (
    _comp("LaLiga", LALIGA_ID, "2025/2026"),
    _comp("Premier League", "l_4WFCIZ", "2025/2026"),
    _comp("Serie A", "l_0ALvwF", "2025/2026"),
    _comp("Bundesliga", "l_1Isor4", "2025/2026"),
    _comp("Ligue 1", "l_3FJFUl", "2025/2026"),
    _comp("LaLiga", LALIGA_ID, "2024/2025"),
)}
DEFAULT_COMPETITION = "laliga-2025-26"


@dataclass(frozen=True)
class Team:
    team_id: str
    name: str        # name as PitchAPI lists it
    slug: str        # file prefix, unique within a competition
    short: str       # display name


DISPLAY_NAMES = {"t_32jSEF": "Barça"}   # optional display overrides by team ID
BARCELONA_ID, REAL_MADRID_ID = "t_32jSEF", "t_4NZcri"
# App defaults per competition: selected club, and the Club Comparison pair. Elsewhere: the league leader
# and the top two by points.
DEFAULT_TEAM_BY_COMPETITION = {"laliga-2025-26": BARCELONA_ID, "laliga-2024-25": BARCELONA_ID}
DEFAULT_PAIR_BY_COMPETITION = {"laliga-2025-26": (BARCELONA_ID, REAL_MADRID_ID),
                               "laliga-2024-25": (BARCELONA_ID, REAL_MADRID_ID)}


def make_teams(id_names: list[tuple[str, str]]) -> dict[str, Team]:
    """Teams keyed by ID with slugs unique within the list (a clash gets the team ID appended)."""
    base = {tid: slugify(name) for tid, name in id_names}
    counts: dict[str, int] = {}
    for sl in base.values():
        counts[sl] = counts.get(sl, 0) + 1
    return {tid: Team(tid, name, base[tid] if counts[base[tid]] == 1 else f"{base[tid]}-{tid.lower()}",
                      DISPLAY_NAMES.get(tid, name))
            for tid, name in sorted(id_names, key=lambda x: x[1])}


def teams_from_fixtures(fixtures: list[dict]) -> dict[str, Team]:
    seen = {}
    for m in fixtures:
        for side in ("home_team", "away_team"):
            seen[m[side]["id"]] = m[side]["name"]
    return make_teams(list(seen.items()))


# ---------- local paths (gitignored output/) ----------

def comp_dir(comp: Competition) -> Path:
    return OUTPUT_DIR / comp.key


def match_csv(comp: Competition, slug: str) -> Path:
    return comp_dir(comp) / f"{slug}_xg.csv"


def shots_csv(comp: Competition, slug: str) -> Path:
    return comp_dir(comp) / f"{slug}_shots.csv"


def audit_csv(comp: Competition, slug: str) -> Path:
    return comp_dir(comp) / f"{slug}_shot_audit.csv"


def goals_csv(comp: Competition, slug: str) -> Path:
    return comp_dir(comp) / f"{slug}_goals.csv"


def league_csv(comp: Competition) -> Path:
    """Every team's season totals (league_xg.py): the team list and the league benchmark."""
    return comp_dir(comp) / "league_team_xg.csv"


def fixtures_cache_name(league_id: str, season: str) -> str:
    """Cache key under responses/ for /v1/leagues/{league_id}/matches."""
    return f"league_matches_{league_id}_{season.replace('/', '-')}"


# ---------- generation commands shown by the app ----------

PY = r".venv\Scripts\python.exe"


def export_command(comp: Competition) -> str:
    """One command that (re)builds every file for a competition; cached responses are reused."""
    return f"{PY} export_competition.py --competition {comp.key}"


def league_generation_command(comp: Competition) -> str:
    return f"{PY} league_xg.py --competition {comp.key}"


def generation_commands(comp: Competition, slug: str) -> list[str]:
    arg = f"--competition {comp.key} --team {slug}"
    return [f"{PY} season_xg.py {arg}", f"{PY} fetch_shots.py {arg}", f"{PY} fetch_events.py {arg}"]


# ---------- CLI ----------

def add_competition_arg(p: argparse.ArgumentParser):
    p.add_argument("--competition", choices=list(COMPETITIONS), default=DEFAULT_COMPETITION,
                   help=f"default {DEFAULT_COMPETITION}")


def parse_team_args(description: str) -> argparse.Namespace:
    """--competition KEY plus --team <slug> or --team-id <id>. The team is resolved against the
    competition's fixtures by the exporter (season_xg.resolve_team)."""
    p = argparse.ArgumentParser(description=description)
    add_competition_arg(p)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--team", help="team slug within the competition, e.g. barcelona, arsenal")
    g.add_argument("--team-id", help="PitchAPI team ID, e.g. t_32jSEF")
    a = p.parse_args()
    a.comp = COMPETITIONS[a.competition]
    return a
