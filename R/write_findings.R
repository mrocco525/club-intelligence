# Write docs/player_findings.md, docs/shot_count_check.md and the README's key
# findings (the part between its findings:start and findings:end marks) from the output CSVs,
# so their numbers can't go stale.
#
# Usage (from the project root):
#   Rscript R/write_findings.R           rewrite the documents
#   Rscript R/write_findings.R --check   change nothing, fail if one is out of date
#
# Edit the words in docs/<name>.template.md, never in the .md itself.
# Each {{name}} there is filled from finding_values() below. Sentences that make
# a claim ("last-5 is the weakest") are backed by finding_claims(): if new data
# stops supporting one, this script stops and names the sentence to rewrite.

source("R/player_features.R")

finding_documents <- c("player_findings", "shot_count_check", "readme_findings")
findings_path <- function(document) if (document == "readme_findings") "README.md" else file.path("docs", paste0(document, ".md"))
template_path <- function(document) file.path("docs", paste0(document, ".template.md"))

position_names <- c(
  GK = "Goalkeepers", CB = "Centre-backs", FB = "Full-backs and wing-backs", `DM/CM` = "Central midfielders",
  AM = "Attacking midfielders", W = "Wingers", ST = "Strikers"
)
league_names <- c(
  premier_league = "Premier League", laliga = "LaLiga", serie_a = "Serie A", bundesliga = "Bundesliga", ligue_1 = "Ligue 1"
)
method_names <- c(
  model = "**Model**", model_lineup_known = "Model, start or bench known",
  season_average = "Season average", last_5_average = "Last-5 average"
)

pct <- function(x) sprintf("%.0f%%", 100 * x)
num <- function(x, digits = 3) sprintf("%.*f", digits, x)
big <- function(x) format(x, big.mark = ",", trim = TRUE)
season_label <- function(season) sub("/20", "/", season) # "2025/2026" -> "2025/26"
range_text <- function(x, f) if (f(min(x)) == f(max(x))) f(min(x)) else paste(f(min(x)), "to", f(max(x)))

md_table <- function(df) {
  row <- \(cells) paste0("| ", paste(cells, collapse = " | "), " |")
  paste(c(row(names(df)), row(rep("---", ncol(df))), pmap_chr(df, \(...) row(c(...)))), collapse = "\n")
}

read_outputs <- function() {
  files <- c(
    "player_match", "lineups", "player_season", "player_map", "player_map_quality", "player_role_stability",
    "player_similarity", "player_similarity_check", "shot_accuracy", "shot_calibration", "shot_buckets", "shot_count_check"
  )
  set_names(files) |>
    map(\(f) read_csv(file.path(processed_players_dir, paste0(f, ".csv")), show_col_types = FALSE, guess_max = 2e5))
}

# Share of full-backs in the most defensive role (the fewest shot-creating
# actions in the main season), by season and league.
defensive_full_backs <- function(d) {
  fb <- d$player_map |>
    filter(position_group == "FB") |>
    left_join(select(d$player_season, season, league, player_id, sca_p90), by = c("season", "league", "player_id"))
  most_defensive <- fb |> # not called `role`: that is a column here
    filter(season == main_season) |>
    group_by(role_number) |>
    summarise(sca = mean(sca_p90), .groups = "drop") |>
    slice_min(sca, n = 1, with_ties = FALSE) |>
    pull(role_number)
  fb |>
    group_by(season, league) |>
    summarise(share = mean(role_number == most_defensive), .groups = "drop")
}

# Before (Poisson) and after (negative binomial) for one target, every season.
accuracy_before_after <- function(d, wanted) {
  d$shot_accuracy |>
    filter(target == wanted) |>
    select(season, method, distribution, mae, count_log_loss, any_log_loss) |>
    pivot_wider(names_from = distribution, values_from = c(count_log_loss, any_log_loss)) |>
    transmute(
      Season = season_label(season), Method = unname(method_names[method]), `MAE (same before and after)` = num(mae),
      `Log loss (count), before` = num(count_log_loss_poisson), after = num(count_log_loss_neg_binomial),
      `Log loss (1+), before` = num(any_log_loss_poisson), `after ` = num(any_log_loss_neg_binomial)
    )
}

pooled_buckets <- function(d) {
  d$shot_buckets |>
    filter(method == "model", at_least == 1) |>
    group_by(target, bucket, distribution) |>
    summarise(projected = weighted.mean(projected, projections), actual = sum(times_happened) / sum(projections), n = sum(projections), .groups = "drop")
}

