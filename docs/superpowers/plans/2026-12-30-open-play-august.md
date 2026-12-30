# Open Play, August 1942 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A player can start a new, generated late August 1942 battle with a chosen attacker, a hidden objective and hidden extras.

**Architecture:** One JSON file for each phase holds forces, targets, extras and start points. A pure module, `openplay.py`, checks the choices and builds a normal `GameState` from the file, the choices and a seed. The store keeps a game in a "setup" state until every player is ready, then builds it once. The engine does not change; the bot reads a new public list of targets from its view.

**Tech Stack:** Python 3.14, Pydantic 2, FastAPI, SQLite, plain JS, Playwright. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-30-open-play-august-design.md`

## Global Constraints

- Start 1942-08-23 04:00, end 1942-08-26 23:50. Area: west 143, east 170, south -21, north 0. Daylight and doctrine as in Eastern Solomons.
- The area, bases, landing force, landing start point, points to spend and head start never depend on the target. Points and head start may depend on the attacker.
- No player response before the end holds the enemy's objective, extras, seed or points to spend. The umpire may see all.
- Score is always kept. Weather is always random, over the phase area.
- Weather, start points, bot target, bot extras and battle each use a separate random draw.
- "Ready" is final. Points not spent are lost. Each extra can be bought once.
- Eastern Solomons, its bot play and its balance do not change. Old saves open and run.
- Line length 120. Error and log text in strict ASD-STE100. Building a start takes under 2 s.
- Balance for each of the 6 pairs over at least 100 games: neither side wins more than 65%, landings complete 15% to 60%, no steps on land. If tuning cannot reach this, stop and bring the numbers to the user.

## Review Focus

1. Both players press "Ready" at the same moment, or one presses twice: the game is built once, and the first choice stands. (Task 3)
2. A player reloads, or opens the forces page, while the game waits for setup: a clear page, not an error or an empty map. (Tasks 3 and 6)
3. The phase file changes in a deploy after one player is ready: an accepted choice still builds, with an extra that is gone left out. (Task 3)
4. The defender compares two games, or reads any response, to find the target: nothing differs at the start. (Tasks 2 and 3)
5. The landing force is driven off and comes back late, or all its transports are sunk: escorts that were bought do not sit still or steam for the beach for ever. (Task 4)

---

### Task 1: Ship classes

**Files:**
- Modify: `src/flattop/data/ship_classes.json`
- Test: `tests/test_ships.py`

**Interfaces:**
- Produces: class keys `wasp`, `pensacola`, `county`, `leander`, `benson`, `bagley`, `attack_transport`, `kongo`, `takao`, `aoba`, `nagara`.

- [ ] **Step 1: Change the tests.** In `test_library_covers_the_scenario`, the library has 32 classes. Add:

```python
def test_open_play_classes():
    lib = ship_classes()
    got = {k: (lib[k].type, lib[k].side, lib[k].length_m, lib[k].speed_kn, lib[k].aa) for k in (
        "wasp", "pensacola", "county", "leander", "benson", "bagley", "attack_transport", "kongo", "takao", "aoba", "nagara")}
    assert got == {
        "wasp": ("CV", "allied", 226, 29.5, 5), "pensacola": ("CA", "allied", 178, 32.5, 4),
        "county": ("CA", "allied", 192, 31.5, 4), "leander": ("CL", "allied", 169, 32.5, 4),
        "benson": ("DD", "allied", 106, 37.5, 4), "bagley": ("DD", "allied", 104, 38.5, 2),
        "attack_transport": ("AP", "allied", 150, 18, 2), "kongo": ("BB", "japan", 222, 30, 6),
        "takao": ("CA", "japan", 204, 34, 5), "aoba": ("CA", "japan", 185, 33, 4), "nagara": ("CL", "japan", 162, 36, 3)}
