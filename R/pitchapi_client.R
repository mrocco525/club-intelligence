# PitchAPI client: cached GETs with a call counter shared with soccer-match-model.
#
# PITCH_API_KEY is read from the user-level .Renviron and only ever sent in the
# X-API-KEY header. It is never printed or written to disk.

library(httr2)
library(jsonlite)

pitch_base_url <- "https://api.pitchapi.dev/v1"

get_pitch_key <- function() {
  # R reads a .Renviron in the working directory instead of the user one, so
  # load the user file explicitly.
  user_renviron <- path.expand("~/.Renviron")
  if (file.exists(user_renviron)) readRenviron(user_renviron)
  key <- Sys.getenv("PITCH_API_KEY")
  if (!nzchar(key)) stop("PITCH_API_KEY is not set in the user .Renviron")
  key
}

# ---- Shared call counter -----------------------------------------------------
# One row per day: date, calls. Same format and same local date as the
# soccer-match-model client, so either project can read the other's count.

read_call_log <- function() {
  if (!file.exists(call_counter_path)) {
    return(data.frame(date = character(), calls = numeric()))
  }
  read.csv(call_counter_path, stringsAsFactors = FALSE)
}

read_calls_today <- function() {
  log <- read_call_log()
  sum(log$calls[log$date == as.character(Sys.Date())])
}

add_call <- function() {
  log <- read_call_log()
  today <- as.character(Sys.Date())
  if (today %in% log$date) {
    log$calls[log$date == today] <- log$calls[log$date == today] + 1
  } else {
    log <- rbind(log, data.frame(date = today, calls = 1))
  }
  ensure_dir(dirname(call_counter_path))
  write.csv(log, call_counter_path, row.names = FALSE)
}

# Raised when no more calls should be made today. It has its own class so the
# fetch script can stop cleanly instead of treating it as a failure.
stop_fetching <- function(msg) {
  stop(structure(class = c("fetch_stopped", "error", "condition"), list(message = msg, call = NULL)))
}

# ---- Cached GET --------------------------------------------------------------
# Saves the raw body to cache_file and returns "cached", "fetched" or
# "missing". A 404 is saved as <cache_file>.err so it isn't asked for again.
# Anything else (bad key, plan limit, quota, outage) stops the run and is not
# cached, because it may work later.

pitch_fetch <- function(path, query = list(), cache_file, max_tries = 4) {
  err_file <- paste0(cache_file, ".err")
  if (file.exists(cache_file)) {
    return("cached")
  }
  if (file.exists(err_file)) {
    return("missing")
  }

  req <- request(pitch_base_url) |>
    req_url_path_append(sub("^/", "", path)) |>
    req_url_query(!!!query) |>
    req_headers(`X-API-KEY` = get_pitch_key(), Accept = "application/json", .redact = "X-API-KEY") |>
    req_user_agent("club-intelligence/0.2") |>
    # The API allows 600 calls a minute; 8 a second stays under it.
    req_throttle(rate = 8) |>
    req_error(is_error = \(r) FALSE) |>
    req_timeout(60)

  # Retries are done here, not with req_retry(), so every attempt is counted.
  for (attempt in seq_len(max_tries)) {
    if (read_calls_today() >= daily_call_cap) {
      stop_fetching(sprintf("Daily cap of %d calls reached.", daily_call_cap))
    }
    add_call()
    resp <- tryCatch(req_perform(req), httr2_failure = \(e) NULL) # NULL = no connection or timeout
    status <- if (is.null(resp)) 0 else resp_status(resp)
    if (!status %in% c(0, 429, 500, 502, 503, 504)) break
    wait <- 2^attempt
    if (status == 429) {
      retry_after <- suppressWarnings(as.numeric(resp_header(resp, "Retry-After", "0")))
      # A long wait means the daily quota is gone, not the per-minute limit.
      if (!is.na(retry_after) && retry_after > 120) stop_fetching("PitchAPI says the daily quota is used up.")
      wait <- max(wait, retry_after, na.rm = TRUE)
    }
    if (attempt < max_tries) Sys.sleep(wait)
  }

  ensure_dir(dirname(cache_file))
  if (status == 200) {
    body <- resp_body_raw(resp)
    if (is.null(fromJSON(rawToChar(body), simplifyVector = FALSE)$data)) {
      stop_fetching(sprintf("%s returned 200 without data.", path))
    }
    # Write then rename, so an interrupted run can't leave half a file that
    # later counts as cached.
    part_file <- paste0(cache_file, ".part")
    writeBin(body, part_file)
    file.rename(part_file, cache_file)
    return("fetched")
  }
  if (status == 404) {
    writeBin(resp_body_raw(resp), err_file)
    return("missing")
  }
  stop_fetching(sprintf("%s returned HTTP %d.", path, status))
}

# ---- Match lists -------------------------------------------------------------

# Newest cached match list for a league-season, from either project.
latest_match_list <- function(league, season) {
  dirs <- c(
    file.path(soccer_dir, "data", "raw", league, "match_lists"),
    file.path("data", "raw", "match_lists", league)
  )
  pattern <- paste0("^matches_", season_tag(season), ".*\\.json$")
  files <- list.files(dirs, pattern = pattern, full.names = TRUE)
  if (length(files) == 0) {
    return(NA_character_)
  }
  files[order(basename(files), decreasing = TRUE)][1] # the name ends in the date
}

# Past seasons never change. The season in progress needs a list from today,
# or matches played since the last download would be skipped.
ensure_match_list <- function(league, season) {
  file <- latest_match_list(league, season)
  fresh <- season != current_season || grepl(as.character(Sys.Date()), basename(file), fixed = TRUE)
  if (!is.na(file) && fresh) {
    return(file)
  }
  suffix <- if (season == current_season) paste0("_", Sys.Date()) else ""
  new_file <- file.path("data", "raw", "match_lists", league, sprintf("matches_%s%s.json", season_tag(season), suffix))
  league_id <- leagues$pitchapi_league_id[leagues$league == league]
  status <- pitch_fetch(sprintf("/leagues/%s/matches", league_id), list(season = season, status = "all"), new_file)
  if (status == "missing") stop("No match list for ", league, " ", season)
  new_file
}

# Windows file names ignore case but PitchAPI ids don't, so two ids that differ
# only in case would share a cache file. Those get a suffix spelling out their
# case (1 = upper-case letter). Same rule as soccer-match-model.
case_safe_stem <- function(ids) {
  lower <- tolower(ids)
  clash <- lower %in% lower[duplicated(lower)]
  mask <- vapply(strsplit(ids, ""), \(ch) paste(as.integer(ch %in% LETTERS), collapse = ""), character(1))
  ifelse(clash, paste0(ids, "_case", mask), ids)
}

# One row per finished match. Awarded results are left out: they were decided
# off the pitch and have no player data. Stems use the full fixture list, so
# they don't change as a season goes on.
read_match_list <- function(file, league, season) {
  items <- fromJSON(file, simplifyVector = FALSE)$data$matches
  get_chr <- function(...) vapply(items, \(m) as.character(purrr::pluck(m, ..., .default = NA)), character(1))
  out <- data.frame(
    league = league, season = season, match_id = get_chr("id"), date = as.Date(get_chr("date")),
    status = get_chr("status"), home_team_id = get_chr("home_team", "id"), home_team = get_chr("home_team", "name"),
    away_team_id = get_chr("away_team", "id"), away_team = get_chr("away_team", "name"), stringsAsFactors = FALSE
  )
  out$stem <- case_safe_stem(out$match_id)
  out[out$status == "finished", ]
}
