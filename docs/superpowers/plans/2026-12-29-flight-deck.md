# Flight Deck Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give each carrier her own air group and a flight deck that takes time to work, so that strikes can be late and carriers can be caught with planes on deck.

**Architecture:** Planes move from the task force to a `Deck` on each carrier. A new module, `deck.py`, does one tick of crew work for a task force and knows nothing about battles. `engine.py` calls it, and hands it planes that come home. `forecast.py` runs the same tick on a copy with the enemy removed, and feeds the schedule and the warnings.

**Tech Stack:** Python 3.14, FastAPI, Pydantic 2, SQLite, pytest, ruff; plain JavaScript and SVG, no build step.

**Spec:** `docs/superpowers/specs/2026-12-29-flight-deck-design.md`. Approved mockup: `.superpowers/brainstorm/22370-1798558170/content/flight-deck.html` (local, not in git).

## Global Constraints

- Work on branch `flight-deck`. Two PRs: Tasks 1 to 7, then Task 8. Ask the user before each merge: a merge to `main` deploys.
- Use `uv` only. Run `uv run ruff check src tests` and `uv run pytest -q` before each commit. No new runtime dependencies.
- `step` stays deterministic and never changes its input. New dice use their own `_rng(state, salt)` stream.
- A player response never shows the enemy's deck state, except a scouting report, a strike report, or a battle that seat may resolve.
- In two-player games, no new event stops the clock.
- Rates for a CV / CVL: 12 / 8 planes in 10 minutes. A damaged CV with an open deck: 8. Deck limit, and most planes in one strike from her: 36 / 24.
- Times: arm 30 min, refuel 30, stand down 30, circle 30, patrol 120 plus 60 more if the deck is closed.
- Airbases and floatplanes keep instant launch and turnaround.
- Saved games open. Their planes start below on their group's carriers.
- An existing test may change only where the new rules make its old expectation wrong. Say which rule in the commit.
- README text follows STE-flavored style. Error messages and log text follow strict ASD-STE100.
- Commits end with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.

## Review Focus

1. A game saved before this change with strikes in the air and a tabletop battle pending: it opens, the result can be entered, and no aircraft are lost or gained (Tasks 1 and 3).
2. A carrier sinks, or her deck closes, while her strike is launching: planes in the air go on, planes aboard follow the rules, and the totals still add up (Task 3).
3. Two carriers, one deck closed, and more planes coming home than the open deck can hold: they land as space clears, and only planes past their limit ditch (Task 3).
4. The deck changes between drafting an order and sending it: the order is refused with a reason, and the rest of the draft stays (Tasks 5 and 7).
5. The preview call is slow, fails, or answers out of order: the last good schedule stays, marked as not current (Tasks 7 and 8).

## Files

| File | Responsibility |
|---|---|
| `src/flattop/deck.py` (new) | Rates, room, exposure, fire points, one tick of crew work |
| `src/flattop/forecast.py` (new) | Runs crew work ahead for one side; schedule blocks. Its own file because it needs both `engine` and `deck` |
| `src/flattop/balance.py` (new) | Computer-against-computer games and the three balance measures |
| `src/flattop/model.py` | `Deck` and its parts, `Ship.deck`, `TaskForce.forming`, `StrikeMission.parts`, conversion of old saves |
| `src/flattop/orders.py` | New order shapes |
| `src/flattop/engine.py` | Orders, landings, patrol, fire damage, sightings, events |
| `src/flattop/bot.py` | Deck doctrine |
| `src/flattop/view.py`, `server.py`, `store.py` | Forecast in the view; preview call |
| `src/flattop/scenario.py`, `report.py`, `repair.py`, `sheet.py` | Totals, `fire`, planes caught |
| `src/flattop/web/deck.js`, `deck.css` (new) | Panel, deck view, schedule |
| `src/flattop/web/app.js`, `forces.js`, `index.html`, `guide.html` | Order forms, air group on records and cards |
| `tests/test_deck.py`, `tests/test_forecast.py` (new) | Crew work; engine rules; forecast |

---

### Task 1: Air groups on carriers

Planes move to the ships. Launch and turnaround stay instant, so the suite stays green before the clockwork arrives.

**Files:** Modify `model.py`, `orders.py`, `engine.py`, `scenario.py`, `view.py`, `bot.py`, `scenarios/eastern_solomons.json`, existing tests. Create `tests/test_deck.py`.

**Interfaces — produces:**

