# Forces Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give every ship a record (outline, ratings, AA, hit history), show it on a forces page with print cards, and report how long damaged ships are out of action when a scenario ends.

**Architecture:** A packaged JSON ship library holds classes. Loading a scenario copies each ship's ratings onto the ship, so a game keeps the ratings it started with and a player's view carries only their own. The engine records each hit with its cause. A static page reads the existing seat API, plus one library endpoint and one report endpoint.

**Tech Stack:** Python 3.14, FastAPI, Pydantic 2, SQLite, pytest, ruff; plain JavaScript and SVG, no build step.

**Spec:** `docs/superpowers/specs/2026-12-28-forces-page-design.md`. Approved mockup: `.superpowers/brainstorm/67165-1798516087/content/forces-page.html` (local, not in git).

## Global Constraints

- Work on branch `forces-page`. One PR at the end: a merge to `main` deploys.
- Use `uv` only. Run `uv run ruff check src tests` and `uv run pytest -q` before each commit. No new runtime dependencies.
- `step` stays deterministic and never changes its input.
- During play, a player response never contains enemy ships, names, hull numbers, classes or damage, except a tabletop battle that seat may resolve.
- Guns, torpedoes, capacity, hangar and deck limits keep today's type values in every class. Only AA differs.
- Speed is shown, never enforced. The report names no winner.
- Saved games open and keep their odds.
- Seeded tests: change an expected value only when the AA change explains it, and say so in the commit.
- README text follows STE-flavored style. Error messages follow strict ASD-STE100.
- Commits end with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.

## Review Focus

1. A saved game with a tabletop battle still pending from before this change: it opens, and the result can be entered (Task 1).
2. Tabletop damage split over two causes that exceeds what the ship can take: the ship sinks, and the history totals exactly her capacity (Task 2).
3. A ship whose every hit was patched at sea: damage shows 0, but she still has days out of action (Task 3).
4. A side with no carriers, or all of them sunk: the report shows zero available and does not fail (Task 4).
5. The server is asleep or unreachable while the forces page is open: the last data stays on screen with a "Connection lost" notice, and the page recovers (Task 5).

## Files

| File | Responsibility |
|---|---|
| `src/flattop/ships.py` (new) | Load the library; copy ratings onto ships |
| `src/flattop/data/ship_classes.json` (new) | Class data and outlines |
| `src/flattop/repair.py` (new) | Repair-time constants and formula |
| `src/flattop/report.py` (new) | End-of-battle report |
| `src/flattop/model.py` | `ShipRatings`, `Hit`, `HitReport`, new `Ship` fields |
| `src/flattop/engine.py`, `resolve.py`, `sheet.py`, `scenario.py`, `server.py`, `store.py` | Use the above |
| `src/flattop/web/common.js` (new) | Helpers moved out of `app.js` |
| `src/flattop/web/ships.js` (new) | Silhouettes, damage boxes, fleet rows |
| `src/flattop/web/forces.html`, `forces.js`, `forces.css` (new) | The page: fleet, plate, print, report |
| `tests/test_ships.py`, `tests/test_report.py` (new) | Library, hits, repair, report |

---

### Task 1: Ship library and ratings

**Files:** Create `src/flattop/ships.py`, `src/flattop/data/__init__.py`, `src/flattop/data/ship_classes.json`, `tests/test_ships.py`. Modify `model.py`, `engine.py`, `resolve.py`, `sheet.py`, `scenario.py`, `server.py`, `scenarios/eastern_solomons.json`, `web/app.js`.

**Interfaces — produces:**

```python
# model.py (replaces ShipClass and SHIP_CLASSES)
class ShipRatings(BaseModel):
    aa: int = Field(ge=1, le=10)
    capacity: int
    deck_out_at: int | None = None
    hangar: int = 0
    guns: int = 0
    torpedoes: int = 0
    speed_kn: float
GENERIC_RATINGS: dict[ShipType, ShipRatings]
class Ship:  # new fields
    cls: str | None = None
    hull_no: str | None = None
    aa: int | None = None          # scenario override of the class AA
    ratings: ShipRatings           # validator fills GENERIC_RATINGS[type] (a copy) when missing
class GameState:
    start_air: dict[Side, dict[str, int]] = {}   # aircraft by type at the start; empty in older games
# ships.py
class ShipClass(ShipRatings): name: str; type: ShipType; side: Side; length_m: float; outline: str
class Outline(BaseModel): name: str; type: ShipType; length_m: float; outline: str
def ship_classes() -> dict[str, ShipClass]            # cached
def outlines() -> dict[str, Outline]                  # every class key, plus one generic per type keyed "CV", "DD", ...
def rate_ships(state: GameState) -> None              # sets ship.ratings from ship.cls and ship.aa
```