finding_values <- function(d) {
  seasons <- sort(unique(d$player_season$season))
  check <- filter(d$player_similarity_check, season == main_season)
  chosen <- filter(d$player_map_quality, chosen)
  two_roles <- filter(d$player_map_quality, k == 2)
  stability <- d$player_role_stability
  overall <- filter(stability, position_group == "all")
  model <- filter(d$shot_accuracy, method == "model", target == "shots")
  main_shots <- filter(d$shot_accuracy, season == main_season, target == "shots", distribution == "neg_binomial")
  loss <- set_names(main_shots$count_log_loss, main_shots$method)
  main_model <- filter(model, season == main_season)
  before <- filter(main_model, distribution == "poisson")
  after <- filter(main_model, distribution == "neg_binomial")
  low_bin <- d$shot_calibration |> filter(season == main_season, method == "model", target == "shots", at_least == 1, bin == 1)
  shots_per_match <- d$player_match |>
    group_by(season) |>
    summarise(shots = sum(shots) / n_distinct(match_id), xg = sum(xg) / n_distinct(match_id), .groups = "drop")
  per_match <- \(s, col) shots_per_match[[col]][shots_per_match$season == s]
  same_league <- d$player_similarity |> filter(season == main_season, rank == 1)
  missing_matches <- d$lineups |>
    distinct(season, league, match_id) |>
    anti_join(d$player_match, by = "match_id")
  bad_rows <- d$player_match$minutes_flag != "ok"

  closest <- function(name) {
    rows <- d$player_similarity |>
      filter(season == main_season, player_name == name, rank <= 3) |>
      arrange(rank)
    if (nrow(rows) != 3) stop("No single set of matches for ", name, " in ", main_season, ". Change the examples in R/write_findings.R.")
    sprintf("- **%s:** %s", name, paste(sprintf("%s (%s)", rows$similar_player, num(rows$similarity, 2)), collapse = ", "))
  }

  fb <- defensive_full_backs(d)
  fb_table <- fb |>
    mutate(share = pct(share), season = season_label(season)) |>
    pivot_wider(names_from = season, values_from = share) |>
    arrange(match(league, names(league_names))) |>
    mutate(league = unname(league_names[league])) |>
    rename(League = league)

  bucket_table <- pooled_buckets(d) |>
    pivot_wider(names_from = distribution, values_from = c(projected, actual, n)) |>
    # A handful of player-matches says nothing about calibration.
    mutate(across(starts_with("actual_"), \(a) ifelse(is.na(a), "none", pct(a)))) |>
    transmute(
      `Projected chance` = paste("about", pct(bucket)), Of = if_else(target == "shots", "1+ shot", "1+ on target"),
      `Happened, before` = paste0(actual_poisson, " (", big(coalesce(n_poisson, 0)), ")"),
      `Happened, after` = paste0(actual_neg_binomial, " (", big(coalesce(n_neg_binomial, 0)), ")")
    )

  list(
    main_season = season_label(main_season), earlier_season = season_label(stability_season),
    first_season = season_label(min(seasons)), last_season = season_label(max(seasons)),
    player_seasons = big(nrow(d$player_season)), main_players = big(sum(d$player_season$season == main_season)),
    projections = big(sum(model$projections[model$distribution == "poisson"])),
    last_match = format(as.Date(max(d$player_match$date)), "%d %B %Y"),
    role_range = range_text(chosen$k, as.character), silhouette_range = range_text(chosen$silhouette, \(x) num(x, 2)),
    role_table = md_table(chosen |> left_join(select(two_roles, position_group, two = silhouette), by = "position_group") |>
      transmute(Position = unname(position_names[position_group]), Players = players, Roles = k, Silhouette = num(silhouette, 2), `Silhouette with 2 roles` = num(two, 2))),
    kept_share = pct(overall$kept_share), kept = big(overall$kept_role), same_position = big(overall$same_position),
    chance_kept = pct(overall$chance_kept), in_both = big(overall$players_in_both),
    changed_position = big(overall$players_in_both - overall$same_position),
    am_both = filter(stability, position_group == "AM")$players_in_both, am_same = filter(stability, position_group == "AM")$same_position,
    stability_table = md_table(stability |> filter(position_group != "all") |> arrange(desc(kept_share)) |>
      transmute(Position = unname(position_names[position_group]), `Players compared` = same_position, `Kept role` = kept_role, Share = pct(kept_share), `By chance` = pct(chance_kept))),
    full_back_table = md_table(fb_table),
    similarity_table = md_table(check |> arrange(desc(top_10)) |>
      transmute(Position = unname(position_names[position_group]), `Own other half in top 10` = pct(top_10), `By chance` = pct(chance_top_10))),
    other_league = pct(mean(same_league$league != same_league$similar_league)),
    similar_examples = paste(map_chr(c("Lamine Yamal", "Pedri", "Alisson Becker"), closest), collapse = "\n"),
    haaland_match = same_league$similar_player[same_league$player_name == "Erling Haaland"],
    haaland_similarity = num(same_league$similarity[same_league$player_name == "Erling Haaland"], 2),
    shots_table = md_table(accuracy_before_after(d, "shots")), on_target_table = md_table(accuracy_before_after(d, "shots_on_target")),
    bucket_table = md_table(bucket_table),
    happened_70 = pct(with(pooled_buckets(d), actual[target == "shots" & bucket == 0.7 & distribution == "neg_binomial"])),
    dispersion = num(after$dispersion, 2), nb_gain = sprintf("%.1f%%", 100 * (1 - after$count_log_loss / before$count_log_loss)),
    model_gain = sprintf("%.1f%%", 100 * (1 - loss[["model"]] / loss[["season_average"]])),
    lineup_gain = sprintf("%.1f%%", 100 * (1 - loss[["model_lineup_known"]] / loss[["model"]])),
    low_projected = pct(low_bin$projected[low_bin$distribution == "neg_binomial"]), low_actual = pct(low_bin$actual[low_bin$distribution == "neg_binomial"]),
    last_xg = num(per_match(max(seasons), "xg"), 2), main_xg = num(per_match(main_season, "xg"), 2),
    last_season_players = big(sum(d$player_season$season == max(seasons))),
    bad_minutes = big(sum(bad_rows)), player_matches = big(length(bad_rows)),
    no_xag_matches = n_distinct(d$player_match$match_id[d$player_match$xag_missing]),
    missing_matches = nrow(missing_matches), missing_where = paste(unique(paste(league_names[missing_matches$league], season_label(missing_matches$season))), collapse = ", "),
    map_variance = range_text(chosen$pc1_variance + chosen$pc2_variance, pct)
  )
}

