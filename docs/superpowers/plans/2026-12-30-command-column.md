# Command Column and Log Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The player sees contacts, the next events and "Next phase" with no scrolling, in one of three layouts, with the log on the map and a box to send feedback.

**Architecture:** Each part of the column is one function that returns elements. A layout is only an arrangement of the parts. The parts move from `app.js` to `column.js`, the log to `log.js`. The words for "Coming up" and for the state of a force come from functions that do no drawing. The server gets one new table and one endpoint for feedback.

**Tech Stack:** Python 3.14, Pydantic 2, FastAPI, SQLite, plain JS, MapLibre 5.24.1, Playwright. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-30-command-column-design.md`. The approved look is `.superpowers/brainstorm/24245-1798684378/content/command-column.html` (open it in Chrome).

**Pull request:** one, after Task 7.

## Global Constraints

- The engine, the orders and the view that a side gets do not change. Each layout sends the same orders for the same clicks.
- "Coming up" and the state of a force use only `S.d`, the draft and the deck preview.
- Layout names in the page: "Situation", "Color sections", "Tabs". Keys: `situation` (default), `sections`, `tabs`. Browser storage: `flattop.layout`, `flattop.log`. A blocked or broken storage gives the default.
- A color is never the only sign of a subject.
- Column 380 px. Log about 420 × 200 px, the last 40 entries, newest first. Map under 900 px wide: the log shrinks to one line while the card is open. Window of 760 px or less: nothing covers the map.
- Feedback: 1 to 1,000 characters after trimming, at most 20 in 24 hours for each seat. Never store the seat token.
- Existing browser tests pass. They may change a selector, not what they check.
- Text on the page in STE style. Error text in strict ASD-STE100. Line length 120 in Python.
- Test runs: `suite.sh` in the plan's workspace (copy it from the workspace of the recording plan). While working, run only the files named in the task.

## Review Focus

1. The page draws again (a poll, a preview answer) while the player types in the card or presses a button: the text, the focus and the scroll place stay. Task 3.
2. The selected force sinks, or its contact is lost, while the card is open: the card closes or says so, and nothing throws. Task 3.
3. A player changes the layout, or closes the card, with a strike half filled in: the numbers are there when the force opens again. Tasks 3 and 4.
4. The window gets smaller after the log was dragged to a far corner: the log is still fully inside the map. Task 5.
5. A tabletop battle waits for its result: the form is on top in each layout, and a new drawing does not clear typed numbers. Tasks 4 and 6.

## Files

| File | What it holds after this work |
|---|---|
| `src/flattop/feedback.py` (new) | `SCHEMA`, `Feedback`, `keep`, `recent`, and the command that prints the table |
| `src/flattop/web/upcoming.js` (new) | `Upcoming.events()`, `forceState(u)`: words and times, no drawing |
| `src/flattop/web/column.js` (new) | The parts, the three layouts, the card, the dock, the layout switch |
| `src/flattop/web/log.js` (new) | The log box on the map |
| `src/flattop/web/column.css` (new) | Styles for the three above |
| `src/flattop/web/app.js` | State, map, forms for search and strike, actions |

---

### Task 1: Keep feedback on the server

**Files:** Create `src/flattop/feedback.py`, `tests/test_feedback.py`. Modify `store.py`, `server.py`.

**Interfaces:**
- Produces: `Feedback(BaseModel)`: `text: str`, `layout: Literal["situation", "sections", "tabs", "umpire"]`, `width: int`, `height: int` (1 to 20,000).
- Produces: `keep(c, game_id: str, role: str, phase: int, at: datetime, f: Feedback) -> None`; `recent(c, limit: int = 100) -> list[Row]`, newest first; `Store.feedback(token: str, f: Feedback) -> None`.
- Produces: `POST /api/seats/{token}/feedback`, status 204.
- Table: `feedback(id INTEGER PRIMARY KEY, game_id TEXT, at TEXT, role TEXT, phase INTEGER, layout TEXT, width INTEGER, height INTEGER, text TEXT)`.

- [ ] **Step 1: Write the failing tests**
  - `test_feedback_is_kept_with_what_the_page_was`: post, then `recent` gives text, layout, size, role and phase.
  - `test_the_seat_token_is_not_kept`: dump the table: the token is in no column.
  - `test_empty_and_too_long_text_is_refused`: `""`, `"   "` and 1,001 characters give 422. 1,000 give 204.
  - `test_a_seat_can_send_20_a_day`: 20 pass, number 21 gives 429 with "You sent 20 messages in the last 24 hours. Try again tomorrow." The other seat of the game can still send. With the clock 25 hours later it passes.
  - `test_an_unknown_seat_cannot_send`: 404, as for the other endpoints.
  - `test_the_command_prints_the_newest_first`: `python -m flattop.feedback` with `FLATTOP_DB` set prints one block for each message. An empty table prints "No feedback."
- [ ] **Step 2: Run** `uv run pytest -q tests/test_feedback.py`. Expected: FAIL, no module `flattop.feedback`.
- [ ] **Step 3: Implement.** Count by game and role. The command opens the database read-only, so it can run beside the server.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** "Keep feedback from players".

### Task 2: What comes next, and the state of each force

**Files:** Create `src/flattop/web/upcoming.js`, `tests/browser/test_upcoming.py`. Modify `index.html`.

**Interfaces:**
- Consumes: `S.d`, `Decks.of(name)`, `Decks.preview`, `strikePhase`, `deckOpen`, `isSunk`, `minutesAfter`.
- Produces: `Upcoming.events(): {at: string | null, subject: "strike" | "search" | "own" | "day", text: string, detail: string, own: boolean, sent: boolean}[]`. `at` null comes first, then by time.
- Produces: `forceState(u): {text: string, urgent: boolean}`.

Events: a strike that waits for an order (`at` null, "Waiting for your order"); strike armed, on deck, away; over target; lands; search back; dawn; dusk; next load ashore. `sent` is false when the event comes from the preview and the server's own forecast does not have it.

State, the first that applies: "Sunk" / "Deck closed"; "Strike waits for your order"; "No room to land" (the forecast has a conflict); "Strike arming" / "Strike on deck"; "N searching" / "N in the air"; "Unloading"; "Damaged"; "N kn" / "Stopped". A base: "Closed", then searching or in the air, then "N fighters" or "Ready". The first three are urgent.

The umpire's data has no deck forecast, so the umpire gets the times of planes in the air, landings, dawn and dusk only.

- [ ] **Step 1: Write the failing tests**, each on a staged game through `page.evaluate`:
  - `test_events_are_in_order_of_time`: one strike out, one arming, one search: over target, on deck, lands, search back, dusk, in time order, with the times that the engine then meets when the test plays the phase.
  - `test_a_strike_that_waits_comes_first`.
  - `test_an_order_that_is_not_sent_is_marked`: `sent` is false after "Add strike", true after "Next phase".
  - `test_the_most_urgent_state_wins`: parametrized over the list above.
  - `test_the_enemy_is_never_in_the_events`: the names and ids of enemy forces are not in the JSON of the events.
  - `test_the_umpire_gets_the_events_of_both_sides`.
- [ ] **Step 2: Run** `uv run pytest -q tests/browser/test_upcoming.py`. Expected: FAIL, `Upcoming is not defined`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** "Work out what comes next for each side".

### Task 3: The situation column and the force card

**Files:** Create `column.js`, `column.css`, `tests/browser/test_column.py`. Modify `app.js`, `index.html`, `style.css`, `deck.js`, `tests/browser/pages.py` and the tests that look for the old places.

**Interfaces:**
- Consumes: Task 2.
- Produces: `Column.draw()`, called by `draw()` in `app.js`; `Column.layout: string`; `Column.parts = {battle, umpire, contacts, coming, forces, targets, weather, force, dock}`, each a function that returns an element or `null`.
- Produces: `S.forms: Map<string, {search, strike, speed}>` by force. `S.form` becomes a getter for the selected force. Emptied when the phase changes.
- Produces: `S.target: string | null`, a target that waits for a force.
- DOM: `#panel` has `display: contents` and holds `aside#column` (a scroll area, then `section.dock`) and `section#card`. A row of the force list is `button.force-row` with `aria-expanded`.

