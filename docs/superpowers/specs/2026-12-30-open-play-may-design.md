# Open play: May 1942 (Coral Sea)

Status: approved 2026-12-30. Checked once by a fresh reviewer. First half of project 4 of 4 for open play. October 1942 is a separate design.

It follows `2026-12-30-open-play-august-design.md` in everything that it does not mention. Items marked **(call)** are the author's decisions, open to correction. Items marked **(estimate)** have no exact number in the sources that were read.

## Intent

A second phase for open play. The Japanese invasion fleet is at sea with three carriers, and two Allied carrier groups must find it before it lands. The user chose on 2026-12-30 that only Japan attacks in this phase, because that is closest to history.

## Goals

1. A game of about four days from 2 May 1942, before Japan took Tulagi.
2. The player takes either side: Japan always attacks and the Allies always defend.
3. The two carrier fleets, the covering group and Crace's cruisers have their historical ships.
4. The new code for phases does not change August. The changes to the bot do: August was tuned again (see "Balance results").

## Non-goals

- An Allied attack in May. Nauru and Ocean Island: they were in the real plan, but the voyage takes over 80 hours.
- Fuel, submarines, oilers, and an objective that changes hands.
- New rules. Only data, the support for a phase with one attacker, and the changes to the bot below.

## Anti-goals

- Anything at the start, or in any message, that tells the defender the target.
- An "Attacker" choice with only one answer.

## Approaches

| Approach | Trade-off |
|---|---|
| A start day for each attacker | Both sides can attack, but the Allied landing is invented, and dates and base owners must depend on the attacker. |
| One start on 5 May for both | No code change, but Japan loses Tulagi as a target. |
| **Only Japan attacks (chosen by the user)** | Closest to history and quickest to balance. Three pairs to measure in place of six. |

## Time, area and targets

- **Time:** 04:00 on 2 May to 23:50 on 5 May **(call)**.
- **Area:** 143°E–170°E and 23°S–0°. It reaches 2° farther south than August, because Nouméa is a base.
- **Landing force:** starts within 60 nm of 4.6°S 154.6°E, east of Rabaul, at 10 knots, whatever its target. In history the Tulagi group sailed first; one common start keeps the target secret.

| Target | From the start point | Note |
|---|---|---|
| Tulagi | 38 to 49 hours | In history taken on 3 May |
| Milne Bay | 39 to 49 hours | Not in the real plan. A "what if", on the way to Port Moresby |
| Port Moresby | 63 to 72 hours | In history planned for 10 May |

Each target has its own landing value, seen by both sides. Tuning sets the values.

## Forces

Each group starts at a random water point within 60 nm of its fixed point. No carrier group starts within 350 nm of an enemy carrier group.

| Group | Ships | Aircraft | Fixed point (call) |
|---|---|---|---|
| Carrier Striking Force | *Shokaku*, *Zuikaku*, *Myoko*, *Haguro*, *Ushio*, *Akebono*, *Ariake*, *Yugure*, *Shiratsuyu*, *Shigure* | *Shokaku* 21 A6M, 20 D3A, 19 B5N; *Zuikaku* 25 A6M, 22 D3A, 20 B5N | 1.5°S 162°E |
| Covering Group | *Shoho*, *Aoba*, *Kako*, *Kinugasa*, *Furutaka*, *Sazanami* | 8 A6M, 4 A5M, 6 B5N | 4.5°S 156.5°E |
| Japanese landing force | *Yubari*, *Oite*, *Asanagi*, *Mutsuki*, *Goyo Maru*, *Akiba Maru*, *Shoka Maru* | none | 4.6°S 154.6°E |
| TF 17 | *Yorktown*, *Astoria*, *Chester*, *Portland*, *Morris*, *Anderson*, *Hammann*, *Russell* | 17 F4F, 35 SBD, 13 TBD | 14°S 159°E |
| TF 11 | *Lexington*, *Minneapolis*, *New Orleans*, *Phelps*, *Dewey*, *Aylwin*, *Monaghan* | 21 F4F, 35 SBD, 12 TBD | 14.5°S 160°E |
| TF 44 (Crace) | *Chicago*, *Australia*, *Hobart*, *Perkins*, *Walke*, *Farragut* | none | 13.5°S 154.5°E |

- History had 11 transports for Port Moresby and one for Tulagi. The game has three for every target **(call)**: the number would tell the target, and 24 loads keep the points like those of August.
- The split of cruisers and destroyers between TF 17 and TF 11 is a **(call)**. The source lists them as one screen, formed later.
- "Aircraft" means carrier planes. As in August, each group with cruisers also has floatplanes to search with: 3 to 5 SOC or E13A **(call)**.
- *Ariake* and *Yugure* use the ratings of *Shiratsuyu* **(call)**.
- The bot moves TF 44 by the present rules for a surface group: it joins the nearest Allied carriers, and makes a night run to the likely target when transports are reported. In history Crace held a position of his own off New Guinea. A player can do that; the bot does not **(call)**.

## Airfields

| Base | Aircraft |
|---|---|
| Tulagi (Allied) | 4 PBY **(estimate)** |
| Port Moresby | 26 P-39, 3 P-40, 4 Hudson, 6 PBY **(estimate)** |
| Townsville | 10 B-17, 12 B-26 **(estimate; the source gives 17 B-17 in the group)** |
| Nouméa | 12 PBY |
| Rabaul | 17 G4M, 25 G3M, 6 A6M, 6 H6K |
| Lae | 12 A6M, 6 A5M |
| Shortland | 6 H6K |