```

- [ ] **Step 2: Run** `uv run pytest -q tests/test_ships.py`. Expected: 2 fail, on the count and on `KeyError: 'wasp'`.
- [ ] **Step 3: Add the 11 classes.** The other ratings are those of the type (`test_only_aa_and_speed_differ_from_the_generic_type`). Check lengths and speeds against each class's Wikipedia page; if one differs by more than 2%, use the source, change the test and record it. Draw each outline in the manner of the nearest present class, with what makes it known: *Wasp*'s island, *Kongo*'s pagoda mast and two funnels, *Takao*'s large bridge, *County*'s three funnels, *Nagara*'s three funnels.
- [ ] **Step 4: Run** the same command. Expected: PASS. Render the 11 outlines at one scale into one contact sheet of at most 1600×2000 and look at it once.
- [ ] **Step 5: Commit** "Add eleven ship classes for open play".

### Task 2: The phase file and the generator

**Files:**
- Create: `src/flattop/phases/__init__.py`, `src/flattop/phases/august_1942.json`, `src/flattop/openplay.py`
- Modify: `src/flattop/model.py` (`Target`, `OpenRecord`, `GameState.open`), `src/flattop/view.py` (`SideView.targets`), `src/flattop/report.py`
- Test: `tests/test_openplay.py`

**Interfaces:**
- `model.py` (`Target` is taken there by strikes, so): `class LandingTarget(BaseModel): key: str; name: str; pos: Pos` and `class OpenRecord(BaseModel): attacker: Side; targets: list[LandingTarget]; objective: str; extras: dict[Side, list[str]]` (names of what was bought). `GameState.open: OpenRecord | None = None`.
- `view.py`: `SideView.targets: list[LandingTarget] = []`, `SideView.attacker: Side | None = None`. Nothing else of `OpenRecord`.
- `report.py`: `BattleReport.open: OpenRecord | None`.
- `openplay.py`:

```python
class Choice(BaseModel):          # frozen, extra="forbid"
    extras: list[str] = []        # keys
    objective: str | None = None  # key; the attacker only
class Extra(BaseModel):
    key: str; name: str; points: int = Field(ge=1)
    force: TaskForce | None = None                # a new group; its `pos` is the fixed point
    ships: dict[str, list[Ship]] = {}             # task force id -> ships that join it
    air: dict[str, dict[str, int]] = {}           # airbase id -> aircraft
class Offer(BaseModel):           # what one player may see before the start
    attacker: Side; side: Side; points: int
    targets: list[LandingTarget]; extras: list[OfferedExtra]   # key, name, points
    forces: list[OfferedForce]    # name and ship names; bases: name and aircraft as text
def list_phases() -> dict[str, str]                                  # key -> name
def load_phase(key: str) -> Phase                                    # cached; ValueError for an unknown key
def offer(phase: Phase, attacker: Side, side: Side) -> Offer
def check_choice(phase: Phase, attacker: Side, side: Side, c: Choice) -> None   # ValueError with the reason
def draw_choice(phase: Phase, attacker: Side, side: Side, seed: int) -> Choice  # the bot's
def build(phase: Phase, attacker: Side, choices: dict[Side, Choice], seed: int) -> GameState
```

- `Phase` holds: `name`, `time`, `end`, `area`, `daylight`, `doctrine`, `aircraft_types`, `bases`, `forces` (both sides, `pos` is the fixed point), `landing: dict[Side, TaskForce]`, `targets: dict[Side, list[LandingTarget]]` (by attacker), `extras: dict[Side, list[Extra]]`, `points: dict[Side, dict[Side, int]]` and `head_start: dict[Side, dict[Side, int]]` (attacker, then side).

**Values in the file:**
- Forces TF11, TF16, KB, RYU: ships and aircraft copied from `eastern_solomons.json`. Landing forces `LANDJ` "Japanese landing force" and `LANDA` "Allied landing force". The ships, bases, aircraft and extras are the spec's tables.
- Fixed points: TF11 -12.5, 160.0; TF16 -12.8, 160.8; Wasp group -13.8, 161.5; KB -2.2, 161.0; RYU -2.6, 159.6; battleships -2.0, 160.0; *Atago* group -2.0, 162.0; *Chokai* group -5.0, 153.6; LANDJ -5.4, 153.0; LANDA -15.0, 155.0. Each unit starts at the nearest water to a random point within 60 nm of its point, and at least 350 nm from every enemy carrier group.
- *Wasp* air: 25 F4F, 26 SBD, 10 TBF. Cruisers with floatplanes: 4 SOC or 3 E13A for each group that has a heavy cruiser or a battleship.
- New types: `P40` fighter, 175 kn, strike 200 nm, air combat 1.0. `B26` level, 190 kn, strike 400 nm, search 400 nm, hit 0.04, damage 1. `HUD` Hudson, search, 140 kn, search 400 nm.
- Keys: targets `guadalcanal`, `milne_bay`, `port_moresby`, `rekata`, `shortland`, `buna`; extras `wasp`, `destroyers`, `sbd`, `f4f`, `b17`, `pby`, `battleships`, `atago`, `chokai`, `g4m`, `a6m`, `seaplanes`.
- Points 12 for each side and head start 0, for both attackers, until Task 5.

- [ ] **Step 1: Write the failing tests.** `PAIRS` is each attacker with each of its three targets; `game(attacker, target, seed, extras=())` builds with those extras for the attacker's enemy too, when it has them.

```python
@pytest.mark.parametrize(("attacker", "target"), PAIRS)
def test_every_start_is_fair_and_at_sea(attacker, target):
    for seed in range(40):
        s = game(attacker, target, seed, extras=ALL)          # ALL: build() itself does not check points
        assert all(s.area.contains(t.pos) and not is_land(t.pos) for t in s.task_forces)
        cv = {side: [t.pos for t in s.task_forces if t.side is side and t.carriers] for side in Side}
        assert min(distance_nm(a, b) for a in cv[US] for b in cv[JP]) >= 350
        land = s.tf("LANDJ" if attacker is JP else "LANDA")
        hours = length_nm(land.pos, route(land.pos, land.objective, s.area)) / 10
        assert 25 <= hours <= 70 and land.speed_kn == 10
        assert all(t.waypoint is None for t in s.task_forces if t is not land)
        assert s.keep_score and s.weather and s.start_air[US]

