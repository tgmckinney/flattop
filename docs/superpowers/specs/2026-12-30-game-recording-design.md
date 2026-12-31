# Game recording and replay

Status: approved by the user on 2026-12-30. Checked once by a fresh reviewer. First of five projects that the user listed on 2026-12-30.

Items marked **(call)** are the author's decisions, open to correction. Everything else was agreed in conversation or is a fact about the code.

## Intent

The user makes after-battle reports for YouTube, as full videos and as Shorts. OBS (the `obs-kit` repo) supplies the historical setting with period video and images. Then the report shows the battle on the map from both sides at once, with the user's voice over it.

Today that is not possible. The game keeps only its newest state, and each player sees one side.

The story to tell is the difference between what each side believed and what was true: a strike flies to an empty sea while the carriers it wants are 60 miles away.

## Goals

1. Every game is recorded from its first minute, with nothing to switch on.
2. After the game, one page shows both sides' maps at any moment.
3. Both maps always show the same area at the same zoom.
4. One key switches between the two maps and the true positions.
5. The user prepares a list of shots, then steps through them with one key while recording.
6. The picture fits a 1920 × 1080 video and a 1080 × 1920 Short.

## Non-goals

- Video files made by the game. This can come later, on top of this page.
- Voice, music, captions, period images: OBS and the video editor do these.
- A replay of the command column, the flight deck view and the forces page. The recording holds all their data, so a later version can add them.
- Vertical versions of the `obs-kit` scenes, such as a camera beside the map in a Short.
- Turns played before this ships.

## Anti-goals

- Any way to see the other side before the game ends.
- Two maps that drift apart in time, position or zoom.
- Buttons, pointers or other page controls in the recorded picture.
- A game that plays differently because it is recorded.

## Approaches

### The replay picture

| Approach | Trade-off |
|---|---|
| **A. One page with both maps (chosen by the user)** | One clock and one camera, so the maps cannot drift. OBS captures one window. OBS cannot move the two maps separately. |
| B. Two linked windows | OBS places each map freely. The link can break, and there are two captures to set up. |
| C. The game makes video clips | Smooth and repeatable. No pausing or pointing while talking; each change needs a new render. |

### What is recorded (call)

| Approach | Trade-off |
|---|---|
| **A. The full state every 10 minutes of game time** | About 1.6 MB for a full game (measured: Eastern Solomons, 407 steps, compressed). Any later screen can be drawn from it. |
| B. Orders only, and play the game again | Almost no storage. Any change to the rules breaks every old replay. |
| C. Only what the two maps draw | Smallest and simplest. Data that a later version wants is lost for good. |

## Recording

- The engine already works in steps of 10 minutes. After each step, the state is saved: compressed, without the log, one row for each game and step. `step()` gets an optional callback for this; it has no other effect. The only other engine change is the facts for reports (see below).
- The state at the start of the game is saved too, when the first turn runs. The same rule gives a game in progress its first moment.
- A tabletop result changes the state without a new step. It replaces the row of that step.
- All rows are written in the transaction that saves the turn, so a turn and its recording cannot disagree.
- The log is taken from the newest state, which holds every event with its time and who saw it.
- Orders are stored already, for players and for the computer. Nothing changes there.
- A game in progress when this ships is recorded from its next turn. Its replay starts there and says so.
- Recordings are kept with the game. Nothing deletes them **(call)**.
- A recorded state must open after later changes to the model, as saved games must today.

## Who can see a replay

- The replay opens when the scenario has ended and no battle waits for a result. This is the rule of the end-of-battle report. Before that, the server refuses it for every seat, the umpire's included **(call)**.
- After that, every seat of the game can open it and sees everything.
- A game that the players stop early has no replay **(call)**. The recording exists, so this rule can change later.

## The replay page

`/replay.html?seat=<token>`, with a link beside "After the battle" on the map page.

### Layouts

The user approved these from mockups on 2026-12-30: "2 and then 3 with quick switch".

**Both views (main).** The maps fill the picture. The clock and date sit on the line between them, at the bottom in the wide format. Each map has its side's name in the top left corner, and under it that side's newest report.

**Truth and both views.** A large map shows where every force really is. A line joins each report to the force it was about. Two smaller maps show what each side believes.

**One map (call).** Allied, Japanese or true positions alone, for a close look.

```
 Both views                    Truth and both views
┌───────────┬───────────┐     ┌───────────────┬───────┐
│ Allied    │ Japanese  │     │ True          │Allied │
│           │           │     │ positions     ├───────┤
│        ┌──┴──┐        │     │ ┌────┐        │Japan. │
│        │1316 │        │     │ │1316│        │       │
└────────┴─────┴────────┘     └─┴────┴────────┴───────┘
```

In the tall format the maps stack: Allied above Japanese with the clock on the line, or the true map above the two small ones. YouTube draws its own controls over the bottom and the right edge of a Short, so names, reports and the clock stay clear of the lowest fifth **(call)**.

### What each map shows

