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
  key: null, turn: null, timer: null, newest: 0,

  /** Ask what the draft does. Safe to call on every render: the same draft is asked once. */
  request(draft) {
    const turn = `${S.body.status.phase} ${S.d.time}`;
    if (turn !== this.turn) Object.assign(this, { turn, preview: null, stale: false, error: null, key: null });
    const key = JSON.stringify(draft);
    if (key === this.key) return;
    this.key = key;
    clearTimeout(this.timer);
    const mine = ++this.newest;
    if (!Object.values(draft).some((list) => list.length)) return Object.assign(this, { preview: null, stale: false, error: null });
    this.stale = true;
    this.timer = setTimeout(() => this.ask(draft, mine), PREVIEW_WAIT_MS);
  },
  async ask(draft, mine) {
    try {
      const preview = await api(`/api/seats/${seat}/preview`, { method: "POST", body: JSON.stringify(draft), signal: AbortSignal.timeout(PREVIEW_TIMEOUT_MS) });
      if (mine !== this.newest) return;
      Object.assign(this, { preview, stale: false, error: null });
    } catch (err) {
      if (mine !== this.newest) return;
      this.error = err.status === 422 ? err.message : null;
      if (!this.error) this.timer = setTimeout(() => this.ask(draft, mine), PREVIEW_RETRY_MS);
    }
    keepInputs(render);
  },
  of(name) {
    const ship = S.d.tfs.flatMap((t) => t.ships).find((s) => s.name === name);
    return { deck: this.preview?.decks[name] ?? ship.deck, forecast: this.preview?.forecast[name] ?? S.d.forecast[name] ?? { blocks: [], conflicts: [] } };
  },
};

/** Run `draw` and put back what the player was typing. */
function keepInputs(draw) {
  const el = document.activeElement, label = el?.matches?.("#game input, #game select, #game button") && (el.getAttribute("aria-label") || el.textContent);
  const typed = el?.matches?.("#game input") ? el.value : null;
  draw();
  if (!label) return;
  const again = [...document.querySelectorAll(`#game ${el.tagName}`)].find((x) => (x.getAttribute("aria-label") || x.textContent) === label);
  if (!again) return;
  if (typed != null) again.value = typed;
  again.focus({ preventScroll: true });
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
  keepInputs(render);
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
function deckSlots(ship, d) {
  const limit = DECK_LIMIT[ship.type], p = d.strike, up = count(p?.up), landed = onDeck(d) - up;
  const coming = p && p.when !== "below" && !p.standing_down && !p.clearing && !p.launching ? armedBelow(d) : 0;
  const kind = (i) => (i < up ? "up" : i < up + landed ? "landed" : i < up + landed + coming ? "coming" : "");
  const label = `${up + landed} of ${limit} places on deck are full${landed ? `, ${landed} with planes that just landed` : ""}${coming ? `, ${coming} more to come up` : ""}`;
  return h("div", { class: "slots", role: "img", "aria-label": label }, Array.from({ length: limit }, (_, i) => h("i", { class: kind(i) })));
}

function deckPanel(tf, ship) {
  const { deck: d, forecast: f } = Decks.of(ship.name), open = deckOpen(ship), due = dueText(ship, d);
  const row = (k, v) => [h("dt", {}, k), h("dd", {}, v)];
  return h("section", { class: "deck-panel", "data-ship": ship.name },
    h("h3", {}, `${ship.name}: ${strikePhase(ship, d)}`, Decks.stale && h("span", { class: "not-current" }, "Not current")),
    open && deckSlots(ship, d),
    h("dl", {}, row("Strike", strikeText(d, f)), due.length > 0 && row("Coming in", due.map((t) => h("div", {}, t))), row("Patrol", patrolText(d)), row("Below", belowText(d))),
    [...dangerText(ship, d), ...new Set(f.conflicts)].map((t) => h("p", { class: "deck-warn" }, t)),
    open ? [patrolOrder(tf, ship), deckOrders(tf, ship)] : h("p", { class: "small" }, "She cannot launch or land planes until damage control opens the deck."));
}
