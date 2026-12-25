# Build the tidy player tables from cached responses. Makes no API calls.
#
# Usage (from the project root):
#   Rscript R/build_players.R                # every season with cached data
#   Rscript R/build_players.R 2024/2025      # only the seasons given
#
# Writes to data/processed/players/ (columns: docs/data_dictionary.md):
#   player_match.csv   one row per player who appeared in a match
#   player_season.csv  per-90 rates, players with at least 900 minutes
#   lineups.csv        one row per player on a team sheet, unused subs included
#
# Shots come from soccer-match-model's shots.csv, where is_on_target already
# leaves out blocked shots.

source("R/config.R")
source("R/pitchapi_client.R")
source("R/positions.R")
suppressPackageStartupMessages({
  library(dplyr)
  library(purrr)
  library(readr)
  library(tidyr)
})

# ---- Parse cached responses --------------------------------------------------

value_or_na <- function(x) if (is.null(x)) NA else x

parse_lineup_file <- function(file, match_id) {
  d <- fromJSON(file, simplifyVector = FALSE)$data
  map_dfr(c("home", "away"), \(side) {
    sheet <- d[[side]]
    map_dfr(c("starters", "subs"), \(part) {
      players <- sheet[[part]]
      if (length(players) == 0) {
        return(NULL)
      }
      field <- \(name) map_vec(players, \(p) value_or_na(p[[name]]))
      tibble(
        match_id = match_id, team_id = d[[paste0(side, "_team")]]$id, team = d[[paste0(side, "_team")]]$name,
        is_home = side == "home", formation = value_or_na(sheet$formation), coach = value_or_na(sheet$coach$name),
        role = if (part == "starters") "starter" else "sub", slot_order = seq_along(players),
        player_id = field("player_id"), player_name = field("name"), shirt_number = as.character(field("shirt_number")),
        is_captain = field("is_captain"), position_id = as.integer(field("position_id")),
        pitch_x = as.numeric(field("pitch_x")), pitch_y = as.numeric(field("pitch_y"))
      )
    })
  })
}

# One row per player who appeared. flatten = TRUE turns possession_value$xt_total
# into possession_value.xt_total; the group prefix is then dropped because the
# metric names are unique, except for the shot-creation breakdown.
parse_advanced_file <- function(file, match_id) {
  players <- fromJSON(file, simplifyVector = TRUE, flatten = TRUE)$data$players
  if (NROW(players) == 0) {
    return(NULL)
  }
  names(players) <- names(players) |>
    sub(pattern = "^creation\\.sca_breakdown\\.", replacement = "sca_from_") |>
    sub(pattern = "^player\\.", replacement = "player_") |>
    sub(pattern = "^(possession_value|passing|carrying|creation|defending|goalkeeping)\\.", replacement = "")
  as_tibble(players) |>
    select(-any_of(c("player_shirt_number", "goalkeeping", "sca_breakdown"))) |>
    # A null is read as a logical NA; make every metric numeric so files stack.
    mutate(match_id = match_id, across(-c(player_id, player_name, team_id, match_id), as.numeric))
}

read_season <- function(league, season) {
  list_file <- latest_match_list(league, season)
  if (is.na(list_file)) {
    return(NULL)
  }
  matches <- read_match_list(list_file, league, season)
  files <- \(endpoint) file.path(player_cache_dir(league, season, endpoint), paste0(matches$stem, ".json"))
  has_lineup <- file.exists(files("lineups"))
  has_advanced <- file.exists(files("advanced_players"))
  if (!any(has_lineup)) {
    return(NULL)
  }
  message(sprintf(
    "%s %s: %d finished matches | lineups %d | advanced stats %d",
    league, season, nrow(matches), sum(has_lineup), sum(has_advanced)
  ))
  meta <- select(matches, league, season, match_id, date)
  list(
    lineups = map2_dfr(files("lineups")[has_lineup], matches$match_id[has_lineup], parse_lineup_file) |>
      left_join(meta, by = "match_id"),
    advanced = map2_dfr(files("advanced_players")[has_advanced], matches$match_id[has_advanced], parse_advanced_file) |>
      left_join(meta, by = "match_id")
  )
}