# Values for docs/shot_count_check.md.
shot_check_values <- function(d) {
  check <- d$shot_count_check
  newest <- max(check$season)
  whole <- filter(check, period == "season", league == "all")
  row <- \(s) filter(whole, season == s)
  by_league <- filter(check, period == "season", league != "all")
  yearly <- function(rows) {
    rows |> transmute(
      Season = season_label(season), Matches = big(matches), `PitchAPI shots` = num(pitchapi_shots, 1), `Official shots` = num(official_shots, 1), Ratio = num(ratio),
      `Official on target` = num(official_on_target, 1), xG = num(xg, 2), Goals = num(goals, 2), `xG per shot` = num(xg_per_shot)
    )
  }
  wide <- function(rows) {
    rows |>
      transmute(League = league, season = season_label(season), cell) |>
      pivot_wider(names_from = season, values_from = cell) |>
      arrange(match(League, names(league_names))) |>
      mutate(League = unname(league_names[League]))
  }
  list(
    checked_matches = big(sum(whole$matches)), check_first_season = season_label(min(whole$season)),
    shots_rise = pct(row(newest)$pitchapi_shots / row(main_season)$pitchapi_shots - 1), last_ratio = num(row(newest)$ratio),
    ratio_low = num(min(whole$ratio)), ratio_high = num(max(whole$ratio)), last_within_one = pct(row(newest)$within_one),
    last_xg_per_shot = num(row(newest)$xg_per_shot), main_xg_per_shot = num(row(main_season)$xg_per_shot),
    official_last = num(row(newest)$official_shots, 1), official_main = num(row(main_season)$official_shots, 1),
    last_shots = num(row(newest)$pitchapi_shots, 1), main_shots = num(row(main_season)$pitchapi_shots, 1),
    all_table = md_table(yearly(whole)), to_date_table = md_table(yearly(filter(check, period == "to_date", league == "all"))),
    league_table = md_table(wide(mutate(by_league, cell = sprintf("%s (%s)", num(pitchapi_shots, 1), num(ratio, 2))))),
    xg_table = md_table(wide(mutate(by_league, cell = num(xg, 2))))
  )
}

