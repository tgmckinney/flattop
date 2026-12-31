"use strict";
// Flight decks on the map page: the panel beside the map, its orders, and the preview of draft orders.
// Uses the page state `S` and `render` from app.js. Load after common.js and before app.js.

const ROLE_WORD = { fighter: "fighter", dive: "dive", torpedo: "torpedo", level: "level", search: "search" };
const minutesAfter = (iso, min) => new Date(Date.parse(iso + "Z") + min * 60e3).toISOString().slice(0, 19);
const hhmm = (iso) => fmtTime(iso, false);

// --- preview ---------------------------------------------------------------------------------
const PREVIEW_WAIT_MS = 250, PREVIEW_TIMEOUT_MS = 8000, PREVIEW_RETRY_MS = 3000;
const Decks = {
  preview: null, // last good answer: { forecast, decks }
  stale: false, // true while it does not match the draft
  error: null, // why the server refuses the draft
  wrong: null, // the order that it means, when the answer says so
  failed: false, // true after a request with no answer; it asks again
  routes: new Map(), // the way by sea for a move, by the move as JSON
  key: null, turn: null, timer: null, newest: 0,

  /** Ask what the draft does. Safe to call on every render: the same draft is asked once. */
  request(draft) {
    const turn = `${S.body.status.phase} ${S.d.time}`;
    if (turn !== this.turn) {
      Object.assign(this, { turn, preview: null, stale: false, error: null, failed: false, key: null });
      this.routes.clear(); // the forces have moved
    }
    const key = JSON.stringify(draft);
    if (key === this.key) return;
    this.key = key;
    clearTimeout(this.timer);
    const mine = ++this.newest;
    if (!Object.values(draft).some((list) => list.length)) return Object.assign(this, { preview: null, stale: false, error: null, failed: false });
    Object.assign(this, { stale: true, failed: false });
    this.timer = setTimeout(() => this.ask(draft, mine), PREVIEW_WAIT_MS);
  },
  async ask(draft, mine) {
    const body = JSON.stringify(draft); // the draft can change while we wait
    try {
      const preview = await api(`/api/seats/${seat}/preview`, { method: "POST", body, signal: AbortSignal.timeout(PREVIEW_TIMEOUT_MS) });
      if (mine !== this.newest) return;
      Object.assign(this, { preview, stale: false, error: null, failed: false });
      for (const o of JSON.parse(body).moves) if (preview.routes[o.tf_id]) this.routes.set(JSON.stringify(o), preview.routes[o.tf_id]);
    } catch (err) {
      if (mine !== this.newest) return;
      const at = wrongOrder(err, draft);
      this.error = err.status === 422 ? (at ? at.text : err.message) : null;
      this.wrong = at?.order ?? null;
      this.failed = !this.error;
      if (!this.error) this.timer = setTimeout(() => this.ask(draft, mine), PREVIEW_RETRY_MS);
    }
    render();
  },
  routeOf(move) { return this.routes.get(JSON.stringify(move)); },
  of(name) {
    const ship = S.d.tfs.flatMap((t) => t.ships).find((s) => s.name === name);
    return { deck: this.preview?.decks[name] ?? ship.deck, forecast: this.preview?.forecast[name] ?? S.d.forecast[name] ?? { blocks: [], conflicts: [] } };
  },
};

const FIELD_WORDS = { count: "Planes", fighters: "Fighters", speed_kn: "Speed", bearing_from: "Bearing from", bearing_to: "Bearing to" };
/** The order in `draft` that an error is about, and the reason in words. */
function wrongOrder(err, draft) {
  const i = err.loc?.findIndex((k) => Array.isArray(draft[k])) ?? -1;
  const order = i >= 0 && draft[err.loc[i]][err.loc[i + 1]];
  return order ? { order, text: `${FIELD_WORDS[err.loc.at(-1)] ?? err.loc.at(-1)}: ${err.message}` } : null;
}

