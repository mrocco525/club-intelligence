# Tests for the maps, similarity finder and shot projections. No API calls.
# Run from the project root: Rscript tests/test_player_analysis.R
# The last test needs the built tables and is skipped without them.

library(testthat)
source("R/player_maps.R")
source("R/player_similarity.R")
source("R/shot_props.R")
source("R/write_findings.R")
source("R/shot_count_check.R")

test_that("standard scores are capped, and missing or constant stats count as average", {
  expect_equal(max(standardise(c(rep(0, 99), 100))), 3)
  expect_equal(standardise(c(1, NA, 3))[2], 0)
  expect_equal(standardise(c(2, 2, 2)), c(0, 0, 0))
})

test_that("similarity finds the same shape and names the stats behind it", {
  players <- tibble(
    season = "s", league = "l", main_position_group = "W", team = "t", minutes = 1000,
    player_id = c("a", "b", "c", "a"), player_name = c("A", "B", "C", "A")
  )
  features <- tibble(stat = c("p", "q", "r"), label = c("P", "Q", "R"))
  z <- rbind(c(2, -1, 0), c(1, -0.5, 0), c(-2, 1, 0), c(2, -1, 0))
  top <- similar_in_group(players, z, features) |> filter(player_id == "a", rank == 1)
  expect_equal(unique(top$similar_player_id), "b") # not the player's own other row
  expect_equal(unique(top$similarity), 1)
  expect_true(startsWith(top$drivers[1], "P (both high); Q (both low)"))
})

# 40 players, 12 match days, two of them each day for each team.
fake_rows <- function() {
  set.seed(3)
  expand_grid(player_id = sprintf("p%02d", 1:40), day = 1:12) |>
    mutate(
      season = "s", league = "l", date = as.Date("2025-01-01") + 7 * day, match_id = paste0("m", day),
      player_name = player_id, team = "t", opponent = "o", is_home = TRUE, role = if_else(row_number() %% 4 == 0, "sub", "starter"),
      position_id = if_else(role == "starter", 115, NA), position_group = "ST", minutes = if_else(role == "starter", 90, 20),
      shots = rpois(n(), 2), shots_on_target = rbinom(n(), shots, 0.3)
    ) |>
    select(-day) |>
    arrange(season, player_id, date)
}

test_that("a projection never uses its own match or a later one", {
  rows <- fake_rows()
  cutoff <- as.Date("2025-01-01") + 7 * 8
  changed <- rows |> mutate(
    shots = if_else(date >= cutoff, 50, shots), shots_on_target = if_else(date >= cutoff, 40, shots_on_target),
    minutes = if_else(date >= cutoff, 5, minutes)
  )
  projected <- \(d) add_projections(d) |> filter(date <= cutoff) |> select(starts_with("model_"), starts_with("season_average"), starts_with("last_5"))
  expect_equal(projected(rows), projected(changed))
})

test_that("season and last-5 averages are the plain averages of earlier matches", {
  rows <- fake_rows()
  out <- add_projections(rows) |> filter(player_id == "p01")
  expect_equal(out$season_average_shots[9], mean(out$shots[1:8]))
  expect_equal(out$last_5_average_shots[9], mean(out$shots[4:8]))
})

test_that("a dispersion of 0 is a Poisson, and more dispersion means more spread", {
  expect_equal(log_chance(0:5, rep(1.3, 6), rep(0, 6)), dpois(0:5, 1.3, log = TRUE))
  expect_equal(chance_at_least(2, 1.3, 0), 1 - ppois(1, 1.3))
  expect_equal(exp(log_chance(0, 2, 0.5)), 1 - chance_at_least(1, 2, 0.5))
  expect_gt(1 - chance_at_least(1, 2, 0.5), dpois(0, 2)) # more blanks at the same mean
})

test_that("the dispersion is recovered, and fitted on earlier dates only", {
  set.seed(4)
  date <- rep(as.Date("2025-01-01") + 1:20, each = 500)
  mean <- runif(10000, 0.3, 3)
  count <- rnbinom(10000, size = 1 / 0.4, mu = mean)
  fitted <- fit_dispersion(date, count, mean)
  expect_equal(fitted$through[20], 0.4, tolerance = 0.15)
  expect_equal(fitted$before[1:2], c(0, 0)) # too few rows yet: Poisson
  expect_gt(fitted$before[3], 0)
  # Changing a day and everything after it must not move that day's value.
  changed <- fit_dispersion(date, if_else(date >= as.Date("2025-01-11"), 30, count), mean)
  expect_equal(changed$before[1:10], fitted$before[1:10])
  expect_false(changed$before[11] == fitted$before[11])
  # Neither the order of the rows nor counts that really are Poisson upset it.
  shuffled <- sample(10000)
  expect_equal(fit_dispersion(date[shuffled], count[shuffled], mean[shuffled]), fitted)
  expect_lt(fit_dispersion(date, rpois(10000, mean), mean)$through[20], 0.03)
})

