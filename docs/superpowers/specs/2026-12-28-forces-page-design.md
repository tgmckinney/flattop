# Forces page, ship records and end-of-battle report

Status: draft for approval. Mockup approved 2026-12-28 (A, B and C combined).

Items marked **(call)** are the author's decisions, open to correction. Everything else was agreed in conversation or is a fact about the code.

## Intent

The player fights campaign battles on the map and some of them on the tabletop with miniatures. Today a ship is a name, a type and a damage number. The forces page makes each ship a record that:

- keeps her damage through the scenario,
- shows her outline and ratings, including an AA rating of her own,
- moves a battle to the table and its results back with little effort,
- looks good,
- feeds an assessment of strategic effect: how long each damaged ship, above all each carrier, is out of action.

## Goals

1. A ship library: classes with outline, ratings and AA.
2. A history of hits on each ship.
3. A forces page (fleet view, ship plate, print cards).
4. An end-of-battle report with repair times and carrier availability.

## Non-goals

- Flight deck management and air groups per carrier. This is the next project. Until then the page shows aircraft per task force.
- A linked campaign. Repair dates do not carry into another scenario.
- Hit locations and effects ("aft elevator jammed"). The hit record leaves room for them; nothing writes or shows them. The mockup's locations previewed this.
- Enforcing ship speed. Speed is shown on the card. Move orders keep their present 0-32 kn limit.
- Changing guns, torpedoes, hits to sink, hangar or deck limits. Each class starts with the value its type has today.
- Naming a winner. The report gives the measures; the player judges.

## Anti-goals

- Anything that shows a player enemy ships, damage or names during play, except in a tabletop battle they are allowed to resolve.
- Ratings that exist in two places and drift apart.
- A saved game that no longer opens, or whose odds change halfway through.

## Approaches

| Approach | Trade-off |
|---|---|
| **1. Shared ship library, separate forces page (chosen)** | One source for ratings and outlines. The page can stay open on a second screen. Costs more setup now. |
| 2. Data in each scenario, view inside the map page | Quicker. Every scenario repeats the data, and the 800-line map script grows. |

The user picked 1 because the numbers then agree everywhere and a second scenario reuses the work.

## Design

### 1. Ship library

A JSON file in the package holds classes by key. Pydantic validates it at load. Fields:

| Field | Meaning |
|---|---|
| `name`, `type`, `side` | "Yorktown", `CV`, `allied` |
| `length_m` | Sets the common drawing scale |
| `outline` | SVG path in metres: stern at x = 0, waterline at y = 0, bow to the right |
| `aa` | Integer AA rating, 1 to 10 |
| `capacity`, `deck_out_at`, `hangar`, `guns`, `torpedoes` | As in `SHIP_CLASSES` today |
| `speed_kn` | Shown only |

`Ship` gains optional `cls`, `hull_no` and `aa` (an override of the class rating; the only override in this version **(call)**).

One function returns the ratings of a ship. All current uses of `SHIP_CLASSES` in `model.py`, `engine.py`, `resolve.py` and `sheet.py` go through it. A ship with no `cls` gets a generic class for her type, with the values that type has today and a generic outline. Saved games use this path, so they open and keep their odds.

**A game keeps the ratings it started with (call).** At creation, the game state stores the ratings of every class its ships use, as it already does for `aircraft_types`. A later edit to the library changes new games only. The ratings function, the resolvers, the sheets and both pages read this stored copy. Outlines are not stored: they come from the library, so a better drawing appears in every game.

The stored copy covers both sides, so a player view must carry only the classes of that side's own ships. The full list would reveal the enemy's order of battle. The umpire state carries all of them. Battle sheets and the end report carry the classes of the ships they show.

A public endpoint serves the library outlines and names. It holds reference data for all classes and says nothing about who is in a game. `app.js` takes capacity, hangar and deck limits from the game data instead of its own copies: `CAPACITY`, `HANGAR`, `DECK_OUT`, and the deck limits written into `operational()`.