```python
# model.py
Planes = dict[str, int]
class Landed(BaseModel):      aircraft: Planes; ready_at: datetime
class Patrol(BaseModel):      aircraft: Planes; up_since: datetime
class Returning(BaseModel):   aircraft: Planes; label: str; kind: EventKind; circled: int = 0  # minutes with the deck closed
class StrikePrep(BaseModel):
    id: str                   # shared by every carrier in the strike; becomes the mission id
    aircraft: Planes          # planes still aboard for this strike, on deck or below
    up: Planes = {}           # the part of `aircraft` that is on deck
    contact_id: str | None = None
    aim: Pos | None = None    # a point on the map, in place of a contact
    when: Literal["launch", "deck", "below"] = "launch"
    armed_at: datetime
    launching: bool = False
    clearing: bool = False
    stand_down_at: datetime | None = None   # set once its planes are below
class Deck(BaseModel):
    below: Planes = {}
    strike: StrikePrep | None = None
    landed: list[Landed] = []
    patrols: list[Patrol] = []
    want_patrol: int = 0
    returning: list[Returning] = []
    landings_first: bool = False
    aboard: Planes            # property: below + strike + landed

class Ship:            deck: Deck | None = None        # CV and CVL only
class TaskForce:       air: Planes                     # floatplanes only
                       forming: dict[str, dict[str, Planes]] = {}   # strike id -> ship -> planes in the air
                       carriers: list[Ship]            # property: CV and CVL afloat
                       aboard: Planes                  # property: air + every carrier's aboard
class StrikeMission:   parts: dict[str, Planes] = {}   # by ship name; empty for a base

# orders.py
class CapOrder:    unit_id: str; ship: str | None = None; fighters: int
class SearchOrder: ... ; ship: str | None = None       # needed for carrier aircraft
class StrikeOrder:
    source_id: str
    parts: dict[str, Planes] = {}                      # by ship name, for a task force
    aircraft: Planes = {}                              # for a base
    contact_id: str | None = None
    aim: Pos | None = None
    when: Literal["launch", "deck", "below"] = "launch"
```

- [ ] **Step 1: Write the failing tests** in `tests/test_deck.py`:

```python
def test_eastern_solomons_air_groups(s0):
    assert ship(s0, "Shokaku").deck.below == {"A6M": 26, "D3A": 27, "B5N": 18}
    assert ship(s0, "Zuikaku").deck.below == {"A6M": 25, "D3A": 27, "B5N": 18}
    assert ship(s0, "Enterprise").deck.below == {"F4F": 29, "SBD": 36, "TBF": 15}
    assert s0.tf("TF16").air == {"SOC": 5}

def test_totals_did_not_change(s0):
    assert aircraft_of(s0, JP) == JP_TOTAL and aircraft_of(s0, US) == US_TOTAL   # literals taken from main

def test_old_save_shares_planes_by_hangar():
    s = GameState.model_validate(old_save())          # tests/data/save_before_decks.json
    assert aircraft_of(s, JP) == OLD_JP_TOTAL and aircraft_of(s, US) == OLD_US_TOTAL
    assert {sh.name for sh in s.tf("KB").carriers if sh.deck.below} == {"Shokaku", "Zuikaku"}

def test_old_save_with_no_carrier_afloat_loses_no_floatplanes()   # air keeps SOC only; no error

def test_planes_go_down_with_their_own_carrier(s0):
    # sink Shokaku with a tabletop result; Zuikaku keeps 70 planes, the group loses 71

def test_strike_losses_come_off_the_larger_part(s0):
    # parts Shokaku 9 D3A, Zuikaku 6 D3A; 4 lost -> 5 and 6
```

  Make `save_before_decks.json` from `main` first: a solo tabletop game with one strike in the air, one search out, CAP up and one air battle pending. Trim its log.
- [ ] **Step 2: Run** `uv run pytest -q tests/test_deck.py`. Expected: failures on missing `deck`.
- [ ] **Step 3: Implement the model.** `GameState` gets an after-validator, `_planes_to_carriers`: for each task force with carriers afloat that have no deck, share each carrier type of `air` by hangar size, largest remainder first, ties by ship order. Old `cap` fighters become a `Patrol` up since `time`, with `want_patrol` set. A strike with no `parts` from a task force gets parts by the same rule. Floatplanes stay in `air`. `TaskForce.cap` stays readable from old saves and is then 0.
- [ ] **Step 4: Move engine, scenario and bot to the new shapes**, with instant launch. A strike from a task force must give `parts`. An order for carrier aircraft must name a carrier of that force. Errors: `"{ship}: no such carrier in {tf}"`, `"{ship}: only {n} {type} available"`.
- [ ] **Step 5: Update existing tests** to the new order shapes. Values must not change, except where a pooled count is now read from a ship.
- [ ] **Step 6: Run** the full suite and ruff. Expected: pass. **Commit.**

