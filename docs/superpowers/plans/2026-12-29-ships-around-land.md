# Ships Go Around Land Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A force sails around islands by itself, and the map shows the route before the orders are sent.

**Architecture:** A builder turns the coastline that the map draws into a committed grid of land and water squares. A pure module `sea.py` answers "is this land", "nearest water", "is this course clear" and "what is the route". The engine keeps the route on the task force; the bot, the preview and the page use the same functions.

**Tech Stack:** Python 3.14 standard library, Pydantic 2, FastAPI, plain JS, MapLibre 5, Playwright. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-29-ships-around-land-design.md`

## Global Constraints

- Land source: `world-atlas` 2.0.2 `land-50m.json`. The game never downloads it on the server.
- Grid: squares of 1/20 degree; 40° S to 60° N (2000 rows), 95° E eastward to 150° W (2300 columns), across 180°. Outside the grid all is water. A square is land if its middle is land. Water with no link to the ocean is land.
- `waypoint` stays the destination. No event and no change of speed at a turn.
- Both ends in the game area: prefer a route inside it; if none, the shortest route.
- A player never gets an enemy route.
- A route in the game area takes less than 0.2 s.
- Older saves load and run. Line length 120. Error and log text in strict ASD-STE100.
- Balance targets in `balance.py` do not change. If one is missed, stop and bring the numbers to the user.

## Review Focus

1. A save or a scenario with a waypoint and no route, or a waypoint that was changed without its route: the force must not follow an old route. (Task 3)
2. A force that is on a land square now, commanded by the computer and near a threat: it must get off the land, not stop there for ever. (Task 5)
3. A force that has arrived at the water nearest a goal on land: no "reached its waypoint" event every ten minutes. (Task 5)
4. A coast outline that crosses 180° (Fiji): drawn wrongly it is a wall across the ocean at 16.5° S. (Task 1)
5. The player changes or removes a draft move while its route is on the way from the server: the late answer must not draw. (Task 6)

---

### Task 1: The land grid

**Files:**
- Create: `src/flattop/landgrid.py` (builder and file format), `src/flattop/data/land.bin`
- Test: `tests/test_sea.py`

**Interfaces:**
- Produces: `SOUTH = -40`, `WEST = 95`, `PER_DEG = 20`, `ROWS = 2000`, `COLS = 2300`; `rasterize(rings: Iterable[list[tuple[float, float]]]) -> bytearray` (row-major from the south-west, 1 is land; points are lon, lat); `close_lakes(grid: bytearray) -> None`; `rings(topology: dict) -> Iterator[list[tuple[float, float]]]`; `load_grid() -> bytes`; `python -m flattop.landgrid land-50m.json` writes `data/land.bin`.

- [ ] **Step 1: Write the failing tests**

```python
def land_at(grid, lat, lon):
    return grid[int((lat - SOUTH) * PER_DEG) * COLS + int((lon - WEST) % 360 * PER_DEG)]

def test_an_outline_across_180_does_not_fill_the_ocean():
    g = rasterize([[(179, -17), (-179, -17), (-179, -16), (179, -16), (179, -17)]])
    assert land_at(g, -16.5, 179.5) and land_at(g, -16.5, -179.5)
    assert not land_at(g, -16.5, 170) and not land_at(g, -16.5, -170) and sum(g) == 40 * 20

def test_a_hole_is_water_until_lakes_are_closed():
    g = rasterize([box(150, -10, 154, -6), box(151, -9, 152, -8)])   # box(): a closed ring, written in the test
    assert not land_at(g, -8.5, 151.5)
    close_lakes(g)
    assert land_at(g, -8.5, 151.5) and not land_at(g, 0, 170)

def test_the_file_in_the_project():
    g = load_grid()
    assert len(g) == ROWS * COLS
    for lat, lon in ((-9.6, 160.2), (-6.2, 155.3), (-9.5, 148.5), (36, 138)): assert land_at(g, lat, lon)
    for lat, lon in ((-9.2, 159.9), (0, 170), (-16.5, 172), (-16.5, -160)): assert not land_at(g, lat, lon)
```

- [ ] **Step 2: Run** `uv run pytest -q tests/test_sea.py`. Expected: FAIL, no module `flattop.landgrid`.
- [ ] **Step 3: Implement.** `rasterize`: unwrap each ring first (each point within 180° of the one before), then for each row take the crossings of the row's middle latitude over all rings, sort them, and fill between pairs (even-odd), at offsets -360, 0 and 360. `close_lakes`: flood through the four neighbours; keep the largest body of water and set the rest to land. File format: `zlib.compress(bytes(grid), 9)`.
- [ ] **Step 4: Build the file** from the downloaded source in the scratchpad: `uv run python -m flattop.landgrid <scratchpad>/land/land50.json`. Expected: `data/land.bin`, 25 to 35 KB. Confirm first that this source equals the published file (`curl -s https://unpkg.com/world-atlas@2.0.2/land-50m.json | shasum`, against the local file).
- [ ] **Step 5: Run** the tests. Expected: PASS. **Commit:** `Land and water squares from the map's coastline`.

