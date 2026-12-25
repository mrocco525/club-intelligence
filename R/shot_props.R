# Shot projections: expected shots and shots on target per player and match.
#
# Usage (from the project root): Rscript R/shot_props.R
# Reads player_match.csv. Writes to data/processed/players/:
#   shot_projections.csv         each player's next-match projection
#   shot_projection_history.csv  the walk-forward projection for every tested match
#   shot_accuracy.csv            error against two simple baselines
#   shot_calibration.csv         ten equal groups: did "60% chance" happen 60% of the time?
#   shot_buckets.csv             the same for chances near 50%, 70% and 90%
#
# projected shots = shots per 90 x expected minutes / 90, treated as the mean of
# a negative binomial distribution to get the chance of 1+ or 2+ shots. It is a
# Poisson with extra spread: variance = mean + dispersion x mean^2. A dispersion
# of 0 is exactly the Poisson, which is still scored as the "before" version.
#
# Walk-forward: every projection uses only earlier matches from the same season,
# and every dispersion only projections from earlier dates (any season).
# The settings below were fixed before looking at the results, not tuned.
#
# There are no player prop odds in this project, so this measures accuracy only.
# It says nothing about beating a bookmaker.

source("R/player_features.R")

min_prior_matches <- 5 # earlier appearances needed before a player is projected
prior_minutes <- 450 # weight of the position average in a player's rate
prior_role_matches <- 3 # weight of the all-player average in minutes by role
mean_floor <- 0.05 # a mean of exactly 0 would make any shot "impossible"
targets <- c("shots", "shots_on_target")
methods <- c("model", "model_lineup_known", "season_average", "last_5_average")
distributions <- c("poisson", "neg_binomial")
# Dispersions tried when fitting. A fixed grid lets each date's best value come
# from running totals instead of thousands of separate fits.
dispersion_grid <- c(0, exp(seq(log(0.005), log(5), length.out = 80)))
min_dispersion_rows <- 1000 # earlier projections needed; plain Poisson until then
bucket_centres <- c(0.5, 0.7, 0.9)
bucket_half_width <- 0.05 # "90%" = projected 85% to 95%

# ---- Walk-forward features ---------------------------------------------------

# Running total of everything BEFORE each row.
lag_sum <- function(x) cumsum(x) - x

# Mean of the previous n non-missing values, excluding the current row.
previous_mean <- function(x, n = 5) {
  map_dbl(seq_along(x), \(i) {
    past <- x[seq_len(i - 1)]
    past <- tail(past[!is.na(past)], n)
    if (length(past) == 0) NA_real_ else mean(past)
  })
}

# Totals for a group over all EARLIER dates. Same-day matches are left out,
# because they may not have finished before kick-off.
earlier_totals <- function(rows, group, ...) {
  rows |>
    group_by(season, {{ group }}, date) |>
    summarise(..., .groups = "drop") |>
    arrange(date) |>
    group_by(season, {{ group }}) |>
    mutate(across(-date, lag_sum)) |>
    ungroup()
}

read_shot_rows <- function() {
  read_csv(file.path(processed_players_dir, "player_match.csv"), show_col_types = FALSE, guess_max = 1e5) |>
    # Goalkeepers almost never shoot and would flatter every error measure.
    filter(!is.na(shots), role %in% c("starter", "sub"), !coalesce(position_group == "GK", FALSE), !coalesce(sub_category == "GK", FALSE)) |>
    select(season, league, date, match_id, player_id, player_name, team, opponent, is_home, role, position_id, position_group, minutes, all_of(targets)) |>
    arrange(season, player_id, date)
}

# next_match = TRUE adds one empty future row per player, so the projection
# table goes through exactly the same steps as the tested ones.
add_next_match <- function(rows) {
  future <- rows |>
    group_by(season, player_id) |>
    slice_tail(n = 1) |>
    ungroup() |>
    mutate(
      last_match = date, date = as.Date("9999-12-31"), match_id = "next", opponent = NA, is_home = NA, role = NA,
      position_id = NA, minutes = NA, shots = NA, shots_on_target = NA, position_group = NA
    )
  bind_rows(rows, future) |> arrange(season, player_id, date)
}