`GET /api/ship-classes` returns `outlines()`. The browser looks up `cls ?? type`. Generic drawings reuse a class: CV yorktown, CVL ryujo, BB north_carolina, CA portland, CL atlanta, DD benham, AP maru. Generic names: "Fleet carrier", "Light carrier", "Battleship", "Heavy cruiser", "Light cruiser", "Destroyer", "Transport".

**Values.** Generic AA: CV 6, CVL 4, BB 10, CA 6, CL 6, DD 3, AP 1. Generic speed: CV 32, CVL 29, BB 27, CA 32, CL 32, DD 35, AP 15. All other generic values are those of `SHIP_CLASSES` today. `FLAK_PER_POINT = 0.006`; `FLAK_CAP` stays 0.3.

| Key | Name | Type | AA | Length m | Speed | Ships (hull number) |
|---|---|---|---|---|---|---|
| lexington | Lexington | CV | 6 | 271 | 33 | Saratoga (CV-3) |
| yorktown | Yorktown | CV | 6 | 251 | 32 | Enterprise (CV-6) |
| north_carolina | North Carolina | BB | 10 | 222 | 27 | North Carolina (BB-55) |
| new_orleans | New Orleans | CA | 5 | 179 | 32 | Minneapolis (CA-36), New Orleans (CA-32) |
| portland | Portland | CA | 5 | 186 | 32 | Portland (CA-33) |
| atlanta | Atlanta | CL | 9 | 165 | 32 | Atlanta (CL-51) |
| farragut | Farragut | DD | 3 | 104 | 36 | Farragut (DD-348), Worden (DD-352), Macdonough (DD-351), Dale (DD-353) |
| porter | Porter | DD | 2 | 116 | 37 | Phelps (DD-360), Balch (DD-363) |
| gridley | Gridley | DD | 2 | 104 | 38 | Maury (DD-401) |
| benham | Benham | DD | 3 | 104 | 38 | Benham (DD-397), Ellet (DD-398) |
| gleaves | Gleaves | DD | 4 | 106 | 37 | Grayson (DD-435), Monssen (DD-436) |
| shokaku | Shokaku | CV | 5 | 257 | 34 | Shokaku, Zuikaku |
| ryujo | Ryujo | CVL | 3 | 180 | 29 | Ryujo |
| mogami | Mogami | CA | 5 | 201 | 35 | Kumano, Suzuya |
| tone | Tone | CA | 5 | 201 | 35 | Tone |
| sendai | Sendai | CL | 3 | 162 | 35 | Jintsu |
| kagero | Kagero | DD | 2 | 118 | 35 | Akigumo, Hatsukaze, Amatsukaze, Tokitsukaze, Kagero |
| yugumo | Yugumo | DD | 2 | 119 | 35 | Yugumo, Makigumo, Kazagumo |
| akizuki | Akizuki | DD | 5 | 134 | 33 | Akizuki |
| shiratsuyu | Shiratsuyu | DD | 2 | 107 | 34 | Kawakaze, Suzukaze |
| maru | Maru transport | AP | 1 | 135 | 15 | Kinryu Maru, Boston Maru, Daifuku Maru |

Lengths, speeds, hull numbers and class membership are from memory. Check each against a reference and correct the table's values where they are wrong; AA is not to be changed.

