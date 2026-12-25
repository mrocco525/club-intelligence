# Data dictionary: player tables

The tables are in `data/processed/players/`, built by `R/build_players.R` from responses cached by `R/fetch_players.R`. Missing values are empty cells. Seasons are written as `2024/2025`.

## Read this first

- **Position groups are INFERRED.** PitchAPI doesn't document its slot numbers. The groups come from the slot plus the formation, using `R/positions.R`. The evidence is in `player_data_inventory.md`.
- **Minutes include stoppage time.** A full match is about 95, so per-90 rates are about 5% lower than on sites that count a match as 90.
- **Shots on target = on target and not blocked.** PitchAPI's own flag also counts shots blocked by a defender. The fix is applied in soccer-match-model's `shots.csv`, which these tables read, and in `fetch_shots.py`.
- **Missing xAG is empty, never 0.** The API has no xAG, xG chain or xG buildup for 38 matches between 2 and 13 December 2026.
- **18 Bundesliga matches in 2024/25 have no player stats.** They are in `lineups.csv` but not in the other two tables, so some Bundesliga players fall short of 900 minutes because of it. The awarded Union Berlin v Bochum match is left out everywhere.

## player_match.csv: one row per player who appeared in a match

| Column | Meaning |
|---|---|
| league, season, match_id, date | the match (date in UTC) |
| team_id, team, opponent_id, opponent, is_home | the player's team and the opponent |
| player_id, player_name | PitchAPI player |
| role | `starter`, `sub`, or `not_on_sheet` (late change: in the stats but not on the team sheet) |
| formation | the team's kick-off formation |
| position_id | starting slot in the formation; empty for substitutes |
| position_group | **inferred**: `GK`, `CB`, `FB` (includes wing-backs), `DM/CM`, `AM`, `W`, `ST` |
| position_source | `slot_inferred` = from this match's slot; `season_main_inferred` = the group the player started in most that season, used for substitutes; `none` = never started, so no group |
| sub_category | PitchAPI's broad category for substitutes: `GK`, `DEF`, `MID`, `ATT` |
| minutes | minutes played including stoppage time; empty if flagged. **Use this one** |
| minutes_raw | the API's value, unchanged |
| match_minutes | match length including stoppage time (the most minutes by any starter) |
| minutes_flag | `ok`, `missing`, `over_match_length` or `team_total_too_high` (see below) |
| goals, shots, shots_on_target | from the shots feed, own goals excluded. `shots` includes blocked shots |
| xg, npxg, penalties_taken | shot xG, the same without penalties, and penalties taken |
| xag_missing | TRUE when the API has no xAG for the match |
| actions | on-ball actions |
| xt_total, vaep_\*, pv_\* | possession value: expected threat, VAEP, and PitchAPI's own model |
| passes to switches | passing: attempts, `pass_accuracy` (%), progressive passes and distance (m), passes into the box, key passes, assists, through balls, crosses, switches |
| carries to dispossessed | carrying: carries and distance (m), progressive carries and distance, carries into the final third and box, take-ons tried and won, miscontrols, times dispossessed |
| sca, gca, chances_created, second_assists | shot- and goal-creating actions, chances created, the pass before the assist |
| xag, xg_chain, xg_buildup | expected assisted goals; xG of moves the player was in; the same without shots and key passes |
| sca_from_\* | shot-creating actions by type. A type gets a column only if it appears in the data |
| tackles to aerials_won | defending: tackles, interceptions, blocks, clearances, duels won, aerials and aerials won |
| claims to distribution_accuracy | goalkeeping; empty for everyone except starting goalkeepers |

### Minutes flags

A team's minutes should add up to exactly 11 × the match length, or less after a red card. If they add up to more than 5 minutes over, a substitute was given too many.

The data doesn't say which substitute, so every one with more minutes than the excess is flagged. Some flagged rows are therefore correct. In 2024/25, 174 rows are flagged across 87 team-matches, plus 1 row with no minutes.

Flagged rows keep their stats but have empty `minutes`, and they don't count in `player_season.csv`. An error in a team that also had a red card can be missed.

## player_season.csv: per-90 rates for players with at least 900 minutes

One row per player, league and season. A player who moved between Big 5 leagues mid-season needs 900 minutes in one of them (9 players in 2024/25 miss out this way).

| Column | Meaning |
|---|---|
| league, season, player_id, player_name | |
| team, teams | latest team, and every team that season in this league |
| main_position_group | **inferred**: the group with the most starting minutes |
| main_position_share | share of starting minutes in that group |
| second_position_group | the next group, if any |
| matches, starts | appearances and starts that count here |
| matches_excluded | appearances left out because the minutes were flagged |
| minutes | total minutes, including stoppage time |
| minutes_with_xag | minutes from matches that have xAG |
| goals_total, shots_total, xg_total | season totals from the matches that count |
| pass_accuracy, claim_rate, launch_pct, avg_pass_length, distribution_accuracy | season values, weighted by attempts |
| \*_p90 | the player_match stat per 90 minutes |

`xag_p90`, `xg_chain_p90` and `xg_buildup_p90` use only matches that have xAG, for both the total and the minutes.

## lineups.csv: one row per player on a team sheet

Includes substitutes who didn't play.

