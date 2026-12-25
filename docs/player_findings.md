# Player findings: Big 5, 2024/25 to 2026/27

This file is generated from the output CSVs by `R/write_findings.R`. To change the words, edit `player_findings.template.md`.

It covers 4,032 player-seasons with 900+ minutes and 89,406 tested shot projections, with matches up to 21 December 2026. The main season is 2025/26. 2026/27 is still being played.

## 1. Roles are a sliding scale, not separate types

The roles were worked out from the 1,631 players in 2025/26, and other seasons were then placed on the same map. Each position has 3 to 5 roles, but the borders are soft. Silhouette measures how cleanly groups separate (1 = perfectly, 0 = not at all), and it is only 0.13 to 0.28.

| Position | Players | Roles | Silhouette | Silhouette with 2 roles |
| --- | --- | --- | --- | --- |
| Goalkeepers | 117 | 3 | 0.28 | 0.26 |
| Centre-backs | 345 | 5 | 0.13 | 0.25 |
| Full-backs and wing-backs | 305 | 5 | 0.16 | 0.21 |
| Central midfielders | 356 | 3 | 0.19 | 0.26 |
| Attacking midfielders | 97 | 3 | 0.20 | 0.22 |
| Wingers | 210 | 3 | 0.18 | 0.22 |
| Strikers | 201 | 3 | 0.20 | 0.30 |

For outfield players, two roles separate better. That split is mostly "creates a lot" against "creates little", so the number of roles was chosen from 3 to 6 to say something more useful.

## 2. Most players keep their role from one season to the next

**70% of players had the same role in 2024/25 and 2025/26** (646 of 920). Chance alone would give 32%. The 2024/25 season played no part in defining the roles.

| Position | Players compared | Kept role | Share | By chance |
| --- | --- | --- | --- | --- |
| Strikers | 93 | 76 | 82% | 47% |
| Central midfielders | 216 | 164 | 76% | 37% |
| Wingers | 102 | 77 | 76% | 41% |
| Attacking midfielders | 35 | 26 | 74% | 38% |
| Full-backs and wing-backs | 186 | 125 | 67% | 23% |
| Goalkeepers | 83 | 54 | 65% | 39% |
| Centre-backs | 205 | 124 | 60% | 22% |

- Centre-backs change role most often. Positions with more roles also have more ways to change.
- 1,055 players had 900+ minutes in both seasons. The 135 whose main position changed are left out, because roles belong to a position.
- Attacking midfield is the least settled position: only 35 of its 63 players were also attacking midfielders the season before.

## 3. League differences among full-backs are not stable

This is the share of full-backs in the most defensive role (few chances created, more clearances).

| League | 2024/25 | 2025/26 | 2026/27 |
| --- | --- | --- | --- |
| Premier League | 46% | 47% | 56% |
| LaLiga | 49% | 40% | 38% |
| Serie A | 33% | 30% | 21% |
| Bundesliga | 24% | 35% | 24% |
| Ligue 1 | 35% | 35% | 32% |

The Premier League had the highest share in 2025/26, but LaLiga did the season before. An earlier version of this page, based on one season, presented this as a clear league difference. That was too strong.

Part of the gap is probably formation: wing-backs in a back three count as full-backs here, and they attack more.

## 4. Player style is stable enough to compare

The 2025/26 season was split into odd and even matches, and each player was matched against everyone's other half. If the profiles were noise, players would find themselves only by luck.

| Position | Own other half in top 10 | By chance |
| --- | --- | --- |
| Attacking midfielders | 86% | 11% |
| Wingers | 72% | 5% |
| Goalkeepers | 64% | 9% |
| Central midfielders | 63% | 3% |
| Full-backs and wing-backs | 60% | 3% |
| Strikers | 59% | 5% |
| Centre-backs | 50% | 3% |

Centre-back matches deserve the least trust. Both halves come from the same team, so some of this is team style.

## 5. The closest match is usually in another league

For 74% of players in 2025/26, the most similar player is in a different league. Examples:

- **Lamine Yamal:** Michael Olise (0.92), Rayan Cherki (0.89), Jérémy Doku (0.87)
- **Pedri:** Petar Sučić (0.77), Fabián Ruiz (0.77), Vítinha (0.75)
- **Alisson Becker:** Obed Nkambadio (0.93), Péter Gulácsi (0.92), Thibaut Courtois (0.90)

This compares style, not quality. Erling Haaland's closest match is Bamba Dieng (0.76).

## 6. The shot chances are now much closer to reality

Real shot counts vary more than a Poisson distribution allows, so the old chances were too confident. The projections now use a negative binomial distribution, which adds extra spread. The amount of spread is fitted only on earlier matches (currently 0.26 for shots in 2025/26, where 0 would be a Poisson).

This table shows how often it really happened, with the number of player-matches in brackets, for all seasons together. Each row holds chances within 5 points of the figure shown.

| Projected chance | Of | Happened, before | Happened, after |
| --- | --- | --- | --- |
| about 50% | 1+ shot | 47% (13,991) | 49% (15,144) |
| about 70% | 1+ shot | 63% (10,352) | 69% (10,783) |
| about 90% | 1+ shot | 83% (7,378) | 90% (3,159) |
| about 50% | 1+ on target | 46% (6,753) | 48% (6,757) |
| about 70% | 1+ on target | 62% (2,023) | 67% (1,218) |
| about 90% | 1+ on target | 78% (92) | 89% (9) |