/** Run `draw` and put back what the player was typing. */
function keepInputs(draw) {
  const el = document.activeElement, label = el?.matches?.("#game input, #game select, #game button, #game a, #deck-view h2") && (el.getAttribute("aria-label") || el.textContent);
  const typed = el?.matches?.("#game input") ? el.value : null, all = !!typed && String(getSelection()) === typed;
  const take = (x) => {
    x.focus({ preventScroll: true });
    if (typed == null) return;
    x.value = ""; // a number box has no caret position to set: a new value puts the caret at its end
    x.value = typed;
    if (all) x.select();
  };
  draw();
  if (label && el.isConnected) return document.activeElement === el ? undefined : take(el); // the same control is back, with its value
  if (!label) return;
  const again = [...document.querySelectorAll(`#game ${el.tagName}`)].find((x) => (x.getAttribute("aria-label") || x.textContent) === label);
  if (!again || again.disabled) return void $("#deck-view h2")?.focus({ preventScroll: true }); // it cannot take the focus: stay in the view
  take(again);
}

// --- words -----------------------------------------------------------------------------------
function targetText(p) {
  return p.contact_id ? `Target ${p.contact_id}.` : p.aim ? `Target ${fmtPos(p.aim)}.` : "No target yet.";
}

function strikeText(d, f) {
  const p = d.strike;
  if (!p) return "None in preparation.";
  const n = count(p.aircraft), up = count(p.up), arming = p.armed_at > S.d.time;
  const away = f.away_at ? ` Away by ${hhmm(f.away_at)}.` : "";
  const ready = p.ready_at ? " Ready now." : f.ready_at ? ` Ready ${hhmm(f.ready_at)}.` : "";
  if (p.standing_down) return up ? `${planesText(up)} going below to be unarmed.` : `${planesText(n)} standing down until ${hhmm(p.stand_down_at)}.`;
  if (p.launching) return `Launching. ${up} still on deck.${away}`;
  if (p.clearing) return `Going below. ${up} still on deck.`;
  if (up) return `${up} of ${n} on deck.${ready}${away} ${targetText(p)}`;
  if (p.when === "below") return `${n} ${arming ? `arming until ${hhmm(p.armed_at)}, then they wait` : "armed, waiting"} below. ${targetText(p)}`;
  return `${n} ${arming ? `arming until ${hhmm(p.armed_at)}` : "armed below"}.${ready}${away} ${targetText(p)}`;
}

function strikePhase(s, d) {
  const p = d.strike;
  if (!deckOpen(s)) return isSunk(s) ? "sunk" : "deck closed by damage";
  if (!p) return d.returning.length || d.landed.length ? "landing planes" : "deck open";
  if (p.launching) return "launching";
  if (p.standing_down || p.clearing) return "strike going below";
  if (count(p.up)) return p.ready_at ? "strike ready on deck" : "strike coming up";
  return p.armed_at > S.d.time ? "strike arming" : "strike armed below";
}

function dueText(ship, d) {
  const out = d.returning.map((r) => `${r.label}: ${count(r.aircraft)} over the ship${r.circled ? `, circling for ${r.circled} min` : ""}.`);
  for (const m of S.d.strikes) {
    const n = count(m.parts?.[ship.name]);
    if (n) out.push(`Strike ${m.id}: ${n}, due ${hhmm(m.return_at ?? minutesAfter(m.arrive_at, (Date.parse(m.arrive_at) - Date.parse(m.launched_at)) / 60e3))}.`);
  }
  for (const m of S.d.searches) if (m.ship === ship.name) out.push(`Search ${m.id}: ${m.count}, due ${hhmm(minutesAfter(m.launched_at, 120 * m.radius_nm / S.d.types[m.aircraft].speed_kn))}.`);
  for (const q of d.scouts) out.push(`${q.count} ${q.aircraft} wait to launch on a search.`);
  return out;
}

function patrolText(d) {
  const up = d.patrols.reduce((a, p) => a + count(p.aircraft), 0);
  const first = d.patrols.map((p) => p.up_since).sort()[0];
  if (!up) return d.want_patrol ? `None up. ${d.want_patrol} ordered.` : "None.";
  return `${up} up until ${hhmm(minutesAfter(first, 120))}.${d.want_patrol !== up ? ` ${d.want_patrol} ordered.` : ""}`;
}