def test_the_defender_sees_the_same_start_for_every_target():
    for attacker in Side:
        views = {view(game(attacker, t, 7), attacker.enemy).model_dump_json() for a, t in PAIRS if a is attacker}
        assert len(views) == 1

def test_views_hold_the_target_list_only():
    s = game(JP, "milne_bay", 3, extras=["wasp", "g4m"])
    v = view(s, US)
    assert [t.name for t in v.targets] == ["Guadalcanal", "Milne Bay", "Port Moresby"] and v.attacker is JP
    assert all(t.objective is None for t in v.task_forces)
    assert not {"open", "seed", "extras", "objective"} & set(v.model_dump())

def test_same_seed_same_game_and_other_seed_other_start(): ...   # model_dump equal; LANDJ.pos differs for seeds 1 and 2
def test_weather_does_not_depend_on_extras(): ...                # s.weather equal with and without "wasp"
def test_extras_reach_the_map(): ...   # wasp: a new group; destroyers: 3 more ships in TF11; sbd: Henderson 24 SBD

@pytest.mark.parametrize(("side", "choice", "why"), [
    (US, Choice(extras=["wasp", "pby"]), "14 points"), (US, Choice(extras=["pby", "pby"]), "twice"),
    (US, Choice(extras=["g4m"]), "g4m"), (US, Choice(objective="buna"), "attacker"),
    (JP, Choice(), "objective"), (JP, Choice(objective="buna"), "buna")])
def test_a_bad_choice_is_refused(side, choice, why): ...         # attacker is JP; ValueError, match=why

def test_the_bots_choice_is_legal_and_spends_what_it_can(): ...  # 200 seeds, both sides and attackers: check_choice passes;
    # no unbought extra still fits; each target is drawn at least 40 times of 200
