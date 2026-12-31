# Open Play, October 1942 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A player can start a generated battle of late October 1942 (Santa Cruz) in which either side brings troops to one of three targets.

**Architecture:** A third phase file, `october_1942.json`. The API, the form and the balance tool read phases from their files, so they do not change. The bot gets one new rule: an attacker's base that is on its own beach sweeps the enemy side.

**Tech Stack:** Python 3.14, Pydantic 2, FastAPI, plain JS, Playwright. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-30-open-play-october-design.md`. It follows the August and May designs in everything that it does not mention.

## Global Constraints

- Start 1942-10-23 04:00, end 1942-10-26 23:50. Area: west 143, east 170, south -21, north 0.
- Both sides can attack. Allied targets: Guadalcanal, Ndeni, Shortland. Japanese targets: Guadalcanal, Ndeni, Milne Bay.
- No *Hiyo*, *Wasp* or *Saratoga*. No P-38, no extra A6M at Buin.
- The landing force, its start point, the points to spend and the head start never depend on the target. Three transports for every target.
- Before the end, no player response holds the enemy's objective, extras, seed or points to spend.
- August, May and Eastern Solomons do not change: same starts, and same bot orders.
- All extras of a side cost at least 1.4 times its points together, and its points buy at least one ship group. So the Allies get 8 to 12 points and Japan 8 to 17.
- Balance for each of the 6 pairs over 100 games: neither side wins more than 65%, no steps on land. Landings should complete in 15% to 60%; report each target outside that. If the wins cannot be met by tuning, stop and bring the numbers to the user.
- Line length 120. Error text in strict ASD-STE100. Guide and README in STE style.

## Review Focus

1. The attacker lands at its own base and the enemy waits north of it: the base's flying boats must find that side, not search the beach. Task 2.
2. Transports that have unloaded at their own base: they stop near the beach, and are not sent across the map or onto land. Task 2.
3. Guadalcanal and Ndeni are targets for both sides: the form, the map and the report must not keep a choice, a value or a head start from the other attacker. Task 4.
4. A defender with no base near Ndeni (Japan): its carriers get a legal waiting point in water, and nothing crashes. Task 3.
5. An *Enterprise* or *Hornet* game with ships of the same name in an extra: no ship can appear two times. Task 3.

### Task 1: Ship classes

**Files:**
- Modify: `src/flattop/data/ship_classes.json`, the design (sources)
- Test: `tests/test_ships.py:60`

**Interfaces:**
- Produces: class keys `south_dakota`, `junyo`, `helena`, `fletcher`.

- [ ] **Step 1: Confirm the ships.** The candidates below come from memory, not from a page. Read the Navy's ship histories (DANFS) or Wikipedia's ship pages for each and keep only those with the group in the last ten days of October. A name that no page confirms is left out, and the design says so. If fewer than *Washington*, one cruiser and two destroyers stay, tell the user before Task 3.
  - Task Force 64: *Washington*, *San Francisco*, *Helena*, *Atlanta*, *Aaron Ward*, *Benham*, *Fletcher*, *Lansdowne*, *Lardner*, *McCalla*.
  - Allied landing force: *McCawley* and *Zeilin* are confirmed for the October convoy; *Crescent City*, *Gwin*, *Nicholas*, *Sterett* are candidates.
  - Japanese landing force: *Sado Maru*, *Nankai Maru*, *Sakito Maru*, *Samidare*, *Yudachi*, *Harusame*, *Murasame*; extra: *Shigure*, *Shiratsuyu*.
  - *Wasp* sunk on 15 September; *Saratoga* in repair in October.
- [ ] **Step 2: Change the tests.** The library has 45 classes. Leave out `helena` or `fletcher`, and lower the count, if Step 1 leaves no ship of that class.

```python
def test_october_classes():
    lib = ship_classes()
    got = {k: (lib[k].type, lib[k].side, lib[k].length_m, lib[k].speed_kn, lib[k].aa) for k in (
        "south_dakota", "junyo", "helena", "fletcher")}
    assert got == {
        "south_dakota": ("BB", "allied", 207, 27.5, 10), "junyo": ("CV", "japan", 219, 25.5, 4),
        "helena": ("CL", "allied", 185, 32.5, 6), "fletcher": ("DD", "allied", 115, 36.5, 4)}