function belowText(d) {
  const roles = {};
  for (const [k, n] of Object.entries(d.below)) if (n > 0) roles[S.d.types[k].role] = (roles[S.d.types[k].role] ?? 0) + n;
  return Object.entries(ROLE_WORD).filter(([r]) => roles[r]).map(([r, w]) => `${roles[r]} ${w}${r === "fighter" && roles[r] !== 1 ? "s" : ""}`).join(", ") || "None";
}

// --- orders ----------------------------------------------------------------------------------
const STANDING = ["strike_first", "landings_first"];
const DECK_WORDS = { launch_now: "launch what is on deck", clear: "clear the deck", stand_down: "stand down the strike", strike_first: "strike first", landings_first: "landings first" };
function deckOrderText(o) {
  if (o.action !== "retarget") return `${o.ship}: ${DECK_WORDS[o.action]}`;
  const target = o.contact_id ? `target ${o.contact_id}` : o.aim ? `target ${fmtPos(o.aim)}` : "";
  return `${o.ship}: ${[target, { launch: "launch when ready", deck: "wait on deck", below: "wait below" }[o.when]].filter(Boolean).join(", ")}`;
}
/** One order for the strike and one standing order for each ship: a new one replaces the old one. */
function giveDeckOrder(tf, ship, order) {
  const standing = STANDING.includes(order.action);
  S.draft.decks = S.draft.decks.filter((o) => o.ship !== ship.name || STANDING.includes(o.action) !== standing);
  if (!standing || (order.action === "landings_first") !== ship.deck.landings_first) S.draft.decks.push({ tf_id: tf.id, ship: ship.name, ...order });
  render();
}

function deckOrders(tf, ship) {
  const p = ship.deck.strike; // the strike the crew has, not one that is only in the draft
  const act = (text, order) => h("button", { class: "deck-button", onclick: () => giveDeckOrder(tf, ship, order) }, text);
  const buttons = [];
  if (p && !p.launching) {
    const up = count(p.up), target = p.contact_id || p.aim;
    if (up && target && S.d.isDay) buttons.push(act(`Launch ${up} now`, { action: "launch_now" }));
    if (!p.standing_down) {
      if (p.when !== "launch" && target) buttons.push(act("Launch when ready", { action: "retarget", when: "launch" }));
      if (p.when !== "deck") buttons.push(act("Wait on deck", { action: "retarget", when: "deck" }));
      if (up) buttons.push(act("Clear the deck", { action: "clear" }));
      buttons.push(act("Stand down", { action: "stand_down" }));
    }
  }
  const drafted = S.draft.decks.findLast((o) => o.ship === ship.name && STANDING.includes(o.action));
  const landings = drafted ? drafted.action === "landings_first" : ship.deck.landings_first;
  const rule = (text, on, action) => h("button", { class: `deck-button ${on ? "on" : ""}`, "aria-pressed": String(on), onclick: () => giveDeckOrder(tf, ship, { action }) }, text);
  const retarget = p && !p.launching && !p.standing_down && S.d.contacts.length > 0 && h("label", { class: "small" }, p.contact_id || p.aim ? "Change the target " : "Give it a target ",
    h("select", { "aria-label": `${ship.name}, new target`, onchange: (e) => e.target.value && giveDeckOrder(tf, ship, { action: "retarget", contact_id: e.target.value, when: p.when }) },
      h("option", { value: "" }, "Choose a contact"), S.d.contacts.map((c) => h("option", { value: c.id }, `${c.id}: ${c.description}`))));
  return h("div", { class: "deck-orders" }, buttons.length > 0 && h("div", { class: "row" }, buttons), retarget,
    h("div", { class: "row" }, h("span", { class: "small" }, "If both need the deck"), h("span", { class: "deck-pair", role: "group", "aria-label": `${ship.name}, standing order` },
      rule("Strike first", !landings, "strike_first"), rule("Landings first", landings, "landings_first"))));
}

