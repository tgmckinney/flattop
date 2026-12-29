# Landing and points

Status: approved 2026-12-29. Checked once by a fresh reviewer. Project 1 of 4 for open play.

Items marked **(call)** are the author's decisions, open to correction. Everything else was agreed in conversation or is a fact about the code.

## Intent

Open play needs something to fight over and a way to win. The user chose the *Flat Top* model: transports unload at an objective and score points for each hour. A landing force that must sit still gives both sides a reason to come within reach, which is the friction the user wants.

This project adds landings and points to the present game. The later projects are: ships go around land; open play with August 1942; May and October 1942.

## Goals

1. Transports unload at an objective, hour by hour, and score.
2. Both sides score for ships and aircraft, and for the time that ships are out of action.
3. A game that keeps score names a winner.
4. The bot carries out a landing, covers it, and attacks an enemy landing.
5. All of it can be played in Eastern Solomons.

## Non-goals

- The setup of open play: phases, choice of objective, candidates for the defender, extras.
- An objective that changes hands, troops ashore, or bombardment.
- Attacks on airbases.
- Fuel, submarines, survivors, and early victory.
- Splitting a task force.
- A different chance to hit a ship that is stopped.

## Anti-goals

- Orders that carry no decision. The crew does the unloading.
- A score on screen that tells a player what the enemy has lost or landed.
- A saved game that no longer opens.
- A historical scenario that names a winner when nobody asked for one.

## Approaches

| Approach | Trade-off |
|---|---|
| **A. Unload by the hour, for points (chosen)** | *Flat Top*'s rule. The risk and the reward both grow with time at the beach. |
| B. Points on arrival | Simple. A raid that touches the beach scores as much as a landing. |
| C. Capture the objective | More like the war. Needs troops, base ownership and base damage. |

## Rules

### 1. Unloading

- A force with an `objective` unloads there. The objective is the present field of the task force, so *Tanaka*'s group in Eastern Solomons can land at Guadalcanal with no change to the scenario.
- It unloads while it is stopped within 5 nm of the objective **(call)**. It needs no order: stopping there is enough.
- The first hour is for anchoring. After it, each transport afloat puts one load ashore each hour, up to 8 loads. Day and night are the same.
- A transport that leaves keeps what it has landed, and can come back for the rest. It must anchor again. A part of an hour is lost **(call)**.
- A surface action stops the work for that hour, and the force must anchor again **(call)**. An air attack does not stop it.
- Damage does not slow a transport **(call)**.
- The log tells the owner when unloading starts, when it is broken off, and when all is ashore. Each of these stops "Run until something happens" for a solo player.

### 2. What the enemy sees

- A search or surface contact that reports transports adds "Unloading." when they are, in clear air.
- An airbase reports any enemy force within 15 nm, once an hour, by day and in clear air only **(call)**. Night and cloud hide a landing from the airfield beside it, so a night landing is the way to beat Henderson Field, which is about 8 nm from the Guadalcanal objective.
- The airbase report is the same if the force unloads or not. It never says "Unloading.", so the start and the end of the work do not show in it.
- The game never gives the defender the number of loads or the landing points. A defender who counts hours can make an estimate, as a real commander could.

### 3. Points

| Event | Points to the other side, or to the lander |
|---|---|
| One load ashore | 3 to the lander, at most 24 for each transport |
| Transport sunk | 24, less 3 for each load it has landed, and 2 when it is empty |
| Fleet carrier sunk | 52 |
| Light carrier sunk | 26 |
| Battleship / heavy cruiser / light cruiser / destroyer sunk | 40 / 16 / 12 / 6 |
| Ship damaged | Her value x weeks out of action / 26, rounded down |
| Aircraft lost | 1 for each 3 |

- The transport values are *Flat Top*'s. Its table for other ships is not in the user's copy of the rules, so those values are the author's **(call)**.
- 26 weeks is the span of the present report. Weeks are counted as that report counts them: whole weeks, from the end of the scenario. A fleet carrier therefore costs 2 points for each week she is out, and a sunk one counts all 26. *Enterprise*'s 53 days of August 1942 would cost 16 points.
- *Flat Top* gives 2 points for 3 aircraft, and 1 as an option for land-based ones. This game loses about 80 to 100 aircraft on each side, so the lower rate applies to all **(call)**.
- Aircraft lost with a carrier count too.

### 4. Winner

The side with more points at the end wins. If neither has 50, or both have the same, it is a draw.

**Head start** (added by the user on 2026-12-29): only Japan can land in Eastern Solomons, so the Allies start with 60 points. The scenario file sets the value, and the setup form can change it for each side (0 to 1000). The report shows it on its own line. It does not count toward the 50 **(call)**.

## In the game

- **Setup:** a box, "Keep score and name a winner". It is off for a historical scenario, as agreed for the end-of-battle report. Landings work with it on or off.
- **During play:** the panel of a landing force shows each transport's loads ("5 of 8 ashore") and when the work will finish. If the game keeps score, the player also sees their own landing points. They see no other points until the end, because the rest would show the true enemy losses.
- **Report:** with score kept, the page starts with the winner and both totals, then a table of where the points came from. With no score kept, it is as today, with the loads landed added.
- **Umpire:** sees both sides' landings and the running score.
- **Guide:** a short section on landings and points.

## The bot

- **Landing force:** it stays to unload by night. By day it still turns away from carriers that can reach it, unless it has 1 hour or less to go **(call)** (tuned from 3). It comes back when the threat is gone. When all is ashore, it goes to its nearest own base.
- **Covering carriers:** with no enemy carrier known, a carrier group goes to a point 200 nm from the objective (tuned from 120), on the side it comes from, while a landing of its side is within 24 hours or in progress **(call)**. All its present rules about threats, cloud and night come first.
- **Against a landing:** with no enemy carrier known, a carrier group closes on reported transports as it does on carriers. Strikes already accept transports as targets.

## Facts measured

In 20 games of the present bot against itself, the transports reached the objective in 17, mostly near midnight on 23/24 August. In 10 games all three were sunk by the end. A front covers the objective until 08:00 on 24 August, so most first landings start in the dark and under cloud.

## Checks

- Unloading: anchoring, eight loads, leaving and coming back, a surface action, an air attack, a transport sunk half-empty.
- What each side sees, with a test that no player response holds enemy loads, points or losses before the end, and that an airbase report is the same for a force that unloads and one that does not.
- Points for each row of the table, the draw rules, and saved games from before this change.
- The bot lands, covers and withdraws.
- Balance over about 300 games (96 proved too few) stays inside its present targets, but the limit for attacks that catch a strike is now 40%, set by the user on 2026-12-29. In addition, neither side wins more than 65% of the games, and a full landing of 24 loads happens in 15% to 50% of them **(call)**. If tuning the bot and the values cannot reach this, the work stops and the user decides.
- Browser tests: the setup box, the loads in the panel, the report with and without score.

## Left to the builder

File and function names, the layout of the loads and of the points table, and the exact words of the log lines.
