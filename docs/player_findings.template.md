# Player findings: Big 5, {{first_season}} to {{last_season}}

This file is generated from the output CSVs by `R/write_findings.R`. To change the words, edit `player_findings.template.md`.

It covers {{player_seasons}} player-seasons with 900+ minutes and {{projections}} tested shot projections, with matches up to {{last_match}}. The main season is {{main_season}}. {{last_season}} is still being played.

## 1. Roles are a sliding scale, not separate types

The roles were worked out from the {{main_players}} players in {{main_season}}, and other seasons were then placed on the same map. Each position has {{role_range}} roles, but the borders are soft. Silhouette measures how cleanly groups separate (1 = perfectly, 0 = not at all), and it is only {{silhouette_range}}.

{{role_table}}

For outfield players, two roles separate better. That split is mostly "creates a lot" against "creates little", so the number of roles was chosen from 3 to 6 to say something more useful.

## 2. Most players keep their role from one season to the next

**{{kept_share}} of players had the same role in {{earlier_season}} and {{main_season}}** ({{kept}} of {{same_position}}). Chance alone would give {{chance_kept}}. The {{earlier_season}} season played no part in defining the roles.

{{stability_table}}

- Centre-backs change role most often. Positions with more roles also have more ways to change.
- {{in_both}} players had 900+ minutes in both seasons. The {{changed_position}} whose main position changed are left out, because roles belong to a position.
- Attacking midfield is the least settled position: only {{am_same}} of its {{am_both}} players were also attacking midfielders the season before.

## 3. League differences among full-backs are not stable

This is the share of full-backs in the most defensive role (few chances created, more clearances).

{{full_back_table}}

The Premier League had the highest share in {{main_season}}, but LaLiga did the season before. An earlier version of this page, based on one season, presented this as a clear league difference. That was too strong.

Part of the gap is probably formation: wing-backs in a back three count as full-backs here, and they attack more.

## 4. Player style is stable enough to compare

The {{main_season}} season was split into odd and even matches, and each player was matched against everyone's other half. If the profiles were noise, players would find themselves only by luck.

{{similarity_table}}

Centre-back matches deserve the least trust. Both halves come from the same team, so some of this is team style.

## 5. The closest match is usually in another league

For {{other_league}} of players in {{main_season}}, the most similar player is in a different league. Examples:

{{similar_examples}}

This compares style, not quality. Erling Haaland's closest match is {{haaland_match}} ({{haaland_similarity}}).

## 6. The shot chances are now much closer to reality

Real shot counts vary more than a Poisson distribution allows, so the old chances were too confident. The projections now use a negative binomial distribution, which adds extra spread. The amount of spread is fitted only on earlier matches (currently {{dispersion}} for shots in {{main_season}}, where 0 would be a Poisson).

This table shows how often it really happened, with the number of player-matches in brackets, for all seasons together. Each row holds chances within 5 points of the figure shown.

{{bucket_table}}

- **Fixed:** chances near 50%, 70% and 90% now happen about as often as they should. The 90% row for shots on target has too few player-matches to judge.
- **Not fixed:** the lowest chances are still too low. In {{main_season}}, the bottom tenth was projected at {{low_projected}} for 1+ shot and happened {{low_actual}} of the time.

## 7. The projections beat simple averages, but only slightly

Every projection used only earlier matches. Lower is better. "Before" is Poisson and "after" is negative binomial. The averages got the same upgrade, so the comparison is fair.

**Shots**

{{shots_table}}

**Shots on target**

{{on_target_table}}

- **Before and after:** the new distribution improves the model's log loss by {{nb_gain}} for shots in {{main_season}}. MAE is unchanged because the projected number of shots is the same. Only the chances around it changed.
- **Against the season average:** the model's log loss is {{model_gain}} better for shots in {{main_season}}, and it is ahead in every season by more than chance. In the two complete seasons, MAE is a tie.
- **Recent form is the weakest guide.** The last-5 average was worst on every measure.
- **Knowing who starts helps more than the model does.** It improves log loss by {{lineup_gain}}.

**This is not a betting result.** There are no player prop odds in this project, so nothing here shows an edge over a bookmaker.

## Limits

- **{{last_season}} is a part season**, with {{last_season_players}} players over 900 minutes so far. It also has more shots: {{last_shots}} per match against {{main_shots}} in {{main_season}}, with xG at {{last_xg}} against {{main_xg}}. The rise is in every league and it is real: the official match counts rose from {{official_main}} to {{official_last}} too ([shot_count_check.md](shot_count_check.md)). Compare a player's raw shot rate with others from the same season, not with earlier ones.
- **Positions are inferred** from line-up slots and formations, not given by PitchAPI. Defensive and central midfielders are merged. Players are placed by the position they started in most.
- **Flagged minutes.** {{bad_minutes}} of {{player_matches}} player-matches had wrong or missing minutes and are left out of all rates. Some errors in matches with a red card may remain.
- **Minutes include stoppage time**, so per-90 rates are about 5% lower than on most sites.
- **No adjustment for team or league strength.** Players in teams with more of the ball look more creative.
- **{{missing_matches}} matches have no player stats** ({{missing_where}}), and {{no_xag_matches}} matches have no xAG.
- **Goalkeepers are described by passing, claims and sweeping only.** There is no shot-stopping in the map or similarity finder.
- **The maps show {{map_variance}} of the differences between players**, so two players who look close may differ in ways that aren't drawn.
- **Projections assume the player plays**, and ignore the opponent, venue and injuries.