function patrolOrder(tf, ship) {
  const drafted = S.draft.cap.find((o) => o.ship === ship.name);
  const inp = h("input", { type: "number", min: 0, "aria-label": "Fighters to keep up", value: drafted?.fighters ?? ship.deck.want_patrol });
  return h("div", { class: "row small" }, "Keep up", inp, "fighters by day", h("button", { "aria-label": `Set the patrol of ${ship.name}`, onclick: () => {
    S.draft.cap = S.draft.cap.filter((o) => o.ship !== ship.name).concat({ unit_id: tf.id, ship: ship.name, fighters: +inp.value }); render(); } }, "Set"));
}

// --- the panel -------------------------------------------------------------------------------
/** Planes of the strike that are below and will come up. */
const comingUp = (d) => { const p = d.strike; return p && p.when !== "below" && !p.standing_down && !p.clearing && !p.launching ? armedBelow(d) : 0; };

function deckSlots(ship, d) {
  const limit = DECK_LIMIT[ship.type], p = d.strike, up = count(p?.up), landed = onDeck(d) - up;
  const coming = comingUp(d);
  const kind = (i) => (i < up ? "up" : i < up + landed ? "landed" : i < up + landed + coming ? "coming" : "");
  const label = `${up + landed} of ${limit} places on deck are full${landed ? `, ${landed} with planes that just landed` : ""}${coming ? `, ${coming} more to come up` : ""}`;
  return h("div", { class: "slots", role: "img", "aria-label": label }, Array.from({ length: limit }, (_, i) => h("i", { class: kind(i) })));
}

function deckPanel(tf, ship) {
  const { deck: d, forecast: f } = Decks.of(ship.name), open = deckOpen(ship), due = dueText(ship, d);
  const row = (k, v) => [h("dt", {}, k), h("dd", {}, v)];
  return h("section", { class: "deck-panel", "data-ship": ship.name },
    h("h3", {}, `${ship.name}: ${strikePhase(ship, d)}`, notCurrent()),
    open && deckSlots(ship, d),
    h("a", { class: "open-deck", href: deckAddress(tf, ship), "aria-label": `Open the deck of ${ship.name}` }, "Open the deck view"),
    h("dl", {}, row("Strike", strikeText(d, f)), due.length > 0 && row("Coming in", due.map((t) => h("div", {}, t))), row("Patrol", patrolText(d)), row("Below", belowText(d))),
    [...dangerText(ship, d), ...new Set(f.conflicts)].map((t) => h("p", { class: "deck-warn" }, t)),
    open ? [patrolOrder(tf, ship), deckOrders(tf, ship)] : h("p", { class: "small" }, "She cannot launch or land planes until damage control opens the deck."));
}

// --- deck view -------------------------------------------------------------------------------
const deckAddress = (tf, ship) => `#deck/${encodeURIComponent(tf.id)}/${encodeURIComponent(ship.name)}`;

/** The player's carrier that the address names, or null for the map. */
function deckRoute() {
  let parts;
  try { parts = location.hash.slice(1).split("/").map(decodeURIComponent); } catch { return null; }
  if (parts[0] !== "deck" || S.body.status.role === "umpire") return null;
  const tf = S.d.tfs.find((t) => t.id === parts[1] && mine(t)), ship = tf?.ships.find((s) => s.name === parts[2] && isCarrier(s));
  return ship ? { tf, ship } : null;
}

// A plane from above, nose to the right, about 10 m long. Heavier types are drawn larger.
const PLANE = "M5 0Q4.6-.7 3.4-.75L2.3-.8 1.5-5.2Q.2-5.6-.3-5L-.5-.8-3.7-.45-4.1-2.2-5-2.1-5 2.1-4.1 2.2-3.7.45-.5.8-.3 5Q.2 5.6 1.5 5.2L2.3.8 3.4.75Q4.6.7 5 0Z";
const PLANE_LOOK = { torpedo: ["#ff9d85", 1.12], level: ["#ff9d85", 1.2], dive: ["#e8c15a", .95], search: ["#9fd3c7", .9], fighter: ["#eef3f2", .82] };
const HEAVY_FIRST = Object.keys(PLANE_LOOK);
const look = (type) => PLANE_LOOK[S.d.types[type].role];
const STATE_WORD = { coming: "on the way up", landed: "just landed, taking on fuel", up: "armed, on deck" };