### Task 2: Crew work

A pure module: one task force, one tick, no enemy.

**Files:** Create `src/flattop/deck.py`. Test `tests/test_deck.py`.

**Interfaces — produces:**

```python
RATE = {"CV": 12, "CVL": 8}; RATE_DAMAGED = 8; LIMIT = {"CV": 36, "CVL": 24}
ARM_MIN = REFUEL_MIN = STAND_DOWN_MIN = CIRCLE_MIN = 30
PATROL_MIN = 120; PATROL_EXTRA_MIN = 60; PART_WAIT_MIN = 30

@dataclass(frozen=True)
class Outcome:                   # what the engine must act on; deck.py emits no events
    departed: list[str]          # strike ids whose last plane is up
    waiting: list[tuple[str, str]]      # (ship, reason): "ready", "no_target", "range", "daylight", "room", "landings"
    landed: list[tuple[str, Returning]]
    lost_patience: list[tuple[str, Returning]]   # past the circling limit: divert or ditch

def rate(ship: Ship) -> int                       # 0 if the deck is closed
def limit(ship: Ship) -> int
def on_deck(ship: Ship) -> int                    # strike planes up + landed
def armed_below(ship: Ship) -> int                # arming or armed, not up
def strike_minutes(ship: Ship, planes: int) -> int          # bring up and launch, whole ticks
def fire_points(points: int, caught: int, limit: int) -> int
def work(state: GameState, tf: TaskForce, *, due: Mapping[str, datetime],
         can_launch: Callable[[TaskForce, StrikePrep], str | None]) -> Outcome
```

`due` gives, for each ship, when her next strike or scouts arrive. `can_launch` returns a reason or `None`, so that `deck.py` does not work out ranges. Work reported at time `t` was done in the tick that ends at `t`.

- [ ] **Step 1: Write the failing tests.** Drive `work` in a loop with a helper `run(s, minutes)`. One test for each line:

```python
@pytest.mark.parametrize("ship_name,n,away,from_deck,from_below", [
    ("Enterprise", 12, 50, 10, 20), ("Enterprise", 24, 70, 20, 40), ("Enterprise", 36, 90, 30, 60), ("Ryujo", 24, 90, 30, 60)])
def test_strike_times(...)

def test_returned_strike_of_36_is_away_again_in_150_minutes()
def test_nothing_lands_or_launches_while_a_strike_is_up_or_coming_up()
def test_strike_first_stops_landings_once_armed_and_waits_for_room()      # 12 landed: strike of 36 starts when they go below
def test_landings_first_holds_a_strike_that_could_not_be_away_in_time()   # due in 50 min: 36 waits, 24 goes
def test_landings_first_takes_a_waiting_strike_down_before_planes_arrive()  # 36 up, 12 due at t: deck clear at t, up again after
def test_landings_first_never_stops_a_launch_that_has_started()
def test_circling_stops_when_landing_starts()        # damaged CV, 36 coming home: all land in 5 ticks, none lost
def test_planes_circle_30_minutes_then_are_handed_back()                  # reported in lost_patience at +30
def test_closed_deck_sends_planes_to_the_open_sister_at_once()            # uses her rate and space
def test_landed_planes_go_below_after_30_minutes_without_using_the_rate()
def test_full_deck_of_landed_planes_keeps_the_rest_waiting_without_loss()  # 48 home at once
def test_patrol_changes_every_two_hours_relief_first()
def test_patrol_stays_up_one_more_hour_behind_a_strike()                   # then lost_patience
def test_strike_on_deck_at_dawn_keeps_the_patrol_down()
def test_patrol_lands_at_dusk()
def test_wait_below_never_comes_up_by_itself()
def test_out_of_reach_strike_waits_below_then_comes_up_when_in_reach()
def test_strike_on_deck_at_sunset_goes_below_armed_and_can_come_up_in_the_night()
def test_launch_that_started_before_sunset_finishes()
def test_clear_the_deck_keeps_planes_armed_and_stand_down_takes_30_minutes_below()
def test_two_carriers_start_together_and_leave_as_one_strike()
def test_late_part_is_left_behind_after_30_minutes()
def test_damaged_carrier_works_at_8()

@pytest.mark.parametrize("points,caught,extra", [(1,12,0),(1,18,1),(1,36,1),(2,12,1),(2,18,1),(2,36,2),(3,12,1),(3,18,2),(3,36,3),(2,0,0),(2,60,2)])
def test_fire_points(points, caught, extra): assert fire_points(points, caught, 36) == extra

def test_no_plane_is_ever_made_or_lost_by_crew_work()   # 200 seeded random order mixes, 6 h each; total constant, no count below 0, on_deck <= limit
```