add_projections <- function(rows) {
  rows <- rows |>
    mutate(
      ok = !is.na(minutes), # flagged minutes can't be used in a rate
      m = coalesce(minutes, 0), s = if_else(ok, shots, 0), t = if_else(ok, shots_on_target, 0),
      # position_group for a substitute comes from the whole season, which would
      # leak the future. Only a slot from a match already started is used below.
      start_group = if_else(!is.na(position_id), position_group, NA_character_)
    ) |>
    group_by(season, player_id) |>
    mutate(
      prior_matches = row_number() - 1L,
      prior_m = lag_sum(m), prior_s = lag_sum(s), prior_t = lag_sum(t),
      known_group = lag(start_group)
    ) |>
    fill(known_group) |>
    mutate(
      known_group = coalesce(known_group, "none"),
      season_average_shots = lag_sum(coalesce(shots, 0)) / prior_matches,
      season_average_shots_on_target = lag_sum(coalesce(shots_on_target, 0)) / prior_matches,
      last_5_average_shots = previous_mean(shots), last_5_average_shots_on_target = previous_mean(shots_on_target),
      expected_minutes = previous_mean(minutes),
      # Earlier appearances and minutes in each role.
      start_n = lag_sum(as.numeric(ok & coalesce(role == "starter", FALSE))), start_m = lag_sum(if_else(ok & coalesce(role == "starter", FALSE), m, 0)),
      sub_n = lag_sum(as.numeric(ok & coalesce(role == "sub", FALSE))), sub_m = lag_sum(if_else(ok & coalesce(role == "sub", FALSE), m, 0))
    ) |>
    ungroup()

  # Averages over all players so far, used to steady players with few minutes.
  group_rates <- earlier_totals(rows, known_group, g_m = sum(m), g_s = sum(s), g_t = sum(t))
  overall <- rows |>
    mutate(everyone = 1) |>
    earlier_totals(everyone,
      a_start_n = sum(ok & coalesce(role == "starter", FALSE)), a_start_m = sum(m[coalesce(role == "starter", FALSE)]),
      a_sub_n = sum(ok & coalesce(role == "sub", FALSE)), a_sub_m = sum(m[coalesce(role == "sub", FALSE)])
    ) |>
    select(-everyone)

  rows |>
    left_join(group_rates, by = c("season", "known_group", "date")) |>
    left_join(overall, by = c("season", "date")) |>
    mutate(
      # A player's own rate, pulled towards the position average. The pull fades
      # as minutes build up: at 450 minutes the two count equally.
      rate_shots = 90 * (prior_s + prior_minutes * g_s / g_m) / (prior_m + prior_minutes),
      rate_shots_on_target = 90 * (prior_t + prior_minutes * g_t / g_m) / (prior_m + prior_minutes),
      minutes_if_start = (start_m + prior_role_matches * a_start_m / a_start_n) / (start_n + prior_role_matches),
      minutes_if_sub = (sub_m + prior_role_matches * a_sub_m / a_sub_n) / (sub_n + prior_role_matches),
      minutes_lineup = if_else(role == "starter", minutes_if_start, minutes_if_sub),
      model_shots = rate_shots * expected_minutes / 90,
      model_shots_on_target = rate_shots_on_target * expected_minutes / 90,
      model_lineup_known_shots = rate_shots * minutes_lineup / 90,
      model_lineup_known_shots_on_target = rate_shots_on_target * minutes_lineup / 90
    )
}

# ---- Distribution ------------------------------------------------------------

# Log chance of a count, and chance of at least n. Dispersion 0 = Poisson.
log_chance <- function(count, mean, dispersion) {
  size <- if_else(dispersion > 0, 1 / dispersion, 1) # 1 is a placeholder, not used
  if_else(dispersion > 0, dnbinom(count, size = size, mu = mean, log = TRUE), dpois(count, mean, log = TRUE))
}
chance_at_least <- function(n, mean, dispersion) {
  size <- if_else(dispersion > 0, 1 / dispersion, 1)
  if_else(dispersion > 0, pnbinom(n - 1, size = size, mu = mean, lower.tail = FALSE), ppois(n - 1, mean, lower.tail = FALSE))
}

