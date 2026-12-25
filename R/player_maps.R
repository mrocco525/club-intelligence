# Style maps: place players with similar per-90 numbers near each other, and
# group them into roles, separately for each position group.
#
# Usage (from the project root): Rscript R/player_maps.R
# Reads player_season.csv (900+ minutes, flagged minutes already excluded).
# Writes to data/processed/players/:
#   player_map.csv          one row per player: coordinates, role, top-3 stats
#   player_roles.csv        one row per role: size and what defines it
#   player_map_quality.csv  one row per position group and k: silhouette etc.
#   player_role_stability.csv  how many players keep their role from the season before
#
# The map and the roles come from the main season only (main_season in config.R).
# Players from other seasons are then placed on that map and given the nearest
# role, so a role means the same thing in every season, and the stability check
# isn't helped by the earlier season having shaped the roles.

source("R/player_features.R")

k_range <- 2:6
# k is the best silhouette among 3 to 6. Two roles usually score higher, but
# they only split players who create a lot from those who don't, which the map's
# x-axis already shows. k = 2 is still reported in the quality file.
min_roles <- 3
min_role_size <- 8 # a "role" of a handful of players is just outliers
min_players <- 30 # below this a group is too small to split into roles
cluster_variance <- 0.8 # share of the variance kept for clustering

# "Take-ons +2.1; Crosses +1.8; Passes -1.5": the stats furthest from average.
top_stats_text <- function(z, labels, n = 3) {
  top <- order(-abs(z))[seq_len(n)]
  paste(sprintf("%s %+.1f", labels[top], z[top]), collapse = "; ")
}

# PCA directions are arbitrary, so a rerun could mirror the map. Fix the sign by
# making the largest loading positive.
fix_signs <- function(pca) {
  flip <- apply(pca$rotation, 2, \(v) sign(v[which.max(abs(v))]))
  pca$rotation <- sweep(pca$rotation, 2, flip, "*")
  pca$x <- sweep(pca$x, 2, flip, "*")
  pca
}

# The stats at each end of an axis, for the chart's axis titles.
axis_ends <- function(loadings, labels) {
  high <- order(-loadings)[1:3]
  low <- order(loadings)[1:3]
  c(
    high = paste(labels[high][loadings[high] > 0.1], collapse = ", "),
    low = paste(labels[low][loadings[low] < -0.1], collapse = ", ")
  )
}

# Name roles from the traits with the highest average score. A role that is
# above average at nothing is named for that instead. Repeats get a further
# trait until every name in the group is different.
name_roles <- function(centres, features) {
  traits <- apply(centres, 1, \(z) unique(features$trait[order(-z)][sort(z, decreasing = TRUE) > 0.25]), simplify = FALSE)
  make_name <- function(t, n) {
    if (length(t) == 0) {
      return("Low involvement")
    }
    text <- paste(head(t, n), collapse = " / ")
    paste0(toupper(substr(text, 1, 1)), substr(text, 2, nchar(text)))
  }
  for (n in 2:5) {
    roles <- map_chr(traits, make_name, n = n)
    if (!anyDuplicated(roles)) break
  }
  make.unique(roles, sep = " ")
}

# Number of the closest role centre for each row.
nearest_role <- function(scores, centres) {
  distances <- sapply(seq_len(nrow(centres)), \(i) rowSums(sweep(scores, 2, centres[i, ])^2))
  max.col(-matrix(distances, nrow = nrow(scores)), ties.method = "first")
}