### Task 2: Routes

**Files:** Create `src/flattop/sea.py`; Test `tests/test_sea.py`.

**Interfaces:**
- Consumes: `load_grid` and the constants of Task 1.
- Produces:
  - `is_land(p: Pos) -> bool`
  - `nearest_water(p: Pos) -> Pos` (`p` itself if it is water; else the middle of the nearest water square)
  - `clear(a: Pos, b: Pos) -> bool` (great circle, a sample at least every 1 nm)
  - `reach(a: Pos, b: Pos) -> Pos` (the last water sample on the course from `a` before land; `b` if clear)
  - `route(a: Pos, b: Pos, area: Area | None = None) -> tuple[Pos, ...]` (turns and then `nearest_water(b)`; `a` is not in it; if `a` is on land the first point is `nearest_water(a)`)
  - `length_nm(a: Pos, points: Sequence[Pos]) -> float`

- [ ] **Step 1: Write the failing tests**

```python
STRAITS = {  # from, to, longest route we accept (nm)
    "Bougainville Strait": ((-6.6, 156.9), (-7.4, 155.9), 95),
    "Buka Passage": ((-5.45, 154.4), (-5.45, 155.0), 42),
    "Manning Strait": ((-7.1, 157.9), (-7.6, 158.3), 42),
    "St George's Channel": ((-4.2, 152.4), (-5.3, 152.6), 72),
    "Milne Bay": ((-10.4, 150.4), (-10.8, 150.4), 50),
    "Vitiaz Strait": ((-5.2, 147.6), (-6.9, 148.0), 112),
    "Ironbottom Sound, west": ((-9.2, 160.0), (-9.9, 159.6), 70),
    "Ironbottom Sound, east": ((-9.2, 160.0), (-9.4, 161.0), 66),
}
@pytest.mark.parametrize(...)
def test_straits_are_open(a, b, most):          # both directions
    r = route(a, b); assert length_nm(a, r) <= most
    assert all(clear(x, y) for x, y in pairwise([a, *r]))

def test_rabaul_to_port_moresby_goes_round_new_guinea():   # places() positions
    assert 640 <= length_nm(rabaul, route(rabaul, moresby)) <= 690
def test_open_water_is_one_course(): assert route(Pos(lat=-5, lon=165), Pos(lat=-8, lon=168)) == (Pos(lat=-8, lon=168),)
def test_a_point_on_land_moves_to_the_nearest_water():
    p = Pos(lat=-9.6, lon=160.2); w = nearest_water(p); assert is_land(p) and not is_land(w) and distance_nm(p, w) < 25
    assert route(Pos(lat=-9.0, lon=161.5), p)[-1] == w
def test_a_force_on_land_sails_to_the_water_first(): assert route(p, far)[0] == nearest_water(p)
def test_stays_in_the_area_when_it_can():   # Tulagi to Shortland in the Eastern Solomons area: every point in the area
def test_leaves_the_area_when_it_must():
    # an area whose north edge cuts off every way round New Georgia inside it: a route still comes back
def test_the_same_question_gives_the_same_route()
def test_reach_stops_at_the_coast(): r = reach(a_north_of_guadalcanal, a_point_south_of_it); not is_land(r) and clear(a, r)
def test_across_180(): route(Pos(lat=-16.5, lon=175), Pos(lat=-16.5, lon=-175)) is clear and < 640 nm
def test_a_long_route_is_quick(): Rabaul to Port Moresby in under 1 s (CI is slow; the target on a desk is 0.2 s)
```

- [ ] **Step 2: Run** `uv run pytest -q tests/test_sea.py`. Expected: FAIL, no module `flattop.sea`.
- [ ] **Step 3: Implement.** The grid loads once (`@cache`). `route`: if clear, one course. If not, A* over water squares with eight neighbours; a diagonal step needs both squares beside it to be water. Cost of a step in nm: 3 north-south, 3 x cos(latitude) east-west. Estimate: diagonal-plus-straight distance with the smaller cosine of the two rows. With `area` and both ends in it, search only squares in it; if that fails, search the whole grid. Then pull tight: from each point take the farthest later point with a clear course (double the step, then halve the gap). Do this from both ends and keep the shorter result. Cache `route` with `lru_cache(4096)`. No route at all (cannot occur after `close_lakes`, but the grid edge is open): return the one straight course.
- [ ] **Step 4: Run.** Expected: PASS. **Commit:** `Find a sea route around land`.

