# Places and the Game Area Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. The user chose to build it in the present session.

**Goal:** Name the significant places of the Pacific on the map, and give each scenario a bounded area.

**Architecture:** `geo.Area` is a lat/lon box that can cross 180°. `flattop.places` loads one JSON list and turns a position into words. The scenario carries an optional `area`, which the views pass to the page. The page draws place names as HTML (no glyph server) and dims the map outside the area.

**Tech Stack:** Python 3.14, Pydantic 2, FastAPI, plain JS, MapLibre 5, Playwright with installed Chrome.

**Spec:** `docs/superpowers/specs/2026-12-29-places-and-area-design.md`

## Global Constraints

- No new outside service. No build step. Line length 120. `uv` only.
- A saved game with no `area` works as today.
- Logged weather seeds give the same fronts as before.
- Place text comes from the reported or estimated position, never the true one.
- Balance over 96 games: strikes that attack 30–45%, attacks that catch a strike 15–30%, carriers sunk 2–3.5.

## Review Focus

1. An area across 180°: `contains`, `clamp`, weather, the opening view, sectors, course lines, and the longitude of a clicked waypoint (Tasks 1, 2, 6).
2. A bot group in a corner with the enemy close: it stops and does not run past the enemy (Task 4).
3. A saved game with no `area` (Tasks 3, 6).
4. A place under a unit or its label: the unit wins, and clicks reach the map (Task 7).
5. A force that starts outside, or crosses in and out: one log line for each outward crossing (Task 3).

### Task 1: `Area` in `geo.py`

- Move `Area` from `weather.py` to `geo.py`; `weather.py` imports it.
- Produces: `Area(south, north, west, east)`, `.centre -> Pos`, `.width -> float`, `.contains(p: Pos) -> bool`, `.clamp(p: Pos) -> Pos`, `.shrunk(deg: float) -> Area`.
- [ ] Tests in `tests/test_places.py`: `test_area_across_the_date_line` (west 170, east -170: contains 175, -175, not 160; centre 180; clamp 160 gives 170, clamp -160 gives -170), `test_area_clamps_latitude`. See them fail, implement, pass, commit.

### Task 2: weather across 180°

- [ ] Tests in `tests/test_weather.py`: `test_seeded_weather_is_unchanged` (golden positions for seed 7, written from the present code first), `test_weather_across_the_date_line` (units at 178°E and 178°W: every front within 3° of the line and longitudes from -180 to 180).
- `play_area` returns a crossing box when the units span more than 180° the long way round.

### Task 3: the scenario's area

- `GameState.area: Area | None = None`; `SideView.area`; event kind `left_area`, not in `INTERRUPTS`; Eastern Solomons 146 / 170 / -18 / 0.
- [ ] Tests: `test_a_force_that_leaves_is_told_once`, `test_leaving_does_not_stop_a_run`, `test_no_area_no_message`, `test_scenario_area_holds_every_unit_and_objective`, `test_both_sides_see_the_area`.

### Task 4: the bot stays inside

- `_run_from(tf, threat, run_nm, v, speed) -> MoveOrder`: straight away if inside; else the point inside, within 90° of straight away, that is farthest from the threat; else stop. Used by `_retire`, `_avoid_at_night` and the out-of-reach move.
- `_shelter` refuses a front centre outside. All other waypoints are clamped. The bot uses the area shrunk by 0.1°, because a great circle bulges past a parallel.
- [ ] Tests in `tests/test_bot.py`: `test_retreat_turns_along_the_edge`, `test_cornered_group_stops`, `test_pursuit_stops_at_the_edge`, `test_no_shelter_outside`, `test_bot_forces_stay_inside` (whole games).
- [ ] Balance over 96 games.

### Task 5: the place list and words for a position

- `src/flattop/data/places.json`; `flattop.places`: `Place(id, name, modern, pos, kinds, rank, source)`, `places() -> list[Place]`, `near(p: Pos) -> str | None` ("60 nm north-east of Tulagi", "near Tulagi", None past 200 nm).
- `GET /api/places`; `ContactView.near`; `SeatView.near: dict[str, str]` for the umpire's contacts; search and surface reports.
- [ ] Tests: ids unique, positions in the theatre, an entry within 10 nm for each scenario base, `near` at 3, 60 and 250 nm, no `water` or rank 3 in `near`, a report uses the reported position.

### Task 6: the map shows the area

- `app.js`: `ll` unwraps longitudes around the map's reference, clicks wrap back to ±180, opening view fits the area, dimming layer, degree grid 90°E to 130°W and 50°S to 65°N, waypoint warning.
- [ ] Browser tests in `tests/browser/test_places.py`: opening view holds the area, no area gives the old view, waypoint warning, a crossing game (view, units, sector, waypoint clicked past 180° sent as a west longitude).

### Task 7: place names

- `app.js`: `/api/places`, HTML labels in the canvas container, ranks by zoom (2 from zoom 5.5, 3 from 6.8), collision with labels of higher rank and with markers, `Places` button, title with the modern name.
- [ ] Browser tests: Rabaul named for the Allies, no name for an own base, no overlaps at three zooms, ranks by zoom, button remembered, click through a place, light sea contrast.

### Task 8: guide, README, full check

- [ ] Guide and README lines; whole suite, ruff, browser tests, contact sheet; review by a fresh reviewer; fix; pull request; CI. The merge needs the user's yes.
