# Download advanced player stats and lineups for every finished Big 5 match.
#
# Usage (from the project root, one or more seasons):
#   Rscript R/fetch_players.R 2024/2025
#   Rscript R/fetch_players.R 2025/2026 2026/2027
#   Rscript R/fetch_players.R 2026/2027 --dry-run    # count what's left, no calls
#
# Responses are cached in data/raw/players/<league>/<season>/<endpoint>/ and
# never downloaded twice, so a stopped run resumes where it left off. The run
# stops when today's calls, counted across both projects, reach the daily cap.

source("R/config.R")
source("R/pitchapi_client.R")

endpoints <- c(advanced_players = "advanced/players", lineups = "lineups")

cache_file_for <- function(match, endpoint) {
  file.path(player_cache_dir(match$league, match$season, endpoint), paste0(match$stem, ".json"))
}

fetch_league_season <- function(league, season, dry_run = FALSE) {
  # A dry run makes no calls, so it uses whatever match list is cached.
  list_file <- if (dry_run) latest_match_list(league, season) else ensure_match_list(league, season)
  if (is.na(list_file)) {
    message(sprintf("%s %s: no cached match list", league, season))
    return(invisible(NULL))
  }
  matches <- read_match_list(list_file, league, season)
  counts <- c(cached = 0, fetched = 0, missing = 0, to_fetch = 0)
  for (i in seq_len(nrow(matches))) {
    for (endpoint in names(endpoints)) {
      file <- cache_file_for(matches[i, ], endpoint)
      if (dry_run) {
        result <- if (file.exists(file)) "cached" else if (file.exists(paste0(file, ".err"))) "missing" else "to_fetch"
      } else {
        result <- pitch_fetch(sprintf("/matches/%s/%s", matches$match_id[i], endpoints[[endpoint]]), cache_file = file)
      }
      counts[result] <- counts[result] + 1
    }
    if (!dry_run && i %% 100 == 0) {
      message(sprintf("  %s %s: %d/%d matches (calls today: %d)", league, season, i, nrow(matches), read_calls_today()))
    }
  }
  message(sprintf(
    "%s %s: %d matches | cached %d, fetched %d, not available %d%s", league, season, nrow(matches),
    counts["cached"], counts["fetched"], counts["missing"], if (dry_run) sprintf(", to fetch %d", counts["to_fetch"]) else ""
  ))
  invisible(counts)
}

run_fetch <- function(seasons, dry_run = FALSE) {
  calls_before <- read_calls_today()
  message(sprintf("Calls today before this run: %d (cap %d)", calls_before, daily_call_cap))
  complete <- tryCatch(
    {
      for (season in seasons) for (league in leagues$league) fetch_league_season(league, season, dry_run)
      TRUE
    },
    fetch_stopped = function(e) {
      message("STOPPED EARLY: ", conditionMessage(e), " Rerun the same command to resume.")
      FALSE
    }
  )
  message(sprintf("Calls this run: %d | calls today: %d", read_calls_today() - calls_before, read_calls_today()))
  complete
}

if (sys.nframe() == 0) {
  args <- commandArgs(trailingOnly = TRUE)
  dry_run <- "--dry-run" %in% args
  seasons <- setdiff(args, "--dry-run")
  # No default season, so calls are never spent on one you didn't ask for.
  if (length(seasons) == 0 || !all(grepl("^\\d{4}/\\d{4}$", seasons))) {
    stop("Give one or more seasons, e.g. Rscript R/fetch_players.R 2024/2025")
  }
  if (!run_fetch(seasons, dry_run)) quit(status = 1)
}