- [ ] **Step 2: Run them.** Expected: failures on a missing module.
- [ ] **Step 3: Implement.** For each carrier, in ship order: free landed planes that are due below; finish arming and standing down; then spend `rate(ship)` in the order of the spec's table in section 5. `fire_points = (2 * points * min(caught, limit) + limit) // (2 * limit)`. Launched planes go to `tf.forming[id][ship]`.
- [ ] **Step 4: Run** the full suite and ruff. Expected: pass. **Commit.**

### Task 3: The engine uses the deck

**Files:** Modify `engine.py`, `model.py` (event kinds), `orders.py`, `store.py` (`_keep_valid` fields). Test `tests/test_deck.py`, `tests/test_engine.py`, `tests/test_recovery.py`.

**Interfaces — consumes:** all of Task 2. **Produces:**

```python
# orders.py
class DeckOrder(BaseModel):
    tf_id: str
    ship: str
    action: Literal["launch_now", "clear", "stand_down", "strike_first", "landings_first", "retarget"]
    contact_id: str | None = None      # retarget
    aim: Pos | None = None
    when: Literal["launch", "deck", "below"] | None = None
class Orders: ... ; decks: list[DeckOrder] = []       # applied after cap, before searches

# engine.py
def due_home(state: GameState, tf: TaskForce) -> dict[str, datetime]
def strike_block(state: GameState, tf: TaskForce, prep: StrikePrep) -> str | None    # "no_target" | "range" | "daylight"

# new EventKind values, all private
"strike_ready", "strike_waiting", "deck_warning", "aircraft_ditched"
```

- [ ] **Step 1: Write the failing tests:**

```python
def test_strike_leaves_90_minutes_after_the_order(s0)            # 36 planes; strike_launched at +90; aim from the newest contact
def test_strike_at_a_map_point_finds_nothing_and_returns(s0)
def test_order_errors(s0)                                        # over the limit; second strike; deck closed; point out of reach; carrier of another force
def test_carrier_sunk_during_launch_keeps_planes_in_the_air(s0)  # 24 of 36 up: 24 go on, the rest are lost with her
def test_deck_closed_during_launch(s0)                           # 24 go on; 12 stand down and are Below 30 minutes later
def test_planes_from_a_sunk_carrier_find_another_deck(s0)
def test_no_deck_in_reach_means_ditching(s0)                     # event aircraft_ditched with the count
def test_two_groups_home_to_one_open_deck(s0)                    # Review Focus 3: 60 planes, one deck
def test_old_save_plays_to_the_end_with_constant_totals()        # Review Focus 1: resolve the pending battle; totals + losses = start
def test_two_player_clock_does_not_stop_for_deck_events(s0)
def test_solo_clock_stops_for_deck_events(s0)
def test_step_is_deterministic_and_does_not_change_its_input(s0)
```

- [ ] **Step 2: Run them.** Expected: failures.
- [ ] **Step 3: Implement.** Order inside a tick: move, surface, search, strikes, **decks**, damage control. `_apply_strike` makes a `StrikePrep` for each part. Missions coming home become `Returning` on their own carrier. A departed strike becomes a `StrikeMission` whose arrival counts from its last plane up. `lost_patience` goes to the nearest other open carrier or field within `DIVERT_NM`, under a carrier's own limits; if there is none, it ditches. `_cap_by_type` counts patrols in the air. Add the four kinds to `DEFAULT_INTERRUPTS` only. Emit each warning once.
- [ ] **Step 4: Update existing tests** whose times or counts assumed instant decks, and name the rule in the commit.
- [ ] **Step 5: Run** the full suite and ruff. Expected: pass. **Commit.**

### Task 4: Fire damage and what the enemy learns

**Files:** Modify `engine.py`, `model.py`, `repair.py`, `sheet.py`, `report.py`. Test `tests/test_deck.py`.

**Interfaces — produces:**

