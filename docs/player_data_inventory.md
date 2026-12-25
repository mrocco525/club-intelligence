# Player data inventory (PitchAPI)

As of 2026-12-24.

**Evidence.** Three sources are used, and the text says which one applies:

- **Cache:** every Big 5 match since 2021/22 in `..\soccer-match-model\data\raw` (shots and team analytics). It holds no player or lineup payloads.
- **Sample:** 269 API calls. 140 finished matches for lineups, 63 for advanced player stats, 22 for `/players`, 5 for events, 19 player profiles.
- **Docs:** the public PitchAPI reference.

## Summary

- Advanced player stats exist for **all Big 5 leagues from 2024/25**. Before that, only the Premier League has them.
- The core table (advanced player stats + lineups, three seasons) needs about **8,500 calls**, which is one day under the 12,000 cap.
- There is **no age, date of birth, current team, market value or contract** data anywhere in the API.
- `position_id` maps cleanly to positions, but only when combined with the formation.
- Three data problems need handling: shots on target, substitute minutes, and missing xAG in December 2026.

## 1. Advanced player stats: `/matches/{id}/advanced/players`

One row per player who appeared. Unused substitutes are left out.

| Group | Fields |
|---|---|
| Top level | `player.id`, `player.name`, `player.shirt_number`, `team_id`, `minutes_played`, `actions` |
| `possession_value` | `xt_total`, `vaep_total`, `vaep_offensive`, `vaep_defensive`, `pv_total`, `pv_offensive`, `pv_defensive` |
| `passing` | `passes`, `pass_accuracy`, `progressive_passes`, `progressive_pass_distance`, `passes_into_box`, `key_passes`, `assists`, `through_balls`, `crosses`, `switches` |
| `carrying` | `carries`, `carry_distance`, `progressive_carries`, `progressive_carry_distance`, `carries_into_final_third`, `carries_into_box`, `take_ons`, `take_ons_won`, `miscontrols`, `dispossessed` |
| `creation` | `sca`, `gca`, `chances_created`, `second_assists`, `xag`, `xg_chain`, `xg_buildup`, `sca_breakdown` (`pass_live`, `pass_dead`, `take_on`, `shot`, `foul_drawn`, `defensive`; can be partial) |
| `defending` | `tackles`, `interceptions`, `blocks`, `clearances`, `duels_won`, `aerials`, `aerials_won` |
| `goalkeeping` (starting keepers only) | `claims`, `claims_won`, `claim_rate`, `sweeper_actions`, `distributions`, `launches`, `launch_pct`, `avg_pass_length`, `distribution_accuracy` |

It has no goals, shots or xG. Those come from the shots feed.

### Coverage: matches with analytics / matches played

Counted from the team-level cache. The player endpoint agreed with it in every sampled match.

| Season | Premier League | LaLiga | Serie A | Bundesliga | Ligue 1 |
|---|---|---|---|---|---|
| 2021/22 to 2023/24 | all | none | none* | none* | none* |
| 2024/25 | 380/380 | 380/380 | 380/380 | **287/306** | 306/306 |
| 2025/26 | 380/380 | 380/380 | 380/380 | 306/306 | 306/306 |
| 2026/27 so far | 160/160 | 172/172 | 160/160 | 126/126 | 126/126 |

\* Judged from the 10 or 11 matches tried per season, which all returned 404. LaLiga was tried in full.

Of the 19 Bundesliga gaps, 18 returned 404 and one is the awarded Union Berlin v Bochum match.

### `minutes_played`

- **Never missing** in 1,941 sampled player rows, and never zero.
- **It includes stoppage time.** A full match reads 90 to 100, usually 93 to 96, and team totals average 1,045 rather than 990. Per-90 rates come out about 5% lower than sites that cap at 90.
- **It is sometimes wrong for substitutes.** 3 of 134 checked substitutes got near-full-match minutes (for example 78 instead of 8). Check against `/players` or the substitution events.

## 2. Shots and xG per player

**From cache, no calls needed.** All five leagues, all six seasons. Every shot has a player ID and an xG value.

