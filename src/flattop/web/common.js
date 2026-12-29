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
