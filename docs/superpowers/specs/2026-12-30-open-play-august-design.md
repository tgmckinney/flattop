# Open play: August 1942

Status: approved 2026-12-30. Checked once by a fresh reviewer. Project 3 of 4 for open play. Projects 1 (landing and points) and 2 (ships go around land) are live.

Items marked **(call)** are the author's decisions, open to correction. Everything else was agreed in conversation or is a fact about the code or a source.

## Intent

The game has one battle with fixed forces and one start, and a player soon knows it by heart. Open play gives a new battle each time: the players choose who attacks and where, history sets the forces, and the defender must find out which target is real. The user wants friction, delay, and a hunt with a real choice in it.

## Goals

1. A game with a chosen attacker and objective, late August 1942, both carrier fleets present.
2. The defender knows three possible targets, one of them real, and the game never gives away which.
3. Each side buys extras that were realistic for the time. The other side does not see them.
4. In a game for two, each player sets up on their own link.
5. The bot can play attacker and defender.
6. May and October 1942 can be added later as data, with no change to the rules.

## Non-goals

- A start on 7 August; May and October 1942; a campaign.
- Attacks on airbases, fuel, submarines, troops ashore, an objective that changes hands.
- Fighters at an airbase that protect ships. In the present rules only a task force's fighters do. Base fighters only escort strikes.
- Free choice of forces, or a target outside the list.
- Turning points set by the player.

## Anti-goals

- A map area, a base list, a start position, a message or a wait that tells the defender the objective.
- A two-player game in which the player who creates it learns the enemy's choices in normal use.
- Extras that could not have been there.

## Approaches

| Approach | Trade-off |
|---|---|
| **A. A phase file and a generator (chosen)** | One data file for each phase. The game builds a fresh start from it. Many combinations need balance tests. |
| B. Hand-made scenarios | Each is tuned with care, but there are about 20 files, and players learn them. |
| C. One 1942 campaign | The richest, and much larger. It needs A first. |

For setup in a game for two, the user chose that each player sets up on their own link. A random draw, or one player who picks everything, were the others.

## Setup

**New game** gets a choice "Open play: August 1942" beside Eastern Solomons. With it, the form asks for the attacker and hides the choices that do not apply. Mode, side, battle resolver and phase length stay. Score is always kept. Weather is always random **(call)**, because the written fronts belong to one battle.

- **Solo:** the same form also shows the player's extras and, for an attacker, the objective. The bot draws its extras, and its objective if it attacks, at random with equal chances.
- **Two players, with or without an umpire:** the creator chooses only the attacker and gets the links, as today. Each link opens a setup page: the possible targets on the map, the player's fixed forces, the extras with a running total, and for the attacker the objective. A player presses "Ready", and the choice is then final **(call)**. When both are ready, the game builds the start and the clock can run. Until then each player sees only that the other is or is not ready.
- **Umpire:** sees both choices after they are made, and cannot make or change them.
- Points that are not spent are lost.
- The creator holds every link, as today, so secrecy depends on not opening the other one.

## Targets

| Attacker | Targets |
|---|---|
| Japan | Guadalcanal, Milne Bay, Port Moresby |
| Allies | Rekata Bay, Shortland, Buna |

- Both sides see the list on the map and in the panel as "Possible targets". The attacker's own objective is marked for the attacker only.
- Japan held Shortland and Buna, and landed at Milne Bay on 25 August. Port Moresby was the goal of that landing. The Allied targets are from the second task of the directive of 2 July 1942: the upper Solomons and northeast New Guinea.
- The objective is in water near the named place, within the 5 nm that a landing needs.

## The start

- **Time:** 04:00 on 23 August to 23:50 on 26 August.
- **Area:** one box for the whole phase, about 143°E–170°E and 21°S–0° **(call)**. It is the same for every target and attacker, so it tells nothing.
- **Landing force:** it starts in the same area whatever its objective, so where it is first seen does not settle the target. Only its course does, and that takes more than one sighting. The start point is a random water point within 60 nm of a fixed point **(call)**: off Rabaul for Japan, and in the Coral Sea at about 18°S 153.5°E for the Allies. The Japanese force sails at 10 knots and the Allied one at 15, because every Allied transport is rated for 17 knots or more.

| From | To | Time, about |
|---|---|---|
| East of Rabaul, 4.6°S 154.6°E, 10 knots | Milne Bay | 39 to 49 hours |
| East of Rabaul | Guadalcanal | 37 to 49 hours |
| East of Rabaul | Port Moresby | 63 to 72 hours |
| Coral Sea, 18°S 153.5°E, 15 knots | Shortland | 41 to 48 hours |
| Coral Sea | Rekata Bay | 44 to 51 hours |
| Coral Sea | Buna | 41 to 48 hours |

  The game lasts 92 hours and unloading takes 9, so each leaves time for a turn away and back. The way to Port Moresby passes close to Milne Bay, so those two stay in doubt the longest.
