# Settings shared by the player-data scripts. Run every script from the
# club-intelligence project root.

leagues <- data.frame(
  league = c("laliga", "premier_league", "bundesliga", "serie_a", "ligue_1"),
  pitchapi_league_id = c("l_0ErfuF", "l_4WFCIZ", "l_1Isor4", "l_0ALvwF", "l_3FJFUl"),
  stringsAsFactors = FALSE
)
current_season <- "2026/2027"

# Roles are defined on the latest complete season. The one before it checks
# whether players keep their role from year to year.
main_season <- "2025/2026"
stability_season <- "2024/2025"

# soccer-match-model already caches match lists and builds the shots table.
soccer_dir <- file.path("..", "soccer-match-model")

# The API quota belongs to the key, not to a project, so both projects count
# calls in the same file and stop at the same daily total.
call_counter_path <- file.path(soccer_dir, "data", "raw", "_api_calls.csv")
daily_call_cap <- 12000

raw_players_dir <- file.path("data", "raw", "players")
processed_players_dir <- file.path("data", "processed", "players")
min_season_minutes <- 900

# "2024/2025" -> "2024_2025", safe for folder names
season_tag <- function(season) gsub("/", "_", season)

player_cache_dir <- function(league, season, endpoint) {
  file.path(raw_players_dir, league, season_tag(season), endpoint)
}

ensure_dir <- function(path) {
  if (!dir.exists(path)) dir.create(path, recursive = TRUE)
  invisible(path)
}