# What the template's sentences say in words, as TRUE/FALSE checks.
finding_claims <- function(d) {
  acc <- d$shot_accuracy
  nb <- filter(acc, distribution == "neg_binomial")
  others <- filter(acc, method != "model")
  wide <- nb |>
    select(season, target, method, mae, count_log_loss, any_log_loss) |>
    pivot_longer(c(mae, count_log_loss, any_log_loss))
  worst <- wide |>
    group_by(season, target, name) |>
    summarise(worst = method[which.max(value)], .groups = "drop")
  season_avg <- filter(nb, method == "season_average")
  lineup <- filter(nb, method == "model_lineup_known")
  chosen <- filter(d$player_map_quality, chosen)
  outfield <- d$player_map_quality |> filter(position_group != "GK")
  stability <- d$player_role_stability
  check <- filter(d$player_similarity_check, season == main_season)
  fb <- defensive_full_backs(d)
  # Only buckets with enough player-matches in both versions to mean something.
  gaps <- pooled_buckets(d) |>
    mutate(gap = abs(projected - actual)) |>
    group_by(target, bucket) |>
    filter(min(n) >= 500, n() == 2) |>
    summarise(before = gap[distribution == "poisson"], after = gap[distribution == "neg_binomial"], .groups = "drop")
  main_loss <- nb |>
    filter(season == main_season, target == "shots") |>
    pull(count_log_loss, name = method)
  low <- d$shot_calibration |> filter(method == "model", target == "shots", at_least == 1, bin == 1, distribution == "neg_binomial")
  tie <- filter(season_avg, season %in% c(main_season, stability_season))
  seasons <- sort(unique(d$player_season$season))
  counts <- d$shot_count_check |> filter(period == "season")
  overall <- filter(counts, league == "all")
  to_date <- d$shot_count_check |> filter(period == "to_date", league == "all")
  newest <- overall[overall$season == max(seasons), ]
  main_row <- overall[overall$season == main_season, ]
  shots <- tapply(d$player_match$shots, d$player_match$season, sum) / tapply(d$player_match$match_id, d$player_match$season, n_distinct)

  list(
    "Role separation is weak (silhouette below 0.3 everywhere)" = all(chosen$silhouette < 0.3),
    "For outfield players, two roles separate better" = all(outfield$silhouette[outfield$k == 2] > outfield$silhouette[outfield$chosen]),
    "Every position keeps roles well above chance" = all(stability$kept_share > stability$chance_kept + 0.15),
    "Centre-backs change role most often" = filter(stability, position_group != "all") |> slice_min(kept_share, n = 1) |> pull(position_group) |> identical("CB"),
    "The Premier League has a higher defensive full-back share than the other leagues in the main season" =
      filter(fb, season == main_season) |> slice_max(share, n = 1) |> pull(league) |> identical("premier_league"),
    "LaLiga was ahead of the Premier League the season before" =
      filter(fb, season == stability_season) |> slice_max(share, n = 1) |> pull(league) |> identical("laliga"),
    "Players find their own other half far more often than chance" = all(check$top_10 > 3 * check$chance_top_10),
    "Centre-back matches are the least reliable" = check$position_group[which.min(check$top_10)] == "CB",
    "Most closest matches are in another league" = with(filter(d$player_similarity, season == main_season, rank == 1), mean(league != similar_league)) > 0.5,
    "The new distribution improves the model's log loss in every season, beyond chance, and never hurts another method" =
      all(filter(nb, method == "model")$count_log_loss_high_vs_poisson < 0) &&
        all(filter(nb, method == "model")$any_log_loss_high_vs_poisson < 0) &&
        all(nb$count_log_loss_diff_vs_poisson < 0) && all(nb$any_log_loss_diff_vs_poisson < 0),
    "Chances near 50%, 70% and 90% are closer to reality than before, and within 3 points" = all(gaps$after < gaps$before) && all(gaps$after < 0.03),
    "The lowest chances are still too low" = all(low$actual > low$projected + 0.03),
    "The model beats the season average on log loss in every season, beyond chance" =
      all(season_avg$count_log_loss_low_vs_model > 0) && all(season_avg$any_log_loss_low_vs_model > 0),
    "MAE is a tie with the season average in the two complete seasons" = all(tie$abs_error_low_vs_model <= 0 & tie$abs_error_high_vs_model >= 0),
    "The last-5 average is the worst on every measure" = all(worst$worst == "last_5_average"),
    "Knowing the line-up helps more than the model does" =
      all(lineup$count_log_loss_high_vs_model < 0) &&
        main_loss[["model"]] - main_loss[["model_lineup_known"]] > main_loss[["season_average"]] - main_loss[["model"]],
    "The newest season has more shots per match than the main season" = shots[[max(seasons)]] > 1.05 * shots[[main_season]],
    "The rise is in every league" = {
      per_league <- d$player_match |>
        group_by(season, league) |>
        summarise(shots = sum(shots) / n_distinct(match_id), .groups = "drop") |>
        pivot_wider(names_from = season, values_from = shots)
      all(per_league[[max(seasons)]] > per_league[[main_season]])
    },
    "PitchAPI's shot counts still match the official ones, so the rise is real" =
      nrow(newest) == 1 && all(abs(overall$ratio - 1) < 0.01) && all(abs(counts$ratio[counts$season == max(seasons)] - 1) < 0.01) &&
        newest$official_shots > 1.05 * main_row$official_shots,
    "xG per shot is steady while xG and goals rose" =
      abs(newest$xg_per_shot / main_row$xg_per_shot - 1) < 0.05 && newest$xg > main_row$xg && newest$goals > main_row$goals,
    "The rise also shows at the same point of the season" =
      to_date$pitchapi_shots[to_date$season == max(seasons)] > 1.05 * max(to_date$pitchapi_shots[to_date$season != max(seasons)]),
    "The same MAE before and after" = all(abs(acc$mae[acc$distribution == "poisson"] - acc$mae[acc$distribution == "neg_binomial"]) < 1e-9)
  )
}