# ---- Minutes -----------------------------------------------------------------

# Flags wrong minutes_played values. A team's minutes add up to exactly
# 11 x match length, or less after a red card. More than that means someone was
# credited with too many, which in practice is a substitute given most of a
# match. Any substitute with more minutes than the excess could be the wrong
# one, so all of them are flagged. Flagged rows get minutes = NA and keep the
# original in minutes_raw.
flag_minutes <- function(rows, tolerance = 5) {
  rows |>
    group_by(match_id) |>
    # Someone nearly always plays the whole match, so the longest starter gives
    # the length including stoppage time.
    mutate(match_minutes = max(minutes_raw[role == "starter"], na.rm = TRUE)) |>
    group_by(match_id, team_id) |>
    mutate(team_minutes_excess = sum(minutes_raw, na.rm = TRUE) - 11 * match_minutes) |>
    ungroup() |>
    mutate(
      minutes_flag = case_when(
        is.na(minutes_raw) ~ "missing",
        minutes_raw > match_minutes ~ "over_match_length",
        role != "starter" & team_minutes_excess > tolerance & minutes_raw > team_minutes_excess ~ "team_total_too_high",
        TRUE ~ "ok"
      ),
      minutes = if_else(minutes_flag == "ok", minutes_raw, NA_real_)
    )
}

# ---- Shots -------------------------------------------------------------------

# Shot totals per player and match. Own goals are logged as shots by the
# defender, so they are dropped.
read_player_shots <- function(leagues_used) {
  map_dfr(leagues_used, \(league) {
    file <- file.path(soccer_dir, "data", "processed", league, "shots.csv")
    read_csv(file, show_col_types = FALSE, guess_max = 1e5) |> mutate(league = league)
  }) |>
    filter(!is_own_goal) |>
    group_by(league, match_id, player_id) |>
    # npxg comes before xg, because summarise() would otherwise reuse the new
    # total in place of the per-shot column.
    summarise(
      goals = sum(event_type == "Goal"), shots = n(), shots_on_target = sum(is_on_target),
      penalties_taken = sum(situation == "Penalty"), npxg = sum(xg[situation != "Penalty"]),
      xg = sum(xg), .groups = "drop"
    )
}

# ---- Tables ------------------------------------------------------------------

xag_fields <- c("xag", "xg_chain", "xg_buildup")
keeper_fields <- c(
  "claims", "claims_won", "claim_rate", "sweeper_actions", "distributions", "launches",
  "launch_pct", "avg_pass_length", "distribution_accuracy"
)
shot_fields <- c("goals", "shots", "shots_on_target", "xg", "penalties_taken", "npxg")

build_lineups <- function(raw_lineups) {
  raw_lineups |>
    mutate(
      position_group = if_else(role == "starter", map_position_group(position_id, formation), NA_character_),
      sub_category = if_else(role == "sub", map_sub_category(position_id), NA_character_),
      # A substitute's position_id is a category and the coordinates are always
      # 0, so blank them: they aren't slots or places on the pitch.
      across(c(position_id, pitch_x, pitch_y), \(v) if_else(role == "starter", v, NA))
    ) |>
    select(
      league, season, match_id, date, team_id, team, is_home, formation, coach, role, slot_order, player_id,
      player_name, shirt_number, is_captain, position_id, position_group, sub_category, pitch_x, pitch_y
    ) |>
    arrange(season, league, date, match_id, desc(is_home), role, slot_order)
}

# Most-played group from starts, per player, league and season.
position_summary <- function(player_rows) {
  player_rows |>
    filter(role == "starter", !is.na(position_group), !is.na(minutes)) |>
    group_by(league, season, player_id, position_group) |>
    summarise(mins = sum(minutes), .groups = "drop_last") |>
    arrange(desc(mins), position_group, .by_group = TRUE) |>
    summarise(
      main_position_group = first(position_group), main_position_share = round(first(mins) / sum(mins), 3),
      second_position_group = nth(position_group, 2), .groups = "drop"
    )
}