test_that("the shot check compares sources, and part seasons only up to the same day", {
  m <- tibble(
    league = "l", season = c("2024/2025", "2024/2025", "2025/2026"), fd_date = as.Date(c("2024-09-01", "2025-03-01", "2025-09-02")),
    shots = c(20, 30, 11), official_shots = c(20, 20, 10), on_target = 5, official_on_target = 5, xg = c(2, 3, 1), goals = 1, low_xg_shots = c(10, 0, 0)
  )
  out <- summarise_shot_counts(m) |> filter(league == "l")
  expect_equal(out$ratio[out$period == "season"], c(1.25, 1.1))
  expect_equal(out$low_xg_share[out$period == "season"], c(0.2, 0))
  expect_equal(out$matches[out$period == "to_date"], c(1, 1)) # the March match is left out
})

test_that("role stability compares the same players in the same position", {
  row <- \(season, id, group, role, minutes = 1000) tibble(season = season, player_id = id, position_group = group, role_number = role, minutes = minutes)
  m <- bind_rows(
    row("b", c("p1", "p2", "p3", "p4"), c("W", "W", "ST", "W"), c(1, 2, 1, 1)),
    row("a", c("p1", "p2", "p3", "p5"), c("W", "W", "W", "W"), c(1, 1, 1, 2)),
    row("a", "p1", "W", 2, minutes = 900) # second league, fewer minutes: ignored
  )
  out <- measure_role_stability(m, "b", "a") |> filter(position_group == "all")
  expect_equal(c(out$players_in_both, out$same_position, out$kept_role), c(3, 2, 1))
})

test_that("the findings template rejects unknown and missing values", {
  expect_equal(fill_template("a {{x}} b", list(x = 5)), "a 5 b")
  expect_error(fill_template("{{y}}", list(x = 5)), "unknown")
  expect_error(fill_template("{{x}}", list(x = NA)), "No single value")
})

test_that("the findings documents match the output CSVs", {
  skip_if_not(file.exists(file.path(processed_players_dir, "shot_buckets.csv")))
  expect_no_error(suppressMessages(run_write_findings(check_only = TRUE)))
})

test_that("everything reruns when more seasons arrive", {
  files <- file.path(processed_players_dir, c("player_match.csv", "player_season.csv"))
  skip_if_not(all(file.exists(files)))
  tmp <- file.path(tempdir(), "players")
  dir.create(tmp, showWarnings = FALSE)
  # Pretend a later season exists: half the matches, with some blank xAG.
  pm <- read_csv(files[1], show_col_types = FALSE, guess_max = 1e5) |> filter(season == min(season))
  ps <- read_csv(files[2], show_col_types = FALSE, guess_max = 1e5) |> filter(season == min(season))
  extra_pm <- pm |> filter(date < as.Date("2024-12-25")) |> mutate(season = "2098/2099", xag = if_else(date > as.Date("2024-12-01"), NA, xag), date = date + 74 * 365)
  extra_ps <- ps |> slice(seq(1, n(), by = 4)) |> mutate(season = "2098/2099", xag_p90 = NA_real_)
  write_csv(bind_rows(pm, extra_pm), file.path(tmp, "player_match.csv"), na = "")
  write_csv(bind_rows(ps, extra_ps), file.path(tmp, "player_season.csv"), na = "")
  old <- processed_players_dir
  processed_players_dir <<- tmp
  on.exit(processed_players_dir <<- old)

  suppressMessages({run_player_maps(main = min(pm$season), earlier = "2098/2099"); run_player_similarity(); run_shot_props()})
  out <- \(f) read_csv(file.path(tmp, f), show_col_types = FALSE, guess_max = 1e5)
  for (f in c("player_map.csv", "player_similarity.csv", "player_profiles.csv", "shot_projections.csv", "shot_accuracy.csv")) {
    expect_equal(n_distinct(out(f)$season), 2, info = f)
  }
  # Similarity and projections stay within a season, so adding one must not
  # change the first season's results.
  first <- \(d) d |> filter(season != "2098/2099") |> arrange(across(everything()))
  same <- \(f) expect_equal(first(out(f)), arrange(filter(read_csv(file.path(old, f), show_col_types = FALSE, guess_max = 1e5), season == min(season)), across(everything())), ignore_attr = TRUE)
  same("player_similarity.csv")
  same("shot_accuracy.csv")
})