```

- [ ] **Step 3: Run** `uv run pytest -q tests/test_ships.py`. Expected: 2 fail, on the count and on `KeyError: 'south_dakota'`.
- [ ] **Step 4: Add the classes.** Check the four rows against Wikipedia; a difference of more than 2% changes the row and the test. Other ratings are those of the type. Outlines: *South Dakota* one funnel joined to a compact tower, three triple turrets; *Junyo* an island with a funnel that leans outward; *Helena* five triple turrets and two funnels; *Fletcher* flush deck, five single mounts, two funnels.
- [ ] **Step 5: Run** the same command. Expected: PASS. Render the outlines at one scale into one contact sheet (at most 1600×2000) and look at it once.
- [ ] **Step 6: Commit** "Add ship classes for October 1942".

### Task 2: A base on its own beach

**Files:**
- Modify: `src/flattop/bot_open.py:56-63`, `src/flattop/bot.py:182-201`
- Create: `tests/open_orders.json`
- Test: `tests/test_bot_open.py`

**Interfaces:**
- Produces: `bot_open.sweep(v: SideView, n: int) -> float`: the enemy side, `own_side(v) + 180`, plus -60, 0 or 60 degrees for `n % 3`. `target_axis` uses it with `turn_no // len(likely)`.

- [ ] **Step 1: Record the orders of today.** Before any change, play one bot game for each of the 9 pairs of August and May (seed 1000), and store the hash of every order in `tests/open_orders.json`, in the manner of `eastern_solomons_orders.json`. Add `test_open_play_orders_are_as_recorded`. It passes now and must pass after this task. If the test takes more than 20 seconds, record the first 24 hours of each game only.
- [ ] **Step 2: Write the failing tests.** They use August with Guadalcanal added to the Allied targets (`model_copy`), so that they do not need October's file.

```python
def test_an_attackers_base_on_its_own_beach_sweeps_the_enemy_side():
    v = own_beach_view()  # Allies attack Guadalcanal; contacts and log empty
    hen, ndeni = (next(b for b in v.airbases if b.id == k) for k in ("HEN", "NDE"))
    want = {round(own_side(v) + 180 + d) % 360 for d in (-60, 0, 60)}
    assert {round(_search_axis(hen, at(v, h), 600)) for h in range(24)} == want
    goal = round(bearing_deg(ndeni.pos, v_landing(v).objective))
    assert {round(_search_axis(ndeni, at(v, h), 600)) for h in range(24)} == {goal}
```

  `own_beach_view`, `at` (a copy with another hour) and `v_landing` are helpers of the test file. Also `test_a_carrier_group_near_the_beach_searches_as_before`: a carrier group 40 nm from the objective still searches toward it. And `test_empty_transports_stay_at_their_own_beach`: put the landing force on the objective with all loads landed, run 12 hours with only the Allies present; at the end it has speed 0, is in water and is at most 15 nm from the objective.
- [ ] **Step 3: Run** `uv run pytest -q tests/test_bot_open.py`. Expected: the first new test fails, because Henderson Field looks at the beach. The other two may pass already: they guard present behavior.
- [ ] **Step 4: Implement.** In `_search_axis`, in the branch for our own landing: an airbase (not a group) within `ON_TARGET_NM` of the objective returns `sweep(v, v.time.hour)`. Everything before that branch, such as a fresh contact, still comes first.
- [ ] **Step 5: Run** the same command and `uv run pytest -q tests/test_bot.py`. Expected: PASS, with both order records unchanged.
- [ ] **Step 6: Commit** "Let a base on its own beach search the enemy side".