def test_objectives_are_water_near_their_place(): ...            # not is_land; within 15 nm of the place in places.json
def test_every_base_is_in_the_place_list(): ...
def test_build_is_quick(): ...                                   # under 2 s
def test_the_report_names_the_target_and_the_extras(): ...       # battle_report(s, s.start_air).open.objective == "Milne Bay"
```

- [ ] **Step 2: Run** `uv run pytest -q tests/test_openplay.py`. Expected: collection error, no module `flattop.openplay`.
- [ ] **Step 3: Implement.** Each draw uses `random.Random(f"{seed}:<purpose>")`, with purposes `start:<unit id>`, `weather`, `target`, `extras:<side>`. The weather seed is an integer from its draw, passed to `generate_weather(state, n, area=phase.area)`. The battle seed `GameState.seed` is another draw. `build` ends as `load_scenario` does: `check`, `rate_ships`, `start_air`; it then calls the engine's `plot`. `build` skips an extra key that the file no longer has. Move the shared ending of `load_scenario` into `scenario.finish(state) -> GameState`.
- [ ] **Step 4: Run** `uv run pytest -q tests/test_openplay.py tests/test_server.py tests/test_report.py tests/test_ships.py`. Expected: PASS.
- [ ] **Step 5: Commit** "Build an open play start from a phase file".

### Task 3: Setup in the store and the API

**Files:**
- Modify: `src/flattop/store.py`, `src/flattop/server.py`
- Test: `tests/test_open_server.py`

**Interfaces:**
- `store.py`: `class OpenPlay(BaseModel): phase: str = "august_1942"; attacker: Side; choice: Choice | None = None`; `GameConfig.open: OpenPlay | None = None`. `choice` is for solo only.
- New table `setups(game_id, role, choice_json, PRIMARY KEY (game_id, role))`, made with `IF NOT EXISTS`.
- A game that waits has `phase = 0` and `state_json = ''`. `_load` raises `StoreError(409, "The game waits for setup. Each player must press Ready.")` for it, which closes every other endpoint at once. The built game starts at phase 1.
- `Store.setup(token) -> SetupView | None` (None once built) and `Store.ready(token, choice: Choice) -> None`.
- `class SetupView(BaseModel): role; mode; attacker; must_ready: list[Role]; ready: list[Role]; offer: Offer | None; choice: Choice | None` for the reader's own side; the umpire gets `choices: dict[Side, Choice]` and no offer.
- `server.py`: `SeatView.setup: SetupView | None = None` with `status: SeatStatus | None`; `POST /api/seats/{token}/setup` (body `Choice`, returns `SeatView`); `GET /api/open-play` → `dict[str, str]`; `GET /api/open-play/{phase}/{attacker}/{side}` → `Offer` (for the solo form; it says nothing about any game).

- [ ] **Step 1: Write the failing tests** (`new_game`, `submit` as in `test_server.py`):

```python
def test_two_players_set_up_and_the_game_starts_once(api): 
    # Japan attacks. Before: allied GET has setup.ready == [], view None. POST orders → 409.
    # allied ready → 200, setup still there, ready == ["allied"]; japan ready with milne_bay → view present, phase 1.
def test_a_player_never_reads_the_other_choice(api):
    # japan is ready first with milne_bay and battleships. The allied response has no "battleships" and no choice but its own (None);
    # its offer is byte-equal to the one before Japan was ready.