map_group <- function(all_players, group, main) {
  all_players <- filter(all_players, main_position_group == group)
  in_main <- all_players$season == main
  players <- all_players[in_main, ]
  if (nrow(players) < min_players) {
    message(sprintf("%s: only %d players in %s, skipped", group, nrow(players), main))
    return(NULL)
  }
  features <- features_for(group)
  all_z <- standardise_group(all_players, features) # within each season
  z <- all_z[in_main, , drop = FALSE]
  pca <- fix_signs(prcomp(z, center = TRUE, scale. = FALSE))
  explained <- pca$sdev^2 / sum(pca$sdev^2)

  # Cluster on enough components to keep 80% of the variance, not only the two
  # that are drawn. This drops noise but keeps real differences that don't show
  # on the map, so roles can overlap there.
  n_pc <- which(cumsum(explained) >= cluster_variance)[1]
  scores <- pca$x[, seq_len(n_pc), drop = FALSE]
  distances <- dist(scores)
  fits <- map(k_range, \(k) {
    set.seed(1) # k-means starts at random; this makes reruns identical
    kmeans(scores, centers = k, nstart = 50, iter.max = 100)
  })
  sil <- map_dbl(fits, \(f) mean(cluster::silhouette(f$cluster, distances)[, "sil_width"]))
  smallest <- map_int(fits, \(f) min(f$size))
  allowed <- k_range >= min_roles & smallest >= min_role_size
  if (!any(allowed)) allowed <- k_range == min_roles
  best <- which(allowed)[which.max(sil[allowed])]
  fit <- fits[[best]]

  # Number the roles by size so the order (and the chart colours) is stable.
  cluster <- match(fit$cluster, order(-tabulate(fit$cluster)))
  centres <- t(sapply(seq_len(k_range[best]), \(i) colMeans(z[cluster == i, , drop = FALSE])))
  roles <- name_roles(centres, features)
  # The player closest to the middle of each role, as an example.
  typical <- map_chr(seq_along(roles), \(i) {
    members <- which(cluster == i)
    middle <- colMeans(scores[members, , drop = FALSE])
    players$player_name[members[which.min(rowSums(sweep(scores[members, , drop = FALSE], 2, middle)^2))]]
  })
  # Place every season on the main season's map.
  all_scores <- sweep(all_z, 2, pca$center) %*% pca$rotation
  role_centres <- t(sapply(seq_along(roles), \(i) colMeans(scores[cluster == i, , drop = FALSE])))
  all_cluster <- nearest_role(all_scores[, seq_len(n_pc), drop = FALSE], role_centres)
  all_cluster[in_main] <- cluster

  x_axis <- axis_ends(pca$rotation[, 1], features$label)
  y_axis <- axis_ends(pca$rotation[, 2], features$label)

  list(
    map = all_players |>
      transmute(
        season, league,
        position_group = group, player_id, player_name, team, minutes, main_position_share,
        x = round(all_scores[, 1], 3), y = round(all_scores[, 2], 3), role_number = all_cluster, role = roles[all_cluster],
        top_stats = apply(all_z, 1, top_stats_text, labels = features$label)
      ),
    roles = tibble(
      position_group = group, role_number = seq_along(roles), role = roles, players = tabulate(cluster),
      defining_stats = apply(centres, 1, top_stats_text, labels = features$label, n = 5),
      typical_player = typical
    ),
    quality = tibble(
      position_group = group, main_season = main, players = nrow(players), k = k_range, silhouette = round(sil, 3), smallest_role = smallest, chosen = k == k_range[best],
      components_used = n_pc, pc1_variance = round(explained[1], 3), pc2_variance = round(explained[2], 3),
      x_high = x_axis["high"], x_low = x_axis["low"], y_high = y_axis["high"], y_low = y_axis["low"]
    )
  )
}

# Of the players with 900+ minutes in both seasons, how many keep their role?
# Someone whose position changed can't be compared, because roles belong to a
# position. chance_kept is what shuffling the roles within a position would give.
measure_role_stability <- function(player_map, main, earlier) {
  one_row <- \(s) player_map |>
    filter(season == s) |>
    arrange(desc(minutes)) |>
    distinct(player_id, .keep_all = TRUE) # two rows = played in two leagues
  both <- inner_join(one_row(main), one_row(earlier), by = "player_id", suffix = c("", "_before"))
  if (nrow(both) == 0) {
    return(tibble())
  }
  summarise_group <- \(d) {
    same <- filter(d, position_group == position_group_before)
    kept <- same$role_number == same$role_number_before
    chance <- same |>
      group_by(position_group) |>
      mutate(p = map_dbl(role_number, \(r) mean(role_number_before == r))) |>
      pull(p)
    tibble(
      main_season = main, earlier_season = earlier, players_in_both = nrow(d), same_position = nrow(same),
      kept_role = sum(kept), kept_share = round(mean(kept), 3), chance_kept = round(mean(chance), 3)
    )
  }
  bind_rows(
    both |> group_by(position_group) |> group_modify(\(d, key) summarise_group(mutate(d, position_group = key$position_group))) |> ungroup(),
    summarise_group(both) |> mutate(position_group = "all", .before = 1)
  )
}

run_player_maps <- function(main = main_season, earlier = stability_season) {
  players <- read_player_season()
  if (!main %in% players$season) stop("No players for the main season ", main, ". Fetch it, or change main_season in R/config.R.")
  parts <- compact(map(position_groups, \(g) map_group(players, g, main)))
  stability <- measure_role_stability(map_dfr(parts, "map"), main, earlier)
  write_player_csv(stability, "player_role_stability.csv")
  write_player_csv(map_dfr(parts, "map"), "player_map.csv")
  write_player_csv(map_dfr(parts, "roles"), "player_roles.csv")
  write_player_csv(map_dfr(parts, "quality"), "player_map_quality.csv")
  invisible(stability)
}

if (sys.nframe() == 0) print(as.data.frame(run_player_maps()))