function planeShape(type, state, attrs = {}) {
  const [color, size] = look(type), scale = attrs.scale ?? 1, outline = state === "coming";
  return Ships.svg("path", { d: PLANE, "data-state": state, "data-type": type, class: `plane ${state}`,
    transform: `translate(${attrs.x ?? 0} ${attrs.y ?? 0}) scale(${(size * scale).toFixed(2)})`,
    fill: outline ? "none" : color, stroke: outline ? color : state === "landed" ? "#fff" : state === "armed" ? "#ff8a80" : "#1d2c36",
    "stroke-width": outline ? .55 : state === "landed" || state === "armed" ? .5 : .25, "stroke-dasharray": state === "landed" ? "1.6 1" : null });
}
/** One entry for each plane, heavy types first. */
const eachPlane = (planes, state) => Object.entries(planes ?? {}).filter(([, n]) => n > 0)
  .sort(([a], [b]) => HEAVY_FIRST.indexOf(S.d.types[a].role) - HEAVY_FIRST.indexOf(S.d.types[b].role))
  .flatMap(([type, n]) => Array.from({ length: n }, () => ({ type, state })));

/** Flight deck and island as [from, to] in metres from the stern, read from the side view of her class. */
function deckPlan(ship) {
  const o = Ships.classes && Ships.outline(ship);
  if (!o) return { deck: [0, ship.type === "CV" ? 245 : 170], islands: [] };
  const boxes = o.outline.split("Z").map((s) => [...s.matchAll(/(-?[\d.]+),(-?[\d.]+)/g)].map((m) => [+m[1], -m[2]])).filter((p) => p.length)
    .map((p) => ({ from: Math.min(...p.map((q) => q[0])), to: Math.max(...p.map((q) => q[0])), low: Math.min(...p.map((q) => q[1])), top: Math.max(...p.map((q) => q[1])) }));
  const deck = boxes.find((b) => b.top - b.low < 3 && b.to - b.from > .7 * o.length_m);
  if (!deck) return { deck: [0, o.length_m], islands: [] };
  const islands = boxes.filter((b) => Math.abs(b.low - deck.top) < .5 && b.top - b.low > 4 && b.to - b.from > 8 && b.to - b.from < 80);
  return { deck: [deck.from, deck.to], islands: islands.map((b) => [b.from, b.to]) };
}

/** Planes to draw as outlines. A strike that has not started to come up is still in the hangar. */
const onTheWay = (d) => (count(d.strike?.up) ? comingUp(d) : 0);