### Task 3: The October phase file

**Files:**
- Create: `src/flattop/phases/october_1942.json`
- Modify: `tests/test_openplay.py`, `tests/test_open_server.py:212`

**Interfaces:**
- Consumes: Task 1's class keys.
- Produces: phase key `october_1942`, name "October 1942 (Santa Cruz)". Target keys `guadalcanal`, `ndeni`, `shortland`, `milne_bay`. Group ids `TF16`, `TF17`, `KB`, `JUNYO`, `VAN`, `LANDJ`, `LANDA`. Base ids `HEN`, `NDE`, `ESP`, `MOR`, `MIL`, `TOW`, `RAB`, `BUI`, `SHO`, `BUN`, `REK`.

- [ ] **Step 1: Write the failing tests.** Add October to the expected lists of phases (three phases, 15 pairs) and to the table of carrier groups: 2 and 2. The present tests then cover the 6 new pairs: fair start at sea, same view for every target, objectives in water, bases in the place list, the bot's choice, one game to the end. Add:

```python
def test_october_is_as_designed():
    p = PHASES["october_1942"]
    assert (p.time, p.end) == (datetime(1942, 10, 23, 4), datetime(1942, 10, 26, 23, 50))
    assert p.attackers == [US, JP]
    assert [t.key for t in p.targets[US]] == ["guadalcanal", "ndeni", "shortland"]
    assert [t.key for t in p.targets[JP]] == ["guadalcanal", "ndeni", "milne_bay"]
    fixed = [s.name for t in [*p.forces, *p.landing.values()] for s in t.ships]
    bought = [s.name for e in p.extras[US] + p.extras[JP]
              for ships in [*e.ships.values(), e.force.ships if e.force else []] for s in ships]
    names = fixed + bought
    assert len(names) == len(set(names)) and not {"Hiyo", "Wasp", "Saratoga"} & set(names)
    assert {"Enterprise", "Hornet", "South Dakota", "Shokaku", "Zuikaku", "Zuiho", "Junyo", "Hiei"} <= set(fixed)
    decks = {s.name: s.deck.below for t in p.forces for s in t.ships if s.deck}
    assert decks == {
        "Enterprise": {"F4F": 31, "SBD": 34, "TBF": 10}, "Hornet": {"F4F": 37, "SBD": 30, "TBF": 17},
        "Shokaku": {"A6M": 20, "D3A": 21, "B5N": 24}, "Zuikaku": {"A6M": 20, "D3A": 23, "B5N": 20},
        "Zuiho": {"A6M": 20, "B5N": 9}, "Junyo": {"A6M": 22, "D3A": 19, "B5N": 4}}
    assert all(sum(s.type == "AP" for s in x.ships) == 3 for x in p.landing.values())
    for attacker in Side:
        for side in Side:
            assert p.points[attacker][side] >= min(e.points for e in p.extras[side] if e.force)
```

  In `test_bot_open.py`: `test_japan_waits_in_water_when_only_ndeni_is_likely`: `waiting_point` for that one target is in the area and not on land. In `test_open_server.py`: the list of phases has October with both attackers.
- [ ] **Step 2: Run** `uv run pytest -q tests/test_openplay.py tests/test_open_server.py tests/test_bot_open.py`. Expected: the October tests fail because the phase does not exist.
- [ ] **Step 3: Write the phase file** from the design's tables. Use August's form and its values for doctrine, aircraft and present bases. Values that the design leaves open:
  - Sunrise 05:45, sunset 18:10, on August's clock.
  - Targets: Guadalcanal, Shortland and Milne Bay as in August. Ndeni 10.7°S 165.75°E: water, 3 nm from the base there.
  - P-39 from May. Only aircraft that the phase uses are in the file.
  - Buin at 6.83°S 155.75°E, 15 A6M. Rabaul 20 A6M, 24 G4M. Shortland 6 H6K. Rekata Bay 4 E13A. Milne Bay 30 P40, 2 Hudsons; Port Moresby 4 B-17, 10 B-26; Townsville 8 B-17. All are estimates.
  - Floatplanes: TF 16 4 SOC, TF 17 6 SOC. Carrier Striking Force 3 E13A, *Junyo* group none, Vanguard 10 E13A, landing forces none.
  - Extras: 12 more F4F, 12 more SBD, 6 more PBY, 12 more G4M, 6 more H6K.
  - First values: 12 points for each side for both attackers. Landing values Guadalcanal 5, Ndeni 2, Shortland 5, Milne Bay 2. Head start: 0 when the Allies attack, 20 for the Allies when Japan attacks.
