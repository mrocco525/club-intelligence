# Shared by player_maps.R and player_similarity.R: which per-90 stats describe a
# player's style, and how they are put on one scale.

source("R/config.R")
source("R/positions.R")
suppressPackageStartupMessages({
  library(dplyr)
  library(purrr)
  library(readr)
  library(tidyr)
})

# stat = column in player_season.csv, label = name shown in the app,
# trait = word used to name a role when the stat is what sets it apart.
# Goals and assists are left out because they swing with luck; npxG and xAG
# measure the same habits more steadily.
outfield_features <- tribble(
  ~stat, ~label, ~trait,
  "npxg_p90", "npxG", "goal threat",
  "np_shots_p90", "Shots (no pens)", "shooter",
  "xag_p90", "xAG", "chance creator",
  "key_passes_p90", "Key passes", "chance creator",
  "sca_p90", "Shot-creating actions", "chance creator",
  "xg_buildup_p90", "xG buildup", "build-up player",
  "passes_p90", "Passes", "high-volume passer",
  "pass_accuracy", "Pass accuracy", "safe passer",
  "progressive_passes_p90", "Progressive passes", "progressive passer",
  "passes_into_box_p90", "Passes into box", "box supplier",
  "through_balls_p90", "Through balls", "through-ball passer",
  "crosses_p90", "Crosses", "crosser",
  "switches_p90", "Switches", "switcher of play",
  "progressive_carries_p90", "Progressive carries", "ball carrier",
  "carries_into_box_p90", "Carries into box", "box carrier",
  "take_ons_p90", "Take-ons", "dribbler",
  "dispossessed_p90", "Dispossessed", "risk-taker",
  "tackles_p90", "Tackles", "tackler",
  "interceptions_p90", "Interceptions", "interceptor",
  "blocks_p90", "Blocks", "shot blocker",
  "clearances_p90", "Clearances", "clearer",
  "aerials_p90", "Aerial duels", "aerial player",
  "aerial_win_pct", "Aerial win %", "aerial winner"
)

# The feed has no save data for this table, so keepers are described by
# distribution, claims and sweeping only.
keeper_features <- tribble(
  ~stat, ~label, ~trait,
  "passes_p90", "Passes", "high-volume passer",
  "pass_accuracy", "Pass accuracy", "safe passer",
  "progressive_passes_p90", "Progressive passes", "progressive passer",
  "launch_pct", "Launch %", "long kicker",
  "avg_pass_length", "Avg pass length", "long passer",
  "xg_buildup_p90", "xG buildup", "build-up player",
  "claims_p90", "Claims", "cross claimer",
  "sweeper_actions_p90", "Sweeper actions", "sweeper",
  "clearances_p90", "Clearances", "clearer"
)

features_for <- function(group) if (group == "GK") keeper_features else outfield_features

read_player_season <- function() {
  read_csv(file.path(processed_players_dir, "player_season.csv"), show_col_types = FALSE, guess_max = 1e5) |>
    filter(!is.na(main_position_group)) |>
    mutate(
      np_shots_p90 = shots_p90 - penalties_taken_p90,
      aerial_win_pct = if_else(aerials_p90 > 0, 100 * aerials_won_p90 / aerials_p90, NA_real_)
    )
}

# Standard scores: how many standard deviations a player is from the average of
# the same position group and season. Working within a season stops a change in
# the feed, or a part-played season, from looking like a change in style.
# Values are capped at 3 so one extreme stat can't decide everything, and a
# missing value counts as average (0).
standardise <- function(x) {
  s <- sd(x, na.rm = TRUE)
  if (is.na(s) || s == 0) {
    return(rep(0, length(x)))
  }
  z <- (x - mean(x, na.rm = TRUE)) / s
  replace_na(pmin(pmax(z, -3), 3), 0)
}

standardise_group <- function(players, features) {
  players |>
    group_by(season) |>
    mutate(across(all_of(features$stat), standardise)) |>
    ungroup() |>
    select(all_of(features$stat)) |>
    as.matrix()
}

write_player_csv <- function(df, name) {
  write_csv(df, file.path(processed_players_dir, name), na = "")
  message(sprintf("%s: %d rows", name, nrow(df)))
}
