# Flight deck operations

Status: draft for review, 2026-12-29.

Items marked **(call)** are the author's decisions, open to correction. Everything else was agreed in conversation or is a fact about the code.

## Intent

Today a strike of any size leaves at once, and planes that land can leave again at once. The deck costs nothing and risks nothing. The user wants friction and delay, and two opportunities that come from them:

- catching the enemy with planes on deck,
- facing an enemy who cannot form a strike fast enough to use a sighting (and suffering the same).

The models are the Avalon Hill games *Midway* (1964) and *Flat Top*. The player gives orders and the crew does the work.

## Goals

1. Each carrier has her own air group and her own deck.
2. A strike takes 50 to 90 minutes from order to departure, depending on its size.
3. Launches, landings and a waiting strike compete for one deck.
4. A full deck makes a carrier much easier to sink.
5. The player sees the danger and the schedule, and decides from them.
6. The computer opponent follows the same rules.

## Non-goals

- Choice of bomb types. Strikes attack only ships.
- Readying at airbases. Bases keep instant launch and turnaround **(call)**.
- Moving planes one by one.
- Night landing losses, wind direction, and deck crashes.
- Hit locations.

## Anti-goals

- Clicks that carry no decision.
- A forecast on screen that the engine does not follow.
- Anything that tells a player the enemy's deck state, except a scouting or strike report.
- A saved game that no longer opens.

## Approaches

| Approach | Trade-off |
|---|---|
| 1. *Midway* style: one "ready" switch for each carrier | Quick to play. Little to manage. |
| 2. *Flat Top* style: the player moves planes between boxes each turn | Most control. Too many clicks at 10 minutes a turn. |
| **3. *Flat Top*'s flow, run by orders (chosen)** | The crew works at a set rate. The player steps in for the hard choices. |

## Rules

### 1. Air groups

Each CV and CVL holds her own aircraft. `TaskForce.air` keeps only the floatplanes that ride on cruisers. Floatplanes do not use the deck, so their searches stay free of these rules.

Eastern Solomons totals do not change. *Saratoga*, *Enterprise* and *Ryujo* take their group's carrier aircraft. Kido Butai splits as follows **(call)**:

| Carrier | A6M | D3A | B5N |
|---|---|---|---|
| *Shokaku* | 26 | 27 | 18 |
| *Zuikaku* | 25 | 27 | 18 |

When a carrier sinks, the planes aboard go down with her. Planes in the air look for another deck.

### 2. Plane states

| State | Where | Can do |
|---|---|---|
| Below | Hangar, fueled, not armed | Be armed for a strike. Leave as patrol or scouts. |
| Arming | Hangar | Nothing for 30 minutes |
| Armed | Hangar | Go up to the deck |
| On deck | Deck, armed | Launch |
| Landed | Deck, refueling | Nothing for 30 minutes, then Below |
| In the air | Strike, patrol or scouts | |

### 3. Rates

| | CV | CVL |
|---|---|---|
| Planes moved in 10 minutes (bring up, take down, launch, land; one shared limit) | 12 | 8 |
| Most planes on deck, and most in one strike from her | 36 | 24 |

Arming takes 30 minutes for any number of planes. The result for a CV:

| Strike | Order to last plane away | If waiting on deck | If armed below |
|---|---|---|---|
| 12 | 50 min | 10 min | 20 min |
| 24 | 70 min | 20 min | 40 min |
| 36 | 90 min | 30 min | 60 min |

A returned strike of 36 needs about 2½ hours to land, refuel and leave again.

Scouts and patrol fighters need no arming. They go from below to the air in one move **(call)**.

### 4. Strikes

A strike order names the planes from each carrier, a target, and what to do when they are armed:

- **Launch when ready** (the default if there is a target),
- **Wait on deck**, ready to leave fastest and most exposed,
- **Wait below**, armed: slower to leave, exposed only to torpedoes.

The target is a contact, a point on the map, or none yet. A strike with no target waits. A point lets the player launch on a guess to clear the deck.

One carrier prepares one strike at a time **(call)**. Several carriers of one task force can form one strike. It leaves when its last plane is up, as one mission.

- Range and aim are worked out when launching starts, from the newest report, with the launch time included. If the target is out of reach, the strike waits and the player is told.
- Strikes launch by day only. Arming and bringing up can be done at night, so a strike can be ready at dawn.
- Before launch the player can change the target, launch only the planes now on deck (the rest go back to Armed below **(call)**), clear the deck, or stand down.
- **Clear the deck** takes planes down at the normal rate. They stay armed.
- **Stand down** disarms planes below in 30 minutes. Planes on deck go down first.

### 5. One deck

While any strike plane is on deck, nothing else can land or launch. Landed planes that are refueling do not block landings or a strike coming up, but they count against the deck limit.

Within a tick, the crew uses its rate in this order: launch a strike that has started, land planes, launch patrol, launch scouts, bring up a strike.

**Standing order**, set for each carrier and changeable at any time:

- **Strike first** (default): the strike comes up when it is armed. Returning planes wait.
- **Landings first**: the strike stays below if planes are due before it could be away. If a strike is already waiting on deck when planes come home, the crew takes it down, lands them, and brings it up again. A launch that has started always finishes.

