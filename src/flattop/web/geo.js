"use strict";
// Positions, distances and shapes for a map. Shared by the map page and the replay.

// --- geo (matches flattop.geo) ---------------------------------------------------------------
const R_NM = 3440.065, rad = (d) => (d * Math.PI) / 180, deg = (r) => (r * 180) / Math.PI;
function dest(p, brg, nm) {
  const d = nm / R_NM, b = rad(brg), la = rad(p.lat), lo = rad(p.lon);
  const la2 = Math.asin(Math.sin(la) * Math.cos(d) + Math.cos(la) * Math.sin(d) * Math.cos(b));
  const lo2 = lo + Math.atan2(Math.sin(b) * Math.sin(d) * Math.cos(la), Math.cos(d) - Math.sin(la) * Math.sin(la2));
  return { lat: deg(la2), lon: deg(lo2) };
}
function dist(a, b) {
  const dla = rad(b.lat - a.lat), dlo = rad(b.lon - a.lon);
  const x = Math.sin(dla / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dlo / 2) ** 2;
  return 2 * R_NM * Math.asin(Math.sqrt(x));
}
function bearing(a, b) {
  const y = Math.sin(rad(b.lon - a.lon)) * Math.cos(rad(b.lat));
  const x = Math.cos(rad(a.lat)) * Math.sin(rad(b.lat)) - Math.sin(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.cos(rad(b.lon - a.lon));
  return (deg(Math.atan2(y, x)) + 360) % 360;
}
const wrapLon = (lon) => (lon >= -180 && lon <= 180 ? lon : ((((lon + 180) % 360) + 360) % 360) - 180);
// The map draws longitudes without a jump at 180°: each point goes to the copy of the world nearest the middle of the game.
let midLon = 161;
const ll = (p) => [Math.abs(p.lon - midLon) <= 180 ? p.lon : midLon + wrapLon(p.lon - midLon), p.lat];
const setMiddle = (lon) => { midLon = lon; };
/** Where a position is on a map. The map renumbers its own middle past 180°, so go by where it is now. */
function pointOn(map, p) {
  const mid = map.getCenter().lng;
  return map.project([mid + wrapLon(p.lon - mid), p.lat]);
}
const areaWidth = (a) => (((a.east - a.west) % 360) + 360) % 360 || 360;
/** West, south, east, north for the map. East can pass 180. */
const areaBox = (a) => [a.west, a.south, a.west + areaWidth(a), a.north];
function circle(p, nm, n = 72) {
  return Array.from({ length: n + 1 }, (_, i) => ll(dest(p, (i * 360) / n, nm)));
}
function sector(o, from, to, nm) {
  let w = (((to - from) % 360) + 360) % 360;
  if (w === 0) w = 360;
  const n = Math.max(8, Math.ceil(w / 3));
  const arc = Array.from({ length: n + 1 }, (_, i) => ll(dest(o, from + (w * i) / n, nm)));
  return [ll(o), ...arc, ll(o)];
}