| Column | Meaning |
|---|---|
| league, season, match_id, date, team_id, team, is_home | the match and team |
| formation, coach | kick-off formation and coach |
| role, slot_order | `starter` or `sub`, and the order on the sheet |
| player_id, player_name, shirt_number, is_captain | |
| position_id | starting slot; empty for substitutes |
| position_group | **inferred**, starters only |
| sub_category | broad category, substitutes only |
| pitch_x, pitch_y | place in the formation, 0 to 1; empty for substitutes. `pitch_y` is wrong for slot 58 in some back-three line-ups, so use `position_id` |

# Analysis tables

Built by `R/player_maps.R`, `R/player_similarity.R` and `R/shot_props.R`, or all at once with `R/run_players.R`. The app reads these.

"Standard deviations" below means distance from the average player in the same position group and season, capped at 3.

## player_map.csv, player_roles.csv, player_map_quality.csv, player_role_stability.csv

The map and roles are worked out from the main season only (`main_season` in `R/config.R`, now 2025/26). Players from other seasons are placed on that map and given the nearest role. Player counts in `player_roles.csv` and `player_map_quality.csv` are for the main season.

| Column | Meaning |
|---|---|
| x, y | place on the map (first two principal components). Compare only within a position group |
| role_number, role | the player's role. Names are written automatically from the role's strongest stats |
| top_stats | the player's three stats furthest from average, in standard deviations |
| defining_stats, typical_player | the role's five stats furthest from average, and the player closest to its middle |
| k, silhouette, chosen | each number of roles tried, how well it separated, and the one used (best of 3 to 6 with at least 8 players per role) |
| components_used | principal components used for clustering (80% of the variance) |
| pc1_variance, pc2_variance | share of the differences shown by each axis |
| x_high, x_low, y_high, y_low | the stats at each end of the axes |
| players_in_both, same_position | stability file: players with 900+ minutes in both seasons, by main-season position, and those who also had that position in the earlier one. `all` = every position together |
| kept_role, kept_share, chance_kept | how many of `same_position` had the same role in both, the share, and what shuffled roles would give |

## player_similarity.csv, player_profiles.csv, player_similarity_check.csv

| Column | Meaning |
|---|---|
| rank, similar_player, similar_team, similar_league, similar_minutes | the ten closest players in the same position group and season, any league |
| similarity | cosine similarity: 1 = same shape of profile, 0 = unrelated, -1 = opposite. Not adjusted for league strength |
| drivers | the three stats that add most to the match, and whether both players are high or low |
| stat, value, percentile | radar stats: the per-90 value, and its percentile within the position group and season |
| top_1, top_10, chance_top_10, median_rank | where a player's own other half-season ranks among everyone's, and what luck would give |

## shot_projections.csv, shot_projection_history.csv

| Column | Meaning |
|---|---|
| shots_per_90, on_target_per_90 | the player's rate so far, pulled towards the position average (equal weight at 450 minutes) |
| expected_minutes | average of the last 5 appearances |
| projected_shots, projected_on_target | rate x expected minutes / 90, if the player appears |
| chance_1_shot, chance_2_shots, chance_1_on_target | chance of at least that many, from a negative binomial distribution |
| minutes_if_start, \*_if_start | the same, given that the player starts |
| last_match | the projection uses matches up to this date |
| \*_lineup_known | history file: the projection once start or bench is known |

The history file has every tested projection next to what happened. A player needs 5 earlier appearances that season. Goalkeepers are left out.

## shot_accuracy.csv, shot_calibration.csv, shot_buckets.csv

| Column | Meaning |
|---|---|
| method | `model`, `model_lineup_known`, `season_average` or `last_5_average` |
| distribution | `neg_binomial` = used now; `poisson` = the earlier version, kept for comparison |
| dispersion | extra spread at the end of that season: variance = mean + dispersion x mean squared. 0 = Poisson. Each projection used only the value fitted on earlier dates |
| mae | average miss. The same for both distributions, because the projected number is the same |
| count_log_loss, any_log_loss | log loss of the exact count, and of "at least one". Every method's mean is at least 0.05, because a mean of 0 would make any shot infinitely surprising |
| \*_diff_vs_model, \*_low_vs_model, \*_high_vs_model | difference from the model with a 95% range. Above 0 = worse than the model |
| \*_diff_vs_poisson, \*_low_vs_poisson, \*_high_vs_poisson | the same, against the Poisson version of the same method. Below 0 = better than Poisson |
| at_least | 1 = chance of 1+, 2 = chance of 2+ |
| bin, projected, actual | ten equal groups by projected chance, and how often it happened |
| bucket, times_happened | buckets file: chances within 5 points of 50%, 70% or 90%, and how many of them happened |

## shot_count_check.csv

PitchAPI shots against the official counts from football-data.co.uk, averaged over matches that both have. Built by `R/shot_count_check.R`.

| Column | Meaning |
|---|---|
| period | `season` = whole season; `to_date` = every season stopped at the calendar day the newest one has reached |
| league, season, matches | `all` = the five leagues together |
| pitchapi_shots, official_shots | shots per match, both teams, own goals excluded |
| ratio | PitchAPI total divided by the official total |
| same_count, within_one | share of matches where the two agree exactly, and within one shot |
| pitchapi_on_target, official_on_target | shots on target per match |
| xg, goals, xg_per_shot | PitchAPI xG and goals per match, and xG per shot. Own goals excluded |
| low_xg_share | share of shots worth less than 0.05 xG |
