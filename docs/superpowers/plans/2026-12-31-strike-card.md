# Strike Card Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The player clicks an enemy contact, picks who launches, and orders, times and aims a strike on one card.

**Architecture:** The server makes a `StrikePlan` with the forecast's own run of the engine, and returns it with the preview of the draft. A new page file `strike.js` holds the card and draws its aim on the map. The present strike form and the strike buttons of the deck view go, and the deck view uses the card's launch control.

**Tech Stack:** Python 3.14, Pydantic 2, FastAPI, plain JS, MapLibre, Playwright with Chrome.

**Spec:** `docs/superpowers/specs/2026-12-31-strike-card-design.md`

## Global Constraints

- Branch `strike-card`, cut from `wind`. It merges after `wind`. If `wind` changes, merge it in.
- No new kind of order. Saved games, recordings and the replay open as before.
- Words: "Ready strike" (carriers), "Launch strike" (airfields), "Launch", "Hold on deck", "Hold below", "Launch now", "Stand down". The orders behind them stay `launch`, `deck`, `below`, `launch_now`, `stand_down`.
- Find distance: 30 nm by day, 8 nm at night, a front's `acquire_nm` if that is less. Good up to 1.0 times that distance, Fair up to 1.6, Poor above.
- Suggested load: ready dive bombers, then torpedo bombers, up to the room on deck; no fighters. Airfield: all bombers.
- Nothing in a plan comes from the enemy's true position or from a future wind shift.
- The page calculates no distance, reach or time of a strike itself.
- Error texts in strict STE. Python has type hints. Ruff is clean.

## Review Focus

1. The draft holds an order that the server refuses, and the card holds a good one (and the reverse): each error shows at its own place, and the other part still works. (Task 2, 3)
2. The contact on the card is lost, or its strike leaves or stands down, when the phase ends: the card shows the new state or closes, and no error shows. (Task 4)
3. The player changes the carrier, the planes and the hold faster than the server answers: an old answer never shows as current. (Task 3)
4. One of two carriers in a strike is hit, sunk or closed: the card still opens, and its orders go only to ships that can take them. (Task 4)
5. The same strike is changed on the card and in the deck view in one phase: the last order counts, and both show it. (Task 4)

---

### Task 1: "Below" takes planes below, and one find distance

**Files:**
- Modify: `src/flattop/engine.py` (`_apply_deck`, `acquire_nm`), `src/flattop/model.py` (`front_over`)
- Test: `tests/test_deck.py`, `tests/test_weather.py` (or the file that tests `acquire_nm` now)

**Interfaces:**
- Produces: `engine.find_nm(state: GameState, pos: Pos, at: datetime) -> float`; `GameState.front_over(p: Pos, t: datetime | None = None) -> Front | None`. `acquire_nm(state, tf)` returns `find_nm(state, tf.pos, state.time)`.

- [ ] **Step 1: Write the failing tests**
  - `test_a_new_target_with_below_takes_the_planes_below`: 24 up, order `clear`, then `retarget` with an aim and `when="below"`: no planes on deck after 60 minutes, and the strike has the new aim. Today 24 stay up.
  - `test_below_alone_takes_the_planes_below`: 24 up, `retarget` with `when="below"` and no target: none on deck after 60 minutes.
  - `test_launch_after_below_brings_them_up_again`: then `retarget` with `when="launch"`: they leave.
  - `test_find_nm`: 30.0 at 12:00, 8.0 at 02:00, 10.0 at 12:00 under a front with `acquire_nm=10`, 8.0 under it at 02:00, and 30.0 at a time when the front has drifted away.
- [ ] **Step 2: Run them.** Expected: the first two fail with `24 == 0`, `find_nm` is missing.
- [ ] **Step 3: Implement.** In the `retarget` branch, `clearing` is `q.when == "below" and bool(q.up)`.
- [ ] **Step 4: Run the unit suite.** Expected: all pass. A record of a computer game that changes is a ruling in the ledger: check in the record that the first difference is a strike taken below.
- [ ] **Step 5: Start the balance run in the background,** on a separate copy: 60 games for Eastern Solomons and each open pair, with wind, fix against no fix, same seeds.
- [ ] **Step 6: Commit** "Take planes below when their strike must wait there"