- **Fields:** player, team, x/y, xG, xGOT, body part, situation, outcome, minute, goal-line position, blocked position, keeper, and flags for own goal, blocked and saved off the line.
- **Shot counts are reliable.** They matched `/players` for all 681 player-matches compared.

| Season | Players with a shot | 20+ shots | 40+ shots |
|---|---|---|---|
| 2024/25 | 2,245 | 808 | 302 |
| 2025/26 | 2,240 | 812 | 306 |
| 2026/27 so far | 1,972 | 322 | 45 |

The 20+ and 40+ columns count each player within one league.

**Problems**

- **`is_on_target` counts blocked shots.** In 22 matches it gave 351 shots on target against 196 in `/players`. `is_on_target & !is_blocked` matched for every player.
- **Fixed in both projects on 2026-12-24.** soccer-match-model's `is_on_target` and `shots_on_target` now leave out blocked shots, and so does `fetch_shots.py` here. In 27 of 30 league-seasons the new counts match football-data.co.uk's official figures exactly for 92–99% of team-matches. Bundesliga 2021/22 to 2023/24 matches for 70–76%, with 97% or more within one shot.
- **xGOT changes format.** Off-target shots are blank before 2024/25 and 0 from then on.
- **Own goals** are listed as shots by the defender. Drop them with `is_own_goal`.

## 3. Lineups: `/matches/{id}/lineups`

**All 140 finished matches sampled returned full lineups**, across every league and season from 2021/22.

- **Per team:** `formation`, `confirmed`, `lineup_type`, `coach.name`.
- **Per player:** `player_id`, `name`, `shirt_number`, `position_id`, `is_captain`, `pitch_x`, `pitch_y`.
- **Completeness:** in the 135 matches parsed in detail, always 11 starters and 7 to 15 substitutes, with no missing formation, coach or `position_id`.
- **Substitutes have no real position.** Their `position_id` is only a category (0 GK, 1 DEF, 2 MID, 3 ATT) and their coordinates are 0.
- **Formation is the kick-off shape only.** Later changes aren't recorded.
- **Predicted lineups:** the docs say up to 48 hours before kick-off. A 26 December fixture returned a predicted XI; a fixture at the end of the season returned none.

Substitution times come from `/matches/{id}/events`.

## 4. Match box score: `/matches/{id}/players`

This wasn't in the brief, but it matters for props. It holds official minutes, shots, shots on target, goals, xG, xA, touches, touches in the box, recoveries, duels, fouls and goalkeeper saves.

- **Reaches further back.** It worked in the three 2021/22 matches tried (Premier League, LaLiga, Bundesliga), and in a Bundesliga 2024/25 match that has no advanced stats.
- **Minutes use the 90-minute scale.** They were missing for one whole match of 22, the newest Premier League one.
- **Tracking data** (distance, sprints, top speed) appeared only in the two 2026/27 Premier League matches.

## 5. Player profile: `/players/{id}`

| Wanted | Available? |
|---|---|
| Name | Yes |
| Nationality | Yes, `country_code` (19 of 19 sampled) |
| Position | Unreliable. Mixes 0–3 categories with lineup slots, and often differs from where the player started |
| Team | No. Use the latest match's `team_id` |
| Age or date of birth | **No** |
| Height, foot, value, contract | **No** |

It also returns short name, shirt number and photo. Age would need an outside source matched on name, club and nationality.

## 6. `position_id` mapping (INFERRED)

**This mapping is inferred.** PitchAPI only calls the field "a slot in the formation grid". It comes from 270 team sheets (2,970 starters) covering 19 formations.

**How the number works:** the last digit is the side, from 1 (right) to 9 (left), with 5 in the centre. The digits before it are the line, from 1 (goalkeeper) to 11 (striker). So 32 is right-back, 38 is left-back and 115 is a lone striker.

**Updated after the full 2024/25 fetch** (25 formations). The sample had no 4-5-1 or 3-3-1-3, which added the 71/79 rule and slots 102/108. The built tables merge DM and CM into `DM/CM`. The code is `R/positions.R`.