- **Fixed:** chances near 50%, 70% and 90% now happen about as often as they should. The 90% row for shots on target has too few player-matches to judge.
- **Not fixed:** the lowest chances are still too low. In 2025/26, the bottom tenth was projected at 19% for 1+ shot and happened 25% of the time.

## 7. The projections beat simple averages, but only slightly

Every projection used only earlier matches. Lower is better. "Before" is Poisson and "after" is negative binomial. The averages got the same upgrade, so the comparison is fair.

**Shots**

| Season | Method | MAE (same before and after) | Log loss (count), before | after | Log loss (1+), before | after  |
| --- | --- | --- | --- | --- | --- | --- |
| 2024/25 | **Model** | 0.800 | 1.214 | 1.202 | 0.628 | 0.623 |
| 2024/25 | Model, start or bench known | 0.762 | 1.162 | 1.158 | 0.595 | 0.593 |
| 2024/25 | Season average | 0.799 | 1.235 | 1.221 | 0.643 | 0.637 |
| 2024/25 | Last-5 average | 0.819 | 1.303 | 1.278 | 0.684 | 0.672 |
| 2025/26 | **Model** | 0.809 | 1.232 | 1.219 | 0.633 | 0.629 |
| 2025/26 | Model, start or bench known | 0.770 | 1.181 | 1.176 | 0.602 | 0.601 |
| 2025/26 | Season average | 0.808 | 1.252 | 1.236 | 0.646 | 0.642 |
| 2025/26 | Last-5 average | 0.834 | 1.329 | 1.300 | 0.694 | 0.682 |
| 2026/27 | **Model** | 0.884 | 1.328 | 1.311 | 0.623 | 0.619 |
| 2026/27 | Model, start or bench known | 0.842 | 1.271 | 1.264 | 0.590 | 0.588 |
| 2026/27 | Season average | 0.891 | 1.371 | 1.349 | 0.652 | 0.644 |
| 2026/27 | Last-5 average | 0.906 | 1.413 | 1.383 | 0.672 | 0.662 |

**Shots on target**

| Season | Method | MAE (same before and after) | Log loss (count), before | after | Log loss (1+), before | after  |
| --- | --- | --- | --- | --- | --- | --- |
| 2024/25 | **Model** | 0.403 | 0.662 | 0.660 | 0.499 | 0.498 |
| 2024/25 | Model, start or bench known | 0.391 | 0.644 | 0.643 | 0.484 | 0.484 |
| 2024/25 | Season average | 0.403 | 0.677 | 0.674 | 0.511 | 0.509 |
| 2024/25 | Last-5 average | 0.413 | 0.718 | 0.710 | 0.543 | 0.536 |
| 2025/26 | **Model** | 0.406 | 0.668 | 0.667 | 0.506 | 0.506 |
| 2025/26 | Model, start or bench known | 0.394 | 0.651 | 0.650 | 0.492 | 0.492 |
| 2025/26 | Season average | 0.406 | 0.682 | 0.679 | 0.518 | 0.516 |
| 2025/26 | Last-5 average | 0.419 | 0.730 | 0.721 | 0.555 | 0.548 |
| 2026/27 | **Model** | 0.444 | 0.727 | 0.725 | 0.531 | 0.530 |
| 2026/27 | Model, start or bench known | 0.430 | 0.709 | 0.708 | 0.516 | 0.515 |
| 2026/27 | Season average | 0.448 | 0.759 | 0.754 | 0.557 | 0.553 |
| 2026/27 | Last-5 average | 0.455 | 0.788 | 0.779 | 0.578 | 0.570 |

- **Before and after:** the new distribution improves the model's log loss by 1.1% for shots in 2025/26. MAE is unchanged because the projected number of shots is the same. Only the chances around it changed.
- **Against the season average:** the model's log loss is 1.4% better for shots in 2025/26, and it is ahead in every season by more than chance. In the two complete seasons, MAE is a tie.
- **Recent form is the weakest guide.** The last-5 average was worst on every measure.
- **Knowing who starts helps more than the model does.** It improves log loss by 3.6%.

**This is not a betting result.** There are no player prop odds in this project, so nothing here shows an edge over a bookmaker.

## Limits

- **2026/27 is a part season**, with 778 players over 900 minutes so far. It also has more shots: 28.5 per match against 25.2 in 2025/26, with xG at 3.14 against 2.83. The rise is in every league and it is real: the official match counts rose from 25.2 to 28.4 too ([shot_count_check.md](shot_count_check.md)). Compare a player's raw shot rate with others from the same season, not with earlier ones.
- **Positions are inferred** from line-up slots and formations, not given by PitchAPI. Defensive and central midfielders are merged. Players are placed by the position they started in most.
- **Flagged minutes.** 456 of 130,807 player-matches had wrong or missing minutes and are left out of all rates. Some errors in matches with a red card may remain.
- **Minutes include stoppage time**, so per-90 rates are about 5% lower than on most sites.
- **No adjustment for team or league strength.** Players in teams with more of the ball look more creative.
- **18 matches have no player stats** (Bundesliga 2024/25), and 38 matches have no xAG.
- **Goalkeepers are described by passing, claims and sweeping only.** There is no shot-stopping in the map or similarity finder.
- **The maps show 39% to 65% of the differences between players**, so two players who look close may differ in ways that aren't drawn.
- **Projections assume the player plays**, and ignore the opponent, venue and injuries.