- [ ] **Step 1: Write failing tests** in `tests/test_ships.py`:
  - `test_library_covers_the_scenario`: every ship in `load_scenario("eastern_solomons")` has a `cls` in `ship_classes()`, and class `type` equals ship `type`; there are 39 ships and 21 classes.
  - `test_only_aa_and_speed_differ_from_the_generic_type`: for each class, `capacity, deck_out_at, hangar, guns, torpedoes` equal `GENERIC_RATINGS[c.type]`.
  - `test_group_aa_totals`: `sum(sh.ratings.aa ...)` is `{"TF16": 48, "TF11": 30, "KB": 35, "RYU": 12, "TAN": 12}`.
  - `test_aa_override`: a ship with `cls="atlanta", aa=7` has `ratings.aa == 7` after `rate_ships`, and the library class still has 9.
  - `test_unknown_class_is_refused`: `rate_ships` raises `ValueError` matching `no ship class 'nope'`.
  - `test_outlines_are_in_metres`: each `outline` uses only absolute `M`, `L`, `Z`; every x is in `[-1, length_m + 1]`; every y is `<= 0`; the x extent is at least `0.97 * length_m`.
  - `test_old_save_keeps_generic_ratings`: take a scenario dump, delete `cls`, `hull_no`, `aa`, `ratings` from every ship and `start_air`, load with `GameState.model_validate`; every ship's ratings equal `GENERIC_RATINGS[type]`, and the 0.006 × AA sum for TF 16 is `pytest.approx(0.276)`.
  - `test_ratings_are_kept_when_the_library_changes`: dump a state, monkeypatch `ship_classes` so atlanta has AA 1, load the dump; *Atlanta* still has 9.
  - `test_start_air`: `start_air[Side.ALLIED]["F4F"] == 28 + 29 + 14`.

  In `tests/test_server.py`:
  - `test_ship_classes_endpoint`: 200, has `yorktown` and `CV`, and no value contains `aa`.
  - `test_old_save_with_pending_battle_can_be_resolved`: stage a pending air engagement as `test_umpire_tabletop_flow` does, strip the new keys from ships in `task_forces` and in `pending`, write the JSON back, then GET the seat (200), GET engagements (200), and POST `{"ship_damage": {}}` (200).
  - Extend `test_player_responses_never_leak_enemy_truth`: enemy `hull_no` and `cls` values never equal any string in `seen[side]`.
- [ ] **Step 2: Run** `uv run pytest -q tests/test_ships.py tests/test_server.py`. Expected: import errors and failures.
- [ ] **Step 3: Implement the model and library.** Remove `SHIP_CLASSES`. `Ship.sunk`, `Ship.deck_out`, `TaskForce.hangar`, `_hit`, both resolvers and both sheets read `ship.ratings`. Sheet column "Flak" becomes "AA". `load_scenario` calls `rate_ships`, then fills `start_air` from task forces and airbases.
- [ ] **Step 4: Draw the 21 outlines.** Start from the mockup's `SH` paths (yorktown, north_carolina, portland, atlanta, porter, benham, gleaves). Write the rest at the same level of detail, true to each ship's recognition features: Lexington's single huge funnel apart from the island; New Orleans's short hull and close funnels; Shokaku's small island and side-venting funnels; Ryujo with no island; Mogami's trunked funnel and three turrets forward; Tone with all four turrets forward; Sendai's four funnels; Japanese destroyers' curved bow and raked trunked forefunnel; Akizuki's single trunked funnel. Store only path strings; do not ship a generator.
- [ ] **Step 5: Check the outlines by eye.** Render all 21 with names on one contact sheet with Playwright (`channel="chrome"`), at most 1600×2000 JPEG, and fix any that do not read as their ship.
- [ ] **Step 6: Point `app.js` at the data.** Delete `CAPACITY`, `HANGAR` and `DECK_OUT`, and the limits inside `operational()`. Use `s.ratings.capacity`, `.hangar`, `.deck_out_at`. A sunk carrier is not operational, as in `can_operate_aircraft`.
- [ ] **Step 7: Run** `uv run pytest -q && uv run ruff check src tests`. Expected: all pass. Then `grep -rn "SHIP_CLASSES\|CAPACITY\b\|DECK_OUT" src` prints nothing.
- [ ] **Step 8: Commit** "Add the ship library with outlines and AA ratings".

### Task 2: Hit history and causes

**Files:** Modify `model.py`, `engine.py`, `resolve.py`, `web/app.js`. Test in `tests/test_ships.py`, `tests/test_server.py`.

**Interfaces — produces:**

```python
Cause = Literal["bomb", "torpedo", "gunfire", "unknown"]
class Hit(BaseModel): time: datetime | None = None; cause: Cause; points: int; repairable: int = 0; patched: int = 0
class HitReport(BaseModel): ship: str; cause: Cause; points: int = Field(ge=1)
Ship.hits: list[Hit]
EngagementResult.hits: list[HitReport]
SurfaceResult.hits: dict[Side, list[HitReport]]
```