build_player_match <- function(advanced, lineups, player_shots) {
  sheets <- distinct(lineups, match_id, team_id, team, is_home, formation)
  opponents <- transmute(sheets, match_id, is_home = !is_home, opponent_id = team_id, opponent = team)
  matches_with_shots <- unique(player_shots$match_id)

  rows <- advanced |>
    rename(minutes_raw = minutes_played) |>
    left_join(sheets, by = c("match_id", "team_id")) |>
    left_join(opponents, by = c("match_id", "is_home")) |>
    left_join(select(lineups, match_id, player_id, role, position_id, position_group, sub_category), by = c("match_id", "player_id")) |>
    # A few late changes appear in the stats but not on the team sheet.
    mutate(role = coalesce(role, "not_on_sheet")) |>
    flag_minutes() |>
    left_join(player_shots, by = c("league", "match_id", "player_id")) |>
    mutate(
      # No shot rows for a player means 0, unless the match itself has no shots
      # downloaded yet.
      across(all_of(shot_fields), \(v) if_else(match_id %in% matches_with_shots, coalesce(v, 0), NA_real_)),
      # The breakdown only lists the types that happened.
      across(starts_with("sca_from_"), \(v) if_else(is.na(sca), NA_real_, coalesce(v, 0))),
      # The API has blank xAG for some matches (38 between 2 and 13 Dec 2026).
      # They stay NA, because 0 would look like a player who created nothing.
      xag_missing = is.na(xag)
    )

  rows |>
    left_join(select(position_summary(rows), league, season, player_id, main_position_group), by = c("league", "season", "player_id")) |>
    mutate(
      # Substitutes have no slot, so they take the group they start in most.
      position_source = case_when(
        !is.na(position_group) ~ "slot_inferred",
        !is.na(main_position_group) ~ "season_main_inferred",
        TRUE ~ "none"
      ),
      position_group = coalesce(position_group, main_position_group)
    ) |>
    select(
      league, season, match_id, date, team_id, team, opponent_id, opponent, is_home, player_id, player_name, role,
      formation, position_id, position_group, position_source, sub_category, minutes, minutes_raw, match_minutes,
      minutes_flag, all_of(shot_fields), xag_missing, actions, everything(), -main_position_group, -team_minutes_excess
    ) |>
    arrange(season, league, date, match_id, desc(is_home), desc(role == "starter"), player_name)
}

# Weighted average that ignores rows where the value or weight is missing.
weighted_or_na <- function(x, w) {
  ok <- !is.na(x) & !is.na(w) & w > 0
  if (any(ok)) sum(x[ok] * w[ok]) / sum(w[ok]) else NA_real_
}

# Per 90, using only matches where the stat exists. A match with blank xAG is
# left out of both the total and the minutes, so it can't drag the rate down.
per_90 <- function(x, minutes) {
  ok <- !is.na(x)
  if (any(ok)) 90 * sum(x[ok]) / sum(minutes[ok]) else NA_real_
}

build_player_season <- function(player_match) {
  percent_fields <- c("pass_accuracy", "claim_rate", "launch_pct", "avg_pass_length", "distribution_accuracy")
  id_fields <- c(
    "league", "season", "match_id", "date", "team_id", "team", "opponent_id", "opponent", "is_home", "player_id",
    "player_name", "role", "formation", "position_id", "position_group", "position_source", "sub_category", "minutes",
    "minutes_raw", "match_minutes", "minutes_flag", "xag_missing"
  )
  rate_fields <- setdiff(names(player_match), c(id_fields, percent_fields))

  flagged <- player_match |>
    group_by(league, season, player_id) |>
    summarise(matches_excluded = sum(is.na(minutes)), .groups = "drop")

  player_match |>
    filter(!is.na(minutes)) |> # without minutes the match can't count towards a rate
    arrange(date) |>
    group_by(league, season, player_id) |>
    filter(sum(minutes) >= min_season_minutes) |>
    summarise(
      player_name = last(player_name), team = last(team), teams = paste(unique(team), collapse = "; "),
      matches = n(), starts = sum(role == "starter"), minutes_total = sum(minutes),
      minutes_with_xag = sum(minutes[!xag_missing]),
      goals_total = sum(goals), shots_total = sum(shots), xg_total = sum(xg),
      pass_accuracy = weighted_or_na(pass_accuracy, passes),
      claim_rate = weighted_or_na(claim_rate, claims),
      launch_pct = weighted_or_na(launch_pct, distributions),
      avg_pass_length = weighted_or_na(avg_pass_length, distributions),
      distribution_accuracy = weighted_or_na(distribution_accuracy, distributions),
      across(all_of(rate_fields), \(v) per_90(v, minutes), .names = "{.col}_p90"),
      .groups = "drop"
    ) |>
    left_join(position_summary(player_match), by = c("league", "season", "player_id")) |>
    left_join(flagged, by = c("league", "season", "player_id")) |>
    relocate(main_position_group, main_position_share, second_position_group, .after = teams) |>
    relocate(matches_excluded, .after = starts) |>
    rename(minutes = minutes_total) |>
    mutate(across(where(is.double), \(v) round(v, 4))) |>
    arrange(season, league, player_name)
}

