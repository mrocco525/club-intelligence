# Rebuild every player table, analysis and the findings documents from cached data. Makes no API calls.
# Run from the project root after R/fetch_players.R:
#   Rscript R/run_players.R

source("R/build_players.R")
source("R/player_maps.R")
source("R/player_similarity.R")
source("R/shot_props.R")
source("R/shot_count_check.R")
source("R/write_findings.R")

run_build()
run_player_maps()
run_player_similarity()
run_shot_props()
run_shot_count_check()
# Last, so the tables are already saved if new data contradicts the text.
run_write_findings()