```python
Cause = Literal["bomb", "torpedo", "gunfire", "fire", "unknown"]
EnteredCause = Literal["bomb", "torpedo", "gunfire", "unknown"]     # HitReport.cause: a player cannot enter fire
PLANES_PER_POINT = 3
GOOD_LOOK_P = 1 / 3; SEEN_ON_DECK = 12
def caught(ship: Ship, limit: int) -> tuple[int, int]               # deck.py: (on deck, armed below)
def engagement_sheet(e, types, *, viewer: Side | None = None) -> str   # hides armed planes of the other side
```

- [ ] **Step 1: Write the failing tests:**

```python
def test_three_bombs_sink_a_full_deck(s0)                 # Shokaku, 36 up, bomb 3 -> sunk; history bomb 3, fire 3
def test_three_bombs_on_an_empty_deck_do_not(s0)          # damage 3, no fire entry
def test_torpedoes_burn_planes_armed_below_not_on_deck(s0)
def test_each_point_destroys_three_planes(s0)             # bomb 1 with 18 up: 2 points, 6 planes, from the deck first
def test_fire_never_exceeds_capacity(s0)
def test_gunfire_adds_no_fire(s0)
def test_player_cannot_enter_fire(client)                 # 422
def test_good_look_reports_the_deck(s0)                   # patched dice: "planes on deck" at 12, "decks clear" at 11, silent when not a good look or under cloud
def test_good_look_does_not_change_other_dice(s0)         # same positions and errors as without it
def test_strike_report_mentions_a_full_deck(s0)
def test_sheet_hides_the_enemys_armed_planes(s0)          # viewer US, target KB: no "armed below"; own ships show both
```

- [ ] **Step 2: Run them.** Expected: failures.
- [ ] **Step 3: Implement.** Add up a battle's points by cause for each ship, apply the hits, then the fire. `repair.py`: `fire` uses the bomb rate. The report text for torpedo fire: `"{ship}: armed aircraft burned below. {n} more points of damage."`
- [ ] **Step 4: Run** the full suite and ruff. Expected: pass. **Commit.**

### Task 5: Forecast and preview

**Files:** Create `src/flattop/forecast.py`, `tests/test_forecast.py`. Modify `view.py`, `store.py`, `server.py`, `engine.py` (warnings).

**Interfaces — produces:**

```python
class Block(BaseModel):
    lane: Literal["strike", "scouts", "patrol", "deck"]
    kind: Literal["arm", "up", "ready", "launch", "down", "flying", "circle", "land", "refuel", "strike", "open"]
    start: datetime; end: datetime; planes: int
class DeckForecast(BaseModel):
    blocks: list[Block]; ready_at: datetime | None; away_at: datetime | None
    conflicts: list[str]                   # plain sentences for the player
def forecast(state: GameState, side: Side, minutes: int = 120) -> dict[str, DeckForecast]   # by ship name

class SideView:  forecast: dict[str, DeckForecast]
class Preview(BaseModel):  forecast: dict[str, DeckForecast]; decks: dict[str, Deck]
Store.preview(token: str, orders: Orders) -> Preview          # 403 for the umpire, 422 with the reason
POST /api/seats/{token}/preview
```

`Deck` also keeps `recent: list[Block]`, the last 30 minutes of work.

- [ ] **Step 1: Write the failing tests:**

```python
def test_forecast_matches_what_happens(s0)      # 36-plane strike, 8 scouts due, patrol: ready_at and away_at equal the events of a real run with no enemy near
def test_forecast_does_not_change_the_state(s0)
def test_forecast_knows_nothing_of_the_enemy(s0)  # same result with every enemy unit moved or removed
def test_warning_30_minutes_before_planes_are_due_to_a_closed_deck(s0)   # once only
def test_preview_shows_the_draft_and_changes_nothing(client)
def test_preview_refuses_with_a_reason(client)                           # Review Focus 4
def test_no_enemy_deck_in_any_player_response(client)                    # walk every allied and japan response over a full strike cycle
def test_view_with_forecast_is_fast(s0)                                  # under 0.5 s
```

- [ ] **Step 2: Run them.** Expected: failures.
- [ ] **Step 3: Implement.** Copy the state, drop the other side's units, missions and pending battles, then loop `_move` and the deck step. A strike still outbound is due home after its arrival plus the same flight time.
- [ ] **Step 4: Run** the full suite and ruff. Expected: pass. **Commit.**

### Task 6: Computer opponent and balance

**Files:** Modify `bot.py`. Create `src/flattop/balance.py`. Test `tests/test_bot.py`.