The 39 ships of Eastern Solomons need 21 classes:

- Allied: Lexington, Yorktown, North Carolina, New Orleans, Portland, Atlanta, Farragut, Porter, Gridley, Benham, Gleaves.
- Japan: Shokaku, Ryujo, Mogami, Tone, Sendai, Kagero, Yugumo, Akizuki, Shiratsuyu, Maru transport.

Outlines have the detail level of the mockup, which the user accepted. The mockup's path code is a starting point. Check each length and profile against a reference before use: the mockup was drawn from memory.

### 2. AA rating

AA becomes a whole number at twice the present flak value, so cards have no fractions. `FLAK_PER_POINT` halves, from 0.012 to 0.006. `FLAK_CAP` stays 0.3. Generic classes therefore keep today's odds exactly.

Proposed ratings **(call, for the user to check)**:

| AA | Classes |
|---|---|
| 10 | North Carolina |
| 9 | Atlanta |
| 6 | Lexington, Yorktown |
| 5 | New Orleans, Portland, Shokaku, Mogami, Tone, Akizuki |
| 4 | Gleaves |
| 3 | Farragut, Benham, Ryujo, Sendai |
| 2 | Porter, Gridley, Kagero, Yugumo, Shiratsuyu |
| 1 | Maru transport |

Generic: CV 6, CVL 4, BB 10, CA 6, CL 6, DD 3, AP 1.

Effect on the chance that flak hits each bomber, for a full group:

| Group | Now | Proposed |
|---|---|---|
| TF 16 | 27.6% | 28.8% |
| TF 11 | 19.8% | 18.0% |
| Kido Butai | 25.2% | 21.0% |
| Ryujo group | 9.6% | 7.2% |
| Reinforcement group | 10.8% | 7.2% |

Japanese groups become somewhat easier to attack. This is intended and matches their weaker AA.

### 3. Hit history

`Ship` gains `hits`, a list of:

| Field | Meaning |
|---|---|
| `time` | Game time, or none if unknown |
| `cause` | `bomb`, `torpedo`, `gunfire` or `unknown` |
| `points` | Damage points |
| `repairable` | Points damage control can still fix |
| `patched` | Points damage control has fixed |

`damage` and `repairable` on the ship keep their meaning: current damage, and what can still be fixed at sea. For every ship, `damage` = sum of `points - patched`, and ship `repairable` = sum of hit `repairable`. Damage control patches the oldest repairable hit first **(call)**. Points beyond what sinks a ship are dropped, as now.

On load, a saved ship with damage but no hits gets one `unknown` hit that accounts for it.

**Results carry the cause.** `EngagementResult` and `SurfaceResult` gain an optional list of hits (ship, cause, points; by side for surface). The automatic resolvers fill it: torpedo aircraft and torpedo rolls give `torpedo`, other aircraft give `bomb`, gun rolls give `gunfire`. `ship_damage` still works alone for existing API users, and then the cause is `unknown`. If both are sent, their totals must agree or the result is rejected.

The entry form asks for points by cause for each ship: bomb and torpedo in an air attack, gunfire and torpedo in a surface action. Each non-zero entry becomes one hit **(call)**.

### 4. Forces page

A static page beside the map, no build step, opened with the same `?seat=` token. The map header links to it, and it links back. The drawing code is one shared script used by all three views.

**Fleet view (mockup A).** Each own task force as silhouettes at one common scale on the horizon, largest first. Under each ship: name, AA, speed, damage boxes, and "Flight deck closed" when true. A sunk ship stays in place, faded and marked "Sunk". The group line shows ship count, carriers, total AA of ships afloat, and aircraft. The umpire sees both sides. Airbases are not shown **(call)**.

