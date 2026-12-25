"""Smoke test: every view loads, and the player views respond to their filters. No API calls.

Run:  .venv/Scripts/python.exe tests/check_player_views.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from streamlit.testing.v1 import AppTest  # noqa: E402

import app  # noqa: E402
import player_views as pv  # noqa: E402

passed = 0


def ok(cond, msg):
    global passed
    if not cond:
        raise AssertionError(msg)
    passed += 1
    print("  PASS", msg)


def open_view(view):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=180).run()
    at.radio(key="view").set_value(view).run()
    ok(not at.exception, f"{view}: loads")
    return at


for v in app.CLUB_VIEWS:
    ok(v in open_view(v).title[0].value or v == "Club Comparison", f"{v}: title shown")

at = open_view("Player map")
main_season = pv.load("player_map_quality")[0]["main_season"].iloc[0]
ok(at.selectbox(key="map_season").value == main_season, f"map: opens on the main season ({main_season})")
ok(any("by chance" in c.value for c in at.caption), "map: shows how many players keep their role")
for position in at.selectbox(key="map_position").options:
    key = next(k for k, name in pv.POSITION_NAMES.items() if name == position)
    at.selectbox(key="map_position").set_value(key).run()
    ok(not at.exception and len(at.dataframe[0].value) >= 3, f"map: {position}")
role = at.multiselect(key="map_role").options[0]
at.multiselect(key="map_role").set_value([role]).run()
at.multiselect(key="map_league").set_value(["LaLiga"]).run()
players = at.dataframe[1].value
ok(not at.exception and set(players["role"]) == {role} and set(players["league"]) == {"LaLiga"}, "map: league and role filters")
at.selectbox(key="map_position").set_value("CB").run()
ok(not at.exception and at.multiselect(key="map_role").value == [], "map: changing position drops the old role")

at = open_view("Similar players")
ok(len(at.dataframe) == 0 and len(at.info) == 1, "similar: asks for a player first")
sim, = pv.load("player_similarity")
sim = sim[sim["season"] == sim["season"].max()]
keys = (sim["player_id"] + "|" + sim["league"]).drop_duplicates().tolist()   # the option values behind the labels
at.selectbox(key="sim_player").set_value(keys[0]).run()
ok(not at.exception and len(at.dataframe[0].value) == 10, "similar: 10 players in the table")
ok(at.dataframe[1].value.shape == (8, 2), "similar: radar table has 8 stats for both players")
fifth = sim[(sim["player_id"] + "|" + sim["league"]) == keys[0]].iloc[4]
at.selectbox(key="sim_compare").set_value(f"{fifth.similar_player_id}|{fifth.similar_league}").run()
ok(not at.exception, "similar: compare with another player")
for position in pv.POSITION_NAMES:
    r = sim[sim["position_group"] == position].iloc[0]
    at.selectbox(key="sim_player").set_value(f"{r.player_id}|{r.league}").run()
    ok(not at.exception and len(at.dataframe) == 2, f"similar: {position} ({r.player_name})")

at = open_view("Shot projections")
ok(len(at.dataframe[1].value) == 4 and len(at.dataframe[2].value) == 4, "shots: accuracy tables show one version of each method")
ok(len(at.dataframe) == 5 and list(at.dataframe[3].value["Projected"]) == ["about 50%", "about 70%", "about 90%"],
   "shots: 50/70/90% table")
at.multiselect(key="shot_position").set_value(["ST"]).run()
ok(not at.exception and set(at.dataframe[0].value["position_group"]) == {"ST"}, "shots: position filter")
striker = pv.load("shot_projections")[0].query("position_group == 'ST'").iloc[0]
at.selectbox(key="shot_player").set_value(striker.player_id).run()
ok(not at.exception and len(at.dataframe) == 6, "shots: match-by-match table")

real = pv.PLAYER_DIR
pv.PLAYER_DIR = ROOT / "no_such_folder"
ok(pv.load("player_map") is None, "missing files show the build command")
pv.PLAYER_DIR = real
print(f"ALL {passed} CHECKS PASSED")
