# Similarity finder: for each player, the 10 most alike in the same position
# group and season, across all five leagues.
#
# Usage (from the project root): Rscript R/player_similarity.R
# Reads player_season.csv and player_match.csv. Writes to data/processed/players/:
#   player_similarity.csv        top 10 matches per player, with the 3 stats behind each
#   player_profiles.csv          percentiles within position group (for the radar)
#   player_similarity_check.csv  does the method recognise the same player twice?
#
# Cosine similarity compares the shape of two profiles: 1 = strong and weak at
# the same things, 0 = unrelated, -1 = opposite. It ignores size, so a star and
# an average player with the same shape can match. Nothing adjusts for league
# strength: the same numbers may be harder to reach in one league than another.

source("R/player_features.R")

n_similar <- 10

# Stats drawn on the radar, 8 at most so it stays readable.
radar_stats <- list(
  GK = c("passes_p90", "pass_accuracy", "progressive_passes_p90", "launch_pct", "xg_buildup_p90", "claims_p90", "sweeper_actions_p90", "clearances_p90"),
  defence = c("progressive_passes_p90", "pass_accuracy", "progressive_carries_p90", "sca_p90", "crosses_p90", "tackles_p90", "interceptions_p90", "aerial_win_pct"),
  midfield = c("npxg_p90", "xag_p90", "sca_p90", "progressive_passes_p90", "progressive_carries_p90", "take_ons_p90", "tackles_p90", "interceptions_p90"),
  attack = c("npxg_p90", "np_shots_p90", "xag_p90", "sca_p90", "progressive_carries_p90", "take_ons_p90", "carries_into_box_p90", "aerial_win_pct")
)
radar_for <- function(group) {
  radar_stats[[switch(group,
    GK = "GK",
    CB = ,
    FB = "defence",
    `DM/CM` = ,
    AM = "midfield",
    "attack"
  )]]
}

unit_rows <- function(z) {
  size <- sqrt(rowSums(z^2))
  z / ifelse(size == 0, 1, size)
}

# After scaling each row to length 1, similarity is the sum over stats of a * b.
# The largest terms are therefore the stats that drive the match.
similar_in_group <- function(players, z, features) {
  u <- unit_rows(z)
  sims <- tcrossprod(u)
  map_dfr(seq_len(nrow(players)), \(i) {
    # Skip the player's own rows: someone can have two in a season after moving league.
    s <- replace(sims[i, ], players$player_id == players$player_id[i], NA)
    best <- head(order(-s, na.last = NA), n_similar)
    drivers <- map_chr(best, \(j) {
      top <- order(-u[i, ] * u[j, ])[1:3]
      paste(sprintf("%s (both %s)", features$label[top], ifelse(u[i, top] > 0, "high", "low")), collapse = "; ")
    })
    tibble(
      season = players$season[i], league = players$league[i], position_group = players$main_position_group[i],
      player_id = players$player_id[i], player_name = players$player_name[i], team = players$team[i],
      rank = seq_along(best), similar_player_id = players$player_id[best], similar_player = players$player_name[best],
      similar_team = players$team[best], similar_league = players$league[best], similar_minutes = players$minutes[best],
      similarity = round(s[best], 3), drivers = drivers
    )
  })
}

build_similarity <- function(players) {
  players |>
    group_split(season, main_position_group) |>
    map_dfr(\(p) {
      if (nrow(p) < 2) {
        return(NULL)
      }
      features <- features_for(p$main_position_group[1])
      similar_in_group(p, standardise_group(p, features), features)
    })
}

# Long format: one row per player and radar stat.
build_profiles <- function(players) {
  all_features <- distinct(bind_rows(outfield_features, keeper_features), stat, label)
  players |>
    group_split(season, main_position_group) |>
    map_dfr(\(p) {
      stats <- radar_for(p$main_position_group[1])
      p |>
        # 50 = middle of the position group, 100 = the highest value.
        mutate(across(all_of(stats), \(v) round(100 * percent_rank(v)), .names = "{.col}__pct")) |>
        select(season, league, player_id, player_name, team, position_group = main_position_group, all_of(stats), ends_with("__pct")) |>
        rename_with(\(n) paste0(n, "__value"), all_of(stats)) |>
        pivot_longer(matches("__(value|pct)$"), names_to = c("stat", ".value"), names_sep = "__") |>
        mutate(stat_order = match(stat, stats), value = round(value, 2))
    }) |>
    left_join(all_features, by = "stat") |>
    select(season, league, player_id, player_name, team, position_group, stat_order, stat = label, value, percentile = pct)
}

