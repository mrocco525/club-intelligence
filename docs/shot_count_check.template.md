# Shot count check: is the {{last_season}} rise real?

This file is generated from `data/processed/players/shot_count_check.csv` by `R/write_findings.R`. To change the words, edit `shot_count_check.template.md`.

**Verdict: the rise is real, not a change in how PitchAPI counts.** The official match statistics show the same rise, so the {{last_season}} shot projections are neither scaled nor flagged.

## The question

PitchAPI has {{last_shots}} shots per match in {{last_season}}, against {{main_shots}} in {{main_season}}. That is {{shots_rise}} more, and it appears in every league. A jump that size could mean teams are shooting more, or that the source started counting more events as shots.

## The check

PitchAPI's shots were compared with the official counts from [football-data.co.uk](https://www.football-data.co.uk) (home plus away shots), match by match, for {{checked_matches}} matches since {{check_first_season}}. Own goals are left out.

If PitchAPI had changed its counting, its ratio to the official count would jump in {{last_season}}. It doesn't:

{{all_table}}

- **The ratio is {{last_ratio}} in {{last_season}}.** Across all six seasons it stays between {{ratio_low}} and {{ratio_high}}.
- **The two sources agree to within one shot in {{last_within_one}} of {{last_season}} matches.**
- **Chance quality hasn't dropped.** Counting more weak attempts would pull xG per shot down. It is {{last_xg_per_shot}}, against {{main_xg_per_shot}} in {{main_season}}, and xG and goals per match have risen too.

## Same part of the season

{{last_season}} only runs to late December, so this table stops every season at the same calendar day. The rise doesn't come from comparing autumn with a full season.

{{to_date_table}}

## By league

Shots per match in full seasons, with the ratio of PitchAPI to the official count in brackets. {{last_season}} is the season so far.

{{league_table}}

xG per match over the same seasons:

{{xg_table}}

## Limits

- **Both sources could share a supplier.** If the company behind both changed its own definition, this check would not see it. The steady xG per shot, and the rise in goals, make that unlikely as the main cause.
- **This says the rise happened, not why**, and it may fade as the season goes on.
- **A few Bundesliga seasons agree less closely.** In 2021/22 to 2023/24 the two sources often differ by a shot or two in single matches, although the averages are close.
- football-data.co.uk data is for private use, so only averages are published here, not its match files.
