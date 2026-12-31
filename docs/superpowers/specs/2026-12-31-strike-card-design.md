# The strike card

Date: 2026-12-31. Status: approved by the user on 2026-12-31.
Mockup: `.superpowers/brainstorm/11770-1798719949/content/strike-card-2.html` (on the user's computer only; this text is enough to build from).

## Why

The deck rules do their work: delay, friction, and the risk of armed planes on deck or below. What fails is the order itself. The user asked for two things:

- a clear way to order a strike to launch,
- a clear way to aim it, and to know how precise the aim must be.

Today "Add strike" sounds like a launch, but it starts 50 to 100 minutes of work. The launch choice is a small menu that later turns into other buttons. The game never says that a strike finds the nearest enemy group within 30 nm of its target point.

## Goals

- The player starts at the enemy contact, picks who launches, and gives the whole order in one place.
- The card shows when the strike leaves, when it arrives, and how good the report is, before the player orders it.
- The map shows where the strike looks for a target.
- One launch control, the same from the order to takeoff.

## Not in this version

- No change to the rules or the balance, except one fault that is fixed (see "The engine"). The computer player gets no new rules.
- No joint attack of two forces that arrives at one time.
- No new target for a strike in the air.
- No percentage for the chance to find the target. The game cannot know if the enemy will turn.

## Failure, even if it works

- The card promises a time or a range that the engine does not keep.
- The card tells a player something true about the enemy that no report told them.
- A strike takes more clicks than today.

## Approaches

- **A. A strike card that opens from the contact (chosen by the user).** Everything is in one place, with the map in view. It is one new card to build.
- **B. The contact, then the card of the carrier.** Cheapest, but the strike stays at the bottom of a long card, and the player cannot compare carriers.
- **C. A strike planner page.** Room for joint attacks, but it is the most work and hides the map.

## Decided by the user

- Click the contact first, then pick the carrier.
- "Ready strike" replaces "Add strike".
- The card is at the bottom left of the map.

## Opening the card

- A click on a contact on the map, or on its "Target" button in the column, opens the card for that contact.
- "Ready a strike" on the card of a force, and in the deck view, opens it with that force picked and the newest contact as target. This button replaces the strike form there. From the deck view it goes to the map.
- A click on a strike opens the card of that strike. So does the row of a carrier that has a strike in preparation, and the strike in "Coming up".
- The strike card takes the place of the force card. Only one of them is open. A click on a force, or the close button, closes the strike card. What the player typed stays until the phase ends.
- It works the same in all three layouts of the column. On a phone it stands below the map, as the force card does.
- The umpire gets no strike card. A click on a contact does what it does today.

## A new strike

From top to bottom:

1. **Target.** Id, description, age of the report, course, speed and "give or take". A control changes the target to another contact, to a point on the map, or, for a carrier, to no target yet.
2. **Who launches?** A row for each carrier and airfield that has planes for a strike: distance from the launch place to the aim point at the planned launch, and "In reach" or "Too far". The nearest one in reach is picked first. A row that cannot be picked says why: strike in preparation, deck closed, or no launch at night (airfields).
   - Carriers of one force can launch one strike together, so the player can pick more than one of them. A pick in another force replaces the first pick.
3. **Planes.** One line for each picked carrier or airfield, with the number ready for each type. More than fit on deck is an error, as today. The boxes start with a suggested load: all ready dive and torpedo bombers up to the room on deck, dive bombers first, and no fighters. For an airfield: all its bombers.
4. **When ready** (carriers only): **Launch**, **Hold on deck**, **Hold below**. These are today's `launch`, `deck` and `below`. With no target, Launch is not available.
5. **Times.** With Launch: "Away 12:40. Over the target 13:31." and a bar with the steps: arm, bring up, turn, launch, fly. With a hold: when it is ready, and how long it then takes from the order to the last plane away. Hold on deck also says that nothing can land. Arrival is the ten-minute step in which the engine attacks. If the strike will not leave in the two hours of the forecast, the card says so and gives the reason, for example "Not away before 13:00. It waits for planes to land."
6. **The report** (see below).
7. **The button.** "Ready strike" for carriers, "Launch strike" for airfields. It puts the order in "Orders this phase", as today.

**Out of reach.** The engine's rules stay. A carrier strike against a contact that is too far can be ordered: the card says that with Launch it waits below until the target comes in reach, and with Hold on deck it comes up anyway. A point that is too far, or any target too far from an airfield, is refused, so the button is off and the card says why.

**An airfield can aim at a point.** The engine allows this already, but today's page does not offer it.

## The same card after the order

- **Not sent yet:** the form stays open to change, with "Update strike" and "Remove".
- **Crew at work:** the title is the strike's id and carrier. "When ready" stays, and a click on another choice is an order. The bar shows what is done. Below it: "Change target", "Aim at a point" and "Stand down".
- **Planes on deck:** "Launch now" is the main button. It says how many planes leave if some are still below. The card shows the danger to the ship ("If she is hit now"), with the words of today.
- **Hold below with planes on deck** takes them below, still armed. It replaces "Clear the deck".
- **A strike of two carriers** is one strike: a new target, the launch control and Launch now count for both. "Stand down" on the card is for both too. In the deck view it is for that carrier only, and the button has her name.
- **Launching:** no orders are possible, and the card says so.
- **In the air:** when it arrives and where it is aimed. If its contact has a newer report, the card says how far that puts the enemy from the target point, and if that is inside the circle. After the attack: when it is back.

The deck view keeps its deck orders, with the same launch control and the same words. The three words Launch, Hold on deck and Hold below replace all other names for these choices, also in the guide.

## Aim and report

**On the map**, for the strike on the card:

- the line from the launch place to the aim point, red if it is too far,
- the run into the wind, as today,
- a yellow circle around the aim point: "The strike looks here (30 nm)",
- a dashed red circle: "Where they may be by then". It is the uncertainty of the contact at the time of arrival. There is none for a point.

**The size of the yellow circle** is the distance at which a strike finds a group: 30 nm by day and 8 nm at night, at the time of arrival.

**Clouds.** The engine counts the clouds over each enemy group, and a player cannot know where that group is. So the page is careful:

- If the aim point will be under a front at arrival, the circle has the smaller distance of that front (10 or 15 nm by day).
- If a front will only touch one of the two circles, the yellow circle stays, and the card adds: "Under the clouds the strike sees only 10 nm."

**The words** compare the two circles:

| Uncertainty at arrival | Words |
|---|---|
| not larger than the yellow circle | Good chance to find them |
| up to 1.6 times as large | Fair chance to find them |
| more | Poor chance to find them |

These limits come from a small simulation of the engine's report errors, in clear daylight. If the enemy holds course, a strike finds it about 90% of the time at the first limit and 74% at the second. If it turns 90° right after the report, two hours are enough to lose it. So each text also gives the age of the report at arrival, and fair and poor say what helps: a new sighting before the first planes leave moves the aim.

For a point: "The strike attacks the nearest enemy group in the circle. If nobody is there, it comes home." The card for a contact says it too, because the nearest group can be another one than the contact.

## Where the figures come from

The server calculates everything on the card with the code of the engine: launch place, aim point, distance, reach, ready, away and arrival times, uncertainty at arrival, and the find distance. The preview of draft orders gives this for the strike on the card, also before the player adds it, and for each row of "Who launches?". It counts the arming, the landings, the wind, the land and the standing order.

"At the planned launch" is what counts everywhere: a contact at 20 knots moves 30 nm while a large strike gets ready. The rows use the suggested load, or the typed load for a picked carrier, and no waiting for landings.

Until the answer comes, the card says "Not current", as the deck view does. The page keeps no calculation of its own for this. If the server would refuse the order, the button is off and the card gives the server's reason.

## The engine

- The preview has the new figures. Today it gives only the ready and away times of carriers.
- **A fault to fix:** a new target for a strike that is going below stops it: its planes stay on deck and keep the deck closed. After the fix, "below" always takes planes on deck below. One order can then carry a new target and Hold below. The computer player has the same fault when it takes a strike with an old report below, so the fix changes its play. The balance is measured again, and a figure that goes over a limit goes to the user.

## Calls I made

- With no contact at all, the player opens the card from a force, and it starts with "Point on the map".
- The suggested load. Today the boxes start at zero.
- Launch control and new target count for the whole strike of two carriers. Today "Clear the deck" is for one ship.
- The new form is not a new kind of order. Saved games, recordings and the computer player stay as they are.
- The guide gets a short section "Order a strike", with the circle and the table of ages. It replaces the text on "Add strike", "When armed" and "Pick the point".

## Tests

- In real Chrome: from contact to order; two carriers of one force; a carrier with a strike; an airfield by day and at night; a point; each choice of the launch control before and after the order; Launch now with part of the strike on deck; a strike in the air with a newer report; all three layouts; a phone.
- The times on the card are the times at which the engine launches and attacks.
- The yellow circle is the distance that the engine uses: by day, at night, and for a group at the aim point under cloud.
- What the card calls in reach is launched by the engine, and what it calls too far is not, if nothing changes on the way.
- A strike that gets a new target while it goes below ends below.
- Nothing on the card or in the data for it comes from the enemy's true position.
- A redraw while the player types loses nothing.

## Left to the builder

File layout, exact wording in the project's style, and how the page keeps the state of the card.