function deckDrawing(ship, d) {
  const { deck: [from, to], islands } = deckPlan(ship), open = deckOpen(ship), svg = Ships.svg, len = to - from;
  const beam = ship.type === "CV" ? 27 : 25, row = (beam - 1.5) / 3, p = d.strike;
  const coming = onTheWay(d) ? Object.fromEntries(Object.entries(p.aircraft).map(([k, n]) => [k, n - (p.up[k] ?? 0)])) : {};
  // Fighters come up first and are parked forward, so planes still to come leave a gap at the stern of each type.
  const strike = eachPlane(p ? addAir(p.up, coming) : {}).reduce((out, { type }) => {
    const first = out.filter((x) => x.type === type).length;
    return [...out, { type, state: first < (coming[type] ?? 0) ? "coming" : "up" }];
  }, []);
  const landed = eachPlane(addAir(...d.landed.map((x) => x.aircraft)), "landed");
  const place = (list, x0, step) => list.map(({ type, state }, i) => {
    const c = Math.floor(i / 3), r = i % 3;
    return planeShape(type, state, { x: (x0 + c * step + (r === 1 ? 2.2 : 0)).toFixed(1), y: (.75 + row * (r + .5)).toFixed(1), scale: .72 });
  });
  const aft = Math.ceil(strike.length / 3) * 9.3, fore = Math.ceil(landed.length / 3) * 9.3, clear = len - aft - fore, middle = from + aft + clear / 2;
  const text = (s) => clear > 45 && svg("text", { x: middle, y: 5, "text-anchor": "middle" }, s);
  const says = [`Flight deck of ${ship.name} from above`, !open && "closed by damage", `${onDeck(d)} of ${DECK_LIMIT[ship.type]} places are full`,
    ...Object.entries(STATE_WORD).map(([state, word]) => { const n = [...strike, ...landed].filter((x) => x.state === state).length; return n > 0 && `${n} ${word}`; })].filter(Boolean).join(", ");
  const deckPath = `M${from} 3Q${from} 0 ${from + 3} 0L${to - 18} 0Q${to - 2} 2 ${to} ${beam / 2}Q${to - 2} ${beam - 2} ${to - 18} ${beam}L${from + 3} ${beam}Q${from} ${beam} ${from} ${beam - 3}Z`;
  return svg("svg", { class: "deck-drawing", viewBox: `${from - 2} -2 ${len + 4} ${beam + (islands.length ? 10 : 4)}`, role: "img", "aria-label": says },
    svg("path", { class: `flight-deck ${S.d.side ?? ""} ${open ? "" : "closed"}`, d: deckPath }),
    svg("path", { class: "centre-line", d: `M${from + 5} ${beam / 2}H${to - 8}` }),
    svg("path", { class: "lifts", d: [.14, .47, .79].map((x) => `M${(from + x * len).toFixed(1)} ${beam / 2 - 6.5}h13v13h-13Z`).join("") }),
    ...islands.map(([a, b], i) => svg("path", { class: i ? "funnel" : "island", d: `M${a} ${beam}H${b}v5q${-(b - a) / 2} 3 ${-(b - a)} 0Z` })),
    ...[!open ? text("Closed by damage") : S.d.isDay && (p?.ready_at || p?.launching) && !p.clearing && !p.standing_down && !landed.length ? text("Clear for takeoff") : null].filter(Boolean),
    ...place(strike, from + 8, 9.3), ...place(landed, to - 14, -9.3));
}

/** Planes in the hangar, a group for each state. */
function hangar(d) {
  const p = d.strike, left = p ? Object.fromEntries(Object.entries(p.aircraft).map(([k, n]) => [k, n - (p.up[k] ?? 0)])) : {};
  const arming = p && p.armed_at > S.d.time, scouts = addAir(...d.scouts.map((q) => ({ [q.aircraft]: q.count - q.up })));
  const groups = [[onTheWay(d) ? {} : left, "armed", p?.standing_down ? "Armed, standing down" : !arming ? "Armed" : p.when === "below" ? "Arming, then wait below" : "Arming"],
    [scouts, "scouts", "Scouts that wait to launch"], [d.below, "below", "Not armed"]];
  return h("div", { class: "hangar" }, h("h3", {}, `Below: ${count(d.below) + (onTheWay(d) ? 0 : count(left)) + count(scouts)}`),
    groups.filter(([air]) => count(air)).map(([air, state, word]) => h("div", {}, h("p", { class: "small" }, `${word}: ${airText(air)}`),
      h("div", { class: "parked", "aria-hidden": "true" }, eachPlane(air, state).map((x) => Ships.svg("svg", { viewBox: "-6.5 -6.5 13 13" }, planeShape(x.type, state)))))));
}

function planeKey(d) {
  const types = Object.keys(aboardShip(d)).filter((k) => aboardShip(d)[k] > 0).sort((a, b) => HEAVY_FIRST.indexOf(S.d.types[b].role) - HEAVY_FIRST.indexOf(S.d.types[a].role));
  return h("div", { class: "plane-key small" }, types.map((k) => h("span", {}, Ships.svg("svg", { viewBox: "-6.5 -6.5 13 13", "aria-hidden": "true" }, Ships.svg("path", { d: PLANE, fill: look(k)[0], transform: `scale(${look(k)[1]})` })), S.d.types[k].name)),
    onTheWay(d) > 0 && h("span", {}, "Outline: still to come up"), d.landed.length > 0 && h("span", {}, "Dashed edge: just landed"));
}