- **Carrier groups:** each starts at a random water point within 60 nm of a fixed point in the phase file **(call)**. The fixed points depend on the attacker, never on the objective. Japanese carriers start north of the Solomons, Allied ones south of them. No carrier group starts within 350 nm of an enemy carrier group **(call)**.
- **Groups that are bought** start with their own fixed point in the same way.
- One stored seed gives the whole start, so a game can be built again for a test.
- The attacker's landing force has its objective and course from the start. All other groups start with no orders.

## Forces

Base forces are the same whoever attacks, except the landing force. Carrier groups, ships and air groups are those of the present Eastern Solomons scenario: TF 11 (*Saratoga*), TF 16 (*Enterprise*), Kido Butai (*Shokaku*, *Zuikaku*) and the *Ryujo* group.

**Landing forces.** Each attacker has one landing force, the same for all its targets **(call)**. In history the Milne Bay convoy had other ships (*Tenryu*, *Tatsuta* and three destroyers). Using them would tell the target, because reports count warships and a tabletop sheet names ships.

| Force | Escort | Transports |
|---|---|---|
| Japan | *Jintsu*, *Kagero*, *Kawakaze*, *Suzukaze* | *Kinryu Maru*, *Boston Maru*, *Daifuku Maru* |
| Allies | *Australia*, *Hobart*, *Bagley*, *Patterson* | *Crescent City*, *President Adams*, *President Hayes* |

The Allied escort sailed with *Saratoga* on 23–25 August in one source. The present scenario leaves it out, so it is free for this. No such Allied landing took place; the transports are three of those that landed at Guadalcanal on 7 August.

**Airbases**

| Base | Aircraft |
|---|---|
| Henderson Field | 19 F4F, 12 SBD |
| Ndeni | 9 PBY |
| Espiritu Santo | 6 PBY, 14 B-17 |
| Port Moresby | 4 B-17, 10 B-26 **(call)** |
| Milne Bay | 30 P-40, 2 Hudson **(call)** |
| Townsville | 8 B-17 **(call)** |
| Rabaul | 24 G4M, 15 A6M |
| Shortland | 6 H6K |
| Buna | none; it watches the coast **(call)** |
| Rekata Bay | 4 E13A **(call)** |

- These numbers are for open play only. Henderson Field and Espiritu Santo follow the sources, so they differ from the Eastern Solomons scenario.
- Sources give no late August count for Port Moresby, Townsville, Buna, Shortland or Rekata Bay. Those numbers are estimates.
- The seaplane command that used Rekata Bay was formed on 28 August. The game has it a few days early.
- P-40, B-26 and Hudson are new aircraft types.

## Extras

When the Allies attack, they have 18 points to spend and Japan has 8. When Japan attacks, the Allies have 12 and Japan has 16. A side can buy each item once.

| Allied extra | Points |
|---|---|
| *Wasp* group: *Wasp*, *San Francisco*, *Salt Lake City*, *Farenholt*, *Lang*, *Stack*, *Sterett* | 12 |
| Destroyers *Aaron Ward*, *Buchanan*, *Selfridge*, added to TF 11 | 3 |
| 12 more SBD at Henderson Field (arrived at the end of August) | 4 |
| 19 more F4F at Henderson Field (arrived at the end of August) | 3 |
| 11 more B-17 at Espiritu Santo | 3 |
| 6 more PBY at Ndeni | 2 |

| Japanese extra | Points |
|---|---|
| Battleships *Hiei*, *Kirishima*, with *Nagara*, *Nowaki*, *Maikaze* | 8 |
| Heavy cruisers *Atago*, *Maya*, *Takao*, with *Kuroshio*, *Oyashio*, *Hayashio* | 7 |
| Heavy cruisers *Chokai*, *Aoba*, *Kinugasa*, *Furutaka* | 7 |
| 19 more G4M (Kavieng) | 4 |
| 13 more A6M at Rabaul (arrived on 31 August) | 3 |
| Seaplane carrier's planes at Shortland: 7 E13A | 2 |

- *Wasp* was in the area but took no part in the battle, because she had gone to refuel. The three Japanese groups were at sea that week.
- The totals come from tuning (see Balance results). The prices are the first values, and tuning did not change them. The user agreed that the weaker side gets more to spend. Each side sees its own total and never the other's. Totals and head start may depend on who attacks, but never on the target, because each side can see its own and the head start is public.
- New ship classes, each with ratings and a drawing: *Wasp*, *Pensacola*, *County*, *Leander*, *Benson*, *Bagley*, attack transport, *Kongo*, *Takao*, *Aoba*, *Nagara*. *Furutaka* uses *Aoba*'s and *Hobart* uses *Leander*'s **(call)**.

## The bot

The May 1942 project changed the defender: see "The bot as defender" in `2026-12-30-open-play-may-design.md`.

It plays from its own view, which holds the list of possible targets and, for the attacker, its own objective.