Rules:
- Invariant for engine-made damage: `damage == sum(points - patched)` and `repairable == sum(h.repairable)`.
- Result validators: hits only → fill `ship_damage` with their totals. `ship_damage` only → add one `unknown` hit per ship with positive damage. Both → totals must agree, else `ValueError("hits and ship_damage do not agree for <ship>")`. Leave negative `ship_damage` alone, so `_check_result` still rejects it.
- Loading a ship with `damage > 0` and no hits adds one `unknown` hit with `time=None`, `points=damage`, `repairable=repairable`.
- Apply hits in the order given. Points past capacity are dropped, and a hit left with 0 points is not recorded. A sunk ship's hits all have `repairable = 0`.
- Damage control patches the oldest hit with `repairable > 0`. If a ship has no hits (only possible in tests that set `damage` directly), it still lowers `damage` and `repairable`.
- Automatic air attack: one hit per bomb or torpedo, cause from the aircraft role (`torpedo` → torpedo, else bomb). Automatic surface action: gun points on one ship in one action merge into one `gunfire` hit; each torpedo is its own hit. Do not change the order of random draws in either resolver.

- [ ] **Step 1: Write failing tests:**
  - `test_auto_air_hits_carry_causes`: run `AutoResolver` on an engagement with only TBFs over 50 seeds; every hit has cause `torpedo` and points 2, and `ship_damage` equals the totals. With only SBDs: `bomb`, 1.
  - `test_auto_surface_hits_carry_causes`: over 50 seeds, causes are a subset of `{"gunfire", "torpedo"}`, both occur, at most one `gunfire` hit per ship per action, and totals agree with `ship_damage`.
  - `test_hit_history_matches_damage_through_a_day`: stage a night action, step 24 h, and check the invariant for every ship.
  - `test_overkill_is_trimmed`: *Balch* (capacity 2) takes `[bomb 1, torpedo 2]`; she sinks, history is bomb 1 and torpedo 1, `repairable` is 0 throughout.
  - `test_damage_control_patches_the_oldest_hit_first`.
  - `test_disagreeing_result_is_refused` and `test_damage_without_hits_is_unknown`.
  - `test_old_save_with_damage_gets_an_unknown_hit`.
  - Server: posting `{"hits": [{"ship": "Shokaku", "cause": "torpedo", "points": 2}]}` for a pending engagement gives 200, and the umpire state shows that hit with the battle's time. A disagreeing body gives 422. The attacking player's own view contains no hit on an enemy ship.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement** the model, `_hit(ship: Ship, report: HitReport, at: datetime, rng: random.Random) -> None`, `_damage_tf(..., hits: list[HitReport], ...)`, `_damage_control` and both resolvers.
- [ ] **Step 4: Update the entry forms** in `app.js`. Air: "Bomb" and "Torpedo" number inputs per ship. Surface: "Gunfire" and "Torpedo". Each input is damage points, maximum `ratings.capacity - damage`. Send `hits` only. Skip sunk ships.
- [ ] **Step 5: Run** the full suite and ruff. Expected: pass.
- [ ] **Step 6: Commit** "Record each hit with its cause and time".

### Task 3: Time out of action

**Files:** Create `src/flattop/repair.py`. Modify `model.py`. Test in `tests/test_report.py`.

**Interfaces — produces:**

```python
# repair.py: imports nothing from model.py except under TYPE_CHECKING
BASE_DAYS = 14
DAYS_PER_POINT = {"bomb": 13, "torpedo": 35, "gunfire": 8, "unknown": 13}
PATCHED_FACTOR = 0.5
TYPE_FACTOR = {"DD": 0.6, "AP": 0.6, "CL": 0.8}   # others 1
def days_out(type_: str, hits: Sequence[Hit]) -> int
# model.py: Ship computed fields, so they reach the browser; ignored when a state is loaded
Ship.days_out: int | None      # None when sunk, 0 with no hits
Ship.back_on: date | None      # last timed hit + days_out; None if sunk, unhurt or no hit has a time
```

- [ ] **Step 1: Write failing tests:**
  - `test_enterprise_check`: three bomb hits of 1 at 15:14 on 1942-08-24 → 53 days, back 1942-10-16.
  - `test_saratoga_check`: one torpedo hit of 2 → 84 days.
  - `test_patched_hits_still_need_a_dockyard`: one bomb hit fully patched on a CV, damage 0 → 20 days (20.5 with Python `round`).
  - `test_type_factor`: one bomb point on a DD → 16.
  - `test_unhurt_and_sunk`: 0 and `None`.
  - `test_state_round_trips_with_computed_fields`: `GameState.model_validate_json(s.model_dump_json()) == s`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full suite. Expected: pass.
- [ ] **Step 5: Check the two historical dates** (*Enterprise* repairs complete, October 1942; *Saratoga* back at sea, November 1942) in a published reference. Cite it in a comment beside the constants. If either differs from the formula by more than two weeks, stop and tell the user.
- [ ] **Step 6: Commit** "Estimate how long a damaged ship is out of action".