### Task 3: Forces follow routes

**Files:** Modify `src/flattop/model.py` (TaskForce), `src/flattop/engine.py` (`_course`, `_apply_move`, `_move`, `step`), `src/flattop/scenario.py`, `src/flattop/store.py` (`_load`); Test `tests/test_routes.py` (create).

**Interfaces:**
- Consumes: `sea.route`, `sea.nearest_water`.
- Produces: `TaskForce.route: list[Pos] = Field(default_factory=list)`, ends at `waypoint`; `engine.plot(state: GameState) -> None`: for each force, `waypoint is None` gives `route = []`; a route that is empty or does not end at `waypoint` is found again, and `waypoint` moves to the nearest water.

- [ ] **Step 1: Write the failing tests** (base state: `staged(...)` or `load_scenario` with all forces stopped and no weather)

```python
def test_a_force_goes_round_guadalcanal():
    # TF16 north of the island, ordered to a point south of it at 20 kn; step in 10 minute ticks until it stops
    # never sea.is_land(tf.pos); ends at the waypoint; the hours taken == length / 20 within one tick
    # one "waypoint" event in the whole trip
def test_one_step_can_pass_a_turn():
    # tf.route = [turn 1 nm away, end 60 nm away], waypoint = end, 30 kn, 10 minutes: the length covered is 5 nm, route == [end]
def test_an_order_for_a_point_on_land(): waypoint becomes sea.nearest_water(p), route[-1] == waypoint
def test_stop_clears_the_route()
def test_a_save_with_a_waypoint_and_no_route(): route = []; after one step the force has moved and has a route
def test_a_changed_waypoint_does_not_keep_the_old_route(): set tf.waypoint by hand while tf.route ends elsewhere; it goes to the new one
def test_a_force_on_land_sails_off_it_and_does_not_jump(): first step moves it at most speed x time
def test_a_sighting_reports_the_present_leg(): engine._course(tf) == bearing to route[0], not to waypoint
def test_a_scenario_with_a_landing_on_land_fails():
    # move the objective of TAN to -9.6, 160.2 through the check function; ValueError "TAN: the objective is on land."
```

- [ ] **Step 2: Run** `uv run pytest -q tests/test_routes.py`. Expected: FAIL (no `route` on TaskForce).
- [ ] **Step 3: Implement.** `step` calls `plot` before the first tick; `_apply_move` sets the fields and plots that force; `Store._load` calls `plot` on the state it returns, so an old save shows its route at once. `_move` uses up `run` leg by leg. `scenario.check(state: GameState) -> None` holds the landing check and `load_scenario` calls it.
- [ ] **Step 4: Run** the full non-browser suite (`<scratchpad>/suite.sh`). Tests that place forces across land can change position or time: correct the test's geometry, not the rule, and note each one in the ledger.
- [ ] **Step 5: Commit:** `Forces follow a route around land`.

### Task 4: The preview tells the route

**Files:** Modify `src/flattop/store.py` (`Preview`, `preview`); Test `tests/test_server.py`.