### Task 2: The plan of a strike

**Files:**
- Create: `src/flattop/strikeplan.py`
- Modify: `src/flattop/forecast.py` (keep each strike's departure and each force's place per tick), `src/flattop/store.py` (`preview`), `src/flattop/server.py`
- Test: `tests/test_strikeplan.py`, `tests/test_api.py` (or the file that tests `/preview` now)

**Interfaces:**
- Consumes: `engine.find_nm`, `engine._aim`, `contacts.estimate`, `wind.launch_place`, `deck.move_minutes`.
- Produces, in `strikeplan.py`:

```python
class Leg(BaseModel):
    kind: Literal["arm", "up", "turn", "launch", "fly"]
    start: datetime
    end: datetime

class StrikePlan(BaseModel):
    strike_id: str | None = None
    launch_from: Pos | None = None          # where the last plane takes off
    aim: Pos | None = None                  # None: no target
    distance_nm: float | None = None
    reach_nm: float
    in_reach: bool | None = None
    ready_at: datetime | None = None        # on deck; with "below": armed
    away_at: datetime | None = None         # None: not in the forecast
    arrive_at: datetime | None = None
    minutes_to_leave: int                   # from the order to the last plane away, for a hold
    waits: str | None = None                # why it is not away in the forecast, in words
    legs: list[Leg] = []
    report_age_minutes: int | None = None   # at arrival
    uncertainty_nm: float | None = None     # at arrival
    find_nm: float | None = None
    cloud_nm: float | None = None           # a front touches a circle, but not the aim point
    chance: Literal["good", "fair", "poor"] | None = None
    newest: Newest | None = None            # in the air only
    error: str | None = None                # the server refuses this order

class Newest(BaseModel):
    reported_at: datetime
    off_nm: float                           # from the target point, at arrival
    inside: bool

class Launcher(BaseModel):
    unit_id: str
    ship: str | None                        # None: an airfield
    distance_nm: float | None
    in_reach: bool | None
    load: Planes                            # the suggested load
    ready: Planes                           # what it has for a strike
    limit: int | None                       # places on deck
    why_not: str | None                     # it cannot be picked
    strike_id: str | None                   # it prepares this one

class CardQuery(BaseModel):
    order: StrikeOrder | None = None        # a strike that is not in the draft
    strike_id: str | None = None            # or one that exists: in preparation or in the air
    contact_id: str | None = None           # the target for the rows
    aim: Pos | None = None

class CardAnswer(BaseModel):
    plan: StrikePlan | None = None
    launchers: list[Launcher] = []

def answer(state: GameState, side: Side, q: CardQuery) -> CardAnswer: ...   # `state` has the draft orders
```

  - `POST /api/seats/{token}/preview` takes the present orders plus `card: CardQuery | None = None` (`class PreviewRequest(Orders)`), and `Preview` gets `card: CardAnswer | None = None`. The draft that the player sends with `/orders` has no `card`.

How: `answer` applies `order` to its own copy, so an error becomes `plan.error` and does not refuse the draft. The figures of a strike that leaves in the forecast come from the `StrikeMission` of that run (`aim`, `launched_at`, `arrive_at`). For one that does not leave, they come from `_aim` at the first time it could leave. The rows use one run without the strike for the places of the forces, then arm + up + turn + launch for the load, with no waiting.

