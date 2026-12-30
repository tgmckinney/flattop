"use strict";
// Helpers shared by the map page and the forces page. Load this first.

const $ = (s, el = document) => el.querySelector(s);
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat(Infinity)) if (k != null && k !== false) el.append(k.nodeType ? k : String(k));
  return el;
}
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => (t.hidden = true), 6000);
}
async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "content-type": "application/json" }, ...opts });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) {
    const d = body.detail;
    const err = new Error(typeof d === "string" ? d : d ? d.map((e) => e.msg).join("; ") : r.statusText);
    err.status = r.status;
    err.loc = Array.isArray(d) ? d[0]?.loc : null; // the part of the request that is wrong
    throw err;
  }
  return body;
}
const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body) });

const fmtPos = (p) => `${Math.abs(p.lat).toFixed(1)}°${p.lat < 0 ? "S" : "N"} ${Math.abs(p.lon).toFixed(1)}°${p.lon < 0 ? "W" : "E"}`;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function fmtTime(iso, withDate = true) {
  const [d, t] = iso.split("T");
  const [y, m, day] = d.split("-");
  return (withDate ? `${+day} ${MONTHS[+m - 1]} ${y} ` : "") + t.slice(0, 5);
}
const sum = (o) => Object.values(o || {}).reduce((a, b) => a + b, 0);
const airText = (air) => Object.entries(air || {}).filter(([, n]) => n > 0).map(([k, n]) => `${n} ${k}`).join(", ") || "none";

const seat = new URLSearchParams(location.search).get("seat");
const isSunk = (s) => s.damage >= s.ratings.capacity;
const deckOpen = (s) => s.ratings.deck_out_at != null && !isSunk(s) && s.damage < s.ratings.deck_out_at;

// --- flight decks ------------------------------------------------------------------------------
const DECK_LIMIT = { CV: 36, CVL: 24 }; // matches flattop.deck
const isCarrier = (s) => s.type === "CV" || s.type === "CVL";
const count = (planes) => sum(planes);
const addAir = (...groups) => groups.reduce((a, g) => { for (const [k, n] of Object.entries(g ?? {})) a[k] = (a[k] ?? 0) + n; return a; }, {});
/** Planes on board one carrier, in any state. */
const aboardShip = (d) => addAir(d.below, d.strike?.aircraft, ...d.landed.map((x) => x.aircraft), ...d.scouts.map((q) => ({ [q.aircraft]: q.count - q.up })));
/** Planes on board a task force or at a base. A task force also carries floatplanes. */
const aboard = (u) => addAir(u.air, ...(u.ships ?? []).filter((s) => s.deck && !isSunk(s)).map((s) => aboardShip(s.deck)));
const onDeck = (d) => count(d.strike?.up) + d.landed.reduce((a, x) => a + count(x.aircraft), 0);
const armedBelow = (d) => count(d.strike?.aircraft) - count(d.strike?.up);
const planesText = (n) => `${n} plane${n === 1 ? "" : "s"}`;
/** What a hit does to a carrier with these planes aboard. */
function dangerText(ship, d) {
  const limit = DECK_LIMIT[ship.type], up = onDeck(d), below = armedBelow(d), times = (n) => (1 + Math.min(n, limit) / limit).toFixed(1);
  return [up && `Bomb hits count ${times(up)} times: ${planesText(up)} on deck.`, below && `Torpedo hits count ${times(below)} times: ${planesText(below)} armed below.`].filter(Boolean);
}
/** The same for a battle: one row of the server's table of planes caught. It leaves out what the reader may not know. */
const caughtText = (c) => [`${c.on_deck} on deck, bombs × ${c.bomb_factor.toFixed(2)}`,
  c.armed_below != null && `${c.armed_below} armed below, torpedoes × ${c.torpedo_factor.toFixed(2)}`].filter(Boolean).join("; ");
