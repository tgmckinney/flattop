"use strict";
// What comes next, and the state of each force, in words. Nothing here draws. It uses only what this seat may know.

const CLOSE_WARNING = "Deck warning"; // the forecast has a conflict: planes due with the deck closed, or a strike held back

const Upcoming = {
  /** The next events. A strike that waits for an order has no time and comes first. */
  events() {
    const d = S.d, out = [];
    const add = (e) => out.push({ sent: true, ...e });
    for (const tf of d.tfs) {
      if (d.side && tf.side !== d.side) continue;
      for (const s of tf.ships) {
        if (!s.deck || !isCarrier(s) || isSunk(s)) continue;
        const now = Decks.of(s.name), before = this.strike(s, s.deck, d.forecast[s.name]).map((e) => `${e.at} ${e.text} ${e.n}`);
        for (const e of this.strike(s, now.deck, now.forecast)) add({ ...e, subject: "strike", side: tf.side, sent: before.includes(`${e.at} ${e.text} ${e.n}`) });
      }
      if (tf.landing) add({ at: tf.landing.next_load_at, subject: "own", side: tf.side, text: "Next load ashore", detail: tf.name });
    }
    const from = (m) => unit(m.source_id)?.name ?? m.source_id;
    for (const m of d.strikes) {
      const at = m.contact_id ?? "a map point", n = planesText(sum(m.aircraft));
      if (m.phase === "outbound") add({ at: m.arrive_at, subject: "strike", side: m.side, text: `${m.id} strike over target`, detail: `${n} from ${from(m)} at ${at}` });
      add({ at: m.return_at ?? minutesAfter(m.arrive_at, minutesBetween(m.launched_at, m.arrive_at)), subject: "strike", side: m.side, text: `${m.id} strike lands`, detail: `${n} at ${from(m)}` });
    }
    const back = Map.groupBy(d.searches, (m) => `${m.side} ${minutesAfter(m.launched_at, (120 * m.radius_nm) / d.types[m.aircraft].speed_kn).slice(0, 16)}`);
    for (const [key, ms] of back) {
      const [m] = ms, at = `${key.split(" ")[1]}:00`, n = ms.reduce((a, x) => a + x.count, 0);
      add({ at, subject: "search", side: m.side, ...(ms.length === 1 ? { text: `${m.id} search back`, detail: `${n} ${m.aircraft} from ${from(m)}, ${m.bearing_from}°–${m.bearing_to}°` }
        : { text: `${ms.length} searches back`, detail: `${planesText(n)} from ${[...new Set(ms.map(from))].join(", ")}` }) });
    }
    out.push(...this.light());
    return this.together(out).sort((a, b) => (a.at ?? "").localeCompare(b.at ?? ""));
  },

  /** The steps of the strike that one carrier prepares. */
  strike(ship, deck, forecast) {
    const p = deck.strike, now = S.d.time;
    if (!p || p.standing_down || p.clearing) return [];
    const e = (at, text) => ({ at, text: `${p.id} strike ${text}`, n: count(p.aircraft), ship: ship.name });
    const steps = [];
    if (strikeWaits(p)) steps.push(e(null, "waits for your order"));
    if (p.armed_at > now) steps.push(e(p.armed_at, "armed"));
    if (forecast?.ready_at > now) steps.push(e(forecast.ready_at, "on deck"));
    if (forecast?.away_at > now) steps.push(e(forecast.away_at, "away"));
    return steps;
  },

  /** One event for the carriers that do the same thing at the same time. */
  together(events) {
    const out = [];
    for (const { n, ship, ...e } of events) {
      if (!ship) { out.push(e); continue; }
      const same = out.find((x) => x.at === e.at && x.text === e.text && x.side === e.side);
      if (same) { same.detail += `, ${ship} ${n}`; same.sent &&= e.sent; }
      else out.push({ ...e, detail: `${ship} ${n}` });
    }
    return out;
  },

  /** The next dawn or dusk before the end of the game. */
  light() {
    const { daylight, end } = S.body.view ?? S.body.state, now = S.d.time, day = now.slice(0, 10);
    const next = [[day, daylight.sunrise, "Dawn"], [day, daylight.sunset, "Dusk"], [minutesAfter(now, 1440).slice(0, 10), daylight.sunrise, "Dawn"]]
      .map(([date, time, text]) => ({ at: `${date}T${time}`, text })).find((x) => x.at > now);
    return next.at < end ? [{ ...next, subject: "day", side: null, sent: true, detail: next.text === "Dawn" ? "Searches and strikes can launch" : "No launches after this" }] : [];
  },
};

const minutesBetween = (a, b) => (Date.parse(b) - Date.parse(a)) / 60e3;
/** Is this strike ready, with nothing more to happen until the player says so? */
const strikeWaits = (p) => !p.launching && !p.clearing && !p.standing_down && ((p.when === "below" && p.armed_at <= S.d.time) || (p.when === "deck" && !!p.ready_at));

/** The one thing to know about a force. The first that applies wins. */
function forceState(u) {
  const say = (text, urgent = false) => ({ text, urgent });
  const strikes = S.d.strikes.filter((m) => m.source_id === u.id), searching = S.d.searches.filter((m) => m.source_id === u.id).reduce((n, m) => n + m.count, 0);
  const up = searching + strikes.reduce((n, m) => n + sum(m.aircraft), 0);
  const air = up && say(strikes.length ? `${up} in the air` : `${up} searching`);
  if (!isTf(u)) {
    const fighters = Object.entries(u.air).reduce((n, [k, x]) => n + (S.d.types[k]?.role === "fighter" ? x : 0), 0);
    return !u.operational ? say("Closed", true) : air || say(fighters ? `${fighters} fighter${fighters === 1 ? "" : "s"}` : sum(u.air) ? "Ready" : "No planes here");
  }
  const afloat = u.ships.filter((s) => !isSunk(s)), carriers = afloat.filter((s) => isCarrier(s) && s.deck).map((s) => ({ s, ...Decks.of(s.name) }));
  if (!afloat.length) return say("Sunk", true);
  if (carriers.some(({ s }) => !deckOpen(s))) return say("Deck closed", true);
  if (carriers.some(({ deck }) => deck.strike && strikeWaits(deck.strike))) return say("Strike waits for your order", true);
  if (carriers.some(({ forecast }) => forecast.conflicts.length)) return say(CLOSE_WARNING, true);
  const busy = carriers.find(({ deck }) => deck.strike);
  if (busy) { const text = strikePhase(busy.s, busy.deck); return say(text[0].toUpperCase() + text.slice(1)); }
  if (air) return air;
  if (u.landing) return say("Unloading");
  if (afloat.length < u.ships.length || afloat.some((s) => s.damage)) return say("Damaged");
  return say(u.waypoint && u.speed_kn ? `${Math.round(u.speed_kn)} kn` : "Stopped");
}