Planes that cannot land circle for up to 30 minutes. They then go to the nearest friendly deck or field in reach that is open and has room, as today. If there is none, they ditch. The player gets a warning 30 minutes before planes are due if the forecast shows the deck closed at that time.

### 6. Fighter patrol

The player sets how many fighters each carrier keeps up by day. The crew launches them, and changes them every two hours: the relief launches, then the old patrol lands. Patrol fighters obey the same deck, circling and ditching rules. They land at dusk. Only fighters in the air defend the group.

### 7. Danger

When a carrier is hit in an air attack, the game adds damage for planes caught aboard:

- **Bombs:** planes on deck, plus landed planes.
- **Torpedoes:** planes arming or armed below.

Extra points = points from that cause × (planes caught ÷ deck limit, at most 1), rounded to the nearest whole point, half up. The points from one battle are added up first.

| Bomb points | 12 caught of 36 | 18 of 36 | 36 of 36 |
|---|---|---|---|
| 1 | +0 | +1 | +1 |
| 2 | +1 | +1 | +2 |
| 3 | +1 | +2 | +3 |

The extra points go into her history as a new cause, `fire`, with the repair time of a bomb **(call)**. Gunfire adds nothing.

Each damage point, extra points included, also destroys 3 planes aboard. Bombs and fire take planes on deck first. Torpedoes take planes arming or armed first. Within a state, a seeded draw picks the types.

A damaged CV whose deck is still open works at 8 planes in 10 minutes in place of 12 **(call)**. When her deck closes, her strike stands down and nothing lands or launches until damage control opens it.

For a tabletop battle the player enters the hits as rolled. The game adds the fire damage. The battle sheet, the ship's card and the entry form state the planes caught and the multiplier, so the table can show the result.

### 8. What the enemy learns

- **Scouts:** each daylight sighting of a carrier group in clear air has a 1 in 3 chance of a good look **(call)**. The report then says "planes on deck" if any carrier has 12 or more on deck or landed, or "decks clear". Otherwise it says nothing about decks.
- **Strikes:** a strike that attacks reports planes on deck if it saw 12 or more.
- Nothing else shows deck state. The other side's screen and pauses do not change.

## The screen

The approved mockup has three parts. They work together:

- **Panel (C)**, beside the map: for each carrier of the selected force, the deck as filled boxes, the strike, planes due, patrol, planes below, the danger, and the main orders.
- **Deck view (A)**: opens from the panel at full width. The deck from above with each plane, planes below, and all orders.
- **Schedule (B)**, under the deck: 30 minutes back and 2 hours ahead, with one row each for strike, scouts, patrol and deck.

The deck view opens inside the map page, not on the forces page **(call)**. Orders go into the same draft as moves and searches, and are sent together. It has its own address, so Back works. It redraws from new state without losing the draft.

The forces page shows each carrier's air group and deck state on her record and card. It gives no orders.

Colors in A name the plane type, with a key and different sizes. Text and an outline carry each state, so color is never the only sign. At phone width the deck view stacks and the schedule scrolls sideways inside its own box.

## Engine and data

- A new module, `flattop.deck`, owns states, rates, the tick, and the forecast. `engine.py` calls it.
- **The forecast runs the same tick code** on a copy, with no enemy and no dice. The schedule, the warnings and "landings first" all use it.
- The server sends the forecast with a player's own view.
- Game results stay the same for the same seed and orders.
- New event kinds: strike ready and waiting, strike out of reach, deck conflict warning, planes ditched. They stop the clock in solo games. In two-player games they appear only in that player's log, because a stop would tell the opponent something.
- `StrikeMission` records which carrier each plane came from. Losses come off the carrier with the most of that type in the strike.
- Reports and aircraft totals count planes on carriers, at bases, on cruisers and in the air.

**Open games (call):** a saved game moves to the new rules when it is loaded. Each task force's planes are shared among her carriers afloat by hangar size, and all start below. Patrol fighters start in the air. Strikes and searches in the air finish and land on those carriers.

## Computer opponent

It plays from its own view, under the same rules:

- arms one deckload on one carrier before dawn and waits below,
- brings it up and launches on a fresh report of a carrier in reach,
- strikes with the other carriers as they are armed,
- uses "landings first" while no enemy carrier is known, and "strike first" after that,
- sends floatplanes to search first, and carrier planes only if it has none.

## Balance

The present numbers come from 24 computer-against-computer games at each delay, before any of these rules existed. After the build, run the same test again:

| Measure | Now | Target |
|---|---|---|
| Carrier strikes ordered that attack a group | 56% | 30% to 45% |
| Attacks that catch planes arming or on deck | 0% | 15% to 30% |
| Carriers sunk in a game, both sides | 2.9 | 2 to 3.5 |

If a measure is outside its target, change the rates or the deck limit, and tell the user what changed.

## Delivery

Two stages. Each one can be played.

1. Rules, computer opponent, panel C, sheets, cards and guide.
2. Deck view and schedule (A and B).

## Left to the builder

- Names, file layout and the exact shape of the orders.
- How the plane drawings are made, if they look like the mockup.
- Wording of messages, in the project's style.