// --- schedule --------------------------------------------------------------------------------
const LANES = { strike: "Strike", scouts: "Scouts", patrol: "Patrol", deck: "Flight deck" };
// Color, then the words for a bar of 40 minutes or more, 20 minutes or more, and less.
const BAR = { arm: ["work", "Arm below", "Arm below", "Arm"], up: ["move", "Bring up", "Bring up", "Up"], ready: ["go", "Ready on deck", "Ready", "Ready"], turn: ["move", "Turn into wind", "Turn", "Turn"], launch: ["go", "Launch", "Launch", "Launch"],
  down: ["move", "Take below", "Take below", "Down"], flying: ["air", "In the air", "In the air", "Air"], circle: ["stop", "Circling", "Circling", "Circle"], land: ["move", "Land", "Land", "Land"],
  refuel: ["work", "Taking on fuel", "Fuel", "Fuel"], strike: ["stop", "Strike on deck. Nothing can land.", "Strike on deck", "Full"], open: ["air", "Open", "Open", "Open"] };
const MOVES = ["up", "down", "launch", "land"]; // matches flattop.deck: these count planes moved
const BACK_MIN = 30, AHEAD_MIN = 120;

/** Add blocks in time order. Work that goes on makes one longer bar; planes moved add up. */
function joinBlocks(blocks) {
  const out = [];
  for (const b of blocks) {
    const same = out.find((x) => x.lane === b.lane && x.kind === b.kind && x.end === b.start && (MOVES.includes(b.kind) || x.planes === b.planes));
    if (!same) out.push({ ...b });
    else { same.end = b.end; if (MOVES.includes(b.kind)) same.planes += b.planes; }
  }
  return out;
}

/** What the crew did in the last half hour and will do in the next two hours, a row for each job. */
function schedule(ship, d, f) {
  const from = minutesAfter(S.d.time, -BACK_MIN), total = BACK_MIN + AHEAD_MIN;
  const at = (iso) => Math.min(100, Math.max(0, (Date.parse(iso + "Z") - Date.parse(from + "Z")) / 60e3 / total * 100));
  const bars = joinBlocks([...d.recent, ...f.blocks]).filter((b) => at(b.end) > 0 && at(b.start) < 100);
  const lane = ([id, name]) => {
    const rows = []; // bars that overlap go on rows of their own
    for (const b of bars.filter((x) => x.lane === id).sort((x, y) => x.start.localeCompare(y.start))) (rows.find((r) => r.at(-1).end <= b.start) ?? rows[rows.push([]) - 1]).push(b);
    return [h("b", {}, name, id === "deck" && !deckOpen(ship) && h("span", { class: "hit small" }, " closed by damage")), h("ul", { class: "lane", "aria-label": name }, h("i", { class: "now", "aria-hidden": "true" }), (rows.length ? rows : [[]]).map((r, i) => r.map((b) => {
      const shown = Math.round((at(b.end) - at(b.start)) * total / 100), [look, word, middle, short] = BAR[b.kind];
      const text = shown < 20 ? short : `${shown < 40 ? middle : word}${b.planes ? ` ${b.planes}` : ""}`, // no number in a short bar: it could be cut
        says = `${hhmm(b.start)} to ${hhmm(b.end)}: ${word}${b.planes ? `, ${planesText(b.planes)}` : ""}`;
      return h("li", { class: `bar ${look}`, title: says, "aria-label": says, "data-lane": id, "data-kind": b.kind, "data-from": hhmm(b.start), "data-to": hhmm(b.end), "data-planes": b.planes,
        style: `left:${at(b.start)}%;width:${at(b.end) - at(b.start)}%;top:${i * 30}px` }, text);
    })), h("li", { class: "height", "aria-hidden": "true", style: `height:${Math.max(1, rows.length) * 30 - 2}px` }))];
  };
  const ticks = Array.from({ length: total / 30 + 1 }, (_, i) => i * 30);
  return h("section", { class: "schedule" }, h("h3", {}, "Deck schedule", notCurrent()),
    h("div", { class: "plan", tabindex: 0, role: "region", "aria-label": `Deck schedule of ${ship.name}` }, h("div", { class: "plan-grid" },
      h("b", {}), h("div", { class: "ticks", "aria-hidden": "true" }, ticks.map((m) => h("span", { style: `left:${m / total * 100}%` }, m === BACK_MIN ? `Now ${hhmm(S.d.time)}` : hhmm(minutesAfter(from, m))))), Object.entries(LANES).map(lane))),
    [...new Set(f.conflicts)].map((t) => h("p", { class: "deck-warn" }, t)));
}

