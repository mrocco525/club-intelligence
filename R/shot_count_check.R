# Is the 2026/27 rise in shots real, or did PitchAPI change how it counts?
#
# Usage (from the project root): Rscript R/shot_count_check.R
# Makes no API calls. Compares PitchAPI shots with the official counts from
# football-data.co.uk (HS + AS) match by match, using files soccer-match-model
# already has. Writes one row per league and season, plus "all" leagues, to
#   data/processed/players/shot_count_check.csv
# football-data.co.uk is for private use, so only these averages are saved,
# never its match rows.

source("R/player_features.R")

football_data_codes <- c(laliga = "SP1", premier_league = "E0", bundesliga = "D1", serie_a = "I1", ligue_1 = "F1")

# "D1_2627.csv" -> "2026/2027"
season_from_file <- function(file) {
  code <- sub(".*_(\\d{4})\\.csv$", "\\1", basename(file))
  sprintf("20%s/20%s", substr(code, 1, 2), substr(code, 3, 4))
}

read_official_shots <- function(league) {
  dir <- file.path(soccer_dir, "data", "raw", league, "football_data")
  files <- list.files(dir, pattern = paste0("^", football_data_codes[[league]], "_\\d{4}\\.csv$"), full.names = TRUE)
  map_dfr(files, \(file) {
    read_csv(file, show_col_types = FALSE, col_types = cols(.default = "c"), name_repair = "minimal") |>
      transmute(season = season_from_file(file), fd_home = HomeTeam, fd_away = AwayTeam, official_shots = as.numeric(HS) + as.numeric(AS), official_on_target = as.numeric(HST) + as.numeric(AST)) |>
      filter(!is.na(fd_home))
  })
}

# One row per match that both sources have. Team names differ between them, so
# this reuses the pairing soccer-match-model already made and checked.
read_paired_matches <- function(league) {
  dir <- file.path(soccer_dir, "data", "processed", league)
  pairs <- read_csv(file.path(dir, "odds.csv"), show_col_types = FALSE, guess_max = 1e5) |> select(season, match_id, fd_date, fd_home, fd_away)
  pitch <- read_csv(file.path(dir, "shots.csv"), show_col_types = FALSE, guess_max = 1e6) |>
    filter(!is_own_goal) |>
    group_by(match_id) |>
    summarise(
      # low_xg_shots first: after `xg = ...` the name means the match total.
      low_xg_shots = sum(xg < 0.05, na.rm = TRUE), shots = n(), on_target = sum(is_on_target),
      xg = sum(xg, na.rm = TRUE), goals = sum(event_type == "Goal"), .groups = "drop"
    )
  pairs |>
    inner_join(pitch, by = "match_id") |>
    inner_join(read_official_shots(league), by = c("season", "fd_home", "fd_away"), relationship = "one-to-one") |>
    filter(!is.na(official_shots)) |>
    mutate(league = league)
}

# period "to_date" stops every season at the calendar day the newest one has
# reached, so a part season is compared with the same part of earlier ones.
to_same_day <- function(matches) {
  newest <- max(matches$season)
  days_in <- \(date, season) as.numeric(as.Date(date) - as.Date(paste0(substr(season, 1, 4), "-07-01")))
  reached <- max(days_in(matches$fd_date, matches$season)[matches$season == newest])
  filter(matches, days_in(fd_date, season) <= reached)
}

summarise_shot_counts <- function(matches) {
  # Renamed so that a new average can't replace a column a later line still needs.
  totals <- \(d) d |>
    rename_with(\(n) paste0("m_", n), c(shots, official_shots, on_target, official_on_target, xg, goals)) |>
    summarise(
      matches = n(), pitchapi_shots = mean(m_shots), official_shots = mean(m_official_shots), ratio = sum(m_shots) / sum(m_official_shots),
      same_count = mean(m_shots == m_official_shots), within_one = mean(abs(m_shots - m_official_shots) <= 1),
      pitchapi_on_target = mean(m_on_target), official_on_target = mean(m_official_on_target), xg = mean(m_xg), goals = mean(m_goals),
      xg_per_shot = sum(m_xg) / sum(m_shots), low_xg_share = sum(low_xg_shots) / sum(m_shots), .groups = "drop"
    )
  by_period <- bind_rows(mutate(matches, period = "season"), mutate(to_same_day(matches), period = "to_date"))
  bind_rows(
    by_period |> group_by(period, league, season) |> totals(),
    by_period |> group_by(period, season) |> totals() |> mutate(league = "all")
  ) |>
    select(period, league, season, everything()) |>
    arrange(period, league, season) |>
    mutate(across(where(is.double), \(v) round(v, 4)))
}

run_shot_count_check <- function() {
  needed <- file.path(soccer_dir, "data", c("raw", "processed"), rep(names(football_data_codes), each = 2), c("football_data", "odds.csv"))
  if (!all(file.exists(needed))) {
    message("shot_count_check.csv kept as it is: the football-data.co.uk files aren't in soccer-match-model.")
    return(invisible(NULL))
  }
  out <- summarise_shot_counts(map_dfr(names(football_data_codes), read_paired_matches))
  write_player_csv(out, "shot_count_check.csv")
  invisible(out)
}

if (sys.nframe() == 0) print(as.data.frame(run_shot_count_check()), digits = 3)
