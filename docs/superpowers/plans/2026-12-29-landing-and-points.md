# Landing and Points Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. The user approved the design and the build in the present session.

**Goal:** Transports unload at an objective for points, and a game that keeps score names a winner.

**Architecture:** The engine keeps the state of the work on the task force (`landing`) and the loads on each ship (`loads`). A pure module `score.py` turns a finished or running state into points. The report carries the score only when the game keeps it.

**Tech Stack:** Python 3.14, Pydantic 2, FastAPI, plain JS, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-29-landing-and-points-design.md`

## Global Constraints

- Within 5 nm of the objective and stopped; 1 hour to anchor; then 1 load an hour for each transport, up to 8.
- Airbase watch: 15 nm, once an hour, by day, no front over the force. The words never depend on the work.
- Points: load 3; transport 24 less 3 a load, 2 when empty; CV 52, CVL 26, BB 40, CA 16, CL 12, DD 6; damage = value x whole weeks / 26, rounded down; aircraft 1 for each 3. Win: more points and at least 50; else a draw.
- No player response before the end holds enemy loads, points or losses.
- Older saves load. Line length 120.

## Review Focus

1. A solo player's battle sheet holds the enemy's ships: it must not hold their loads.
2. A force that is stopped near its objective, moves and comes back: no double or lost load.
3. A tabletop surface action pauses the clock in the middle of the work.
4. A transport sunk half-empty: the lander keeps the points and the other side gets the reduced value.
5. A running score (umpire) with ships that have no hit time, and an old save with no `start_air`.

### Task 1: unloading in the engine

- `Ship.loads: int = 0`; `TaskForce.landing: Landing | None`; `Landing(anchored_at: datetime, next_load_at: datetime)`; events `unload_started`, `unload_stopped`, `unload_done` (all in `DEFAULT_INTERRUPTS`).
- `engine._unload(state, fought, out)` after `_surface`; `landing.py` holds `LOADS = 8`, `LAND_NM = 5`, `unloading(tf, now) -> bool`, `to_land(tf) -> list[Ship]`, `hours_left(tf, now) -> float`.
- [ ] Tests in `tests/test_landing.py`: anchoring hour and the first load after two hours, eight loads and done, leaving and coming back, surface action, air attack, sunk transport, no objective, old save.

### Task 2: what the enemy sees

- `engine._base_watch`; "Unloading." on search and surface reports in clear air; sheets blank enemy loads.
- [ ] Tests: hourly by day, nothing at night or under cloud, the same words with and without work, "Unloading." only while it unloads, no loads in any enemy response.

### Task 3: points

- `score.py`: `SideScore(landing, sunk, damaged, aircraft)` with `total`; `Score(sides, winner)`; `score(state, start_air) -> Score`. `GameState.keep_score`, `GameConfig.keep_score`, `SideView.keep_score`, `BattleReport.score`, `SideReport.loads`, `SeatView.score` (umpire).
- [ ] Tests: each row of the table, winner, draw under 50, draw when equal, report with and without score.

### Task 4: the bot

- Stay with 3 hours or less to go; go home when all is ashore; `_cover`; close on transports when no carrier is known.
- `balance.py`: winners, draws, full landings, with targets.
- [ ] Tests for each rule. Balance over 96 games; tune inside the spec's stop rule.

### Task 5: pages

- Setup box; loads and finish time in the force panel; own landing points; umpire score; report with winner and table; guide and README.
- [ ] Browser tests.

### Task 6: whole check

- [ ] Whole suite, browser tests, ruff, screenshots, a fresh reviewer, fixes, pull request, CI. The merge needs the user's yes.