**Interfaces:**
- Produces: `class RoutePreview(BaseModel)`: `points: list[Pos]`, `distance_nm: float` (1 decimal), `hours: float | None`, `arrives: datetime | None` (both None at speed 0), `moved_nm: float` (0 if the order's point is water; else the distance to the nearest water, 1 decimal). `Preview.routes: dict[str, RoutePreview] = {}`, by force id, one for each move with a waypoint.

- [ ] **Step 1: Write the failing tests**
  - `test_preview_gives_the_route`: TF16 to the far side of Guadalcanal at 20 kn: more than one point, `hours == distance_nm / 20` (abs 0.1), `arrives == time + hours`, `moved_nm == 0`.
  - `test_preview_of_a_point_on_land`: `moved_nm > 0`, last point is water.
  - `test_preview_at_speed_zero`: `hours is None and arrives is None`.
  - `test_preview_refuses_an_enemy_force`: allied seat, `tf_id="KB"` gives 422 and no `points` in the body.
  - `test_no_player_response_holds_an_enemy_route`: KB under way with three turns; the coordinates of its turns are in no string or number of the allied seat, preview and report responses.
- [ ] **Step 2: Run** `uv run pytest -q tests/test_server.py -k "preview or route"`. Expected: FAIL on `routes`. The two leak tests can pass at once; prove them by a temporary leak in `view`.
- [ ] **Step 3: Implement. Step 4: Run.** Expected: PASS. **Commit:** `The order preview tells the route, distance and arrival`.

### Task 5: The computer player

**Files:** Modify `src/flattop/bot.py` (`_run_from`, the move loop of `bot_orders`), `src/flattop/balance.py`; Test `tests/test_bot.py`.

**Interfaces:** Consumes `sea.clear`, `sea.reach`, `sea.nearest_water`, `sea.is_land`.

- [ ] **Step 1: Write the failing tests**

```python
def test_runs_along_the_coast_when_land_is_behind():
    # KB close north of Santa Isabel, TF16's carriers known to the north at night: a waypoint, clear(kb, waypoint),
    # farther from the threat than now, and the course is within 90 degrees of straight away
def test_stops_only_with_no_way_out(): sea.reach patched to return the start: waypoint None, speed 0
def test_a_force_on_land_near_a_threat_still_moves(): KB at -9.6, 160.2: an order with a waypoint and speed > 0
def test_empty_transports_go_home_once():
    # TAN with no loads left at nearest_water(Shortland), stopped: no move order; step an hour: no "waypoint" event
def test_arrived_but_under_way_stops(): the same position with a waypoint and speed: MoveOrder(None, 0)
```

- [ ] **Step 2: Run** `uv run pytest -q tests/test_bot.py`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** `_run_from`: the direct goal stands if it is in the area and clear, or if the force is on land. Else the 36 bearings as now, each `sea.reach(tf.pos, area.clamp(point))` (no clamp without an area), with the present filters (more than 10 nm, within 90° of straight away) and the present choice (farthest from the threat). In the move loop, after the clamp: if `nearest_water(m.waypoint)` is less than 1 nm from the force, drop the order, or send a stop if the force is under way.
- [ ] **Step 4: Balance.** Add to `play` a count of steps with a force on land, and to `TARGETS` `"steps on land in a game": (0, 0)`. Run `uv run pytest -q tests/test_bot.py` (PASS), then `uv run python -m flattop.balance 40`, then `uv run python -m flattop.balance 300 > <scratchpad>/bal300.txt`. Expected: 0 steps on land and all targets met. A missed target: commit, stop, and bring the numbers to the user.
- [ ] **Step 5: Commit:** `The computer player sails around land`.

### Task 6: The map and the panel

**Files:** Modify `src/flattop/web/app.js` (`drawMap`, `onMapClick`, `unitPanel`, `ordersPanel`), `src/flattop/web/guide.html`, `README.md`; Test `tests/browser/test_sea_routes.py` (create).

**Interfaces:** Consumes `POST /api/seats/{token}/preview` with `{"moves": [...]}` and `routes` of Task 4; `tf.route` in both the player's and the umpire's body.

- [ ] **Step 1: Write the failing browser tests** (`morning()` state, TF16 placed north of Guadalcanal)
  - `test_the_route_shows_before_the_orders_are_sent`: set 18 kn, click south of the island. The `lines` source holds more than one accent line from TF16 to the waypoint. The panel matches `By sea: \d+ nm, \d+ h at 18 kn\. Arrives \d+ Aug \d\d:\d\d\.`
  - `test_a_click_on_land_says_where_the_force_stops`: `That point is on land. The force will stop \d+ nm from it.`
  - `test_a_force_under_way_draws_its_route`: after `next_phase`, the lines follow `tf.route`.
  - `test_the_order_goes_with_no_preview`: abort `**/preview`: the panel says `The route is not available now. You can still send the order.`, no accent line is drawn, and the next phase moves the force.
  - `test_a_late_route_does_not_draw`: hold the first answer, press Stop, release it: no accent line and no `By sea`.
  - `test_the_umpire_sees_both_routes`.
- [ ] **Step 2: Run** `uv run pytest -q tests/browser/test_sea_routes.py`. Expected: FAIL.
- [ ] **Step 3: Implement.** Keep answers in a map keyed by the JSON of one move; empty it when the phase changes. One request for each new key, with the timeout that `deck.js` uses. Draw and describe only a move that is still in the draft. Each leg is one `line(a, b, color)`, so legs across 180° work as now. Speed 0 shows the distance only. Text rounds nm and hours to whole numbers, with one decimal below 10 h.
- [ ] **Step 4: Docs.** Guide, under Move: the force finds its way around land; the map shows the route, the distance and the arrival; a point on land means the nearest water; to choose a strait, send the force to a point in it first. README: rows for `sea.py` and `landgrid.py`, the command that rebuilds `land.bin`, and its source.
- [ ] **Step 5: Run** all browser tests, one process for each file, and the non-browser suite. Expected: PASS. Then one contact sheet (at most 1600 x 2000) of Rabaul to the far side of New Britain, a click on Guadalcanal, and the light chart, with the real coastline loaded: the route must not cross the drawn land by more than about 2 nm.
- [ ] **Step 6: Commit:** `Show the sea route on the map`.

### After the tasks

One fresh reviewer on the whole branch, fixes with failing tests first, pull request, CI. Ask the user before the merge.
