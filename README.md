# flattop

WW2 Pacific carrier campaign aid. The engine runs in phases, with simultaneous orders and fog of war. Battles resolve automatically or are handed off to the tabletop.

## Engine (`src/flattop`)

| Module | Role |
|---|---|
| `model.py` | `GameState`: umpire truth (task forces, bases, contacts, missions, log) |
| `landing.py` | Transports that unload at their force's `objective`: 1 hour to anchor, then 1 load an hour, up to 8 |
| `score.py` | Points and the winner, for a game with `keep_score` |
| `places.py` | The places of the Pacific war (`data/places.json`), and words for a position: "60 nm north-east of Tulagi" |
| `sea.py` | Where ships can go: the nearest water, courses that touch no land, and the shortest route around land |
| `landgrid.py` | Builds `data/land.bin`, the land and water squares (3 nm) that `sea.py` uses |
| `orders.py` | Per-phase orders: move, CAP, flight deck, search, strike |
| `engine.py` | `step()` (fixed phase), `advance()` (run until something happens), `resolve_pending()` (tabletop result in) |
| `resolve.py` | Air: `AutoResolver` (seeded) and `TabletopResolver` (pauses for the umpire). Surface: `AutoSurfaceResolver` and `TabletopSurfaceResolver` |
| `deck.py` | Flight deck work: one tick at a time for one task force. Knows nothing about the enemy |
| `forecast.py` | The next two hours on each deck, and the warnings. Runs the engine's own code on a copy with no enemy |
| `balance.py` | Computer against computer, to measure the rules and the balance: `uv run python -m flattop.balance 24`, `24 open` for open play, or `24 open may_1942` for one phase |
| `bot.py` | Solo opponent: reads only its own `SideView`; searches, holds CAP, strikes fresh contacts, arms a strike at night, sets its decks to land first until it knows of a carrier, closes to strike range, retires when crippled, hides under cloud when threatened, searches into fronts. Carrier groups steam away from enemy ships after dark. Warship groups hunt contacts they can reach before dawn. Transport groups run for their scenario `objective` and turn away from enemy carriers by day Transports stay to unload and go home when done; carriers cover a landing and close on enemy transports when no carrier is known. A defender in open play closes on transports first, and searches for them whatever else is known. |
| `bot_open.py` | What the bot makes of the possible targets in open play: the likely ones, and where to wait |
| `view.py` | `view(state, side)`: the only thing a player client should receive |
| `weather.py` | Generated weather: random fronts for a game, from a seed |
| `wind.py` | Wind: its shifts for a game, from a seed; the turn and the run into the wind when a carrier launches a strike |
| `ships.py` | The ship library (`data/ship_classes.json`): classes with ratings and outlines |
| `repair.py` | Time out of action for a damaged ship |
| `recording.py` | The recording: the compressed state after each 10-minute step, in the table `moments` |
| `replay.py` | What the replay draws from a recording: each side's view and the truth, the reports, and the prepared shots |
| `report.py` | End-of-battle report: losses, return dates, carriers available by week |
| `sheet.py` | Markdown sheets for tabletop play: air engagements and surface actions |
| `scenarios/` | Scenario JSON (Eastern Solomons, approximate) |
| `openplay.py`, `phases/` | Open play: a phase of the war as data, the players' choices, and a start built from both |
| `store.py` | SQLite sessions: seats, phase submissions, append-only action log |
| `server.py` | FastAPI app; a seat token is the only credential |
| `web/` | Plotting-table page (MapLibre 5, no build step); open `/?seat=<token>`. Shaded relief and depth bands come from the open AWS Terrain Tiles. If they cannot load, the map shows flat land |

## Server

```sh
FLATTOP_DB=flattop.db uv run flattop-server   # map: http://127.0.0.1:8000/  API: /docs
```

| Mode | Seats | Clock runs when | Tabletop results entered by |
|---|---|---|---|
| `solo` | one side; `bot.py` plays the other | that side submits | the solo player |
| `umpire` | allied, japan, umpire | both sides submit, or the umpire forces it | umpire |
| `two_player` | allied, japan | both sides submit | n/a (auto only) |

Each submission asks for `phase` (fixed minutes) or `run` (until an interrupt). The more cautious request wins.
Only events a player can see stop their clock. With two hidden players that means public events only; in solo the bot re-plans on its own events without stopping yours.


### Recording and replay

