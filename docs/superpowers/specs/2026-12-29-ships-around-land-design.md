# Ships go around land

Project 2 of the open play series. Project 1 (landing and points) is live. Projects 3 and 4 (open play for August, then May and October 1942) depend on this one.

## Why

Ships sail through islands today. Land is only a picture on the map. In 40 computer games of Eastern Solomons, each American carrier group crossed land in 37 or 38 games, for about 3 hours a game.
Open play makes this worse: an attack from Rabaul to Port Moresby is 437 nm in a straight line and about 665 nm by sea. That is 13 more hours at 18 knots, which the defender needs.

## What the player gets

1. The player sets a speed and clicks a destination, as today.
2. The map draws the sea route around land before the orders are sent. The force panel shows the distance, the time and the arrival: `By sea: 665 nm, 37 h at 18 kn. Arrives 25 Aug 07:00.`
3. The force follows the route by itself. It does not stop or report at the turns. It reports once, at the destination, as today.
4. A click on land sends the force to the nearest water. The panel says so: `That point is on land. The force will stop 3 nm from it.`

If there is no land in the way, the course and the timing are the same as today.

## Goals

- No force crosses land, whether a player or the computer commands it.
- The route on the screen is the route that the force follows.
- The straits that mattered stay open: Bougainville Strait, Buka Passage, Manning Strait, St George's Channel, China Strait or Milne Bay, Vitiaz Strait, and the ways in and out of Ironbottom Sound.
- Eastern Solomons stays inside the balance targets in `balance.py`.

## Not in this project

- Turning points that the player sets. The user wants these later. Until then a player can send a force to a point part of the way, then give a new order.
- Reefs, shallow water, minefields, currents, and speed limits in narrow water.
- Land that blocks aircraft, searches or gunfire.
- A cleverer computer player that uses islands to hide.

It is a failure if a player must fight the route finder to go through an open strait, or if a route tells a player something about the enemy.

## Ways to do it

The user chose the first on 2026-12-29: "let the ships find their own way, add turning points later".

1. **Ships find their own way (chosen).** One click for each order. The player does not choose the strait.
2. **The player plots each leg**, and the game refuses a leg that crosses land. Full control, but many clicks, and the computer player needs a route finder in any case.
3. **Both.** More to build. The saved route in this design is a list of points, so turning points can be added later without a change to movement.

For the route finder itself (Claude's call), a grid of land and water squares is stored in the project. Exact coastlines need a new geometry library and gain little at this scale. A hand-made list of sea lanes needs new work for each area.

## How it works

### Land data

- Source: `world-atlas` 2.0.2, `land-50m.json`. The map draws the same file, so the picture and the rules agree.
- A script in the repository turns it into a small file of land and water squares in `src/flattop/data/`. The file is committed. The game never downloads land data.
- Squares are 1/20 of a degree (3 nm). The grid covers 40° S to 60° N and 95° E to 150° W, across the 180° line. This includes every place in `places.json`. The game does not know the land outside the grid, so it refuses a waypoint there and says why.
- A square is land if its middle is on land. Water that does not connect to the ocean counts as land, so a force can never be sent into a lake.
- A route can cut a corner of the drawn coast by about 2 nm, and an island narrower than 3 nm may not block. This is accepted.

### Finding a route

- If the straight course to the destination touches no land square, the route is that one course.
- If it does, find the shortest way through water squares, then remove the turns that are not needed. A route does not turn a corner through a land square.
- When both ends are in the game area, prefer a route that stays in it. If there is none, use the shortest route.
- The same start, destination and area always give the same route.
- A route in the game area takes less than 0.2 s. The longest one tested takes 0.06 s. A route across the whole Pacific (3,000 nm) can take about a second.

### Orders and movement

- A force keeps its route as a list of points that ends at `waypoint`. `waypoint` stays the destination.
- The server finds the route when it accepts the order. An order for a point on land gets the nearest water as its `waypoint`.
- In each step a force uses its whole run along the route, across turns if necessary. Speed does not change at a turn.
- The course in an enemy sighting report is the course of the present leg, not the direction of the destination.
- `Stop` clears the route.
- A saved game from before this change has a waypoint but no route. The server finds the route at the next step. A force that is on land sails to the nearest water first, then follows its route. It does not jump.

### Ports and landings

- 15 of the 31 ports and anchorages in the South Pacific are inside the drawn coast, up to 7 nm from water (Manus). Airfields are on land. A force sent to one stops at the nearest water.
- The landing point of Eastern Solomons is in water, and the 5 nm landing rule does not change. A scenario with a landing point on land must fail its load check.

### The computer player

- It gives the same orders as a player, so its forces follow routes too.
- It must treat "arrived" as arrived at the water nearest its goal. Without this, its empty transports would repeat the order to go home to Shortland for ever.
- When it runs from a threat, land can be behind it. Today the check for a course that closes on the threat runs only at the edge of the game area. The new rule covers every run from a threat, by day and at night (Claude's call):
  - If the straight course away is all water and in the area, take it, as today.
  - If not, look along the 36 bearings that the edge rule uses now, without those that close on the threat. On each, go as far as the water and the area allow. Take the point that is farthest from the threat.
  - Stop only if no bearing gives more than 10 nm.
  - These courses are all straight, so this needs no route search and stays fast.
- A run for cloud keeps its present rules and follows a route like any other order. Cloud can be worth a course toward the enemy.
- Its other distances stay in a straight line. Change that only if the balance check fails.

### The screen

- The existing order preview (`POST /api/seats/{token}/preview`) also returns the route, distance, hours and arrival for each move in the draft. It works only for forces of that seat.
- Forces under way draw their remaining route in place of the straight line. The umpire sees both sides' routes. A player never gets an enemy route.
- If the preview fails or is slow, the player can still send the order. The panel then says that the route is not available. The map does not draw a straight line across land.
- The guide and the README explain the new rule.

## How we know that it works

- Tests for each strait above, for Rabaul to Port Moresby (640 to 690 nm), for a click on land, for a turn in the middle of a step, for an old save, and for a force that starts on land.
- Tests for a computer force that runs from a threat with land behind it: it does not close on the threat, and it does not stop while a way out is open.
- A test that a player's view and preview never hold an enemy route.
- Browser tests for the drawn route, the distance line, and the message for a point on land.
- 40 computer games with no step on a land square, except a force that starts there.
- The 300-game balance run. If a target is missed, Claude brings the numbers to the user before any change to the scenario or its points.

## Left to the builder

File and function names, the format of the land file, the search method, how to cache routes, and the exact words on the screen.