- [ ] **Step 4: Run** the same command. Expected: PASS, and `test_august_builds_the_same_starts` with them. The guide test fails on October until Task 4. A start point that breaks a rule moves by the smallest step that satisfies it; the design's table follows.
- [ ] **Step 5: Commit** "Add the October 1942 phase".

### Task 4: The guide, the README and the form

**Files:**
- Modify: `src/flattop/web/guide.html:66-84`, `README.md:87-100`
- Test: `tests/browser/test_open_play.py`

- [ ] **Step 1: Write the browser tests.** The form reads the phase list, so they may pass at once. If they do, they stay as guards.
  - `test_october_lets_either_side_attack`: choose October. The Attacker field shows both sides. As Japan attacking as Japan, select Ndeni; change the attacker to Allied and the side to Allied: no objective is selected, the three Allied targets show, and the extras are the Allied ones. Create the game: its attacker is the Allies.
  - `test_two_players_set_up_october_on_their_own_links`: as the May test, with Allied attack on Guadalcanal. The Japanese page names the three places and never the real one.
- [ ] **Step 2: Run** `uv run pytest -q tests/browser/test_open_play.py`. A failure is a fault to fix in `setup.js`.
- [ ] **Step 3: Guide and README.** The guide gets two table rows for October, its dates and its carriers. It says that a landing can be at a base that the attacker holds, and why that still scores: the troops reinforce it. README: three phases and the design's path. Run `uv run pytest -q tests/test_openplay.py`. Expected: PASS, the guide test included.
- [ ] **Step 4: Look once** at one contact sheet: the form as each attacker, the map at the start, the guide at phone width (JPEG, at most 1600×2000).
- [ ] **Step 5: Commit** "Offer October 1942 in the guide and README".

### Task 5: Balance

**Files:**
- Modify: `src/flattop/phases/october_1942.json`, the design (Balance results), `src/flattop/web/guide.html` (final values)

- [ ] **Step 1: Measure** 24 games for each of the 6 pairs on the first values. Read win rates, landings, points and carriers sunk.
- [ ] **Step 2: Tune in this order.** Points to spend and prices, inside the limits above. Then the start point, inside the design's limits. Then the head start and the landing values, fitted offline from one run, because they move only the score. Aim for the middle, not for the limit.
- [ ] **Step 3: Confirm** with 100 games for each pair on seeds that tuning did not use. If a side wins more than 65% of a pair, stop and bring the numbers to the user.
- [ ] **Step 4: Write** the results into the design and the final values into the guide. August and May are not measured again: the order record of Task 2 and the start record show that their games are the same. **Commit** "Balance October 1942".

### Task 6: Whole check and pull request

- [ ] **Step 1: Run** the full suite, browser tests included, and `uv run ruff check`. Expected: all pass.
- [ ] **Step 2: Review.** One fresh reviewer on the whole branch, with the design, this plan and Review Focus. Fix real findings, each with a failing test first. If a fix changes the bot's orders, repeat Task 5 Step 3 for all phases that it touches.
- [ ] **Step 3: Push, open one pull request, wait for CI.** Ask the user before the merge, because a merge deploys.
- [ ] **Step 4: Update the open items** in the project memory.