The server records each 10-minute step of each game. It keeps the recording for as long as the game. A full Eastern Solomons game is about 1.5 MB.
When the scenario ends and no battle awaits a result, `/replay.html?seat=<token>` shows the game from both sides. Before that, the endpoints below refuse, so that no player can see the other side.

| Endpoint | Gives |
|---|---|
| `GET /api/seats/{token}/replay` | The game area, the bases and all reports |
| `GET /api/seats/{token}/replay/moments?after=-1` | The next part of the recording after a step. An empty part is the end |
| `GET`, `PUT /api/seats/{token}/shots` | The prepared shots, one list for each game. A `PUT` names the version that it changes, and an old version gets 409 |

A game that was in progress before recording began starts its replay at its first recorded step.

### Feedback from players

"Send feedback" on the map page sends `POST /api/seats/{token}/feedback` with the text (1 to 1,000 characters), the layout in use and the size of the window. The server adds the game, the side, the phase and the time in the table `feedback`. It does not keep the seat token. The limit is 20 messages from one seat in 24 hours.

To read the messages, newest first:

```sh
FLATTOP_DB=flattop.db uv run python -m flattop.feedback                       # local
flyctl machine exec <machine-id> 'python -m flattop.feedback' -a flattop     # live
```

### Deploy and backup

Merges to `main` deploy to Fly (app `flattop`, one machine, `iad`) from GitHub Actions. The site is https://flattop.georgewyrd.com.
The database is `/data/flattop.db` on a Fly volume. Litestream (`deploy/`) sends each write to the Cloudflare R2 bucket in `BUCKET_NAME`, takes a daily snapshot, and keeps 30 days of restore points.
At start, if the database file is missing and a backup exists, the machine restores it from R2. Without `BUCKET_NAME`, the server starts without backup.

To restore a copy on the machine (`fly ssh` is blocked on the work network):

```sh
flyctl machine exec <machine-id> 'litestream restore -o /tmp/restore.db /data/flattop.db' -a flattop
```

Add `-timestamp 2026-11-28T12:00:00Z` to restore the database as it was at that time.

## Land

Ships go around land. The server uses land and water squares of 1/20 degree in `data/land.bin`. They come from the coastline that the map draws, `land-50m.json` of world-atlas 2.0.2. To build the file again:

```
curl -sLO https://unpkg.com/world-atlas@2.0.2/land-50m.json
uv run python -m flattop.landgrid land-50m.json
```

A route can cut a corner of the drawn coast by about 2 nm, and an island narrower than 3 nm may not block. A scenario with a landing point on land does not load.

## Places and the game area

A scenario has an optional `area`: `west`, `east`, `south` and `north` in degrees. If `west` is greater than `east`, the area crosses the 180° line. The map opens on the area. The computer keeps its ships inside it. A player can leave, and gets one line in the log.

`data/places.json` has one list for all scenarios. Each base in a scenario needs an entry with the same name.