### Task 4: End-of-battle report

**Files:** Create `src/flattop/report.py`. Modify `store.py`, `server.py`. Test in `tests/test_report.py`.

**Interfaces — produces:**

```python
WEEKS = 26
class SideReport(BaseModel):
    task_forces: list[TaskForce]
    carriers: int
    carriers_by_week: list[int]        # 26 values; index 0 is the scenario end
    carrier_weeks_lost: int            # sum of (carriers - available) over the 26
    aircraft_lost: dict[str, int]      # by type, zero entries left out
class BattleReport(BaseModel): scenario: str; end: datetime; sides: dict[Side, SideReport]
def battle_report(state: GameState, start_air: dict[Side, dict[str, int]]) -> BattleReport
Store.report(token: str) -> BattleReport
```

`GET /api/seats/{token}/report`, every role. 409 with detail `"The report is available when the scenario ends and no battle awaits a result."` until `state.time >= state.end and not state.pending`. A carrier is available in week k if she is afloat and is unhurt or back by `end + 7k days`. If she is hurt with no timed hit, count `days_out` from the scenario end. Aircraft left = task forces + airbases + `searches` (`count`) + `strikes` (`aircraft`). If `state.start_air` is empty, `Store.report` uses `load_scenario(cfg.scenario).start_air`.

- [ ] **Step 1: Write failing tests:**
  - `test_week_count`: *Enterprise* with the three bomb hits of Task 3 and the scenario end 1942-08-25; allied `carriers == 2`, `carriers_by_week[:9] == [1] * 8 + [2]`, `carrier_weeks_lost == 8`.
  - `test_sunk_carrier_loses_every_week`: *Ryujo* sunk → `carrier_weeks_lost == 26`.
  - `test_side_without_carriers`: remove both US carriers → `carriers == 0`, 26 zeros, 0 lost.
  - `test_all_carriers_sunk`: 26 zeros, 52 lost for the US.
  - `test_aircraft_lost_counts_missions_in_the_air`: move 5 SBD from TF16 to a strike in flight, delete 3 more → `{"SBD": 3}`.
  - Server: `test_report_waits_for_the_end` (409 for every seat, umpire included, before the end; 409 at the end with a battle pending; 200 for each seat after), and `test_report_for_an_old_game` (`start_air` stripped → 200, `aircraft_lost` correct).
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full suite. Expected: pass.
- [ ] **Step 5: Commit** "Add the end-of-battle report".

### Task 5: Forces page, fleet and ship plate

**Files:** Create `web/common.js`, `web/ships.js`, `web/forces.html`, `web/forces.js`, `web/forces.css`. Modify `web/index.html`, `web/app.js`. Test in `tests/test_server.py`.

**Interfaces — produces:**

```js
// common.js: $, h, toast, api, post, fmtPos, MONTHS, fmtTime, sum, airText and `seat`, moved unchanged from app.js. Load it before app.js.
// ships.js, one global:
Ships.load()                       // fetches /api/ship-classes once
Ships.outline(ship)                // {name, length_m, outline} for ship.cls ?? ship.type
Ships.silhouette(ship, opts)       // <svg>, with title text
Ships.fleet(tf, {onSelect})        // rows at one scale, 600 m wide, longest ship first
Ships.boxes(ship)                  // one box per capacity point, damage filled, deck limit marked
```

Addresses: `/forces.html?seat=<token>` then `#` (fleet), `#ship/<tf id>/<name>`, `#print/tf/<id>`, `#print/battle/<id>`, `#report`. The two print views and the report come in Tasks 6 and 7.

Look: the mockup's colors, type (Saira Condensed and Saira Semi Condensed, with its fallbacks) and layout. Copy: "Flight deck closed", "Sunk", "No hits so far.", "Fit for service.", "Can be patched", "Patched at sea", "Needs a dockyard". A hit shows the first state that applies: `repairable > 0` on an afloat ship, then `patched == points`, then needs a dockyard. A partly patched hit adds "1 of 2 patched".