**Formation is needed too.** Slots 72 and 78 are wingers in a 4-4-2 but wing-backs in a 3-4-3.

| Group | `position_id` | Condition |
|---|---|---|
| GK | 11 | |
| CB | 33, 34, 35, 36, 37 | |
| FB (includes wing-backs) | 31, 32, 38, 39, 41, 49, 51, 52, 53, 57, 58, 59, 62, 68 | |
| FB | 71, 79 | formation starts with 3 or 5 |
| W | 71, 79 | formation starts with 4 (4-5-1) |
| FB | 72, 78, 82, 88 | formation starts with 3 |
| W | 72, 78, 82, 88 | formation starts with 4 or 5 |
| W | 83, 87, 92, 98, 102, 103, 107, 108 | |
| DM | 55, 64, 65, 66 | |
| CM | 63, 67, 73, 74, 75, 76, 77 | |
| CM | 84, 86 | any formation except 3-4-2-1 |
| AM | 84, 86 | formation is 3-4-2-1 |
| AM | 85, 94, 95, 96 | |
| ST | 104, 105, 106, 114, 115, 116 | |

### Formation against slots

Slots are listed in lineup order, for formations seen on 3 or more sheets.

| Formation | Sheets | `position_id` by slot |
|---|---|---|
| 4-2-3-1 | 79 | 11 · 32 34 36 38 · 64 66 · 83 85 87 · 115 |
| 3-4-2-1 | 28 | 11 · 33 35 37 · 62 64 66 68 · 84 86 · 105 |
| 3-4-2-1 | 7 | 11 · 33 35 37 · 52 58 74 76 · 94 96 · 115 |
| 3-4-2-1 | 4 | 11 · 33 35 37 · 72 74 76 78 · 94 96 · 115 |
| 4-3-3 | 34 | 11 · 32 34 36 38 · 73 75 77 · 103 105 107 |
| 4-4-2 | 29 | 11 · 32 34 36 38 · 72 74 76 78 · 104 106 |
| 3-5-2 | 21 | 11 · 33 35 37 · 71 73 75 77 79 · 104 106 |
| 3-4-3 | 18 | 11 · 33 35 37 · 72 74 76 78 · 103 105 107 |
| 4-1-4-1 | 8 | 11 · 32 34 36 38 · 65 · 82 84 86 88 · 115 |
| 3-4-1-2 | 8 | 11 · 33 35 37 · then three variants |
| 5-3-2 | 7 | 11 · 33 35 37 51 59 · 73 75 77 · 104 106 (one sheet used 31–39) |
| 4-4-1-1 | 5 | 11 · 32 34 36 38 · 72 74 76 78 · 95 · 115 |
| 5-4-1 | 5 | 11 · 33 35 37 51 59 · 72 74 76 78 · 115 |
| 3-5-1-1 | 4 | 11 · 33 35 37 · 71 73 75 77 79 · 95 · 115 |
| 4-1-2-3 | 4 | 11 · 32 34 36 38 · 65 · 84 86 · 103 105 107 |
| 3-1-4-2 | 3 | 11 · 33 35 37 · 65 · 82 84 86 88 · 104 106 (one sheet used 72–78) |

### Does the mapping hold up?

- Every starter mapped, and every formation gave a sensible line-up (one GK, 2 to 3 CB, 2 FB and so on).
- The groups behave as expected. Per 90 minutes, for starters with 45+ minutes:

| Group | Starts | Passes | Clearances | Aerials | Crosses | Take-ons | SCA |
|---|---|---|---|---|---|---|---|
| CB | 292 | 51.0 | 5.10 | 3.59 | 0.25 | 0.33 | 0.79 |
| FB | 248 | 40.0 | 2.77 | 1.77 | 2.18 | 1.52 | 2.13 |
| DM | 125 | 46.3 | 1.66 | 1.75 | 0.44 | 1.07 | 2.01 |
| CM | 161 | 46.6 | 1.37 | 1.62 | 0.77 | 1.38 | 2.38 |
| AM | 80 | 33.1 | 0.81 | 2.18 | 1.14 | 2.46 | 3.09 |
| W | 178 | 33.1 | 0.70 | 1.71 | 2.15 | 3.88 | 3.52 |
| ST | 164 | 21.0 | 0.64 | 4.94 | 0.69 | 2.22 | 2.66 |

