# Shot count check: is the 2026/27 rise real?

This file is generated from `data/processed/players/shot_count_check.csv` by `R/write_findings.R`. To change the words, edit `shot_count_check.template.md`.

**Verdict: the rise is real, not a change in how PitchAPI counts.** The official match statistics show the same rise, so the 2026/27 shot projections are neither scaled nor flagged.

## The question

PitchAPI has 28.5 shots per match in 2026/27, against 25.2 in 2025/26. That is 13% more, and it appears in every league. A jump that size could mean teams are shooting more, or that the source started counting more events as shots.

## The check

PitchAPI's shots were compared with the official counts from [football-data.co.uk](https://www.football-data.co.uk) (home plus away shots), match by match, for 9,649 matches since 2021/22. Own goals are left out.

If PitchAPI had changed its counting, its ratio to the official count would jump in 2026/27. It doesn't:

| Season | Matches | PitchAPI shots | Official shots | Ratio | Official on target | xG | Goals | xG per shot |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2021/22 | 1,826 | 25.0 | 24.9 | 1.004 | 8.7 | 2.73 | 2.73 | 0.109 |
| 2022/23 | 1,826 | 25.1 | 25.0 | 1.002 | 8.8 | 2.81 | 2.68 | 0.112 |
| 2023/24 | 1,750 | 26.1 | 26.0 | 1.004 | 9.1 | 2.86 | 2.80 | 0.109 |
| 2024/25 | 1,751 | 24.9 | 24.8 | 1.006 | 8.7 | 2.80 | 2.75 | 0.112 |
| 2025/26 | 1,752 | 25.2 | 25.2 | 1.000 | 8.6 | 2.83 | 2.70 | 0.112 |
| 2026/27 | 744 | 28.5 | 28.4 | 1.002 | 9.7 | 3.14 | 2.98 | 0.110 |

- **The ratio is 1.002 in 2026/27.** Across all six seasons it stays between 1.000 and 1.006.
- **The two sources agree to within one shot in 99% of 2026/27 matches.**
- **Chance quality hasn't dropped.** Counting more weak attempts would pull xG per shot down. It is 0.110, against 0.112 in 2025/26, and xG and goals per match have risen too.

## Same part of the season

2026/27 only runs to late December, so this table stops every season at the same calendar day. The rise doesn't come from comparing autumn with a full season.

| Season | Matches | PitchAPI shots | Official shots | Ratio | Official on target | xG | Goals | xG per shot |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2021/22 | 862 | 25.0 | 24.9 | 1.005 | 8.7 | 2.70 | 2.75 | 0.108 |
| 2022/23 | 721 | 25.2 | 25.2 | 0.999 | 8.9 | 2.74 | 2.74 | 0.109 |
| 2023/24 | 804 | 25.9 | 25.8 | 1.003 | 9.1 | 2.84 | 2.75 | 0.110 |
| 2024/25 | 770 | 25.1 | 24.8 | 1.012 | 8.8 | 2.81 | 2.81 | 0.112 |
| 2025/26 | 774 | 24.8 | 24.8 | 1.000 | 8.5 | 2.79 | 2.67 | 0.112 |
| 2026/27 | 744 | 28.5 | 28.4 | 1.002 | 9.7 | 3.14 | 2.98 | 0.110 |

## By league

Shots per match in full seasons, with the ratio of PitchAPI to the official count in brackets. 2026/27 is the season so far.

| League | 2021/22 | 2022/23 | 2023/24 | 2024/25 | 2025/26 | 2026/27 |
| --- | --- | --- | --- | --- | --- | --- |
| Premier League | 25.6 (1.00) | 25.3 (1.00) | 27.6 (1.00) | 25.9 (1.00) | 25.0 (1.00) | 27.8 (1.00) |
| LaLiga | 23.6 (1.00) | 24.6 (1.00) | 24.5 (1.00) | 23.8 (1.00) | 25.0 (1.00) | 27.5 (1.00) |
| Serie A | 26.1 (1.01) | 25.4 (1.00) | 25.5 (1.00) | 24.2 (1.01) | 24.6 (1.00) | 29.1 (1.00) |
| Bundesliga | 25.9 (1.01) | 25.5 (1.01) | 27.8 (1.02) | 26.0 (1.01) | 26.5 (1.00) | 31.2 (1.00) |
| Ligue 1 | 24.0 (1.00) | 24.5 (1.00) | 25.5 (1.00) | 24.9 (1.01) | 24.8 (1.00) | 27.1 (1.00) |

xG per match over the same seasons:

| League | 2021/22 | 2022/23 | 2023/24 | 2024/25 | 2025/26 | 2026/27 |
| --- | --- | --- | --- | --- | --- | --- |
| Premier League | 2.78 | 2.92 | 3.19 | 2.92 | 2.83 | 3.07 |
| LaLiga | 2.49 | 2.66 | 2.66 | 2.64 | 2.74 | 3.00 |
| Serie A | 2.75 | 2.60 | 2.55 | 2.48 | 2.56 | 3.04 |
| Bundesliga | 3.02 | 2.97 | 3.11 | 2.99 | 3.19 | 3.60 |
| Ligue 1 | 2.68 | 2.91 | 2.81 | 3.09 | 2.91 | 3.07 |

## Limits

- **Both sources could share a supplier.** If the company behind both changed its own definition, this check would not see it. The steady xG per shot, and the rise in goals, make that unlikely as the main cause.
- **This says the rise happened, not why**, and it may fade as the season goes on.
- **A few Bundesliga seasons agree less closely.** In 2021/22 to 2023/24 the two sources often differ by a shot or two in single matches, although the averages are close.
- football-data.co.uk data is for private use, so only averages are published here, not its match files.