- **Defender's carriers, with no enemy report:** they go to a waiting point from which they can reach all three targets soonest, on their own side of them, and stay there. That point is at least 250 nm from every target. After a report makes some targets unlikely, the distance is 150 nm. The bot weighs each target the same.
- **Defender's search:** with no report, searches take turns over the approaches to the three targets. Today they turn a quarter circle each hour. A report older than 3 hours does not hold the searches.
- **Defender, transports reported:** the bot takes the target that best fits the reported position and course, and moves its waiting point toward it. A later report can change its mind.
- **Attacker:** landing force and cover as today. Before the cover starts (24 hours from landing), carriers keep between the landing force and the enemy's side. Its searches look at the objective until there is a new report.
- **Surface groups that are bought (call):** an attacker's group sails with the landing force, about 20 nm ahead, and guards it while it unloads. A defender's group waits near its carriers. When transports are reported, it makes for the likely target, to be there at night. The present rules for night attacks and for carriers that threaten come first. Without this the group would sit where it started, and the tuning would give it the wrong price.
- **Setup:** it draws extras at random until nothing more fits.
- Present rules for threats, cloud, night, land and the edge come first. In Eastern Solomons, which has no target list, the bot plays as today.

## In the game

- The map marks the possible targets for both sides. The panel lists them, with the attacker's own objective named for the attacker, and the landing value of each.
- The report at the end names the real target, and shows what each side bought.
- The guide gets a short section on open play.

## Constraints

- Saved games open and play as before. A game that waits for setup survives a restart.
- No player response, before the end, holds the enemy's objective, extras, seed or total points to spend.
- The step log for the umpire holds both choices. Players cannot read it today, and that stays.
- Building the start takes under 2 seconds **(call)**.

## Checks

- Every pair of attacker and target, over many seeds: all units in water and in the area, distances kept, landing force on time, no landing objective on land.
- For the defender, the view at the start is the same for all three targets with the same seed. Weather, start points, target and extras use separate random draws, and weather covers the fixed area.
- Setup: totals, items bought twice, an objective outside the list, a second "Ready", a player who opens the game early, an order before the start, the umpire.
- Browser tests: solo setup for both sides, and two players who set up on two links.
- Balance: at least 100 bot games for each of the 6 pairs, with random extras. Neither side wins more than 65% of any pair; landings complete in 15% to 60%; no steps on land. If tuning of points, totals and head start cannot reach this, the work stops and the user decides.
- Eastern Solomons keeps its present balance.

## Landing values

Tuning by attacker could not make all three targets even, because each attacker has one easy target and one hard one. The user decided on 2026-12-30 that each target has its own landing value: points for each load ashore. Both sides see all three values, so they tell the defender nothing. A transport that sinks is worth 3 points for each load aboard, at every target.

## Balance results

Measured again on 2026-12-30, after the May 1942 project changed the bot, with 100 bot games for each pair on seeds that tuning did not use. Japan has a head start of 40 points when the Allies attack, and the Allies have 20 when Japan attacks. For this, Japan got 16 points to spend as attacker in place of 12, its landing force starts about 65 nm farther northeast, and the values of the three Allied targets and of Port Moresby changed.

| Attacker and target | Points a load | Allies win | Japan wins | Landings complete |
|---|---|---|---|---|
| Allies, Rekata Bay | 3 | 51% | 49% | 89% |
| Allies, Shortland | 5 | 52% | 45% | 23% |
| Allies, Buna | 2 | 34% | 51% | 93% |
| Japan, Guadalcanal | 9 | 51% | 49% | 22% |
| Japan, Milne Bay | 1 | 43% | 56% | 42% |
| Japan, Port Moresby | 8 | 44% | 55% | 46% |

Wins meet the target for every pair, and no force went on land. Landings at Rekata Bay and Buna succeed more often than the 60% limit. The other games are draws. Eastern Solomons keeps its present orders and balance: a test compares the bot's orders step by step.

## Sources

- Ships and air groups: [Eastern Solomons order of battle](https://en.wikipedia.org/wiki/Eastern_Solomons_order_of_battle), [NavWeaps](https://navweaps.com/index_oob/OOB_WWII_Pacific/OOB_WWII_Eastern-Solomons.php), [Guadalcanal naval order of battle](https://en.wikipedia.org/wiki/Guadalcanal_naval_order_of_battle). They differ on air groups by a few planes and on some destroyers. Where they differ on ships and carrier air groups, the present scenario's values stay.
- Bases: [AAF history, volume IV](https://ibiblio.org/hyperwar/AAF/IV/AAF-IV-2.html), [Cactus Air Force](https://en.wikipedia.org/wiki/Cactus_Air_Force).
- Milne Bay: [Battle of Milne Bay](https://en.wikipedia.org/wiki/Battle_of_Milne_Bay).

## Left to the builder

File layout, names in the code, how setup choices are stored, the look of the setup page within the present style, exact fixed points for the carrier groups, ratings of the new classes and aircraft in line with the present ones, and the exact words of messages.
