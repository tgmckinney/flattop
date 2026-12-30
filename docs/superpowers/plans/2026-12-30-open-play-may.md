# Open Play, May 1942 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A player can start a generated Coral Sea battle, May 1942, in which Japan attacks one of three targets and the Allies defend.

**Architecture:** A second phase file, `may_1942.json`, beside August's. The sides that can attack are the keys of the file's `targets`; the API, the new game form, the balance tool and the tests read them from there. The engine and the bot do not change.

**Tech Stack:** Python 3.14, Pydantic 2, FastAPI, plain JS, Playwright. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-30-open-play-may-design.md`. It follows `2026-12-30-open-play-august-design.md` in everything that it does not mention.

## Global Constraints

- Start 1942-05-02 04:00, end 1942-05-05 23:50. Area: west 143, east 170, south -23, north 0.
- Only Japan attacks. No *Enterprise*, *Hornet* or *Kaga*.
- The landing force, its start point, the points to spend and the head start never depend on the target. Three transports for every target.
- Before the end, no player response holds the enemy's objective, extras, seed or points to spend.
- August does not change: the same choices and seed build the same start. Eastern Solomons does not change.
- The small extras of a side always cost clearly more together than that side can spend.
- Balance for each of the 3 pairs over 100 games: neither side wins more than 65%, no steps on land. Landings should complete in 15% to 60%; report each target outside that. If the wins cannot be met by tuning, stop and bring the numbers to the user.
- Line length 120. Error text in strict ASD-STE100. Guide and README in STE style.

## Review Focus

1. A request for the Allies as attacker in May (old page, hand-written call): a clear 422 or 404, never a 500, from the offer and from a new game. Task 2.
2. The form goes from August with "Allied" selected to May: it must send Japan, and must not keep the hidden choice. Task 4.
3. A game that waits for setup, or a saved August game, from before this change: opens and plays. Task 2.
4. A solo Allied player in May sees no objective choice, and nothing on the page names the target. Task 4.
5. A base or group whose aircraft type is not in the phase file: fails in a test, not in a game. Task 3.

### Task 1: Ship classes

**Files:**
- Modify: `src/flattop/data/ship_classes.json`
- Test: `tests/test_ships.py`

**Interfaces:**
- Produces: class keys `shoho`, `myoko`, `northampton`, `yubari`, `tenryu`, `fubuki`, `mutsuki`, `sims`, `mahan`.

- [ ] **Step 1: Check the sources.** *Tenryu* was not read for the design. Read its Wikipedia page for length, speed, guns, funnels. If it cannot be read, use another source and record it.
- [ ] **Step 2: Change the tests.** The library has 41 classes. Add:

```python
def test_may_classes():
    lib = ship_classes()
    got = {k: (lib[k].type, lib[k].side, lib[k].length_m, lib[k].speed_kn, lib[k].aa) for k in (
        "shoho", "myoko", "northampton", "yubari", "tenryu", "fubuki", "mutsuki", "sims", "mahan")}
    assert got == {
        "shoho": ("CVL", "japan", 206, 28, 4), "myoko": ("CA", "japan", 204, 34, 5),
        "northampton": ("CA", "allied", 183, 32.5, 4), "yubari": ("CL", "japan", 139, 35.5, 2),
        "tenryu": ("CL", "japan", 143, 33, 2), "fubuki": ("DD", "japan", 118, 34, 2),
        "mutsuki": ("DD", "japan", 103, 33, 1), "sims": ("DD", "allied", 106, 37, 3), "mahan": ("DD", "allied", 104, 37, 3)}
```

- [ ] **Step 3: Run** `uv run pytest -q tests/test_ships.py`. Expected: 2 fail, on the count and on `KeyError: 'shoho'`.
- [ ] **Step 4: Add the 9 classes.** Other ratings are those of the type. If Step 1 differs from the *Tenryu* row by more than 2%, use the source and change the test. Compare each AA value with the nearest present class. Draw each outline in the manner of its nearest class with what makes it known: *Shoho* flat with no island, *Myoko* five turrets and two funnels, *Northampton* three triple turrets and two funnels, *Yubari* one trunked funnel, *Tenryu* three funnels, *Fubuki* three twin mounts, *Mutsuki* open single guns, *Sims* one funnel, *Mahan* two funnels.
- [ ] **Step 5: Run** the same command. Expected: PASS. Render the 9 outlines at one scale into one contact sheet of at most 1600×2000 and look at it once.
- [ ] **Step 6: Commit** "Add nine ship classes for May 1942".

### Task 2: A phase with one attacker

**Files:**
- Modify: `src/flattop/openplay.py`, `src/flattop/server.py:113-123`, `src/flattop/store.py`, `src/flattop/web/setup.js` (reads the new list shape)
- Test: `tests/test_openplay.py`, `tests/test_open_server.py`

**Interfaces:**
- `Phase.attackers: list[Side]`, a property: the sides with targets, in `Side` order.
- `class PhaseInfo(BaseModel): name: str; attackers: list[Side]`; `list_phases() -> dict[str, PhaseInfo]`. `GET /api/open-play` returns it.
- `check_attacker(phase: Phase, attacker: Side) -> None` raises `ValueError(f"{attacker} cannot attack in {phase.name}.")`, with the side as it is shown in other errors. `offer`, `check_choice`, `draw_choice` and `build` call it first.
- The offer route answers 404 with that text; `POST /api/games` answers 422 with it, in every mode, before a game is stored.

- [ ] **Step 1: Record August.** Before any change, write `tests/august_starts.json`: for each of the 6 pairs and seeds 1 to 3 with all extras, the SHA-256 of `game(...).model_dump_json()`. Add `test_august_builds_the_same_starts`, which compares them. It passes now and must pass at the end. If CI on Linux gives other last digits, round positions to 6 decimals before the hash.
- [ ] **Step 2: Write the failing tests.** They use a copy of August with `targets`, `landing`, `points` and `head_start` for Japan only (`model_copy`), so that this task does not need May's file.

```python
def test_a_phase_says_who_can_attack():
    assert AUGUST.attackers == [US, JP] and ONE_SIDED.attackers == [JP]
    for call in (lambda: offer(ONE_SIDED, US, JP), lambda: draw_choice(ONE_SIDED, US, US, 1),
                 lambda: check_choice(ONE_SIDED, US, US, Choice()), lambda: build(ONE_SIDED, US, {}, 1)):
        with pytest.raises(ValueError, match="cannot attack"):
            call()