**Interfaces — produces:** `balance.play(seed: int) -> Counter[str]`; command `uv run python -m flattop.balance 24`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_bot_arms_one_deckload_before_dawn_and_waits_below(s0)
def test_bot_launches_the_armed_strike_on_a_fresh_carrier_report(s0)
def test_bot_searches_with_floatplanes_first(s0)
def test_bot_uses_landings_first_until_it_knows_of_a_carrier(s0)
def test_bot_orders_are_always_legal(s0)     # six seeds, both sides, to the end: _keep_valid drops nothing
```

- [ ] **Step 2: Run them.** Expected: failures.
- [ ] **Step 3: Implement** the doctrine in the spec, from the `SideView` only.
- [ ] **Step 4: Measure.** Run 24 games in at most 5 processes. Targets: 30% to 45% of carrier strikes ordered attack a group; 15% to 30% of attacks catch planes arming or on deck; 2 to 3.5 carriers sunk in a game. Outside a target: change one rate or limit at a time, measure again, and record each run in the ledger for the user. Do not change the fire rule: the user chose it.
- [ ] **Step 5: Run** the full suite and ruff. **Commit** with the measures in the message.

### Task 7: Panel, orders, sheets and guide

**Files:** Create `web/deck.js`, `web/deck.css`. Modify `app.js`, `index.html`, `forces.js`, `forces.css`, `guide.html`, `README.md`.

**Interfaces — produces (deck.js, used by Task 8):**

```javascript
const Decks = {
  preview: null,        // last good Preview
  stale: false,         // true while it does not match the draft
  request(draft),       // waits 250 ms; only the newest answer counts; keeps the last good one on failure
  of(shipName),         // { deck, forecast }, from the preview or the view
};
function deckPanel(tf, ship)   // mockup C
function deckOrders(tf, ship)  // the buttons and the standing order, shared with the deck view
```

- [ ] **Step 1: Write the browser check** (scratch script, installed Chrome), and see it fail: select TF 16; order 36 planes; the panel shows arming with ready and away times before sending; send; advance; the boxes fill 12, 24, 36; change to "Landings first"; launch; no console errors; no sideways scroll at 390 px.
- [ ] **Step 2: Build panel C** and the order forms: one row of aircraft inputs for each carrier, a target list with contacts, "Point on the map" and "No target yet", and the three "when armed" choices. Patrol is set for each carrier. Scouts name their carrier.
- [ ] **Step 3: Refused orders and a failed preview.** Check Review Focus 4 and 5: a refused preview shows the reason beside the order and keeps the draft; a failed one keeps the last schedule with "Not current".
- [ ] **Step 4: Forces page, cards and battle form:** air group and deck state on the record and card, planes caught with the multiplier in the form, `fire` as "Fire among aircraft".
- [ ] **Step 5: Guide and README:** a "Flight deck" section with the times, the standing order and the danger table. Replace the lines on instant strikes and pooled aircraft.
- [ ] **Step 6: Check in Chrome:** the script from Step 1, a full solo game to the end, a tabletop battle with planes caught, and one contact sheet.
- [ ] **Step 7: Run** the full suite and ruff. **Commit.** Whole-branch review, fixes, push, **PR 1**, wait for CI, and ask before merging.

### Task 8: Deck view and schedule

**Files:** Modify `deck.js`, `deck.css`, `app.js`, `index.html`, `guide.html`. Branch from the updated `main`.

**Interfaces — consumes:** `Decks`, `deckOrders`. **Produces:** `deckView(tf, ship)`, `schedule(forecast)`; address `#deck/{tf}/{ship}`.

- [ ] **Step 1: Write the browser check** and see it fail: open from the panel; plane counts in the drawing equal the deck data for each state; the schedule's blocks match the forecast; Back returns to the map with the draft intact; at 390 px only the schedule scrolls sideways, inside its box; the keyboard reaches every order; reduced motion is respected.
- [ ] **Step 2: Build A** from the mockup. American and Japanese decks differ in color. The island and length come from the class. *Ryujo* has no island. Plane types differ in size as well as color; planes on the way up are outlines.
- [ ] **Step 3: Build B** from `forecast` and `recent`, with the line for now and the conflicts as text under it.
- [ ] **Step 4: Redraw** on new state and on preview without losing focus, scroll or the draft. Check Review Focus 5 again here.
- [ ] **Step 5: Check in Chrome** at desktop and phone width, both sides, a carrier with a closed deck, and a sunk carrier.
- [ ] **Step 6: Run** the full suite and ruff. **Commit.** Review, fixes, push, **PR 2**, wait for CI, and ask before merging.