# ---- Checks ------------------------------------------------------------------

check_tables <- function(player_match, player_season, lineups) {
  stopifnot(
    "duplicate player-match rows" = !anyDuplicated(player_match[c("match_id", "player_id")]),
    "duplicate player-season rows" = !anyDuplicated(player_season[c("league", "season", "player_id")]),
    "duplicate lineup rows" = !anyDuplicated(lineups[c("match_id", "player_id")]),
    "unmatched team in player_match" = !anyNA(player_match$opponent_id),
    "more on target than shots" = all(player_match$shots_on_target <= player_match$shots, na.rm = TRUE),
    "more goals than shots on target" = all(player_match$goals <= player_match$shots_on_target, na.rm = TRUE),
    "missing xAG stored as a number" = all(is.na(player_match$xag) == player_match$xag_missing),
    "season row under the minutes limit" = all(player_season$minutes >= min_season_minutes),
    "team sheet without 11 starters" = all(count(filter(lineups, role == "starter"), match_id, team_id)$n == 11)
  )
  unmapped <- lineups |>
    filter(role == "starter", is.na(position_group)) |>
    count(formation, position_id)
  if (nrow(unmapped) > 0) {
    message("Starters in slots the position table doesn't cover (position_group is NA):")
    print(as.data.frame(unmapped))
  }
  if (anyNA(player_match$shots)) {
    message(sprintf(
      "%d matches have no shots in soccer-match-model yet; run its R/snapshot.R. Their shot columns are NA.",
      n_distinct(player_match$match_id[is.na(player_match$shots)])
    ))
  }
}

run_build <- function(seasons = NULL) {
  if (is.null(seasons)) {
    tags <- unique(basename(list.dirs(file.path(raw_players_dir, leagues$league), recursive = FALSE)))
    seasons <- sort(gsub("_", "/", tags))
  }
  grid <- expand_grid(season = seasons, league = leagues$league)
  parts <- compact(map2(grid$league, grid$season, read_season))
  if (length(parts) == 0) stop("No cached player data for: ", paste(seasons, collapse = ", "))

  lineups <- build_lineups(map_dfr(parts, "lineups"))
  player_match <- build_player_match(map_dfr(parts, "advanced"), lineups, read_player_shots(unique(lineups$league)))
  player_season <- build_player_season(player_match)
  check_tables(player_match, player_season, lineups)

  ensure_dir(processed_players_dir)
  write_csv(player_match, file.path(processed_players_dir, "player_match.csv"), na = "")
  write_csv(player_season, file.path(processed_players_dir, "player_season.csv"), na = "")
  write_csv(lineups, file.path(processed_players_dir, "lineups.csv"), na = "")
  message(sprintf(
    "player_match: %d rows | player_season: %d rows | lineups: %d rows",
    nrow(player_match), nrow(player_season), nrow(lineups)
  ))
  message("Minutes flags: ", paste(names(table(player_match$minutes_flag)), table(player_match$minutes_flag), collapse = ", "))
  invisible(list(player_match = player_match, player_season = player_season, lineups = lineups))
}

if (sys.nframe() == 0) {
  args <- commandArgs(trailingOnly = TRUE)
  run_build(if (length(args) > 0) args)
}