```

In `test_open_server.py`: `GET /api/open-play` gives `{"august_1942": {"name": "August 1942", "attackers": ["allied", "japan"]}}`. With `load_phase` patched to the one-sided phase, the offer for the Allies as attacker gives 404; a new solo game and a new two-player game with that attacker give 422, and no game is stored.

- [ ] **Step 3: Run** `uv run pytest -q tests/test_openplay.py tests/test_open_server.py`. Expected: the new tests fail on `attackers` and on the list shape; the August record passes.
- [ ] **Step 4: Implement** the interfaces above. `setup.js` takes `info.name` from the list.
- [ ] **Step 5: Run** the same command, and `uv run pytest -q tests/browser/test_open_play.py`. Expected: PASS, with the tests for waiting and saved August games unchanged.
- [ ] **Step 6: Commit** "Let a phase of open play have one attacker".

### Task 3: The May phase file

**Files:**
- Create: `src/flattop/phases/may_1942.json`
- Modify: `tests/test_openplay.py`, `tests/test_open_server.py`
- Test: the same two files

**Interfaces:**
- Consumes: Task 1's class keys; `Phase.attackers`.
- Produces: phase key `may_1942`, name "May 1942 (Coral Sea)"; target keys `tulagi`, `milne_bay`, `port_moresby`; group ids `TF17`, `TF11`, `TF44`, `KB`, `SHOHO`, `LANDJ`; base ids `TUL`, `MOR`, `TOW`, `NOU`, `RAB`, `LAE`, `SHO`.

- [ ] **Step 1: Check the sources again** for what the design marks: Crace's group, the Allied destroyers, Allied aircraft by base, ranges of the P-39D and B-25C. A number that a source gives replaces the estimate. Update the design's tables, and record what stays an estimate.
- [ ] **Step 2: Run the present tests over both phases.** `PHASES = {k: load_phase(k) for k in list_phases()}`; `PAIRS` becomes `(phase key, attacker, target)`; `game(...)` takes the phase. These tests then cover May: fair start at sea, same view for every target, objectives in water, bases in the place list, the bot's choice, one game to the end. The number of carriers a side has comes from a table: August 3 and 2, May 2 and 2 groups. Add:

```python
def test_may_is_as_designed():
    may = PHASES["may_1942"]
    assert (may.time, may.end) == (datetime(1942, 5, 2, 4), datetime(1942, 5, 5, 23, 50))
    assert may.attackers == [JP] and [t.key for t in may.targets[JP]] == ["tulagi", "milne_bay", "port_moresby"]
    ships = {s.name for t in [*may.forces, *may.landing.values()] for s in t.ships}
    assert {"Yorktown", "Lexington", "Shokaku", "Zuikaku", "Shoho", "Chicago", "Yubari"} <= ships
    assert not {"Enterprise", "Hornet", "Kaga"} & {w for e in may.extras[US] + may.extras[JP] for w in e.name.split()}
    assert sum(s.type == "AP" for s in may.landing[JP].ships) == 3

@pytest.mark.parametrize("phase", PHASES.values(), ids=PHASES)
def test_every_aircraft_and_ship_class_is_known(phase):
    # carrier decks, floatplanes, bases, extras: aircraft in phase.aircraft_types, classes in ship_classes()

@pytest.mark.parametrize("phase", PHASES.values(), ids=PHASES)
def test_the_extras_give_a_real_choice(phase):
    for a in phase.attackers:
        for side in Side:
            assert sum(e.points for e in phase.extras[side]) >= 1.4 * phase.points[a][side]