- [ ] **Step 1: Write a failing test** `test_serves_forces_page`: `/forces.html`, `/forces.js`, `/ships.js`, `/common.js` and `/forces.css` give 200 with `cache-control: no-cache`; `/` contains `common.js` before `app.js` and a link with id `forces-link`.
- [ ] **Step 2: Move the helpers** to `common.js` and confirm the map page still works in Chrome with no console errors.
- [ ] **Step 3: Build the fleet view.** Players see their own task forces; the umpire sees both sides under side headings. Group line: ships afloat, carriers afloat, total AA afloat, aircraft (`airText`). A sunk ship keeps her place at 25% opacity. No airbases. Each ship is a real link, reachable by keyboard.
- [ ] **Step 4: Build the ship plate:** ship list, large outline, evenly spaced numbered hit markers (hollow when fully patched), facts, damage history, and `days_out` with `back_on`. A sunk ship shows "Sunk" in place of the estimate.
- [ ] **Step 5: Refresh** on focus and every 10 s while visible, without losing scroll, focus or the open ship. On a failed refresh keep the data and show "Connection lost. Trying again." until one succeeds. An unknown or missing seat shows "This link has no valid seat." and a link to New game.
- [ ] **Step 6: Link both ways:** `forces-link` in the map header with the seat token, opened in a new tab and hidden when there is no seat; "Map" on the forces page.
- [ ] **Step 7: Check in Chrome** at 1320 and 390 px wide, as a player and as the umpire, with undamaged, damaged, deck-closed and sunk ships staged through a temporary database. Check keyboard use, no sideways page scroll, no console errors, and Step 5 by stopping the server. Use one contact sheet.
- [ ] **Step 8: Run** the full suite. Expected: pass. **Commit** "Add the forces page with fleet view and ship records".

### Task 6: Print cards

**Files:** Modify `web/forces.js`, `web/forces.css`, `web/app.js`.

**Consumes:** `Ships.*` from Task 5; `GET /api/seats/{token}/engagements` as it is today.

- [ ] **Step 1: Build `#print/tf/<id>`:** one card per ship afloat. Card: name, hull number, class, outline at a common scale, AA first in a solid block, guns, torpedoes, speed, one box per point with present damage crossed, a thick edge on the box that closes the flight deck, and "<n> hits sink her". Add a "Print" button that calls `window.print()`.
- [ ] **Step 2: Build `#print/battle/<id>`:** a header page, then the same cards for each ship afloat in the battle, grouped by side for a surface action. Air header: time, position, day or night, attacking aircraft, CAP. Surface header: time, position, day or night, who is surprised, each side's torpedo factor. Torpedo factor is not in the engagement JSON, so add `doctrine: dict[Side, Doctrine] | None` to `PendingSheet` and fill it for surface actions. An id that is no longer pending shows "This battle has a result already."
- [ ] **Step 3: Add the buttons:** "Print cards" beside each battle awaiting a result in `app.js`, and on each task force in the fleet view.
- [ ] **Step 4: Print CSS:** `@page { size: letter; margin: 10mm }`, 2 × 4 cards to a page, no card split across pages, white background, controls hidden, legible in black and white.
- [ ] **Step 5: Check** with Playwright `page.pdf()`: TF 16 (10 ships) gives 2 pages; a surface battle gives a header page plus cards for both sides. Look at the pages as images.
- [ ] **Step 6: Run** the full suite, with an added assertion in `test_umpire_tabletop_surface_action` that `doctrine` has both sides. **Commit** "Print ship cards for the tabletop".

### Task 7: Report view, documents and release

**Files:** Modify `web/forces.js`, `web/forces.css`, `web/index.html`, `web/app.js`, `web/guide.html`, `README.md`.

- [ ] **Step 1: Build `#report`,** titled "After the battle". For each side: carrier-weeks lost, sunk ships, damaged ships with days out and return date (carriers first, then longest out), and aircraft lost by type. A side with no losses says so. While the endpoint gives 409, show its message.
- [ ] **Step 2: Add the chart** of carriers available by week, both sides, as a stepped line in inline SVG. Load the `dataviz` skill first. End the chart at the first week from which both sides stay constant, plus one, with a minimum of 4 weeks. Give the same numbers in a table for screen readers.
- [ ] **Step 3: Link it** from the map header and the forces page once `status.finished && !status.awaiting_umpire`.
- [ ] **Step 4: Update README and `guide.html`:** the library and how to add a class, the AA scale, causes in result JSON, repair time, the report, the forces page and printing.
- [ ] **Step 5: Full check in Chrome:** play a solo game to the end through the page, confirm that a hit appears on the right ship, then read the report. Check 1320 and 390 px.
- [ ] **Step 6: Run** the full suite, ruff and `docker build` (CI also builds the image; the JSON must be inside the package). Expected: pass.
- [ ] **Step 7: Commit, push, open the PR,** wait for CI, and ask the user before merging, because a merge deploys.