# Best-fitting dispersion from everything before each date (maximum likelihood
# over the grid). `before` is the value for matches on that date; `through` also
# includes the date itself, for projecting the match after it.
fit_dispersion <- function(date, count, mean) {
  dates <- sort(unique(date))
  day <- factor(match(date, dates), levels = seq_along(dates))
  daily <- sapply(dispersion_grid, \(d) as.vector(rowsum(log_chance(count, mean, rep(d, length(count))), day)))
  running <- apply(matrix(daily, nrow = length(dates)), 2, cumsum)
  running <- matrix(running, nrow = length(dates))
  best <- dispersion_grid[max.col(running, ties.method = "first")]
  best[cumsum(as.vector(table(day))) < min_dispersion_rows] <- 0
  tibble(date = dates, before = lag(best, default = 0), through = best)
}

# ---- Accuracy ----------------------------------------------------------------

# One row per projection, method and distribution. The baselines get their own
# fitted dispersion too, so the model isn't credited for a better distribution.
to_long <- function(tested) {
  map_dfr(targets, \(target) map_dfr(methods, \(method) {
    # Pulled out first: inside tibble() these names would mean its new columns.
    projected <- pmax(tested[[paste0(method, "_", target)]], mean_floor)
    observed <- tested[[target]]
    fitted <- fit_dispersion(tested$date, observed, projected)
    place <- match(tested$date, fitted$date)
    map_dfr(distributions, \(distribution) {
      nb <- distribution == "neg_binomial"
      tibble(
        season = tested$season, date = tested$date, match_id = tested$match_id, target = target, method = method, distribution = distribution,
        mean = projected, actual = observed,
        dispersion = if (nb) fitted$before[place] else 0,
        dispersion_through = if (nb) fitted$through[place] else 0
      )
    })
  })) |>
    mutate(
      abs_error = abs(actual - mean),
      # How surprised the distribution is by the actual count.
      count_log_loss = -log_chance(actual, mean, dispersion),
      log_none = log_chance(rep(0, n()), mean, dispersion),
      any_log_loss = -if_else(actual > 0, log(-expm1(log_none)), log_none)
    )
}

# Average difference between two sets of rows for the same projections, with a
# 95% range. Players in one match aren't independent, so the range is worked out
# from match totals.
paired_difference <- function(rows, reference, suffix) {
  map(c("abs_error", "count_log_loss", "any_log_loss"), \(measure) {
    diff <- rows[[measure]] - reference[[measure]]
    by_match <- tapply(diff - mean(diff), rows$match_id, sum)
    se <- sqrt(sum(by_match^2)) / length(diff)
    set_names(
      tibble(mean(diff), mean(diff) - 1.96 * se, mean(diff) + 1.96 * se),
      paste0(measure, c("_diff", "_low", "_high"), suffix)
    )
  }) |>
    list_cbind()
}

measure_accuracy <- function(long) {
  pieces <- split(long, list(long$season, long$target, long$method, long$distribution), drop = TRUE)
  piece <- \(season, target, method, distribution) pieces[[paste(season, target, method, distribution, sep = ".")]]
  long |>
    group_by(season, target, method, distribution) |>
    summarise(
      projections = n(), actual_mean = mean(actual), projected_mean = mean(mean),
      dispersion = dispersion_through[which.max(date)], # after the season's last date
      mae = mean(abs_error), count_log_loss = mean(count_log_loss), any_log_loss = mean(any_log_loss), .groups = "drop"
    ) |>
    mutate(differences = pmap(list(season, target, method, distribution), \(season, target, method, distribution) {
      rows <- piece(season, target, method, distribution) # same row order in every piece
      bind_cols(
        if (method != "model") paired_difference(rows, piece(season, target, "model", distribution), "_vs_model"),
        if (distribution != "poisson") paired_difference(rows, piece(season, target, method, "poisson"), "_vs_poisson")
      )
    })) |>
    unnest(differences, keep_empty = TRUE) |>
    mutate(across(where(is.double), \(v) round(v, 4))) |>
    arrange(season, target, match(distribution, distributions), match(method, methods))
}