- [ ] **Step 1: Write the failing tests**
  - `test_the_situation_shows_with_no_scroll`: 1280 × 720: the first contact, the first three events and "Next phase" are inside the window, with TF 16 open.
  - `test_the_card_opens_for_a_force_and_closes`: a click in the list and a click on the map open it; ✕, Escape and a second click on the row close it. The focus goes back to the row.
  - `test_picking_a_point_shrinks_the_card`: after "Set waypoint" only the title shows, a click on the sea that the card covered sets the waypoint, and the card opens again. Escape while picking stops the picking and keeps the card.
  - `test_target_fills_the_strike_of_the_open_force`.
  - `test_target_with_no_force_waits_for_one`: "Select a force to launch", then a click on TF 16: its strike form has the target. A base with no planes to launch does not take it.
  - `test_a_half_filled_strike_stays`: type 9, close the card, open TF 11, open TF 16 again: 9. After "Next phase" the form is empty (Review Focus 3).
  - `test_a_new_drawing_keeps_the_place`: type in the card, scroll the column and the card, call `render()`: value, focus and both scroll places are the same (Review Focus 1).
  - `test_the_card_of_a_sunk_force`: the group sinks in the next phase: no page error, and the card says "Sunk" and has no orders (Review Focus 2).
  - `test_all_orders_can_be_given`: move, stop, CAP, search, strike, deck order, and the orders that the server receives. Written as a helper, `give_all_orders(page) -> dict`, for Task 4.
