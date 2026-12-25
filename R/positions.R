# Position groups from lineup slots. INFERRED: PitchAPI only calls position_id
# "a slot in the formation grid". The evidence is in docs/player_data_inventory.md.
#
# position_id = line * 10 + side. Side runs from 1 (right) to 9 (left) and the
# line from 1 (goalkeeper) to 11 (striker), so 32 is right-back. The same wide
# slot is a winger in a back four but a wing-back in a back three, so the
# formation is needed too.

position_groups <- c("GK", "CB", "FB", "DM/CM", "AM", "W", "ST")

# Vectorised. Returns NA for a slot that isn't in the table.
map_position_group <- function(position_id, formation) {
  back_three <- startsWith(formation, "3")
  dplyr::case_when(
    position_id == 11 ~ "GK",
    position_id %in% 33:37 ~ "CB",
    position_id %in% c(31, 32, 38, 39, 41, 49, 51, 52, 53, 57, 58, 59, 62, 68) ~ "FB",
    # Wing-backs in a 3-5-2, wide midfielders in a 4-5-1.
    position_id %in% c(71, 79) ~ dplyr::if_else(startsWith(formation, "4"), "W", "FB"),
    # Formations starting with 5 already have wing-backs in 51/59 or 41/49, so
    # their 72/78 are wingers, as in a back four.
    position_id %in% c(72, 78, 82, 88) ~ dplyr::if_else(back_three, "FB", "W"),
    position_id %in% c(55, 63:67, 73:77) ~ "DM/CM",
    # In a 3-4-2-1 these are the two behind the striker; elsewhere central midfield.
    position_id %in% c(84, 86) ~ dplyr::if_else(formation == "3-4-2-1", "AM", "DM/CM"),
    position_id %in% c(85, 94, 95, 96) ~ "AM",
    position_id %in% c(83, 87, 92, 98, 102, 103, 107, 108) ~ "W",
    position_id %in% c(104, 105, 106, 114, 115, 116) ~ "ST"
  )
}

# Substitutes only carry a broad category instead of a slot.
map_sub_category <- function(position_id) {
  c("GK", "DEF", "MID", "ATT")[match(position_id, 0:3)]
}