- **A side's map:** its own forces, bases, searches and strikes, and its contacts as that side saw them, with their age and the circle of doubt. This is `view()`, the code that feeds the player's own screen, so the replay cannot show more than the player had.
- **True map:** all forces, bases and strikes of both sides, and each contact joined to its force.
- **"Show true positions"** adds outlines of the enemy's real forces, and the joining lines, to the two side maps. It is off at first.
- Forces under a cloud, clouds and place names follow the map page. Clouds and small place names are off at first **(call)**, because they hide things at video size.
- Reports are short sentences for a viewer, without contact numbers or coordinates: "Strike from *Shokaku* finds nothing" **(call)**. They are built from facts stored with the event, not by cutting its text.
  - Today most events carry no such facts. The engine will add them (which strike, which ship, how many planes, what was seen). A fact may only repeat what the event's readers know already, from its text or from their own forces, and a test checks this **(call)**.
  - Events logged before this ships show their normal text.
  - Reports are: sightings, strikes launched, strikes that find nothing, attacks, ships sunk, surface contacts and actions, enemy scouts seen, and landings started, stopped or finished. Dawn, repairs, searches that return and deck notices are not **(call)**.
- Labels are at least 24 px high at 1920 × 1080. Labels that would overlap move apart.
- **Strikes move.** The recording has no plane positions, so the page works them out from the launch, arrival and return times, between the launching force and the aim point. A strike waits over its target while a tabletop battle waits for a result. Searches stay as arcs **(call)**.
- **Sunk forces:** a force with no ship afloat becomes a wreck mark where it went down, on the true map. A side that still holds a contact on it keeps the contact, and the joining line runs to the wreck: that side still believes in a ship that is gone **(call)**.

### Clock and camera

- One clock drives every map. Between two saved steps, forces and planes move in straight lines, so playback is smooth.
- Playback runs at 10 minutes of game time a second. The user can choose 5, 10, 20 or 60 **(call)**. It can stop at each new report, if the user turns that on **(call)**.
- One camera (center and zoom) drives every map. Drag or zoom any map and all follow in the same frame. A smaller map has its zoom reduced so that it covers about the same area as the large one.

### Shots

- "Add shot" keeps the time, camera, layout, format and the true-positions switch, with a name.
- The list can be renamed, put in order, replaced with the present picture, and deleted from.
- "Next shot" moves the camera smoothly in 1.6 seconds and cuts to the new time **(call)**.
- Shots are stored on the server with the game, so they are there on any computer. All seats share one list **(call)**.

### Keys

| Key | Does |
|---|---|
| Space | Play or pause |
| ← → | 10 minutes back or forward; with Shift, 1 hour |
| Page Down, Page Up | Next or last shot (a slide clicker sends these) |
| Tab, or T | Switch between "Both views" and "Truth and both views" |
| 1 to 5 | Both, truth and both, Allied, Japanese, true |
| P | Show true positions |
| H | Hide or show the controls |

Each key also has a button. Tab keeps its normal use while the controls are visible, and switches layout only while they are hidden **(call)**.

### Recording with OBS

- With the controls hidden, the window holds only the picture at its exact shape, on black. The pointer disappears after 2 seconds without movement.
- **Shorts.** The picture is always laid out at 1080 × 1920 (or 1920 × 1080) and scaled to the window. A Retina screen draws two pixels for each point, so a window 960 points high gives a Short its full size. The guide explains the OBS side: a second profile with a 1080 × 1920 canvas and one scene that holds the window. The scene collections in `obs-kit` do not change **(call)**.
- OBS captures the browser window in the **Battle map** input of the Wargaming Studio collection. "Map Clean" and "Map + Presenter" then show it. The guide gets a short section on this.
- The page address contains the player's private token. The guide says to keep it out of the recorded picture and out of the `scenes/` templates in `obs-kit`.
- The map data needs credit in a published video. "Copy map credits" gives the text for the video description **(call)**.

## Server and code

- New table for steps: game, step number, game time, compressed state. New table for shots: game, and the list as JSON.
- `GET /api/seats/{token}/replay` gives the moments, compact: only what the maps draw, for each side and for the truth. The production server has 256 MB of memory and one shared processor, so it must not load all states at once. It can send the game in parts.
- `GET` and `PUT /api/seats/{token}/shots`. Same access rule as the replay. The list has a limit on shots and on name length.
- The new page has its own files. Map setup that both pages need (relief, grid, place names, clouds) moves out of `app.js` to a shared file, with no change to the map page.

## Tests

- A recorded game ends in the same state as the same game without the callback.
- One row for each step; a tabletop result replaces its row; a failed turn leaves none.
- Every seat is refused before the end, and while a battle waits.
- Each side's part of a moment equals what `view()` gave that side at that time. No truth is in it.
- A game that began before this ships opens with a later first moment.
- In Chrome: after a drag, a zoom, a layout switch and a shot, all maps have the same center and matching zoom. Hidden controls leave only the picture. Shots survive a reload.
- Screenshots of both layouts in both formats, checked by eye.
- A real OBS capture of the page is checked by hand by the user, because it needs their OBS.

## Left to the builder

Table and field names, how the moments are sent in parts, how labels move apart, the look of the control bar, and the split of pull requests.
