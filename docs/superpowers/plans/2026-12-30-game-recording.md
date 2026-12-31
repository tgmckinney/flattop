# Game Recording and Replay Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every game records itself, and after the end one page replays it from both sides at once, ready for OBS to capture.

**Architecture:** `step()` calls back after each 10-minute step, and the store saves that state, compressed, in the transaction of the turn. After the end, `flattop.replay` turns saved states into small "moments" that a new page draws on two or three maps with one clock and one camera. Map setup shared with the game page moves out of `app.js`.

**Tech Stack:** Python 3.14, Pydantic 2, FastAPI, SQLite, plain JS, MapLibre 5.24.1, Playwright. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-30-game-recording-design.md`. The approved look is `.superpowers/brainstorm/24245-1798684378/content/replay-layouts.html` (layouts 2 and 3; open it in Chrome).

**Pull requests:** PR 1 is Tasks 1 and 2, so that games record as soon as possible. PR 2 is Tasks 3 to 7.

## Global Constraints

- A recorded game plays exactly as an unrecorded one: same states, same events.
- No replay data for any seat, the umpire included, until `state.time >= state.end` and nothing is pending. Status 409, as for the report.
- A side's part of a moment comes only from `view(state, side, with_forecast=False)`.
- An event's facts hold only what its readers know already, from its text or from their own forces.
- The production server has 256 MB of memory. No request loads more than 60 states.
- Saved games and recorded states from before this change must open.
- Picture: 1920 × 1080 (wide) or 1080 × 1920 (tall), scaled to the window. Labels at least 24 px at that size. In the tall format, no name, report or clock in the lowest fifth.
- Playback speeds: 5, 10, 20, 60 minutes of game time a second; 10 at the start. Next shot: camera moves in 1.6 s, time cuts.
- Clouds, small place names (rank 2 and 3) and true positions are off at first.
- Names: "Allied view", "Japanese view", "True positions".
- Line length 120. Error text in strict ASD-STE100. Guide and README in STE style.
- Test runs: start `uv run pytest -q --ignore=tests/browser` and `uv run pytest -q tests/browser` at the same time. While working, run only the files named in the task.

## Review Focus

1. A game in progress when this ships: the replay starts at its first recorded moment, says so, and older reports do not break it. Tasks 1 and 5.
2. A strike whose carrier sank, or that left before the recording began: it still has a sensible position and nothing crashes. Task 3.
3. Typing a shot name with "t", "p", "1" or a space in it: the letters go into the name and the picture does not change. Task 6.
4. A game area across 180°: forces and planes move the short way, not around the world. Task 5.
5. Drag on a small map in "Truth and both views", at the edge of the zoom range: the maps still agree. Task 5.

## Files

| File | Responsibility |
|---|---|
| `src/flattop/recording.py` (new) | Pack, save and read recorded states |
| `src/flattop/replay.py` (new) | Moments, reports in viewer's words, shots: the models and how to build them |
| `src/flattop/engine.py`, `model.py` | `on_tick` callback; `Event.facts` |
| `src/flattop/store.py`, `server.py` | Save on each turn; four endpoints |
| `src/flattop/web/geo.js` (new) | Positions, distances, arcs (from `app.js`) |
| `src/flattop/web/mapkit.js` (new) | Sea themes, relief, grid, game area, cloud art, place names, for any map (from `app.js`) |
| `src/flattop/web/replay.html`, `replay.css`, `replay.js`, `replay-map.js`, `replay-shots.js` (new) | The page: clock, camera and layouts; one map; shots |

---

### Task 1: Record every step

**Files:**
- Create: `src/flattop/recording.py`
- Modify: `src/flattop/engine.py:1119` (`step`), `src/flattop/store.py` (`SCHEMA`, `_run`, `resolve`)
- Test: `tests/test_recording.py`

**Interfaces:**
- Produces: `step(..., on_tick: Callable[[GameState], None] | None = None)`, called at the end of each step, before any early return. It gets the live state and must not keep or change it.
- Produces, in `recording.py`: `SCHEMA: str`; `pack(state: GameState) -> bytes` (JSON without `log`, zlib); `unpack(data: bytes) -> GameState` (empty log); `save(c: sqlite3.Connection, game_id: str, state: GameState, *, replace: bool = True) -> None`; `read(c, game_id: str, after: int = -1, limit: int = 60) -> list[GameState]` in tick order; `at(c, game_id: str, time: datetime) -> GameState | None` (that moment, or else the first later one).
- Table: `moments(game_id TEXT, tick INTEGER, time TEXT, state BLOB, PRIMARY KEY (game_id, tick))`.

- [ ] **Step 1: Write the failing tests**
  - `test_the_callback_changes_nothing`: Eastern Solomons, bot orders for both sides, 24 hours, with and without `on_tick`: equal `state.model_dump_json()` and equal events. The callback ran once for each step.
  - `test_pack_drops_the_log_and_keeps_the_rest`: `unpack(pack(s)) == s.model_copy(update={"log": []})`.
  - `test_a_turn_saves_its_start_and_each_step`: new solo game, one phase of 60 minutes with nothing to stop it: ticks 0 to 6.
  - `test_a_solo_run_through_several_bot_turns_has_no_gap`: "run": ticks are consecutive up to the state's tick.
  - `test_a_tabletop_result_replaces_its_moment`: the row of that tick shows the new damage, and the number of rows is the same.
  - `test_a_turn_that_fails_leaves_no_moment`: monkeypatch `Store._save` to raise: no rows.
  - `test_a_game_from_before_starts_where_it_is`: put a state at tick 30 with no rows, play one phase: the first tick is 30 (Review Focus 1).
- [ ] **Step 2: Run** `uv run pytest -q tests/test_recording.py`. Expected: FAIL, no module `flattop.recording`.
- [ ] **Step 3: Implement.** In `Store._run`, before the loop: `save(c, game_id, state, replace=False)`, which gives a new game its start and an old game its first moment. Pass `on_tick=lambda s: save(c, game_id, s)` to `step`. In `Store.resolve`, save `res.state` with `replace=True`.
- [ ] **Step 4: Run** the same command, then the unit suite. Expected: PASS.
- [ ] **Step 5: Measure** one full bot game through the store: size of the table (expected about 1.6 MB) and the added time for each step (expected under 10 ms on this Mac). Write both into the commit message.
- [ ] **Step 6: Commit** "Record every step of a game".

### Task 2: Facts for reports

**Files:**
- Modify: `src/flattop/model.py` (`Event`), `src/flattop/engine.py` (`_emit` and the calls below)
- Test: `tests/test_facts.py`

**Interfaces:**
- Produces: `Event.facts: dict[str, str] = {}`; `_emit(..., facts: dict[str, str] | None = None)`. Counts are strings.

| Event | Facts |
|---|---|
| `sighting` from a search | `by` (name of the source), `seen` (the description) |
| `sighting` from a base | `by`, `seen` |
| `snooper` | `group` |
| `strike_launched` | `by`, `planes` |
| `strike_missed` | `by` |
| `attack`, to the defender | `role`=`defender`, `group`, `planes`, `hit` (names, comma), `sunk` (names, comma) |
| `attack`, to the attacker | `role`=`attacker`, `by`, `hits`, `sinking`=`yes` or `no`, `lost` |
| `attack`, fires | `role`=`fire`, `ship` |
| `ship_sunk` | `ship` |
| `surface_contact`, `surface_action` | `group`, `seen` |
| `unload_started`, `unload_stopped`, `unload_done` | `group` |

- [ ] **Step 1: Write the failing tests**
  - `test_each_report_has_its_facts`: play bot games of Eastern Solomons (seeds until each kind in the table has appeared, at most 4 games, run in parallel processes); each event has exactly the keys above.
  - `test_facts_tell_the_reader_nothing_new`: in the same games, every value of a fact is in the event's text, or is the name of a unit of a side in `visible_to`, or is one of `defender`, `attacker`, `fire`, `yes`, `no`.
  - `test_facts_change_no_game`: the recorded bot orders in `tests/eastern_solomons_orders.json` and `tests/open_orders.json` still match (existing tests).
  - `test_an_old_event_opens`: an event saved without `facts` loads with `{}`.
- [ ] **Step 2: Run** `uv run pytest -q tests/test_facts.py`. Expected: FAIL on `facts`.
- [ ] **Step 3: Implement.** For a strike, `by` is the name of `state.unit(m.source_id)`. No text changes.
- [ ] **Step 4: Run** both suites at the same time and `uv run ruff check src tests`. Expected: PASS.
- [ ] **Step 5: Commit** "Keep the facts of each report with its event". Open PR 1. Merge only with the user's yes.

### Task 3: Moments, reports and shots from the server

**Files:**
- Create: `src/flattop/replay.py`
- Modify: `src/flattop/store.py`, `src/flattop/server.py`
- Test: `tests/test_replay.py`

**Interfaces:**
- Consumes: `recording.read`, `recording.at`, `Event.facts`.
- Produces, in `replay.py`:
  - `class Group: id, name, pos, carriers: bool, afloat: bool`
  - `class Sighted: id, pos, uncertainty_nm, age_minutes, description`
  - `class Flight: id, by, pos, to: Pos, planes: int, outbound: bool`
  - `class Arc: origin, bearing_from, bearing_to, radius_nm`
  - `class SideMoment: groups, contacts, flights, arcs`
  - `class Moment: tick, time, is_day, sides: dict[Side, SideMoment], about: dict[str, str]` (contact id to the group it is about: the only truth that is not a side's own), `weather: list[WeatherView]`
  - `class Report: time, sides: list[Side], kind, text`
  - `class ReplayInfo: scenario, start, end, from_start: bool, area: Area | None, bases: list[Base], reports: list[Report]` with `class Base: name, side, pos`
  - `class Shot: name (1 to 80 characters), time, lat, lon, zoom, layout: Literal["both", "truth", "allied", "japan", "true"], format: Literal["wide", "tall"], true_positions: bool`
  - `moment(state: GameState, launched_from: Callable[[StrikeMission], Pos]) -> Moment`
  - `sentence(e: Event) -> str | None` (None for a kind that is not a report)
- Produces, endpoints: `GET /api/seats/{token}/replay -> ReplayInfo`; `GET /api/seats/{token}/replay/moments?after=-1 -> list[Moment]` (at most 60, empty at the end); `GET` and `PUT /api/seats/{token}/shots -> list[Shot]` (at most 200).
- Table: `shots(game_id TEXT PRIMARY KEY, shots_json TEXT)`.

Position of a strike: outbound, from where its source was at `launched_at` to `aim`, by share of the time to `arrive_at`. Inbound, from `aim` to where its source is now, by share of the time from `arrive_at` to `return_at`; with no `return_at`, at `aim`. Shares stay within 0 to 1. Use `destination` and `bearing_deg`, so that 180° needs no special case.

Sentences. A group's short name is the one name in its brackets plus "group" ("the Saratoga group"), or else the part before the brackets ("Kido Butai"). A base keeps its name.

| Report | Sentence |
|---|---|
| sighting | Search from Henderson Field sights 1 carrier, 4 warships. |
| sighting by a base | Ndeni sights 10 warships. |
| snooper | An enemy scout finds the Saratoga group. |
| strike_launched | 36 planes leave the Saratoga group. |
| strike_missed | The strike from Kido Butai finds nothing. |
| attack, defender | 36 planes attack the Enterprise group. Hit: Enterprise. |
| attack, attacker | The strike from Kido Butai hits 2 ships. 5 planes lost. |
| attack, fire | Planes burn aboard Enterprise. |
| ship_sunk | Ryujo sinks. |
| surface_contact | The Jintsu group meets 5 warships. |
| surface_action | The Jintsu group fights 5 warships. |
| unload_* | The Jintsu group starts to unload. / stops unloading. / has unloaded. |

No hit reads "No hits."; a sinking adds "One sinks." for the attacker and "Sunk: …" for the defender. An event with no facts gives its own text.

- [ ] **Step 1: Write the failing tests**
  - `test_no_seat_sees_a_replay_before_the_end` and `test_nor_while_a_battle_waits`: 409 for every role on all four endpoints.
  - `test_a_side_gets_what_its_view_gave`: groups, contacts, arcs and strikes of each `SideMoment` have the ids and positions of `view()` for that state, and no id of the other side.
  - `test_about_joins_a_contact_to_its_group`.
  - `test_a_strike_moves_out_and_back`: at launch at the source, half way at half time, at the aim on arrival, home at `return_at`; at the aim with no `return_at`.
  - `test_a_strike_from_before_the_recording_or_from_a_sunk_carrier` (Review Focus 2): a position between source and aim, no error.
  - `test_moments_come_in_parts`: a full game: parts of at most 60, all ticks once, in order.
  - `test_sentence`: one case for each row above, and `None` for `dawn`, `repaired`, `search_returned`, `deck_warning`.
  - `test_a_replay_that_starts_late_says_so`: `from_start` is false.
  - `test_shots_are_kept_and_shared`: PUT with one seat, GET with the other. 201 shots, an 81-character name or an unknown layout: 422.
- [ ] **Step 2: Run** `uv run pytest -q tests/test_replay.py`. Expected: FAIL.
- [ ] **Step 3: Implement.** Move the rule of `Store.report` to `Store._finished(state) -> None` (raises 409) and use it for both. Refusal text: "The replay is available when the scenario ends and no battle awaits a result."
- [ ] **Step 4: Run** the same command, then the unit suite. Expected: PASS. Measure one part of 60 moments: expected under 1 s and under 500 KB.
- [ ] **Step 5: Commit** "Serve the replay of a finished game".

### Task 4: Map setup that two pages can use

**Files:**
- Create: `src/flattop/web/geo.js`, `src/flattop/web/mapkit.js`
- Modify: `src/flattop/web/app.js:5-52,88-480`, `src/flattop/web/index.html`
- Test: the existing browser tests

**Interfaces:**
- Produces, `geo.js`: `dest, dist, bearing, wrapLon, circle, sector, areaWidth, areaBox, ll, setMiddle(lon)` and `px(map, p)`.
- Produces, `mapkit.js`: `SEA_THEMES`; `MapKit.addRelief(map, theme)`, `addGrid(map, theme)`, `addArea(map, area, theme)`, `loadLand(map)`; `cloudSrc(id)`; `class CloudLayer(map)` with `draw(weather)`, `show(on)`; `class PlaceLayer(map, {taken, skip, maxRank})` with `draw()`, `show(on)`; `MAP_CREDITS` (plain text).

- [ ] **Step 1: Run** `uv run pytest -q tests/browser` and save a screenshot of the map page in both sea themes, with clouds and places. This is the reference.
- [ ] **Step 2: Move the code.** Functions take the map as an argument and do not read `S` or the global `map`. Buttons and saved settings stay in `app.js`. No behavior changes.
- [ ] **Step 3: Run** the browser tests. Expected: PASS with no test changed. Compare new screenshots with the reference: no visible difference.
- [ ] **Step 4: Commit** "Share the map setup between pages".

### Task 5: The replay page

**Files:**
- Create: `src/flattop/web/replay.html`, `replay.css`, `replay.js`, `replay-map.js`
- Test: `tests/browser/test_replay.py`, with a session fixture that makes one finished recorded bot game

**Interfaces:**
- Consumes: Task 3's endpoints, Task 4's files.
- Produces: `class ReplayMap(el, kind, scale)` with `kind` in `allied`, `japan`, `true`; `draw(a: Moment, b: Moment, share: number, opts)`, `setCamera({center, zoom})`. On the page: `Replay.state = {time, layout, format, truePositions, playing, speed, clouds, places}`, `Replay.camera = {center, zoom}`, `Replay.set(patch)` (the only way to change either).

Zoom of a map = camera zoom + log2(its shorter side ÷ the shorter side of the first map). Limit the camera zoom to 3 to 11, so that every map can follow. While one map moves, set the others and ignore the events that this causes. Set each map's pixel ratio to the device's ratio × the scale of the picture.

- [ ] **Step 1: Write the failing tests**
  - `test_both_maps_follow_one_camera`: drag, wheel zoom, and a zoom to each limit, on each map of "Both views" and "Truth and both views": centers equal within 0.001° and zooms equal after the correction (Review Focus 5).
  - `test_quick_switch_keeps_time_and_camera`.
  - `test_each_map_shows_only_its_side`: names on the Allied map have no Japanese group; with true positions on, its outlines appear and the joining lines are drawn.
  - `test_the_clock_drives_every_map`: set 11:55 between two moments: each force is half way.
  - `test_the_short_way_over_180`: a staged game with a force from 179.9°E to 179.9°W (Review Focus 4).
  - `test_a_late_recording_says_where_it_starts`: "The recording starts at 23 August, 09:00." (Review Focus 1).
  - `test_the_newest_report_of_each_side_shows`, `test_a_sunk_group_is_a_wreck_on_the_true_map`, `test_playback_can_stop_at_each_report`.
  - `test_a_game_that_is_not_over_has_a_clear_message`: the server's text and a link back to the game.
- [ ] **Step 2: Run** `uv run pytest -q tests/browser/test_replay.py`. Expected: FAIL, no page.
- [ ] **Step 3: Implement** from the approved mockup. Load the first part, show the picture, then load the rest; the time slider covers what has arrived. A label goes right, left, below or above its mark, the first place that is free; if none is free, the label of the less important mark is hidden (carriers, other forces, contacts, planes, bases).
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Look at it.** One contact sheet (at most 1600 × 2000 JPEG): both layouts in both formats, one map alone, day and night, a wreck. Fix what is wrong.
- [ ] **Step 6: Commit** "Replay a finished game from both sides".

### Task 6: Shots, keys and a clean picture

**Files:**
- Create: `src/flattop/web/replay-shots.js`
- Modify: `replay.html`, `replay.css`, `replay.js`
- Test: `tests/browser/test_replay_shots.py`

**Interfaces:**
- Consumes: `Replay.state`, `Replay.camera`, `Replay.set`, the shots endpoints.
- Produces: `Shots.add()`, `Shots.go(i)`, `Shots.next()`, `Shots.previous()`.

- [ ] **Step 1: Write the failing tests**
  - `test_a_shot_brings_back_the_picture`: time, camera, layout, format and true positions, also after a reload.
  - `test_shots_can_be_renamed_moved_replaced_and_deleted`.
  - `test_keys`: each key in the spec's table. Tab moves the focus while the controls show, and switches the layout while they are hidden.
  - `test_typing_a_name_does_not_press_keys`: type "Shot 1 at dawn, top" with spaces (Review Focus 3).
  - `test_hidden_controls_leave_only_the_picture`: nothing visible outside the picture, the picture has its exact shape and is as large as the window allows, and the pointer is hidden after 2 s.
  - `test_a_shot_that_cannot_be_saved_says_so`: the server refuses: a message, and the list stays on the page.
- [ ] **Step 2: Run** `uv run pytest -q tests/browser/test_replay_shots.py`. Expected: FAIL.
- [ ] **Step 3: Implement.** Save the whole list after each change. "Copy map credits" copies `MAP_CREDITS`.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** "Prepare shots and step through them".

### Task 7: Link, guide and release

**Files:**
- Modify: `src/flattop/web/index.html`, `app.js` (`header`), `guide.html`, `README.md`
- Test: `tests/browser/test_map_page.py`

- [ ] **Step 1: Test** that "Replay" shows beside "After the battle" only when the report link does, and opens `/replay.html?seat=<token>`. Run it: FAIL. Add the link. PASS.
- [ ] **Step 2: Guide.** A section "Make a video of a battle": shots, keys, the **Battle map** input of the Wargaming Studio collection, a second OBS profile with a 1080 × 1920 canvas for a Short, the window at least 960 points high on a Retina screen, map credits, and a warning that the page address holds the player's private token. README: the table, the endpoints, and how long recordings are kept (for as long as the game).
- [ ] **Step 3: Run** both suites at the same time and `uv run ruff check src tests`. Expected: PASS.
- [ ] **Step 4: Commit** "Link the replay and explain how to film it". Open PR 2. Merge only with the user's yes.
- [ ] **Step 5: After the deploy,** the user captures the page with OBS once in each format. This check needs their OBS.
