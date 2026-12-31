# Wind for carrier launches

Date: 2026-12-31. Status: draft, waits for approval.

## Why

A carrier must steam into the wind to launch. That moves the force off its course and delays the strike. The user wants wind to change two things: the location of the carrier and the time to launch a strike. It adds the friction that the flight deck rules started: a player who plans the approach gets the strike away sooner.

The usual wind in the Solomons is from the southeast. The Navy's account of 24 August 1942 has a southeast wind and "frequent turns into the wind by our carriers" ([hyperwar](https://ibiblio.org/hyperwar/USN/USN-CN-ESols/USN-CN-ESolomons-4.html)). Flat Top has a similar rule (6.10).

## Goals

- A strike launch turns the force into the wind and moves it there while the planes take off.
- The turn costs 10 minutes, unless the force already sails roughly into the wind.
- Both players can see the wind and plan for it.

## Not in this version

- No change to strike radius, flight speed or landing. (User's decision.)
- No wind strength. The wind has a direction only.
- No different winds in different parts of the map.
- No turning for airbases, scouts or patrols.
- No umpire control of the wind.

## Failure, even if it works

- The player gives one more order for each strike.
- The force moves and the player does not know why.
- The game shows a future wind change to a player.

## Approaches

- **A. The crew turns the force (chosen by the user).** The order stays as it is. The turn takes one step of 10 minutes.
- **B. The player turns the force.** The strike waits on deck until the course is into the wind. More control, but one more order for each strike.
- **C. As in Flat Top.** As A, with no time for the turn. Only the location changes.

## The wind

- One direction for the whole map, given as where it blows from. It is one of eight compass points. Both sides and the umpire see the current wind.
- It can change at 00:00, 06:00, 12:00 and 18:00: half of the time it stays, and otherwise it moves 45° to one side or the other. It is never more than 45° from the usual direction, so from there a change goes back to the usual. (Claude's call.)
- Each scenario file and each open play phase file names its usual direction. All four start as southeast. August has a source (above). For October, one account has the Japanese fleet steaming southeast into the wind. For May it is the trade wind, with no source for the day.
- Each new game draws its own wind seed when it is created, and the action log keeps it, as for random weather. The seed of the battle dice does not set the wind: in Eastern Solomons that seed is always the same, so a returning player would know the wind. The balance tool sets the wind from the number of each game, so that a run can be repeated. The game state holds the list. The player's view holds only the current direction.
- Generated clouds drift with the usual wind, with the spread of 40° that they have now. The clouds written into the Eastern Solomons file stay as they are.
- A game saved before this change has no wind. It continues with the old rules to its end.

## The launch

All of this is for a strike from a carrier. A strike of any size turns the force. Scouts and patrols do not: they are few planes, and the user cares about strikes. (Claude's call.)

1. **When the turn starts.** A strike turns the force in the step in which it would start to launch today: it is on deck, it has its order, it is day, the target is in reach, and the other carriers of the strike are ready or have been waited for.
2. **The turn.** If the course of the force is more than 45° from the wind, or the force is stopped, that step is the turn. No plane of the strike leaves. The first planes leave in the next step. If the course is within 45°, planes leave in that same step. This is also true if the force runs into the wind for another strike, or did so in the step before.
   From the turn on, the strike is launching: the player and the crew cannot cancel it, send it below or change its target, as for a launch today.
3. **The run.** In the turn step and in each step in which planes of a strike leave, the whole force runs straight into the wind. Its speed is its ordered speed or 25 knots, whichever is higher, but not more than the rated speed of its slowest ship afloat.
4. **After the run.** The force goes to its waypoint from where it is, at its ordered speed, by a new route around land. A force that was stopped stays where the run ended. The run cannot reach a waypoint.
5. **New orders.** A new course that arrives during the run applies when the run ends.
6. **Land and the edge.** The run stops at the last water before land, and at the edge of the game area. The launch goes on. No run steps on land or leaves the area.
7. **The wind changes during a run.** The run follows the new wind. There is no second turn.
8. **Damage.** If every deck of the strike closes during the turn or the launch, the run ends.
9. **During the turn**, the planes are on deck. The deck stays closed and an attack finds them there, as it does today for a strike that waits.
10. **Sunset.** The turn must start in daylight, as a launch must today. A strike that has turned launches. A strike is brought up only if it can be on deck by day, as today.
11. **Planes that come home.** With landings first, the crew counts the turn as part of the time that the strike needs the deck.

**Reach.** The strike radius does not change. The distance is measured from where the force will be when the last plane leaves, not from where it is now. This applies to each check of the crew, to an order for a point on the map, to the range in the strike form, and to the point where the strike flies. The time in the estimate includes the turn. A check before the turn takes the present place and course, as if the run started now. It does not add the distance that the force sails while planes are armed and brought up. Today's check leaves that out too.

**The target point** is fixed when the first planes leave, as today. A report that arrives during the turn still counts.

**What the enemy sees.** A sighting during the run reports the course and speed of the run. So a scout can report a course that the force leaves a few minutes later.

Example: 36 planes from one fleet carrier, course not into the wind. Turn 10 minutes, launch 30 minutes, at 25 knots. The last plane leaves 40 minutes after the start, and the force is about 17 nm upwind. From the order, the last plane leaves after 100 minutes in place of 90.

## What the player sees

- **Map:** a small wind arrow in a corner, with words: "Wind from SE". The arrow points where the wind blows to. It stays visible when clouds are off.
- **Weather panel in the column:** the first line is the wind, for example "Wind from the southeast. It can change at 12:00."
- **Strike form for a carrier force:** the range from the launch place, and a line below it, for example "Launch: turn 10 min, then 30 min into the wind (SE), about 17 nm." With a course into the wind: "Launch: 30 min into the wind (SE), about 13 nm. No turn needed." It changes with the numbers of planes and with a new course in the draft orders. The page does not know about land, so near a coast the engine's own check can differ.
- **Map, after the order is given:** a dashed line for the run that the forecast expects, from its start to its end. It appears only when the forecast (two hours) holds the launch.
- **Deck schedule:** a new bar, "Turn into wind", between "Ready on deck" and "Launch".
- **Log, own side only:** "TF 16 turns into the wind (SE) to launch strike A-K1." If no turn is needed: "TF 16 runs into the wind (SE) to launch strike A-K1." Each run writes one line. It does not stop the clock.
- **Force card:** during a run, "Runs into the wind to launch" in place of the course line.
- **Replay page:** the wind arrow of the moment, on each map. Recorded games with no wind show no arrow.
- **Guide:** a short part on wind, and new times in the launch table.

**The forecast must not tell the future.** It runs the real engine on a copy of the game, so it must hold the current wind for the whole two hours.

## The computer player

It gives the same orders as now. It measures the reach of a strike from the launch place, so that it does not order strikes that then wait below. It does not plan its course around the wind.

## Balance

A southeast wind can help one side: Japanese carriers north of the enemy run toward them, and Allied carriers run away. After the build, run the balance tool once for Eastern Solomons and once for each open play pair, and compare with its present limits (no side above 65%). If a figure is outside a limit, the user sees the figures and decides. No values change without that.

## Checks

- Unit tests for each numbered rule above, for a saved game with no wind, and for a forecast across a wind change.
- A leak test: no future wind in either player's view.
- Browser tests for the arrow, the strike form line and the schedule bar; one contact sheet with map, form, deck view and phone.

## Left to the builder

Names, file layout, the shape of the saved wind, the look of the arrow within the present style, and the exact place of the arrow, clear of the present buttons, the log and the degree scale.