# ---- Does it work? -----------------------------------------------------------
# Split each season into odd and even matches, build a profile from each half,
# and see where a player's own other half ranks among everyone in the group. If
# the profiles were noise, the average rank would be the middle of the list.

half_profiles <- function(player_match, half) {
  ratio <- \(x, w) sum(x * w, na.rm = TRUE) / sum(w[!is.na(x)])
  sums <- setdiff(unique(c(outfield_features$stat, keeper_features$stat)), c("pass_accuracy", "launch_pct", "avg_pass_length", "aerial_win_pct", "np_shots_p90"))
  base <- sub("_p90$", "", sums)
  player_match |>
    filter(half_number == half) |>
    group_by(league, season, player_id) |>
    summarise(
      half_minutes = sum(minutes),
      pass_accuracy = ratio(pass_accuracy, passes), launch_pct = ratio(launch_pct, distributions),
      avg_pass_length = ratio(avg_pass_length, distributions),
      aerial_win_pct = if (sum(aerials) > 0) 100 * sum(aerials_won) / sum(aerials) else NA_real_,
      np_shots_p90 = 90 * sum(shots - penalties_taken, na.rm = TRUE) / sum(minutes),
      across(all_of(base), \(v) 90 * sum(v, na.rm = TRUE) / sum(minutes[!is.na(v)]), .names = "{.col}_p90"),
      .groups = "drop"
    ) |>
    filter(half_minutes >= min_season_minutes / 2)
}

check_similarity <- function(players, player_match) {
  matches <- player_match |>
    filter(!is.na(minutes)) |>
    semi_join(players, by = c("league", "season", "player_id")) |>
    group_by(league, season, player_id) |>
    arrange(date, .by_group = TRUE) |>
    mutate(half_number = row_number() %% 2) |>
    ungroup()
  keys <- c("league", "season", "player_id")
  groups <- select(players, all_of(keys), main_position_group)
  first <- inner_join(half_profiles(matches, 1), groups, by = keys)
  second <- inner_join(half_profiles(matches, 0), groups, by = keys)

  ranks <- groups |>
    distinct(season, main_position_group) |>
    pmap_dfr(\(season, main_position_group) {
      pick <- \(d, other) d |>
        filter(season == !!season, main_position_group == !!main_position_group) |>
        semi_join(other, by = keys) |>
        arrange(league, player_id)
      a <- pick(first, second)
      b <- pick(second, first)
      if (nrow(a) < 20) {
        return(NULL)
      }
      features <- features_for(main_position_group)
      sims <- tcrossprod(unit_rows(standardise_group(a, features)), unit_rows(standardise_group(b, features)))
      own_rank <- map_int(seq_len(nrow(a)), \(i) sum(sims[i, ] > sims[i, i]) + 1L)
      tibble(season, position_group = main_position_group, own_rank, n = nrow(a))
    })
  ranks |>
    group_by(season, position_group) |>
    summarise(
      players = first(n), top_1 = round(mean(own_rank == 1), 3), top_10 = round(mean(own_rank <= n_similar), 3),
      chance_top_10 = round(min(1, n_similar / first(n)), 3), median_rank = median(own_rank), .groups = "drop"
    )
}

run_player_similarity <- function() {
  players <- read_player_season()
  player_match <- read_csv(file.path(processed_players_dir, "player_match.csv"), show_col_types = FALSE, guess_max = 1e5)
  write_player_csv(build_similarity(players), "player_similarity.csv")
  write_player_csv(build_profiles(players), "player_profiles.csv")
  check <- check_similarity(players, player_match)
  write_player_csv(check, "player_similarity_check.csv")
  invisible(check)
}

if (sys.nframe() == 0) print(as.data.frame(run_player_similarity()))