fill_template <- function(template, values) {
  used <- unique(unlist(regmatches(template, gregexpr("\\{\\{[a-z0-9_]+\\}\\}", template))))
  used <- gsub("[{}]", "", used)
  unknown <- setdiff(used, names(values))
  if (length(unknown) > 0) stop("The template uses unknown values: ", paste(unknown, collapse = ", "))
  bad <- used[map_lgl(values[used], \(v) length(v) != 1 || is.na(v) || grepl("\\bNA\\b", v))]
  if (length(bad) > 0) stop("No single value for: ", paste(bad, collapse = ", "))
  for (name in used) template <- gsub(paste0("{{", name, "}}"), as.character(values[[name]]), template, fixed = TRUE)
  template
}

read_text <- function(path) paste(readLines(path, encoding = "UTF-8", warn = FALSE), collapse = "\n")

# The README with its generated part replaced.
fill_readme <- function(block) {
  lines <- strsplit(read_text("README.md"), "\n", fixed = TRUE)[[1]]
  first <- grep("<!-- findings:start", lines, fixed = TRUE)
  last <- grep("<!-- findings:end", lines, fixed = TRUE)
  if (length(first) != 1 || length(last) != 1 || last < first) stop("README.md needs one findings:start and one findings:end mark.")
  paste(c(lines[1:first], block, lines[last:length(lines)]), collapse = "\n")
}

build_findings <- function(d = read_outputs()) {
  claims <- finding_claims(d)
  failed <- names(claims)[!map_lgl(claims, isTRUE)]
  if (length(failed) > 0) {
    stop("The data no longer supports these statements. Rewrite them in docs/*.template.md and R/write_findings.R:\n- ", paste(failed, collapse = "\n- "), call. = FALSE)
  }
  # Shots per match come from the shot check in every document, so they agree.
  values <- modifyList(finding_values(d), shot_check_values(d))
  list(
    player_findings = fill_template(read_text(template_path("player_findings")), values),
    readme_findings = fill_readme(fill_template(read_text(template_path("readme_findings")), values)),
    shot_count_check = fill_template(read_text(template_path("shot_count_check")), values)
  )
}

run_write_findings <- function(check_only = FALSE) {
  texts <- map(build_findings(), enc2utf8)
  for (document in finding_documents) {
    path <- findings_path(document)
    if (check_only) {
      if (!file.exists(path) || !identical(enc2utf8(read_text(path)), texts[[document]])) {
        stop(path, " doesn't match the output CSVs. Run: Rscript R/write_findings.R", call. = FALSE)
      }
      message(path, " matches the output CSVs")
    } else {
      con <- file(path, open = "wb")
      writeLines(texts[[document]], con, useBytes = TRUE)
      close(con)
      message(path, " written")
    }
  }
  invisible(texts)
}

if (sys.nframe() == 0) run_write_findings("--check" %in% commandArgs(trailingOnly = TRUE))