- [ ] **Step 2: Run** `uv run pytest -q tests/browser/test_column.py`. Expected: FAIL.
- [ ] **Step 3: Implement.** Move the parts out of `app.js` with no change of their words, then restyle from the mockup. The flight deck view keeps its own order list and log, and hides the card.
- [ ] **Step 4: Run** the same command, then all browser tests. Change selectors where a part has moved. List each changed test in the ledger. Expected: PASS.
- [ ] **Step 5: Look at it.** One contact sheet: morning with a strike arming, night, card open and closed, long list of contacts, 1280 × 720 and 1600 × 1000.
- [ ] **Step 6: Commit** "Show the situation in the column and the force on a card".

### Task 4: Color sections, Tabs and the switch

**Files:** Modify `column.js`, `column.css`, `index.html`, `tests/browser/test_column.py`.

**Interfaces:**
- Consumes: `Column.parts`, `give_all_orders`.
- Produces: `Column.set(layout: string)`; a labeled select "Layout" in the header.

- [ ] **Step 1: Write the failing tests**
  - `test_each_layout_sends_the_same_orders`: `give_all_orders` in the three layouts gives equal JSON.
  - `test_next_phase_is_always_in_the_window`: three layouts, 1280 × 720, the force with the longest panel open.
  - `test_a_change_of_layout_keeps_the_work`: the selected force, the draft and typed numbers (Review Focus 3). The layout is the same after a reload.
  - `test_target_in_tabs_goes_to_the_forces_tab`.
  - `test_a_tab_marks_news`: a new contact in the next phase puts a dot and the hidden text "new" on "Enemy". It goes when the tab opens.
  - `test_tabs_work_with_the_keyboard`: arrows move between tabs (`role="tablist"`).
  - `test_a_battle_result_is_on_top_in_each_layout`: numbers typed in the form stay after a change of layout (Review Focus 5).
  - `test_blocked_storage_gives_the_default`.
- [ ] **Step 2: Run** the file. Expected: FAIL.
- [ ] **Step 3: Implement.** In Color sections and Tabs the force opens in place in the list. The battle form is built once for each battle and moved, not built again: this also fixes the open item "selecting a force clears a half-filled tabletop result form".
- [ ] **Step 4: Run** the file. Expected: PASS.
- [ ] **Step 5: Look at it.** One contact sheet with the three layouts.
- [ ] **Step 6: Commit** "Offer three layouts of the column".

