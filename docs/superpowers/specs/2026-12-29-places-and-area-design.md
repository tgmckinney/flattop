# Places and the game area

Status: draft 2026-12-29, awaiting approval. Checked once by a fresh reviewer.

Items marked **(call)** are the author's decisions, open to correction. Everything else was agreed in conversation or is a fact about the code.

## Intent

The map shows true coastlines, but it names only the airbases of the one scenario, and a player sees only their own side's: three for the Allies, two for Japan. The user wants the significant places of the Pacific theatre on it (Port Moresby, Rabaul, Shortland and so on), and wants each scenario to cover a bounded part of that geography. For a historical scenario, history sets the bounds. In open play, which comes later, a player's objective will set them.

## Goals

1. One list of Pacific places, shared by all scenarios.
2. Each scenario states its area. The map opens on it.
3. The player can read where things are without a second map.
4. Reports say where a sighting is in relation to a known place.
5. The list holds what open play needs later: the type and importance of each place.

## Non-goals

- Open play: choosing an objective, forces, start positions or a winner.
- New bases, owners of places, or any effect of a place on play.
- New scenarios.
- Ships blocked by land. They cross it today, and still will.

## Anti-goals

- A place that looks like a base the player can use.
- Names that hide units, contacts or each other.
- A report that tells a player more than its coordinates already do.
- A wall that traps a force at the edge.
- A saved game that no longer opens.
- A new outside service that the map needs to work.

## Approaches

| Approach | Trade-off |
|---|---|
| **A. One curated list, and an area in each scenario (chosen)** | Each entry must be checked. New scenarios get their places free. |
| B. Import a public place database | Accurate positions, but modern names and no sign of what mattered in the war. |
| C. A list in each scenario | Quick for one scenario. Repeats data, and gives open play nothing to choose from. |

## The place list

A JSON file in `src/flattop/data/`, beside the ship classes, and served the same way at `/api/places`. It has 100 to 150 entries and covers the theatre from Singapore to Pearl Harbor and from the Aleutians to Sydney and Nouméa **(call)**. The South Pacific gets the most detail, because the present scenario is there **(call)**.

| Field | Content |
|---|---|
| `id` | Short unique key |
| `name` | The name in Allied use in 1942, such as Hollandia or Truk |
| `modern` | The present name, only where it differs |
| `pos` | Latitude and longitude, longitude from -180 to 180 |
| `kinds` | One or more of `airfield`, `port`, `anchorage`, `town`, `island`, `water` |
| `rank` | 1 major, 2 important, 3 local |
| `source` | Where the position was checked |

- `water` means straits, sounds and seas, such as The Slot.
- `kinds` describes the place during the war as a whole, not on one date **(call)**. Some airfields did not exist in August 1942.
- Each position is checked against GeoNames or another named source, to within 3 nm for a point place. Islands and waters use a sensible label point.
- Every airbase in a scenario has an entry with the same name, within 10 nm of the base.

## The game area

A scenario has an optional `area` with `west`, `east`, `south` and `north` in degrees. An area whose `west` is greater than its `east` crosses the 180° line. The area is public to both sides.

Eastern Solomons: 146°E to 170°E, 18°S to 0° **(call)**. This holds every base and start position, and has Port Moresby near its western edge.

- **Map:** it opens fitted to the area. Outside the area, the map is dimmed but still readable. Places outside it are not named. The player can still pan and zoom anywhere. The degree grid, now fixed at 140°E to 180° and 30°S to 5°N, covers the whole theatre.
- **Player's ships:** they can cross the edge. If a player sets a waypoint outside, the panel says so before the order is sent. When a force crosses outward, its own side gets one log line. That line does not stop "Run until something happens" **(call)**. The enemy is told nothing.
- **Aircraft:** the area does not limit searches or strikes.
- **Bot ships:** they never pick a waypoint outside.
  - If a target is outside, they go to the point inside that is nearest to where they want to be. Bot aircraft still search and strike across the edge, so outside is no safe refuge **(call)**.
  - If a retreat would leave the area, they go along the edge to a point farther from the threat. In a corner with no such point, they stop **(call)**.
  - Shelter under a front counts only while the front's position is inside.
  - Transports keep their objective, which must be inside the area.
- **Random weather:** no change. Fronts still form around the start positions, so a logged seed still gives the same weather. It must also work across the 180° line, which it does not today.
- **Saved games with no area:** they work as today, with no dimming and no edge messages, and with all places named.

An area across the 180° line must also work: distances, the opening view, the dimming, places, search sectors and course lines. No scenario needs it yet, so a test game proves it.

## Places on the map

| Zoom | Named |
|---|---|
| Whole area in view | Rank 1 |
| Closer | Ranks 1 and 2 |
| Close | All |

The exact zoom levels are the builder's choice, by eye.

- Names are smaller and fainter than unit names, with a small mark for the type. A place with several types shows one mark, in this order: airfield, anchorage, port, town, island **(call)**. Water names are italic, with no mark.
- A place with the same name as a base that this viewer can see is not drawn. The base already shows it. An enemy base appears as an ordinary place, with nothing to say that it is a base in this game. An Allied player therefore sees Rabaul and Shortland by name only **(call)**.
- If names would overlap, the place with the lower importance is hidden. A place name also gives way to a unit, contact or strike label.
- Hovering shows the modern name, where it differs. Places do not take clicks, so setting a waypoint on one works as it does on open sea.
- A button beside the clouds button turns places off and on. The browser remembers the choice, as it does for the sea color **(call)**.
- Both the dark and the light sea must be readable.

## Places in reports

Reports of a search sighting and of a surface contact add the nearest place after the coordinates, such as "at 8.5°S 161.0°E, 60 nm north-east of Tulagi".

- The nearest place comes from the reported position, never the true one.
- Only ranks 1 and 2 count, and never `water` **(call)**. Bases in the game count only through their place entry.
- Under 5 nm, the text is "near Tulagi". Past 200 nm, only the coordinates show **(call)**.
- Distances round to 5 nm. Directions use the eight compass points, spelled as in the present reports.
- The contact list on the map page shows the same words for the contact's present estimated position.

## Checks

- The list: unique ids, valid fields, positions inside the theatre, and an entry for every scenario base.
- Reports, the edge message (sent once, to one side only) and old saved games.
- The bot stays inside over many random games.
- Balance stays inside its present targets over 96 games. If the bot's edge rule moves it out, the edges may move outward by up to 3° each. If that is not enough, the work stops and the user decides **(call)**.
- Browser tests: opening view, dimming, places by zoom, no overlap, the button, a click through a place, and the light sea.

## Left to the builder

How the map draws names and dimming, file and function names, colors and type sizes, and the exact zoom levels.