function deckView({ tf, ship }) {
  const { deck: d, forecast: f } = Decks.of(ship.name), open = deckOpen(ship), due = dueText(ship, d), sunk = isSunk(ship);
  const others = S.d.tfs.filter(mine).flatMap((t) => t.ships.filter((s) => isCarrier(s) && !isSunk(s) && s !== ship).map((s) => h("a", { href: deckAddress(t, s) }, s.name)));
  const fact = (k, v) => h("div", {}, h("h3", {}, k), [v].flat().map((t) => h("p", {}, t)));
  const top = h("div", { class: "deck-top" }, h("a", { href: "#map" }, "Back to the map"), h("h2", { tabindex: -1 }, `${ship.name}: ${strikePhase(ship, d)}`, notCurrent()),
    others.length > 0 && h("nav", { "aria-label": "Other carriers" }, others));
  const waits = S.body.status.awaiting_umpire && h("p", { class: "deck-warn" }, `A battle waits for its result. ${S.body.status.can_resolve ? "Enter it on the map page." : "The umpire enters it."}`);
  const phase = h("div", { class: "orders-now" }, ordersPanel());
  if (sunk) return [top, h("p", {}, `${ship.name} has sunk. Her planes in the air look for another deck.`), waits, h("div", { class: "deck-columns" }, phase, h("section", {}, h("h2", {}, "Log"), Log.list()))];
  return [top, waits,
    h("section", {}, h("div", { class: "deck-head" }, h("h3", {}, `On deck: ${onDeck(d)} of ${DECK_LIMIT[ship.type]}`), planeKey(d)), deckDrawing(ship, d), hangar(d)),
    h("div", { class: "deck-columns" },
      h("section", { class: "deck-facts" }, fact("Strike", strikeText(d, f)), fact("Coming in", due.length ? due : "None."), fact("Patrol", patrolText(d)),
        dangerText(ship, d).length > 0 && h("div", { class: "deck-warn" }, h("h3", {}, "If she is hit now"), dangerText(ship, d).map((t) => h("p", {}, t)))),
      h("section", {}, h("h2", {}, "Deck orders"), open ? [patrolOrder(tf, ship), deckOrders(tf, ship)] : h("p", { class: "small" }, "She cannot launch or land planes until damage control opens the deck.")),
      phase),
    schedule(ship, d, f),
    h("div", { class: "deck-columns" }, open && airOrders(tf, [ship]), h("section", {}, h("h2", {}, "Log"), Log.list()))];
}

const notCurrent = () => Decks.stale && h("span", { class: "not-current" }, "Not current");

/** Show the deck view for `at`, or the map for null. Scroll places and the control in use stay. */
function showDeckView(at) {
  const view = $("#deck-view");
  $("#game").classList.toggle("deck-open", !!at);
  view.hidden = !at;
  if (!at) return view.replaceChildren();
  const y = view.scrollTop, x = $(".plan", view)?.scrollLeft ?? 0;
  view.replaceChildren(...deckView(at).filter(Boolean));
  view.scrollTop = y;
  if ($(".plan", view)) $(".plan", view).scrollLeft = x;
}

addEventListener("hashchange", () => {
  if (!S.body) return;
  const was = $("#deck-view h2") && S.deckShip, at = deckRoute();
  S.deckShip = at?.ship.name;
  if (at && S.form.search?.ship && S.form.search.ship !== at.ship.name) S.form.search = null;
  render();
  if (at) { $("#deck-view").scrollTop = 0; $("#deck-view h2").focus(); }
  else if (was && !S.picking) document.querySelector(`.deck-panel[data-ship="${CSS.escape(was)}"] .open-deck`)?.focus();
});