with_chances <- function(long) {
  map_dfr(1:2, \(n_shots) {
    long |>
      filter(startsWith(method, "model")) |>
      mutate(at_least = n_shots, chance = chance_at_least(n_shots, mean, dispersion), happened = actual >= n_shots)
  })
}

# Ten equal-sized groups by projected chance, against how often it happened.
measure_calibration <- function(chances) {
  chances |>
    group_by(season, target, method, distribution, at_least) |>
    mutate(bin = ntile(chance, 10)) |>
    group_by(season, target, method, distribution, at_least, bin) |>
    summarise(projections = n(), projected = round(mean(chance), 4), actual = round(mean(happened), 4), .groups = "drop")
}

# Chances near 50%, 70% and 90%. Changing the distribution moves projections
# between buckets, so before and after don't hold the same player-matches.
measure_buckets <- function(chances) {
  map_dfr(bucket_centres, \(centre) {
    chances |>
      filter(chance >= centre - bucket_half_width, chance < centre + bucket_half_width) |>
      group_by(season, target, method, distribution, at_least) |>
      summarise(bucket = centre, projections = n(), times_happened = sum(happened), projected = round(mean(chance), 4), actual = round(mean(happened), 4), .groups = "drop")
  }) |>
    arrange(season, target, method, desc(distribution), at_least, bucket)
}

# ---- Run ---------------------------------------------------------------------

run_shot_props <- function() {
  all_rows <- read_shot_rows() |>
    add_next_match() |>
    add_projections() |>
    filter(prior_matches >= min_prior_matches, !is.na(expected_minutes))
  tested <- filter(all_rows, match_id != "next")

  history <- tested |>
    transmute(season, league, date, match_id, player_id, player_name, team, opponent, is_home, role,
      expected_minutes = round(expected_minutes, 1), minutes,
      projected_shots = round(model_shots, 3), projected_shots_lineup_known = round(model_lineup_known_shots, 3), shots,
      projected_on_target = round(model_shots_on_target, 3),
      projected_on_target_lineup_known = round(model_lineup_known_shots_on_target, 3), shots_on_target
    )

  long <- to_long(tested)
  # For the next match: the dispersion after the last tested date of that season,
  # so an old season's table never borrows from a later one.
  latest <- long |>
    filter(method == "model", distribution == "neg_binomial") |>
    group_by(season, target) |>
    summarise(dispersion = dispersion_through[which.max(date)], .groups = "drop") |>
    pivot_wider(names_from = target, values_from = dispersion, names_prefix = "dispersion_")

  projections <- all_rows |>
    filter(match_id == "next") |>
    left_join(latest, by = "season") |>
    mutate(across(starts_with("dispersion_"), \(d) coalesce(d, 0))) |>
    transmute(season, league, player_id, player_name, team,
      position_group = na_if(known_group, "none"), last_match, appearances = prior_matches, starts = start_n,
      shots_per_90 = round(rate_shots, 2), on_target_per_90 = round(rate_shots_on_target, 2),
      expected_minutes = round(expected_minutes, 0),
      projected_shots = round(model_shots, 2), projected_on_target = round(model_shots_on_target, 2),
      chance_1_shot = round(chance_at_least(1, model_shots, dispersion_shots), 3),
      chance_2_shots = round(chance_at_least(2, model_shots, dispersion_shots), 3),
      chance_1_on_target = round(chance_at_least(1, model_shots_on_target, dispersion_shots_on_target), 3),
      minutes_if_start = round(minutes_if_start, 0),
      projected_shots_if_start = round(rate_shots * minutes_if_start / 90, 2),
      projected_on_target_if_start = round(rate_shots_on_target * minutes_if_start / 90, 2)
    ) |>
    arrange(desc(season), desc(projected_shots))

  accuracy <- measure_accuracy(long)
  chances <- with_chances(long)
  write_player_csv(projections, "shot_projections.csv")
  write_player_csv(history, "shot_projection_history.csv")
  write_player_csv(accuracy, "shot_accuracy.csv")
  write_player_csv(measure_calibration(chances), "shot_calibration.csv")
  write_player_csv(measure_buckets(chances), "shot_buckets.csv")
  invisible(accuracy)
}

if (sys.nframe() == 0) print(as.data.frame(run_shot_props()))