### Limits

- **DM and CM are barely different.** The label mostly reflects formation: a 4-2-3-1 pivot is DM and a 4-4-2 pair is CM. Combine them for modelling.
- **Players move around.** Of 733 players seen starting at least twice, 70% stayed in one group. Use the group with the most minutes, and keep the second one.
- **Use `position_id`, not `pitch_y`.** Coordinates are wrong for one 3-4-2-1 / 3-4-1-2 variant, where the left wing-back (58) is drawn near the centre.
- **Rare slots rest on one sheet each:** 31, 39, 41, 49, 53, 57, 63, 67, 92, 98.
- **Substitutes** need a position from matches they started.

## 7. Missing data to plan for

- **xAG, xG chain and xG buildup are blank for 38 of 744 matches in 2026/27**, all between 2 and 13 December. Earlier matches are complete, and so are the later ones. Fetch these again later; it isn't known whether they get filled in.
- **Early 2026/27 samples are small:** 14 to 18 matches per team.

## 8. Call estimate

Calls are per match, not per player. Shots and past fixture lists are already cached.

| | 2024/25 | 2025/26 | 2026/27 so far | Total |
|---|---|---|---|---|
| Finished matches | 1,751 | 1,752 | 744 | 4,247 |
| Advanced player stats | 1,751 | 1,752 | 744 | 4,247 |
| Lineups | 1,751 | 1,752 | 744 | 4,247 |
| **Core total** | **3,502** | **3,504** | **1,488** | **8,494** |
| Optional: `/players` | 1,751 | 1,752 | 744 | 4,247 |

- **Optional: profiles** (nationality), one call per player: about 3,700 for all three seasons. This is an estimate.
- **Everything:** about 16,500 calls, or two days under the 12,000-a-day cap in soccer-match-model.
- **Speed:** at that client's 8 calls a second, the core table takes at least 18 minutes.
- **Rest of 2026/27:** 1,008 matches left, so about 2,000 more core calls by May.
- **Small savings:** 18 of the 2024/25 calls can be skipped as known 404s.

**Fetch 2024/25 first.** The docs say the free plan only covers the current season and the one before. Older seasons were still available when this was written, but that may not last, so 2024/25 goes first.

## 9. Recommendations

These were written before the analysis was built. What was built, and how it did, is in [player_findings.md](player_findings.md).

| Use | Leagues | Seasons | Data |
|---|---|---|---|
| (a) 2-D style maps | Big 5 | **2025/26** as the base, 2024/25 as a check | Advanced + lineups + cached shots |
| (b) Similarity finder | Big 5 | **2024/25 to 2026/27**, recent matches weighted more | Same, plus profiles |
| (c) Shot props | Big 5 | Train on **2024/25 and 2025/26**, test on **2026/27** | Cached shots + `/players` + lineups |

**(a) Style maps.** 2025/26 is the only finished season with full coverage in every league. Use outfield players with 900+ minutes, and per-90 rates within position groups. Build 2024/25 separately and check that players land in similar places; if they don't, the map is showing noise. Add 2026/27 as an overlay with a lower minutes limit.

**(b) Similarity finder.** Pooling three seasons gives more minutes per player. Filters can cover position, league, nationality and minutes. **Age can't be a filter without another data source**, which is a real gap for scouting. League strength isn't adjusted for, so say so in the app.

**(c) Shot props.** Use `/players` for minutes and official shots on target, not `minutes_played` or the raw `is_on_target`. Expected minutes will matter most, and predicted lineups help there. For more history, `/players` for 2021/22 to 2023/24 would take about 5,400 more calls. **Neither project has player prop odds**, so a model can be tested for accuracy but not for a betting edge.

**Suggested first step:** fetch the core 8,494 calls, 2024/25 first. That is enough for (a) and most of (b). Add `/players` when work on props starts.