```

- [ ] **Step 3: Run** `uv run pytest -q tests/test_openplay.py`. Expected: the May tests fail on `KeyError: 'may_1942'`.
- [ ] **Step 4: Write the phase file** from the design's tables: forces, airfields, extras. Values that the design leaves open:
  - Daylight for early May at 15°S: sunrise 06:20, sunset 17:50, checked against the same clock as August's 06:10 and 18:20. Doctrine as in August.
  - Tulagi target 9.15°S 160.17°E; Milne Bay and Port Moresby as in August.
  - Floatplanes: TF 17 5 SOC, TF 11 4, TF 44 4; Carrier Striking Force 4 E13A, Covering Group 4, landing force none.
  - New aircraft: TBD torpedo, 110 kn, strike 150 nm, search 150 nm, hit 0.08, damage 2. A5M fighter, 150 kn, strike 200 nm, air combat 0.7. G3M level, 160 kn, strike 700 nm, hit 0.04, damage 1. P-39 fighter, 175 kn, strike 150 nm, air combat 0.9. B-25 level, 185 kn, strike 500 nm, search 500 nm, hit 0.04, damage 1.
  - First values: 12 points for each side, Allied head start 20, landing values Tulagi 5, Milne Bay 3, Port Moresby 5.
- [ ] **Step 5: Run** both test files. Expected: PASS, and `test_august_builds_the_same_starts` with them. A start point that breaks a rule moves by the smallest step that satisfies it; the design's table follows.
- [ ] **Step 6: Commit** "Add the May 1942 phase".

### Task 4: The form, the guide and the README

**Files:**
- Modify: `src/flattop/web/setup.js`, `src/flattop/web/index.html:41-46`, `src/flattop/web/guide.html:55-82`, `README.md:87-100`
- Test: `tests/browser/test_open_play.py`

**Interfaces:**
- Consumes: `GET /api/open-play` with `attackers`.

- [ ] **Step 1: Write the failing browser tests.**
  - `test_may_has_no_attacker_choice`: choose August, select Allied as attacker, change to May. The Attacker field is hidden, a line says "Japan attacks. The Allies defend.", and the offer shows May's extras. Start the game: its attacker is Japan. Change back to August: the Attacker field returns with both sides.
  - `test_the_allies_in_may_see_three_targets`: solo as the Allies. No objective choice on the form; in the game the three places are on the map, and the page text does not say which is real.
  - `test_two_players_set_up_may_on_their_own_links`: as the August test, with the target Tulagi.
- [ ] **Step 2: Run** `uv run pytest -q tests/browser/test_open_play.py`. Expected: the 3 new tests fail; the others pass.
- [ ] **Step 3: Implement.** `sync()` sets the attacker options from `attackers` of the chosen phase and hides the field when there is one.
- [ ] **Step 4: Guide and README.** The guide gets a table for each phase with its targets, dates and head start, and says that only Japan attacks in May. README: two phases, the new shape of the list, how to add a phase.
- [ ] **Step 5: Run** the same command. Expected: PASS. Take one contact sheet (form for May as each side, the map at the start, the guide's section; JPEG at most 1600×2000) and look at it once.
- [ ] **Step 6: Commit** "Offer May 1942 on the new game page".

### Task 5: Balance

**Files:**
- Modify: `src/flattop/balance.py:78-83,139-161`, `src/flattop/phases/may_1942.json`, the design (Balance results), `src/flattop/web/guide.html` (final values)
- Test: `tests/test_balance.py` if it exists, else `tests/test_openplay.py`

**Interfaces:**
- `open_start(attacker: Side, target: str, seed: int, phase: str = "august_1942") -> GameState`.
- `uv run python -m flattop.balance 24 open [phase key]`: without a key, every phase. The heading of each pair names its phase.

- [ ] **Step 1: Write the failing test:** `open_start(JP, "tulagi", 1000, "may_1942").open.objective == "Tulagi"`, and the pairs of the tool are the 9 pairs of the two phases.
- [ ] **Step 2: Run it.** Expected: FAIL on the argument. Implement, run again. Expected: PASS.
- [ ] **Step 3: Measure** 24 games for each May pair on the first values. Read win rates, landings, points and carriers sunk.
- [ ] **Step 4: Tune in this order.** Points to spend and prices first, because they move landing success. Then the start point inside the design's limits. Then the head start and the landing values, fitted offline from one run. Keep August's lesson: a head start and a landing value move only the score.
- [ ] **Step 5: Confirm** with 100 games for each pair on seeds that tuning did not use. If a side wins more than 65% of a pair, stop and bring the numbers to the user.
- [ ] **Step 6: Check that nothing else moved:** `test_august_builds_the_same_starts` passes, and the Eastern Solomons record test passes.
- [ ] **Step 7: Write** the results into the design and the final values into the guide. **Commit** "Balance May 1942".

### Task 6: Whole check and pull request

- [ ] **Step 1: Run** the full suite, browser tests included, and `uv run ruff check`. Expected: all pass.
- [ ] **Step 2: Review.** One fresh reviewer on the whole branch, with the design, this plan and Review Focus. Fix real findings, each with a failing test first.
- [ ] **Step 3: Push, open one pull request, wait for CI.** Ask the user before the merge, because a merge deploys.
- [ ] **Step 4: Update the open items** in the project memory.