- `rank`: 1 shows at every zoom, 2 from about zoom 5.5, 3 from about zoom 6.8 (later on a large screen). Reports use only ranks 1 and 2.
- `kinds`: what the place was during the war as a whole, not on one date.
- `wide`: a large island. Reports do not measure from the middle of it.
- `source`: where the position was checked. Most positions come from [GeoNames](https://www.geonames.org/) (CC BY 4.0).

## Open play

Open play builds a new battle from a phase of the war, the choices of the players and a seed. There are three phases: May 1942 (Coral Sea), August 1942 and October 1942 (Santa Cruz). The designs are in `docs/superpowers/specs/`: `2026-12-30-open-play-august-design.md`, `2026-12-30-open-play-may-design.md` and `2026-12-30-open-play-october-design.md`.

- `phases/<key>.json` holds everything that belongs to a phase: time, area, forces, bases, possible targets, extras with prices, points to spend, head start and start points. A new phase is a new file. A side can attack only if the file has `targets` for it: in May 1942 only Japan attacks. A target can be a base that the attacker holds, such as Guadalcanal for the Allies in October.
- `openplay.py` checks a choice and builds the start. The same phase, choices and seed give the same start. Weather, start points, the target and the extras of the bot each use their own random draw.
- Nothing that the defender can see at the start depends on the target. Points to spend, head start, start points and speed can depend on the attacker, never on the target. The exception is `load_points`, the attacker's points for each load that lands: it is different for each target, and both sides see all three. Keep this rule when you edit a phase file: `tests/test_openplay.py` checks it.

`POST /api/games` with `open: {"attacker": "japan"}` makes an open play game. It ignores `scenario`, `keep_score`, `head_start` and `weather`.

- **Solo:** also send `open.choice`: `{"extras": ["wasp"], "objective": null}`. Only an attacker has an objective. The bot draws its own choice, and the game starts at once.
- **Two players:** the game waits for setup. `GET /api/seats/<token>` then has `setup` in place of `status` and `view`. Each player sends a choice to `POST /api/seats/<token>/setup`, which is final. The last one starts the game. Until then every other path of the game answers 409. An umpire sees both choices and cannot make them.

`GET /api/open-play` lists the phases, each with its name and the sides that can attack. `GET /api/open-play/<phase>/<attacker>/<side>` gives what a side can choose.

To measure the balance for each attacker and target, run `uv run python -m flattop.balance 24 open`.

## Weather

Scenarios list fronts (`weather` in the JSON): a circle that drifts in a straight line and exists between `start` and `end`.
A group under cloud is harder to find: a search's chance of seeing it is multiplied by `search_factor`.
A strike must come within `acquire_nm` of it to find it, instead of 30 nm.
Weather is public; both sides see the same fronts.

`usual_wind` in a scenario or phase file is the direction that the wind usually blows from (135 is southeast). Each new game draws its shifts
from a seed that the action log keeps. Without `usual_wind` there is no wind, and carriers launch on any course. Players see only the present
wind: the later shifts are in `GameState.wind`, for the umpire.

A new game can use generated weather instead: set `weather` to `random` in the game config (the setup form has a "Weather" select).
`weather.py` (`generate_weather`) makes the fronts from a seed. The store picks the seed at create and writes it in the action log (`weather_seed`), so the umpire can make the same weather again.

- Fronts start inside the play area: the box around every task force and airbase, plus 1° on each side.
- There are 3 fronts per scenario day. Each starts at a random time between the scenario start and 6 hours before its end, and lasts 12–36 hours.
- All fronts drift on one prevailing direction (random per game), plus or minus 40°, at 3–10 knots.
- Radius is 40–120 nm. A front of 90 nm or more is thick cloud (`search_factor` 0.3, `acquire_nm` 10). A smaller one is squalls (0.5, 15). A search that cloud defeats reports nothing, as any miss does.

## Ships

Each ship names a class from the library (`cls`). When a game starts, each ship gets her own copy of the class ratings.
If you change a class later, games in progress do not change. A ship with no class gets generic ratings for her type.

- **AA** is a whole number from 1 to 10. Each point in the target group gives flak a 0.6% chance to hit each bomber, to a maximum of 30%. A scenario can set `aa` on one ship.
- **Speed** is for information. Move orders do not enforce it.
- **Outlines** are SVG paths in metres: stern at x = 0, waterline at y = 0, bow to the right.

To add a class, add an entry to `data/ship_classes.json`. The tests check that its values other than AA and speed match its type.

Each hit is kept in the history of the ship with its time, cause (`bomb`, `torpedo`, `gunfire`, `fire` or `unknown`) and points.
A bomb or gunfire hit is 1 point and a torpedo hit is 2.
In a tabletop result, send `hits`. If you send only `ship_damage`, the cause is `unknown`.

**Time out of action** is 14 days, plus 13 for each bomb or fire point, 35 for each torpedo point and 8 for each gunfire point.
A point patched at sea counts half. Multiply by 0.6 for destroyers and transports, and by 0.8 for light cruisers. The constants are in `repair.py`.

**The forces page** (`/forces.html?seat=<token>`) shows the fleet, a record for each ship, and print cards for the table.
When the scenario ends and no battle awaits a result, each seat can read the report at `GET /api/seats/<token>/report`. It shows both sides. It includes the loads put ashore. For a game made with `keep_score: true` in `POST /api/games`, it also has the points and the winner. `head_start` (for example `{"allied": 60}`) sets the points that a side starts with; without it, the scenario's `head_start` applies.

## Flight decks

Each carrier has her own air group (`Ship.deck`). `TaskForce.air` holds only floatplanes. A game saved before this change moves to the new rules when it loads.

| Rule | CV | CVL |
|---|---|---|
| Planes brought up, taken down, launched or landed in 10 minutes | 12 (8 if damaged) | 8 |
| Most planes on deck, and in one strike | 36 | 24 |

- A strike arms below for 30 minutes, comes up, then launches. Carriers of one group that send one strike start their launch together. A part that is more than 30 minutes late stays behind. Range and aim are fixed when the launch starts.
- While a strike is on deck, nothing lands, and no patrol or scouts leave. Planes that land take on fuel on deck for 30 minutes.
- Planes that come home to a closed deck use another open carrier of the group. If there is none, they circle for 30 minutes, then divert or ditch.
- Each carrier has a standing order: `strike_first` or `landings_first`.
- A patrol changes every 2 hours and can stay up for 1 more hour. Only fighters in the air defend the group.
- In an air attack, extra damage = points from the hits × (planes caught ÷ deck limit, at most 1), to the nearest point, half up. Bombs burn planes on deck. Torpedoes burn planes armed below. Each point of damage also destroys 3 planes aboard.
- A scout that reports carriers in clear air has a 1 in 3 chance to say if planes are on deck (12 or more on one carrier).

The rates and limits are constants in `deck.py`.

`POST /api/seats/<token>/preview` takes draft orders. It returns the forecast and decks of that player, or 422 with the reason an order is refused. It changes nothing.

## Surface action

Every tick, each group looks for each enemy group in three ways. Each way has its own roll:

| Way | Range | Chance per tick |
|---|---|---|
| Radar | the best `radar_nm` among her afloat ships; dark and weather do not matter | 0.8 |
| Lookouts | the side's `day_lookout_nm` or `night_lookout_nm` (`doctrine` in the scenario), times 0.4 under cloud | 0.6 |
| Chance | twice lookout range | 0.1 |

The engine uses the closest distance along both tracks during the tick, so groups that pass through each other still meet.
Contact can be one-sided. A contact is private (`surface_contact`), gives a contact with 1–2 nm error, and reports again only after 60 minutes.

If one side has contact and the groups come within gun range (15 nm by day, 6 nm at night), they fight a surface action (`surface_action`, one report per side).
A side that did not see the enemy does not fire in the first round.
The same two groups do not fight again for 120 minutes.
Gun and torpedo values are on the ship classes (see Ships). The side's `torpedo_factor` scales torpedo hits.
`surface_resolver` in the game config picks `auto` or `tabletop`. If you omit it, it follows `resolver`.
With `tabletop`, the clock stops at the action (`engagement_pending` to both sides). The umpire, or the solo player, gets the sheet from `GET /api/seats/<token>/engagements` (`kind: "surface"`) and posts a `SurfaceResult` to `/api/seats/<token>/surface-actions/<id>`: `{"hits": {"japan": [{"ship": "Jintsu", "cause": "gunfire", "points": 2}]}}`.
Two-player games refuse `tabletop` for surface actions too, because the sheet shows both sides' ships.

## Damage control

Damage control works only at sea. Each new point of damage, from the air or from a surface action, is repairable with chance 0.5.
Each tick, every damaged ship may fix one repairable point (`damage_control_p` per hour, from the side's doctrine). It does not repair in a tick when her group fought a surface action.
Permanent damage stays. A carrier can get her flight deck back if repairs bring her below `deck_out_at`. A sunk ship has nothing to repair.

Properties the tests enforce:

- Same state and orders give the same result.
- `step` never mutates its input.
- Player views carry no enemy ids, names or true positions; every allied/japan API response over a full strike cycle is checked for this.
- The bot's orders depend only on its side's view (moving an unseen enemy changes nothing), and its private events never stop the player's clock.
- Crew work never makes or loses a plane, and a deck never holds more than its limit.
- The forecast is the same if every enemy unit moves or goes away.
- Players never get data on the enemy's decks. In a solo tabletop battle, the player sees only what is on deck.
- Weather is the same in both views, and moving an unseen enemy under cloud changes nothing in the other side's view.
- Ids are counted per side, so gaps in your own ids reveal nothing about the enemy.
- A surface action comes from contact plus range, is the same for the same seed, and does not repeat inside the cooldown.
- A private surface contact does not stop a two-player clock. A surface action does.
- Damage control never repairs past permanent damage and never repairs a sunk ship.
- A saved game from before the ship library opens and keeps its odds.
- The report stays closed until the scenario ends and no battle awaits a result.
- Concurrent final submissions resolve a phase once (`BEGIN IMMEDIATE`).

```sh
uv run pytest
```

The tests in `tests/browser` open the real pages in the installed Chrome. The app runs inside the test, and map tiles are blank. The map libraries come from unpkg, so these tests need a network connection. If Chrome is not installed, they are skipped; in CI they fail. To leave them out: `uv run pytest --ignore=tests/browser`.