def test_ready_is_final(api): ...                 # a second POST → 409, first choice stands, before and after the start
def test_two_ready_at_once_build_one_game(db): ... # two threads, as test_simultaneous_final_submissions_resolve_once
def test_bad_choices_are_refused(api): ...         # 422 with the reason; ready stays []
def test_the_umpire_sees_choices_and_cannot_choose(api): ...  # choices after each; POST → 403; advance → 409
def test_solo_starts_at_once(api): ...             # attacker and defender; no choice → 422; view at phase 1; keep_score True
def test_solo_response_tells_nothing_of_the_bot(api): ...     # defender, 30 games: no enemy objective, extras, seed or points
def test_open_play_refuses_a_two_player_choice_at_create(api): ... # 422
def test_a_waiting_game_survives_a_restart(db): ...           # a new Store on the same file; then the last ready builds
def test_a_choice_with_a_removed_extra_still_builds(db, monkeypatch): ...
def test_the_seat_links_of_a_waiting_game_give_409_elsewhere(api): ... # report, preview, engagements
def test_open_play_can_be_played_to_the_end(api): ...  # solo, advance="run" until finished; report has open.objective and a score
```

- [ ] **Step 2: Run** `uv run pytest -q tests/test_open_server.py`. Expected: all fail (no `open` in `GameConfig`, 404 for the new paths).
- [ ] **Step 3: Implement.** `ready` runs in one `_tx`: check the seat, refuse a second choice, check it, insert, log, and build when `must_submit(cfg)` are all ready. The seed is `secrets.randbelow(2**31)`, drawn at build and logged for the umpire. In solo, `create` builds at once with `draw_choice` for the bot. For open play, `keep_score`, `head_start`, `weather` and `scenario` of the request are ignored.
- [ ] **Step 4: Run** `uv run pytest -q --ignore=tests/browser`. Expected: PASS.
- [ ] **Step 5: Commit** "Let each player set up an open play game on their own link".

### Task 4: The bot in open play

**Files:**
- Modify: `src/flattop/bot.py`
- Test: `tests/test_bot_open.py`

**Interfaces:**
- Consumes: `SideView.targets`, `SideView.attacker`; `sea.route`, `sea.nearest_water`; `openplay.build`.
- Produces: `likely_targets(v: SideView) -> list[LandingTarget]`, `waiting_point(v: SideView, targets: list[LandingTarget]) -> Pos`.

**Rules (all only when `v.targets` is not empty):**
- `likely_targets`: with no transport report from the last 12 hours, all targets. With one, take the newest. For each target, find the first leg of `route(reported_pos, target.pos, area)`; keep the targets whose first leg is within 25° of the best fit to the reported course. A report of a group within 15 nm of a target gives that target alone.
- `waiting_point`: over water points on a 1° grid in the area that are at least 150 nm from each target given, the least value of (distance to the farthest target) + 0.5 × (mean distance to own airbases). Cached on its inputs.
- Defender's carrier group with no order from the present rules: go to `waiting_point(v, likely_targets(v))` at `HIDE_KN`; stop within 30 nm of it.
- Defender's search with nothing to go on: in place of the quarter circle by the hour, aim at `targets[(hour + position of the unit in the bot's list) % 3]`.
- Attacker's carriers before cover starts: go to the point 150 nm from the landing force toward the mean of the enemy's likely side, which is the far side of the landing force from the bot's own airbases.
- Bought surface groups. Attacker: while the landing force has loads to land, keep 20 nm ahead of it on its course, at up to `SURFACE_KN`; stop with it at the beach. When it has landed all, or no transport is afloat, go home as transports do. Defender: within 60 nm of the nearest own carrier group; with a transport report, go to the likely target at `SURFACE_KN`, timed to arrive after dusk. Rules for threats and night attacks come first.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_course_shared_by_two_targets_leaves_both_open(): 
    # transports off Rabaul at -6.5, 152.6 on the first leg to Milne Bay → {"milne_bay", "port_moresby"}
def test_a_course_down_the_slot_names_guadalcanal(): ...
def test_transports_at_the_beach_settle_it(): ...           # 10 nm from port_moresby → that one
def test_no_report_or_an_old_one_leaves_all_three(): ...    # 13 hours old → 3
def test_defending_carriers_go_to_the_waiting_point_and_stop(): ...  # 30 hours alone at sea: both groups within 40 nm of it, stopped
def test_defending_searches_cover_all_three_targets_in_a_day(): ...  # bearings to each target fall in some sector in 6 hours
def test_bought_ships_sail_ahead_of_the_landing_and_go_home_after(): ... # battleships: 10 to 35 nm from LANDJ for hours 24-30;
    # with every transport sunk, the next move goes to an own airbase, and there it stops with no order each tick
def test_bought_defenders_leave_the_carriers_for_the_likely_target(): ...
def test_the_bot_never_reads_the_true_target(): ...         # orders are equal for the three targets with no contact, for 12 hours
def test_eastern_solomons_orders_are_as_before(): ...       # hash of all orders over seeds 1000-1002 equals the value from main
```

- [ ] **Step 2: Take the hash** for the last test on `main` first and put it in the test. Run `uv run pytest -q tests/test_bot_open.py`. Expected: the last test passes, the others fail.
- [ ] **Step 3: Implement.** Keep the new code in one block below `_cover`; if `bot.py` passes 650 lines, move it to `src/flattop/bot_open.py`.
- [ ] **Step 4: Run** `uv run pytest -q tests/test_bot.py tests/test_bot_open.py`. Expected: PASS.
- [ ] **Step 5: Commit** "The computer player defends and attacks in open play".

### Task 5: Balance

**Files:**
- Modify: `src/flattop/balance.py`, `src/flattop/phases/august_1942.json`, if needed the constants of Task 4
- Test: `tests/test_openplay.py`

**Interfaces:**
- `play(seed: int, start: GameState | None = None) -> Counter[str]`; `open_start(attacker: Side, target: str, seed: int) -> GameState` with random extras for both sides; `uv run python -m flattop.balance 100 open` prints one block for each pair, with the targets of the spec and a mark on each miss.

- [ ] **Step 1: Write the failing test** `test_one_open_game_for_each_pair_runs_to_the_end` (6 cases: time reaches the end, 0 steps on land, a score exists). Run it. Expected: FAIL, no `open_start`.
- [ ] **Step 2: Implement** and run it. Expected: PASS.
- [ ] **Step 3: Measure.** 24 games for each pair while tuning. Change, in this order: head start by attacker, points to spend by attacker, prices of extras, start points. Never anything by target. Record each change and its numbers in the ledger.
- [ ] **Step 4: Measure 100 games for each pair**, and Eastern Solomons with 300. Expected: every open target met, and Eastern Solomons the same as before (Allies 49%, Japan 50%, landings 43%). If a pair still misses, stop and bring the table to the user.
- [ ] **Step 5: Put the final points and prices in the spec's tables. Commit** "Tune open play" with the table in the message.

### Task 6: Pages, guide and README

**Files:**
- Create: `src/flattop/web/setup.js`
- Modify: `src/flattop/web/index.html`, `app.js`, `style.css`, `forces.js`, `guide.html`, `README.md`
- Test: `tests/browser/test_open_play.py`

**Interfaces:**
- Consumes: the API of Task 3; `view.targets`, `view.attacker`; `report.open`.
- Produces: `Setup.form(form)` (new game page) and `Setup.page(body)` (a seat that waits), both using one extras list with a running total.

**Behavior:**
- New game: "Open play: August 1942" is an entry of the Scenario list. It shows Attacker, hides weather, score and head starts, and in solo shows the objective (attacker) and the extras.
- A seat that waits: the map with the three targets marked, and in the panel the task ("You defend. The enemy will land at one of these."), the fixed forces, the extras with "Points left: 5", the objective for the attacker, and "Ready". An extra that costs more than is left is disabled. After "Ready": the choice, and "Waiting for Japan to set up." The page polls and becomes the game by itself.
- In the game: target markers with names, "Possible targets" in the panel, and "Your objective" for the attacker.
- The forces page for a waiting seat says "The game waits for setup." The report shows "Target: Milne Bay" and what each side bought.
- The guide gets "Open play" after the setup section, with the targets, the extras and how to read a course. The README gets the phase file, the endpoints, the setup state and the balance command.

- [ ] **Step 1: Write the failing browser tests**

```python
def test_solo_attacker_sets_up_and_plays(site, open_page): ...      # objective and extras by click; the game opens; "Your objective: Milne Bay"
def test_solo_defender_sees_three_targets_and_no_objective(...): ...
def test_two_players_set_up_on_two_links(...): ...   # first Ready → "Waiting for"; the second → both pages show the clock, with no reload
def test_points_limit_what_can_be_bought(...): ...   # wasp ticked → all others disabled, "Points left: 0"; unticked → enabled
def test_a_reload_after_ready_keeps_the_choice(...): ...
def test_the_forces_page_waits_for_setup(...): ...
def test_choosing_eastern_solomons_again_restores_the_form(...): ...
def test_the_report_names_the_target(...): ...
```

- [ ] **Step 2: Run** `uv run pytest -q tests/browser/test_open_play.py`. Expected: all fail.
- [ ] **Step 3: Implement**, in the present style of the page.
- [ ] **Step 4: Run** the same tests, then `uv run pytest -q` and `uv run ruff check src tests`. Expected: PASS and clean.
- [ ] **Step 5: Look at it** in Chrome with the real coast: solo form, defender's setup, attacker's setup, the game with targets, the report. One contact sheet, at most 1600×2000.
- [ ] **Step 6: Commit** "Set up and play open play in the browser".

After Task 6: the whole-branch review, its fixes, then one pull request. The merge waits for the user's yes.