- [ ] **Step 1: Write the failing tests**
  - `test_the_plan_is_what_the_engine_does`, for 12, 24 and 36 planes, with and without wind, a contact on course 000 and 180 at 20 kn, and a point: play the order with `step`; `away_at` is the time of `strike_launched`; `aim`, `arrive_at` and the distance (to 1 nm) are those of the mission; the strike attacks at `arrive_at`.
  - `test_in_reach_is_what_launches`: 5 nm inside the reach leaves, 5 nm outside does not and has `waits == "The target is out of reach."` With `when="deck"` it is on deck all the same.
  - `test_a_hold_has_no_arrival`: `below`: `ready_at` is the armed time, `away_at` is None, `minutes_to_leave` is 30 + 10 + 30 for 36 planes that need the turn; `deck`: 40.
  - `test_a_strike_that_waits_for_landings_says_so`: `waits == "It waits for planes to land."`
  - `test_the_report_at_arrival`: age, uncertainty = error + 12 nm for each hour, and `chance` at 1.0, 1.6 and just above each.
  - `test_night_and_cloud`: arrival after dusk: `find_nm == 8`; aim under a front: 10; a front that only touches a circle: `find_nm == 30`, `cloud_nm == 10`.
  - `test_launchers`: nearest first; a busy carrier has `strike_id` and `why_not`; a closed deck; an airfield at night: `why_not == "Airfields launch strikes in daylight only."`; loads of 36 and 24 at most, no fighters; a force with no carrier is not in the list.
  - `test_two_carriers_make_one_plan`; `test_a_strike_in_the_air_has_the_newest_report` (inside and outside the circle).
  - `test_a_bad_card_does_not_refuse_the_draft`, `test_a_bad_draft_still_gives_422`, `test_the_card_changes_nothing` (the stored game is the same).
  - `test_the_card_knows_no_secrets`: move the enemy's true position, course and planes and put a wind shift in the future: the answer is equal.
- [ ] **Step 2: Run them.** Expected: FAIL, no module `flattop.strikeplan`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the unit suite, then measure** one preview with a card for the largest open start. Expected: all pass, under 100 ms on this computer.
- [ ] **Step 5: Commit** "Plan a strike with the engine's own forecast"

### Task 3: The card for a new strike

**Files:**
- Create: `src/flattop/web/strike.js`, `src/flattop/web/strike.css`, `tests/browser/test_strike_card.py`
- Modify: `web/index.html`, `web/app.js` (remove `strikeForm`, `launchOf`, the strike part of `airOrders`; `targetContact`, `drawMap`, `onMapClick`), `web/column.js` (`card`), `web/deck.js` (`Decks.request` sends the card), `web/wind.js` (remove `Wind.launch` and `launchText`), `tests/browser/pages.py` and the tests that used the old form, `.github/workflows/ci.yml` (a browser part for the card)

**Interfaces:**
- Consumes: `CardQuery`, `CardAnswer`.
- Produces: `Strike.open({contact, unit, ship, strikeId, draft})`, `Strike.close()`, `Strike.at` (what is open, or null), `Strike.query()` (the `card` of the request), `Strike.answer()` (`{plan, launchers, stale}`), `Strike.panel()` (the element), `Strike.draw({poly, line, add})` (the map), `Strike.launchControl(when, onPick, disabled)`. In `pages.py`: `open_strike(page, contact="A-C9", by="Enterprise")`, `ready_strike(page, contact, by, **planes)`; `add_strike` keeps its name and uses them.

The card uses the place and the look of `#card`. The typed form stays in `S.forms` until the phase ends, by target. The mockup shows order and look: `.superpowers/brainstorm/11770-1798719949/content/strike-card-2.html`.

- [ ] **Step 1: Write the failing browser tests**
  - `test_from_contact_to_order`: a click on the ring of A-C9 opens the card; Enterprise is picked; the boxes hold the suggested load; a click on "Ready strike" puts the strike in "Orders this phase"; the server gets `contact_id`, `parts` and `when`.
  - `test_the_times_are_the_times_of_the_game`: read "Away" and "Over the target", play on, and find both times in the log.
  - `test_ways_to_open`: the "Target" button in the column in each of the three layouts, "Ready a strike" on a force card, and in the deck view (it goes to the map).
  - `test_one_card_at_a_time`: a click on a force closes it; Escape and the close button close it and return the focus.
  - `test_two_carriers_of_one_force`: Shokaku and Zuikaku picked, one order with both; a pick in another force replaces them.
  - `test_who_cannot_launch_says_why`, `test_an_airfield_launches_at_once` ("Launch strike", no launch control), `test_an_airfield_aims_at_a_point`.
  - `test_a_point`: pick, move it, too far: button off and the server's reason shown.
  - `test_the_map_shows_the_aim`: yellow circle with radius `find_nm`, dashed circle with `uncertainty_nm`, line from `launch_from`; no dashed circle for a point; all gone when the card closes.
  - `test_the_words_for_the_report`: Good, Fair, Poor, and the clouds line.
  - `test_not_current_until_the_answer_comes`: with a slow server, change the planes twice: "Not current" shows, the button stays usable, and the first answer never shows.
  - `test_an_error_shows_at_its_place`: too many planes on the card and a good draft; then a bad draft and a good card.
  - `test_typing_survives_a_redraw`, `test_change_and_remove_a_strike_that_is_not_sent` ("Update strike", "Remove"), `test_no_contact_starts_with_a_point`, `test_the_umpire_gets_no_card`, `test_the_phone` (390 wide: below the map, nothing sideways).