- The source gives 18 A6M and 6 A5M for Lae and Rabaul together, and 12 H6K for three bases. The split is a **(call)**.
- Milne Bay has no airfield in May.

## Extras

The Allies have 12 points to spend and Japan has 6. Tuning set the points and the head start, and did not change the prices. The small items of each side must always cost clearly more together than the points to spend, so that a player has a real choice.

| Allied extra | Points |
|---|---|
| 7 more B-17 at Townsville | 3 |
| 12 B-25 at Port Moresby **(estimate)** | 4 |
| 12 more B-26 at Townsville **(estimate)** | 4 |
| 8 more Hudsons at Port Moresby **(estimate)** | 3 |
| 6 more PBY at Nouméa | 2 |
| Destroyers *Sims* and *Worden* with TF 17 | 2 |

| Japanese extra | Points |
|---|---|
| Light cruisers *Tenryu* and *Tatsuta*, a group of their own | 4 |
| Destroyers *Uzuki*, *Mochizuki* and *Yayoi* with the landing force | 3 |
| 8 more G4M at Rabaul **(estimate)** | 3 |
| 6 more H6K at Shortland **(estimate)** | 2 |
| 10 more G3M at Rabaul **(estimate)** | 3 |
| 9 more A6M at Rabaul **(estimate)** | 3 |
| Seaplane carrier's planes at Shortland: 6 E13A **(estimate)** | 2 |

The user decided on 2026-12-30 to leave out *Enterprise*, *Hornet* and *Kaga*. The first two left Pearl Harbor on 30 April and came too late, and *Kaga* was in repair until 4 May. Every extra could have been there, as in August. The small items cost 18 points together for the Allies and 20 for Japan.

A-24 dive bombers were in the first list. The build took them out: a source says that their squadron had no aircraft in May.

## New ships and aircraft

- **Classes with ratings and a drawing:** *Shoho*, *Myoko*, *Northampton*, *Yubari*, *Tenryu*, *Fubuki*, *Mutsuki*, *Sims*, *Mahan*. *Oite* and *Asanagi* use *Mutsuki*'s **(call)**: the two classes are almost the same size and have the same guns.
- **Aircraft:** TBD Devastator, A5M, G3M, P-39, B-25. The TBD is slower than the TBF and hits less often, and the A5M is weaker than the A6M. Ratings stay in line with the present ones.

## A phase with one attacker

- The phase file says who can attack: the sides that have targets.
- The list of phases also gives the attackers. The new game form shows **Attacker** only when there is a choice.
- A request for an attacker that the phase does not have gets a clear error, not a server fault.
- The balance tool and the tests take any phase.
- The guide gets a table of targets for May.

## The bot as defender

Tuning the data could not balance May: Japan completed 94% to 100% of the landings. The user decided on 2026-12-30 to improve the bot. These changes apply to every phase of open play, for the defender:

- From a base on a target, it searches the side that the enemy comes from, in three directions that take turns. Before, Tulagi's flying boats looked southeast, away from the convoy.
- It searches toward the likely targets until it has a fresh report of transports. A known carrier does not draw its searches away.
- Its carriers close on reported transports before carriers. A carrier in reach is still the first to be struck.
- At night, a deckload has only planes of like range. A TBD in it would hold back the SBDs. This one applies to both sides and all games, and changes nothing where the ranges are equal.

Tried and left out: a waiting distance of 200 nm in place of 250. The carriers were found and sunk more often, and August's landings rose from 8%, 42% and 46% to 21%, 62% and 88% on the same seeds.

## Checks

- All checks of the August design, for the three May pairs.
- August builds the same games from the same choices, seeds and phase file. Its record was made again after the new tuning.
- Balance: 100 bot games for each pair. Neither side wins more than 65%, and no force goes on land. Landings should complete in 15% to 60%; the results state each target that is outside. If the wins cannot be met, the work stops and the user decides.
- Bot games end in both roles, with the surface group of Crace in use.

## Balance results

Measured on 2026-12-30 with 100 bot games for each pair, on seeds that tuning did not use. The Allies have a head start of 110 points.

| Target | Points a load | Allies win | Japan wins | Landings complete |
|---|---|---|---|---|
| Tulagi | 4 | 39% | 60% | 80% |
| Milne Bay | 1 | 46% | 54% | 85% |
| Port Moresby | 2 | 60% | 37% | 61% |

Wins meet the target for every pair, and no force went on land. Landings at all three targets succeed more often than the 60% limit.

The changes to the bot also moved August, so it was tuned again. Its results are in its own design.

## Sources

Read on 2026-12-30 on Wikipedia: Battle of the Coral Sea and its order of battle; Operation MO; the ships *Shoho*, *Kaga*, *Hornet*, *Yubari*, *Perkins*; the classes *Myoko*, *Fubuki*, *Mutsuki*, *Kamikaze*, *Northampton*, *Sims*, *Mahan*; the aircraft TBD, A5M, G3M. Parts of the order of battle were read only as a summary: Crace's group, the Allied destroyers and all Allied land-based aircraft. The build checked again and found: *Walke*, *Farragut* and *Perkins* with Crace; three P-40 fit to fly at Port Moresby on 1 May; *Tenryu*'s size and speed. It found no exact count for the P-39, Hudson, Catalina, B-17 and B-26, and no range for the P-39D and B-25C. Those stay estimates.

## Left to the builder

Layout, names in the code, ratings, exact fixed points inside the rules above, and all values that tuning sets.