### Task 5: The log on the map

**Files:** Create `log.js`, `tests/browser/test_log.py`. Modify `app.js`, `deck.js`, `column.css`, `index.html`.

**Interfaces:**
- Produces: `Log.draw()`, `Log.list(): Element` (also for the flight deck view), `Log.state = {float: boolean, open: boolean, at: [number, number] | null}`.

- [ ] **Step 1: Write the failing tests**
  - `test_the_log_is_at_the_bottom_right_newest_first`.
  - `test_shrink_leaves_the_newest_entry`.
  - `test_float_drag_and_fix`: drag by the title with the mouse, move with the arrow keys while the title has the focus, "Fix" puts it back. All kept after a reload.
  - `test_the_log_stays_inside_a_smaller_window`: drag to the far corner, resize from 1600 × 1000 to 1024 × 700 (Review Focus 4).
  - `test_a_click_moves_the_map_to_a_contact`: an entry with a contact that is still known. An entry for a lost contact is not a button.
  - `test_the_log_and_the_card_do_not_overlap`: 1024, 1280 and 1600 px wide. Under 900 px of map the log shrinks while the card is open, and opens again after.
  - `test_the_log_does_not_block_the_map`: a drag and a wheel turn next to the log move the map. The map credits stay visible.
- [ ] **Step 2: Run** `uv run pytest -q tests/browser/test_log.py`. Expected: FAIL.
- [ ] **Step 3: Implement.** The color of an entry comes from its kind: contacts red, strikes orange, searches green, own forces blue.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** "Put the log on the map".

### Task 6: The umpire, the setup page and small screens

**Files:** Modify `column.js`, `column.css`, `tests/browser/test_column.py`.

- [ ] **Step 1: Write the failing tests**
  - `test_the_umpire_has_one_layout`: no switch; battle form, umpire's panel, coming up, contacts and weather of both sides; "Advance one phase now" and "Run" in the dock.
  - `test_numbers_for_a_battle_stay_while_the_umpire_waits`: type, wait for one poll, same numbers (Review Focus 5).
  - `test_the_setup_page_of_open_play_has_no_log_and_no_switch`.
  - `test_a_phone_has_no_sideways_scroll`: 390 × 844, three layouts, card open: no sideways scroll, and nothing covers the map.
- [ ] **Step 2: Run** the file. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the file. Expected: PASS.
- [ ] **Step 5: Look at it.** One contact sheet: umpire, setup page, phone in each layout.
- [ ] **Step 6: Commit** "Fit the umpire, the setup page and phones to the new column".

### Task 7: Send feedback, guide and release

**Files:** Modify `column.js`, `column.css`, `index.html`, `guide.html`, `README.md`, `tests/browser/test_column.py`.

**Interfaces:** Consumes: `POST /api/seats/{token}/feedback`, `Column.layout`.

- [ ] **Step 1: Write the failing tests**
  - `test_feedback_goes_with_the_layout`: open the box, type, "Send": the server has the text, the layout in use and the window size, and the page says "Thank you. Your message is sent."
  - `test_the_box_says_what_it_sends`: layout, screen size, side and phase number are in its text.
  - `test_feedback_that_fails_keeps_the_text`: 503 and 429: the reason shows, and the text stays.
  - `test_escape_closes_the_box_and_keeps_the_text`.
- [ ] **Step 2: Run** the file. Expected: FAIL.
- [ ] **Step 3: Implement** with a `<dialog>`.
- [ ] **Step 4: Guide and README.** Guide: the three layouts, "Coming up", the card, the log, "Send feedback". README: the endpoint, the table, and how to read the messages: `flyctl machine exec <machine-id> 'python -m flattop.feedback' -a flattop`.
- [ ] **Step 5: Run** all tests and `uv run ruff check src tests`. Expected: PASS.
- [ ] **Step 6: Commit** "Let players send feedback". After the final review, open the pull request. Merge only with the user's yes.
