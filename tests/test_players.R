# Unit tests for the player tables. No API calls and no cached data needed.
# Run from the project root: Rscript tests/test_players.R

library(testthat)
source("R/build_players.R")

test_that("the same slot depends on the formation", {
  expect_equal(map_position_group(c(72, 72, 72), c("4-4-2", "3-4-3", "5-4-1")), c("W", "FB", "W"))
  expect_equal(map_position_group(c(71, 79), c("3-5-2", "4-5-1")), c("FB", "W"))
  expect_equal(map_position_group(c(84, 84), c("3-4-2-1", "4-1-4-1")), c("AM", "DM/CM"))
  expect_equal(map_position_group(c(11, 64, 75, 115), rep("4-2-3-1", 4)), c("GK", "DM/CM", "DM/CM", "ST"))
  expect_true(is.na(map_position_group(999, "4-4-2")))
})

team_rows <- function(sub_minutes, starter_minutes) {
  tibble(
    match_id = "m", team_id = "t", minutes_raw = c(starter_minutes, sub_minutes),
    role = rep(c("starter", "sub"), c(length(starter_minutes), length(sub_minutes)))
  )
}

test_that("a substitute with too many minutes is flagged and blanked", {
  # One starter goes off after 85 of 95; the sub should have 10, not 80.
  bad <- flag_minutes(team_rows(80, c(rep(95, 10), 85)))
  expect_equal(bad$minutes_flag[12], "team_total_too_high")
  expect_true(is.na(bad$minutes[12]))
  expect_equal(bad$minutes_raw[12], 80)
  expect_true(all(bad$minutes_flag[1:11] == "ok"))
})

test_that("correct minutes, red cards and early substitutions are not flagged", {
  expect_true(all(flag_minutes(team_rows(10, c(rep(95, 10), 85)))$minutes_flag == "ok"))
  expect_true(all(flag_minutes(team_rows(10, c(rep(95, 9), 85, 30)))$minutes_flag == "ok"))
  expect_true(all(flag_minutes(team_rows(90, c(rep(95, 10), 5)))$minutes_flag == "ok"))
})

test_that("minutes over the match length and missing minutes are flagged", {
  rows <- flag_minutes(team_rows(c(99, NA), rep(95, 11)))
  expect_equal(rows$minutes_flag[12:13], c("over_match_length", "missing"))
})

test_that("blank xAG stays NA and is left out of the per-90 rate", {
  player <- function(xag) {
    list(
      player = list(id = "p", name = "P"), team_id = "t", minutes_played = 90,
      creation = list(sca = 2, xag = xag), goalkeeping = NULL
    )
  }
  file <- tempfile(fileext = ".json")
  write(toJSON(list(data = list(players = list(player(NULL)))), auto_unbox = TRUE, null = "null"), file)
  expect_true(is.na(parse_advanced_file(file, "m")$xag))
  expect_equal(per_90(c(0.4, NA), c(90, 90)), 0.4)
  expect_true(is.na(per_90(c(NA_real_, NA_real_), c(90, 90))))
})