- [ ] **Step 2: Run them.** Expected: FAIL, no card opens.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Move the old tests to the new helpers.** A test of a rule that is gone (for example the menu "When armed") is replaced, not only deleted: name the new one in the ledger.
- [ ] **Step 5: Run the browser suite.** Expected: all pass.
- [ ] **Step 6: Commit** "Order a strike from the enemy contact"

### Task 4: The card after the order

**Files:**
- Modify: `web/strike.js`, `web/deck.js` (`deckOrders`), `web/upcoming.js` and `web/column.js` (open the card), `web/app.js` (click on a strike)
- Test: `tests/browser/test_strike_card.py`, `tests/browser/test_deck_view.py`

**Interfaces:**
- Consumes: `Strike.open({strikeId})`, `Strike.launchControl`, `giveDeckOrder`.
- Produces: `giveStrikeOrder(tf, strikeId, order)`: one deck order for each carrier that needs one. `retarget` goes to one working carrier of the strike, because the engine gives it to all. `stand_down` goes to each on the card, and to one in the deck view.

- [ ] **Step 1: Write the failing browser tests**
  - `test_the_card_follows_the_strike`: order, next phase, a click on A-K1 in "Coming up", and on Enterprise's row: the same card, title "Strike A-K1 from Enterprise", with the finished steps marked.
  - `test_the_launch_control_after_the_order`: each choice sends `retarget` with `launch`, `deck` or `below`; planes on deck and "Hold below": the deck is empty an hour later.
  - `test_launch_now`: 12 of 24 up: "Launch 12 now", the order is `launch_now`; not there at night, with no target or with none up.
  - `test_change_the_target_and_hold_below_in_one_phase`: one order carries both.
  - `test_aim_at_a_point_after_the_order`.
  - `test_two_carriers_one_strike`: a hold on the card counts for both; stand down on the card for both; in the deck view, "Stand down Shokaku" for her only.
  - `test_launching_takes_no_orders`; `test_in_the_air`: arrival, newest report inside and outside, "home" time after the attack.
  - `test_the_card_when_things_end`: the strike lands, stands down, or its contact is lost: the card changes or closes, with no error on the page.
  - `test_a_carrier_of_the_strike_is_hit`: the card opens, and orders go only to the other.
  - `test_the_deck_view_and_the_card_agree`: an order in one shows in the other.
  - `test_the_danger_shows`: "If she is hit now" with planes on deck.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** The deck view keeps the standing order, the patrol and "Stand down {ship}".
- [ ] **Step 4: Run the browser suite.** Expected: all pass.
- [ ] **Step 5: Commit** "Keep one card for a strike until it is home"

### Task 5: Guide, checks and pull request

- [ ] **Step 1: Guide:** a section "Order a strike" (contact, who launches, when ready, the two circles, the table of report ages from the spec's figures, night and clouds, nearest group). It replaces the present text on ordering, "When armed" and "Pick the point". Correct every old button name: `grep -n "Add strike\|When armed\|Clear the deck\|Wait on deck\|Pick the point" -r src/flattop/web README.md` finds nothing.
- [ ] **Step 2: One contact sheet** in Chrome: new strike, held on deck, in the air, old report, point, airfield, deck view, phone. Look for text that is cut and circles that hide markers.
- [ ] **Step 3: Read the balance run of Task 1.** A side above 65% in a battle where it was not before goes to the user. Change no values.
- [ ] **Step 4: Full suite and ruff,** in parallel parts. Expected: all pass.
- [ ] **Step 5: One fresh review of the branch,** one fix pass, each fix with a test that failed first.
- [ ] **Step 6: Pull request and CI.** The merge waits for the user's yes.
