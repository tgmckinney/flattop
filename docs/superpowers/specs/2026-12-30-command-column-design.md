# Command column and log: design

Status: draft, not yet approved.

## Why

The column at the right of the map holds everything: orders, the selected force, all forces, possible targets, planes in the air, contacts, weather and the log. It is one long gray list, so the player scrolls to find the urgent part, and the log is always at the bottom, out of sight.

**A good result:** in the default layout, a player sees the newest contacts, the next events and the "Next phase" button with no scrolling, and gives a full set of orders without losing the place in the column. The two other layouts promise only that "Next phase" is always visible.

**Not in this work:** new orders or rules, the flight deck view (idea 3), the formation circle (idea 5), and the umpire's own tools, which only move into the new layout.

## What was decided

- Three layouts, all kept in the game. **Situation column and force card** is the default. The others are **Color sections** and **Tabs**.
- The header has a layout switch.
- People who play give the feedback, in the game. A small "Send feedback" box notes the layout in use.
- The log leaves the column. It is at the bottom right of the map, and it can float.

## Approaches

| Approach | For | Against |
|---|---|---|
| **One set of parts, three arrangements** (chosen) | Each part (contacts, coming up, forces, a force's orders, weather, log) is built once. A fix reaches all layouts | Each part must work at two widths |
| Three separate columns | Each can be tuned freely | Each new order or rule needs three changes. The two spare layouts would soon be wrong |
| One layout now, the others as pictures only | Least work | Does not get feedback from play, which was the reason to keep them |

The user chose the layouts and how to get feedback. How the code is arranged is my call.

## The parts

| Part | Color | Holds | From today's |
|---|---|---|---|
| Enemy contacts | red | What was seen, how old, course and speed, error, and a "Target" button. Freshest first | Contacts |
| Coming up | orange, or green for a search | The next events in order of time: strikes on deck, away, over target and back; searches back; dawn or dusk; a landing | Aircraft aloft, and the timings from the flight decks |
| Your forces | blue | Each force with one state: "Strike arming", "9 searching", "Deck closed". The most urgent state wins | Your forces |
| Possible targets | red | Open play only. No change of content | Possible targets |
| Weather | gray-blue | Each front, what it covers, where it goes, when it clears | Weather |
| Force and its orders | blue | The selected force: course and speed, search, strike, CAP, decks, landing | The selected force |
| Dock | none | New orders with their remove buttons, "Repeat last searches", "Next phase", "Run until something happens". Always visible at the bottom of the column | Orders this phase |

- A color is never the only sign: each part also has its title.
- **State of a force.** The first that applies: carrier sunk or deck closed; a strike that waits for your order to launch; planes due back with no room to land; strike arming or on deck; planes in the air; unloading; damaged; under way or stopped. A base uses the ones that fit it.
- **"Coming up"** includes the effect of orders not sent yet, marked "not sent", because the deck forecast already includes them. A strike that waits for an order has no time, so it stands first, as "Waiting for your order".
- **"Target"** fills the strike form of the selected force, and opens that form (in Tabs, it goes to the Forces tab). With no force selected that can launch, the target is kept, and the page says "Select a force to launch". The next force that can launch gets it.
- "Coming up" uses only what the player's own view already contains. It shows no guess about the enemy.
- A result to enter from the tabletop goes above everything in each layout, because the game waits for it. 

## The layouts

- **Situation column and force card.** The column shows contacts, coming up, forces, targets and weather. The selected force opens as a card on the map at the bottom left. "Set waypoint" and a search aim keep the card open but shrink it to its title, so that it does not cover the place to click. The ✕ or Escape closes it. Closing it keeps a half-finished search or strike for that force until the phase ends.
- **Color sections.** The same parts in one column. The selected force opens in place in the list of forces.
- **Tabs.** Forces, Enemy, In the air, Weather, each with a count. A tab with something new since the last phase has a dot.

A change of layout keeps the selected force, the draft orders and anything typed. The browser remembers the choice for all games on that computer.

**When the map is too narrow for the card and the log** (map under 900 px wide), the log shrinks to its one line while a card is open, and opens again after. The card stops above that line and scrolls inside.

**Narrow screens (760 px or less):** the map is on top, as today. The card and the log do not cover the map: they go into the column.

**The umpire** has one layout, with no switch: a column with the results to enter, the umpire's panel, coming up, contacts and weather for both sides, and the log on the map. "Advance one phase now" and "Run" are in the dock.

## The log

- Fixed at the bottom right of the map, about 420 × 200 px, newest entry first. The left edge has the color of the subject.
- "Shrink" leaves one line with the newest entry.
- "Float" lets the player drag it by its title. It stays inside the map when the window gets smaller. "Fix" puts it back.
- The browser remembers fixed or floating, the position, and shrunk or open.
- It shows the last 40 entries, as today. A click on an entry that names a contact or a force moves the map to it, if the player can still see it.

## Feedback

- "Send feedback" in the header opens a small box: a text of up to 1,000 characters and a "Send" button. It says what goes with the text: the layout, the screen size, the side and the phase number. It does not ask for a name.
- `POST /api/seats/{token}/feedback` keeps it in a new table with the game and the time. The limit is 20 for each seat a day, so that one link cannot fill the disk.
- The seat token is not stored with the text.
- To read it: `python -m flattop.feedback`, which prints a table, newest first. On the server it runs with `flyctl machine exec`. There is no web page for it, because the game has no owner login.

## Code

- `app.js` has 900 lines. The parts of the column move to `column.js`, and the log to `log.js`, with no build step.
- "Coming up" and the state of a force are computed in the page from the view, in functions with no drawing in them, so that tests can call them.

## Tests

- In Chrome, for each layout: every order that exists today can be given (move, stop, CAP, search, strike, deck orders), and the server gets the same orders from each layout.
- A change of layout in the middle of an order keeps it.
- "Next phase" is inside the window in each layout at 1280 × 720 with the longest force open.
- The card and the log do not overlap at 1024 px and wider. No sideways scroll at 390 px.
- The log stays inside the map after a drag and a smaller window.
- Feedback: saved with the layout, refused when empty, too long or over the limit. The token is not in the table.
- The existing browser tests pass. Tests that looked for the old place of a part may change their selector, not what they check.

## Calls that I made

1. The log is fixed at first, and floating is an option.
2. "Coming up" replaces "Aircraft aloft", and includes the flight deck timings.
3. The card is at the bottom left, away from the log and the column.
4. The layout is remembered by the browser, not by the server.
5. You read the feedback with a command, not on a page.
6. The order of the force states, and what "Target" does with no force selected.
7. The umpire has one layout.
