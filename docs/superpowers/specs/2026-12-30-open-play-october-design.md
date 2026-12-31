# Open play: October 1942 (Santa Cruz)

Status: approved by the user on 2026-12-30, with *Hiyo* left out. Second half of project 4 of 4 for open play. It builds on the designs for August and May 1942.

## Intent

August and May are about ground that the enemy holds. In October 1942 both sides brought troops to the same islands. The user wants a phase about that race, with the four Japanese carriers and the two American ones of the Battle of the Santa Cruz Islands.

## Goals

1. A game of about four days from 23 October 1942.
2. Either side can attack (the user's choice, 2026-12-30).
3. Both sides can go for Guadalcanal and Ndeni, so the fleets meet near Santa Cruz.
4. The carrier fleets have their historical ships and air groups.
5. August and May do not change.

## Non-goals

- Troops ashore, the land battle, an objective that changes hands.
- Night bombardment of Henderson Field, submarines, fuel.
- New rules. The only new code is the change to the bot below.

## Anti-goals

- Anything at the start, or in any message, that tells the defender the target.
- An extra that could not have been there.

## Approaches

| Approach | Trade-off |
|---|---|
| **A. The race to reinforce (chosen by the user)** | A different battle from August. Two of the six pairs are "what ifs". |
| B. August's targets, two months later | Least work, but it feels like August with other carriers. |
| C. Three beaches on Guadalcanal | Closest to history, but the beaches are too close together to guess between. |

## Time, area and targets

- **Time:** 04:00 on 23 October to 23:50 on 26 October. Sunrise and sunset are those of late October at 10°S.
- **Area:** that of August, 143°E-170°E and 21°S-0°.
- **Start points:** within 60 nm of a fixed point that is the same for every target. The Japanese landing force starts at 3.5°S 157.5°E at 10 knots, the Allied one at 18°S 161.5°E at 15 knots.

| Attacker and target | Time from the fixed point | Note |
|---|---|---|
| Allies, Guadalcanal | about 37 hours | The 164th Infantry landed there on 13 October |
| Allies, Ndeni | about 34 hours | Planned since August. Halsey gave it up on 20 October, so it is a "what if" by three days |
| Allies, Shortland | about 49 hours | A "what if" |
| Japan, Guadalcanal | about 39 hours | Japan landed about 15,000 men there from 1 to 17 October |
| Japan, Ndeni | about 65 hours | A "what if" |
| Japan, Milne Bay | about 61 hours | A "what if": Japan lost there in September |

Random start points change each time by up to about 6 hours. The slowest still has time to unload for 9 hours. Each target has its own landing value, seen by both sides. Tuning sets the values.

A landing at Guadalcanal by the Allies is at a base that they hold. A test on 2026-12-30 showed that the transports unload and score there. The bot needs one change (see "The bot").

## Forces

| Group | Ships | Aircraft | Fixed point (call) |
|---|---|---|---|
| TF 16 | *Enterprise*, *South Dakota*, *Portland*, *San Juan*, *Porter*, *Mahan*, *Cushing*, *Preston*, *Smith*, *Maury*, *Conyngham*, *Shaw* | 31 F4F, 34 SBD, 10 TBF | 14°S 167.5°E |
| TF 17 | *Hornet*, *Northampton*, *Pensacola*, *San Diego*, *Juneau*, *Morris*, *Anderson*, *Hughes*, *Mustin*, *Russell*, *Barton* | 37 F4F, 30 SBD, 17 TBF | 14.3°S 166.5°E |
| Carrier Striking Force | *Shokaku*, *Zuikaku*, *Zuiho*, *Kumano*, *Hatsukaze*, *Yukikaze*, *Maikaze*, *Hamakaze*, *Amatsukaze*, *Tokitsukaze*, *Arashi*, *Teruzuki* | *Shokaku* 20 A6M, 21 D3A, 24 B5N; *Zuikaku* 20 A6M, 23 D3A, 20 B5N; *Zuiho* 20 A6M, 9 B5N | 3°S 164°E |
| *Junyo* group | *Junyo*, *Kuroshio*, *Hayashio* | 22 A6M, 19 D3A, 4 B5N | 2.5°S 162°E |
| Vanguard (Abe) | *Hiei*, *Kirishima*, *Tone*, *Chikuma*, *Suzuya*, *Nagara*, *Makigumo*, *Akigumo*, *Urakaze*, *Kazagumo*, *Yugumo*, *Tanikaze*, *Isokaze* | floatplanes | 4°S 164°E |
| Allied landing force | *McCawley*, *Zeilin*, *Crescent City* **(call)**, *Sterett*, *Nicholas* and *Lansdowne* **(call for the last two)** | none | 18°S 161.5°E |
| Japanese landing force | *Sado Maru*, *Nankai Maru*, *Sakito Maru*, *Samidare*, *Yudachi*, *Harusame*, *Murasame* **(call: from the convoy of 13 to 15 October)** | none | 3.5°S 157.5°E |

- Air groups are the counts of NavWeaps for 26 October. Where Wikipedia differs, it is by a few planes. One D4Y1 on *Shokaku* is left out **(call)**.
- Each side has three transports for every target, as in August and May: the number would tell the target.
- No carrier group starts within 350 nm of an enemy carrier group.
- Japan has four carriers to two, so when Japan attacks the Allies need a head start. The size comes from tuning.

## Airfields

| Base | Aircraft |
|---|---|
| Henderson Field | 16 F4F, 20 SBD, 2 TBF, 12 P-39 (6 of them P-400) |
| Espiritu Santo | 24 F4F, 39 B-17, 23 PBY **(split: call)** |
| Ndeni | 9 PBY **(split: call)**. No source names Ndeni; one gives a PBY "from a base in the Santa Cruz Islands" |
| Milne Bay | 30 P-40, 6 Hudsons **(estimate)** |
| Port Moresby | 4 B-17, 12 B-25, 12 B-26 **(estimate)** |
| Townsville | 14 B-17 **(estimate)** |
| Rabaul, Buin, Shortland | Rabaul 20 A6M, 24 G4M; Buin 15 A6M; Shortland 6 H6K **(estimate)**. A raid of 16 bombers and 25 fighters on 23 October sets the smallest size |

Rekata Bay stays Japanese with floatplanes. Buna is Japanese with no aircraft.

## Extras

Prices are first values. All extras of a side must cost at least 1.4 times its points together, as the present test asks, and the points must be enough for at least one ship group **(call)**.

| Allied extra | Points |
|---|---|
| *Washington* with *San Francisco*, *Helena*, *Atlanta*, *Benham*, *Aaron Ward*, *Fletcher* and *Lardner* (Task Force 64). *Atlanta*'s page names the first four together before 26 October. The destroyers were with her off Lunga Point on 30 October. The force had six; no page read names the other two | 8 |
| More F4F at Henderson Field **(estimate)** | 3 |
| More SBD at Henderson Field **(estimate)** | 4 |
| 6 more PBY at Ndeni **(estimate)** | 2 |

| Japanese extra | Points |
|---|---|
| *Kongo* and *Haruna*, with *Oyashio* and *Kagero* | 8 |
| *Atago*, *Takao*, *Myoko*, *Maya*, with *Isuzu*, *Makinami*, *Kawakaze*, *Suzukaze*, *Naganami*, *Umikaze* and *Takanami* | 8 |
| More G4M at Rabaul **(estimate)** | 4 |
| More H6K at Shortland **(estimate)** | 2 |
| *Shigure* and *Shiratsuyu* with the landing force **(call)** | 3 |

*Hiyo* is left out (the user's decision): she left for Truk on 22 October with engine trouble. P-38s at Milne Bay are left out: they came in November. More A6M at Buin are left out: Henderson Field is 303 nm away and they reach 250. *Wasp* (sunk on 15 September) and *Saratoga* (in repair) are left out.

## New ships and aircraft

- Classes with ratings and a drawing: *South Dakota*, *Junyo*, *Helena*, *Fletcher*. *Zuiho* uses *Shoho*'s class, *Barton* uses *Benson*'s.
- No new aircraft: the P-39 and the B-25 came with May.

## The bot

- **An attacker that lands at its own base.** Its bases search toward the beach. A base within 60 nm of the beach gains nothing from that: Ndeni's flying boats would look west and never north. Such a base searches the side that the enemy comes from, in three directions. The direction changes about every three hours and from day to day, because searches leave at fixed times of the day. No attacker in August or May has such a base, so those phases keep their orders.
- **The Vanguard** follows the present rules for a surface group **(call)**, as Crace's does in May: it covers the landing when Japan attacks, and closes on carriers or makes a night run when Japan defends. A player can hold it ahead of the carriers; the bot does not.
- **Ndeni is hard for Japan to defend.** No Japanese base can search or strike that far, so only ships' planes and a sighting on the way there find the convoy. That is as it was. Tuning gives Ndeni a low value.
- Empty transports stay at a beach that is their own base **(call)**.

## Checks

- All checks of the August design, for the six October pairs.
- August and May build the same games as before from the same choices and seeds.
- Balance: 100 bot games for each pair on seeds that tuning did not use. Neither side wins more than 65%, and no force goes on land. Landings should complete in 15% to 60%; the results state each target that is outside. A pair near a limit is tuned again. If the wins cannot be met, the work stops and the user decides.

## Balance results

Measured on 2026-12-30 with 100 bot games for each pair, on seeds that tuning did not use.

| Attacker and target | Points a load | Allies win | Japan wins | Landings complete |
|---|---|---|---|---|
| Allies, Guadalcanal | 8 | 52% | 48% | 30% |
| Allies, Ndeni | 3 | 43% | 57% | 100% |
| Allies, Shortland | 4 | 43% | 57% | 21% |
| Japan, Guadalcanal | 9 | 55% | 45% | 20% |
| Japan, Ndeni | 5 | 48% | 52% | 37% |
| Japan, Milne Bay | 1 | 46% | 54% | 85% |

Wins meet the target for every pair, and no force went on land. Landings complete more often than the 60% limit at two targets: Ndeni for the Allies, which Japan cannot reach from a base, and Milne Bay.

When the Allies attack, each side has 12 points to spend and there is no head start. When Japan attacks, the Allies have 8 points and a head start of 25, and Japan has 16 points.

A side is not offered an extra whose ships would join a landing force that is not in the game: Japan can buy *Shigure* and *Shiratsuyu* only when it attacks.

## Sources

[NavWeaps, Santa Cruz](https://www.navweaps.com/index_oob/OOB_WWII_Pacific/OOB_WWII_Santa-Cruz.php), [Santa Cruz Islands order of battle](https://en.wikipedia.org/wiki/Santa_Cruz_Islands_order_of_battle), [US Army history, chapter 6](https://ibiblio.org/hyperwar/USA/USA-P-Guadalcanal/USA-P-Guadalcanal-6.html), [AAF history, volume IV](https://www.ibiblio.org/hyperwar/AAF/IV/AAF-IV-2.html), [Battle for Henderson Field](https://en.wikipedia.org/wiki/Battle_for_Henderson_Field). Read on 2026-12-30, some parts only as a summary. The build read the Wikipedia pages of the ships and the combinedfleet.com records of the Japanese destroyers. They confirm that *Wasp* sank on 15 September and that *Saratoga* was torpedoed on 31 August and in repair in October. The Navy's own ship histories could not be read.

## Left to the builder

Names and ratings of the transports, exact fixed points inside the rules above, the split of aircraft between bases, the words on the page, and all values that tuning sets.