**Ship plate (mockup B).** Opens when a ship is selected; the address records which one, so Back works. It has the large outline, name, hull number, class, ratings, damage history with cause, time and state (at sea: "Can be patched", "Patched at sea", "Needs a dockyard"), and the current estimate of time out of action. Hit markers are spaced evenly along the hull **(call)**, because no location is recorded.

**Print cards (mockup C).** One card per ship: outline, AA first, guns, torpedoes, speed and one box per hit point, with existing damage crossed off and the box that closes the flight deck marked. Eight cards to a Letter page, readable in black and white **(call)**. Two ways to print:

- from a battle awaiting a result, a "Print cards" button gives a header page (time, position, light, aircraft or surprise, from the present sheet) and cards for every ship in it, both sides included for a surface action;
- from the fleet view, cards for one own task force at any time.

The battle data comes from the present engagements endpoint, which only an umpire or solo player can read. Results are still entered in the map page.

**Behaviour.** The page refreshes when it regains focus and every 10 seconds while visible. It must work on a phone and tablet, by keyboard, and with reduced motion. With no valid seat it says so and links to New game.

### 5. Time out of action

Days = 14 + sum over hits of `points x rate`. The rate depends on cause: bomb 13, torpedo 35, gunfire 8, unknown 13. A patched point counts half: the ship still needs a proper repair. A ship with no hits needs 0 days. Multiply the total by a type factor: DD and AP 0.6, CL 0.8, all others 1. Round to whole days. The ship is back that many days after her last hit, or after the scenario end if that hit has no time.

Two historical checks set the rates **(call)**:

| Ship | Formula | History |
|---|---|---|
| *Enterprise*, 3 bomb points, 24 August 1942 | 53 days | Repairs complete mid-October, about 53 days |
| *Saratoga*, 1 torpedo (2 points), 31 August 1942 | 84 days | Back at sea in November, roughly 80 days |

Confirm both dates from a reference during the build. The constants stay together in one module so they are easy to tune.

### 6. End-of-battle report

Available to every seat once the scenario has ended and no battle awaits a result. It shows both sides in full, which is safe because no more orders are possible. Before that, the endpoint refuses with 409, the umpire included. The forces page shows it as an "After the battle" view, and the map header links to it.

Content:

- **Ships:** for each side, sunk ships, then damaged ships with days out and return date, carriers first.
- **Carriers available by week:** both sides, from the scenario end for 26 weeks, or until every surviving carrier is back if sooner. Shown as a chart.
- **Carrier-weeks lost:** per side, over 26 weeks. A sunk carrier counts all 26. CV and CVL count the same **(call)**. This is the main measure of strategic effect.
- **Aircraft lost:** per side and type, as the starting numbers minus those left aboard, ashore or in the air. The game state stores the starting numbers at creation. For a game from before this change, the report reads them from the scenario file named in the game's config.

The report is computed on request from the saved state. It needs no new table.

## Constraints

- Python 3.14, FastAPI, Pydantic, SQLite. Plain JavaScript, no build step.
- The engine stays deterministic, and `step` never changes its input.
- `view()` stays the only source of player data. Hits travel inside a side's own ships. The stored class ratings are the one new field that must be filtered by side. The existing leak test must also cover hits, class keys, stored class ratings and hull numbers.
- Seeded tests may change outcome because AA changes. Update an expected value only when AA explains it.
- README and `guide.html` describe the new page, ratings and report.

## Done when

- A solo player can open the forces page beside the map and see a hit appear on the right ship after a strike.
- A tabletop battle can be printed, fought, and entered with causes, and each ship's history is right.
- A saved game from before this change opens and plays on with its old odds.
- An edit to a class rating leaves a game in progress unchanged.
- A finished game shows the report to each seat, and an unfinished one refuses.
- No player response contains enemy ships during play outside a battle they can resolve.
- All three views and the report are checked in Chrome at desktop and phone width, and the print layout as PDF.

## Left to the builder

File names, endpoint paths, module split, how the two damage totals are kept in step, the order of work, and visual details inside the approved mockup.
